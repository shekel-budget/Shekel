"""The app, the per-test database, and the fixtures every test runs under.

``tests/conftest.py`` loads this module as a plugin once the environment is set, so pytest
finds every fixture here by its own name, scope and autouse.
"""

import bcrypt
import pytest
from flask import Flask
from jinja2 import StrictUndefined, Undefined

from app import create_app, ref_cache, ref_loader, tax_law as app_tax_law
from app.extensions import db
from app.jinja_globals import register_ref_id_globals
from tests._fixture_profile import (
    _profile_new_timings,
    _profile_step,
    _profile_write_row,
)
from tests._per_request_globals import PerRequestGlobalsClient
from tests._seed_owner_fixtures import log_in_seed_user
from tests._seeded_start_states import (
    SEEDED_STATE_BUILDERS,
    built_worlds,
    declared_seeded_state,
)
from tests._test_helpers import (
    bind_db_clock_rewriter,
    step_down_through_the_old_credit_drop,
    step_down_through_the_transfer_column_drop,
)
from tests._worker_database import (
    WORKER_DB_NAME,
    clone_worker_database,
    drop_worker_database,
)


# --- App & DB Fixtures ---------------------------------------------------


@pytest.fixture(scope="session", autouse=True)
def fast_bcrypt():
    """Use minimum bcrypt rounds (4) for all tests.

    Bcrypt's default work factor (12) makes each hash take ~250ms.
    Rounds=4 reduces this to ~2ms, saving 10+ seconds across the
    full suite without affecting test correctness.
    """
    _original_gensalt = bcrypt.gensalt

    def _fast_gensalt(rounds=4, prefix=b"2b"):
        """Generate a bcrypt salt with minimum work factor."""
        return _original_gensalt(rounds=rounds, prefix=prefix)

    bcrypt.gensalt = _fast_gensalt
    yield
    bcrypt.gensalt = _original_gensalt


@pytest.fixture(scope="session", autouse=True)
def each_request_has_its_own_g():
    """Give every test-client request a ``flask.g`` of its own, as production does.

    The ``own_database`` fixture below runs each test inside ONE application context,
    and a test-client request REUSES that context -- and its ``g`` -- rather
    than pushing its own.  Flask-Login caches the signed-in user on ``g``, so
    before this, once any request had cached one, every later request in the
    test was answered as that user, whichever client sent it (ledger row
    ``balance:BAL-521``, plan step ``balance:X-cr``).
    :class:`tests._per_request_globals.PerRequestGlobalsClient` gives each
    request a fresh ``g`` and puts the test's back afterwards; its module
    docstring carries the measurement and the design.

    **Set on the ``Flask`` CLASS, not on the session's app**, because the
    suite builds more apps than that one: a test that calls
    ``create_app("testing")`` itself and requests inside its own
    ``with that_app.app_context():`` shares a ``g`` across those requests in
    exactly the same way.  Session-scoped and autouse so it is in place before
    any fixture or test makes a client, and undone when the session ends.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Flask, "test_client_class", PerRequestGlobalsClient)
        yield


@pytest.fixture(scope="session", name="app")
def _app():
    """Create the Flask application configured for testing.

    **It refuses a name nothing gave a template**, by Jinja's own ``StrictUndefined``, where
    the app prints one as nothing: a page that lost its words passed every test, as the credit
    card box in an item's popup did (step#7646).  Only the suite does, since on the app a lost
    word should cost the word and not the page.  A truth test (``{% if x %}``, ``x or y``)
    answers as it does in the app: a page asks one about what its route may leave out.

    Set on the ``Flask`` CLASS, as :func:`each_request_has_its_own_g` sets the client, so an
    app a test builds for itself refuses one too.  Every test runs under this fixture
    (``own_database`` asks for it), so it stands before any test builds one.
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(StrictUndefined, "__bool__", Undefined.__bool__)
        patch.setattr(
            Flask, "jinja_options", {**Flask.jinja_options, "undefined": StrictUndefined},
        )
        yield create_app("testing")


@pytest.fixture(scope="session", autouse=True, name="setup_database")
def _setup_database(app):
    """One-time per-session prep: read the reference ids, drop the start-up database.

    That database was cloned from ``shekel_test_template`` at conftest
    module-load time (:func:`tests._worker_database.bootstrap_worker_database`).
    Every database of a run is a clone of that one template, which keeps its
    row ids, so what is read here is what each test's own database holds, and
    no test reads it again: it was 30 statements a test until step#7589.

    Then the start-up database is dropped, with the engine released
    first, as the ``own_database`` fixture's teardown releases it.  It served no
    test, and a test's database lives exactly as long as the test
    (ruling#3870): each test's ``own_database`` clones under this worker's
    name with no drop before it, so the first one must find the name
    free, and a world's build takes the name as its scratch the same
    way.  ``pytest_sessionfinish`` (``tests/conftest.py``) still drops
    the name if a session ends with a database standing under it.

    It also binds the frozen-clock statement rewriter to the engine
    (finding N-65, balance plan step X-h).  **Here, and not lazily when a
    test first flushes**: binding on first flush made the rewriter's
    installation depend on some earlier test in the same worker process
    having flushed ORM state under a frozen clock, so a frozen test whose
    only writes were bulk ``query.update(...)`` silently got the real wall
    clock.  Same test, same assertion, opposite result depending on
    scheduling -- a fail-OPEN gate.  The listener is inert until a test
    freezes, so binding it before any test runs costs nothing and removes
    the order dependence.

    Returns:
        The :class:`app.ref_cache.RefRows` every test starts on.
    """
    with app.app_context():
        ref_rows, _unavailable = ref_loader.read(db.session)
        bind_db_clock_rewriter(db.engine)
        db.session.remove()
        db.engine.dispose()
    drop_worker_database(WORKER_DB_NAME)
    return ref_rows


@pytest.fixture(scope="session")
def _seeded_snapshots(request, app):
    """Every world this run's tests declare, built ONCE on this worker, in one pass.

    Requested only by :func:`_declared_world`, from inside the ``own_database`` fixture of
    the first test on this worker that declares a world, before that test's
    clone exists, so it runs with the worker's database name free, which a
    build needs (:func:`tests._seeded_start_states.built_worlds`).  A run whose
    tests declare no world never builds one.

    Yields:
        ``{name: (snapshot_database_name, ids)}``, every snapshot dropped at
        this worker's session end.
    """
    with built_worlds(request.session.items, app) as worlds:
        yield worlds


def _declared_world(request):
    """``(snapshot_database_name, ids)`` of the world *request*'s test declared.

    The first call for a declaring test on this worker builds every declared
    world (:func:`_seeded_snapshots`); each later one reads what that built.

    Args:
        request: The test's pytest request.

    Returns:
        The pair, or ``None`` when the test declared no world.
    """
    name = declared_seeded_state(request.node)
    if name is None:
        return None
    return request.getfixturevalue("_seeded_snapshots")[name]


@pytest.fixture(autouse=True)
def own_database(app, request, setup_database):
    """Give each test a freshly-cloned database, and hand back nothing.

    **It yields no value, and a test never names it** (step#7323).  It runs for
    every test by itself, and the object a test reads its database through is
    the one ``app.extensions`` holds, so whoever reads it imports it:
    ``from app.extensions import db``.  A fixture named ``db`` that yielded the
    same object gave it two names, and in most files the one hid the other.

    What a seeded start state's builder needs of the environment, the
    two-factor key and the breached-password check turned off, is written in
    ``tests/conftest.py`` before the app is imported, so no fixture order can
    miss it.  ``setup_database`` is ready before this runs, since pytest sets a
    session's fixtures up before any one test's.

    Clones the per-worker DB from ``shekel_test_template`` via
    ``CREATE DATABASE ... TEMPLATE ... STRATEGY WAL_LOG``
    (Phase 3b of test-performance-implementation-plan.md), and drops
    it when the test ends.  Each test gets bit-for-bit the same start
    state the prior TRUNCATE+reseed cycle provided:

      * ``system.audit_log`` empty -- the template carries zero
        rows by construction; ``scripts/build_test_template.py``
        truncates the log after the seed commits.
      * No rows in ``budget.*`` / ``auth.*`` / ``salary.*`` -- the
        template is freshly migrated and seeded with reference
        data only.
      * Full ref-data seed in ``ref.*`` including the 19
        ``ref.account_types`` built-ins.
      * In-process ``ref_cache`` and the Jinja globals drawn from it
        as the worker read them once (``setup_database``), whatever
        an earlier test loaded in their place.

    **A test that declares a SEEDED START STATE gets the first, third and
    fourth of those and not the second** (plan step balance:X-be-2): its
    database is cloned from that world's snapshot, so it starts holding the
    rows the world's builder wrote.  ``system.audit_log`` is still empty --
    the build truncates it, for the reason the template builder does -- and
    the ref data and cached ids are still the template's, because the snapshot
    is itself a clone of the template.  **What does NOT change is the
    isolation**: the clone below, and the drop when the test ends, run for
    every test either way, so a test still cannot see another's writes.  Only
    the database it is cloned FROM differs.

    **A test's database lives exactly as long as the test**
    (ruling#3870).  The clone is made with no drop before it, onto the name the
    previous test's teardown (or ``setup_database``, for the first test)
    left free, and dropped in the ``finally`` that follows it, so nothing a
    test writes is there for the next one.  A drop that failed leaves the
    name taken, and the next clone refuses it (``already exists``) rather
    than reuse the database standing there.

    Mechanism, in order:

      1. ``setup_restore_ref_cache`` -- put the worker's reference
         ids back, and the Jinja globals drawn from them.  It reads
         no database, and comes before a world is built, whose
         builder reads them.
      2. Resolve the clone source: the empty template, or the
         snapshot of the world the test declared.  The first
         declaring test on this worker builds every declared world
         here (``_seeded_snapshots``).
      3. ``setup_clone_template`` -- ``CREATE DATABASE
         {worker_db} TEMPLATE {source} STRATEGY WAL_LOG``.  See
         ``clone_worker_database`` for why the strategy is named
         explicitly and what ``FILE_COPY`` cost.
      4. ``call`` -- the test body.
      5. ``teardown`` -- release the engine (``session.remove()``
         detaches the scoped session; ``engine.dispose()`` closes
         every pooled connection), then ``DROP DATABASE IF
         EXISTS {worker_db} WITH (FORCE)``.  Disposing first keeps
         the pool from holding a connection to a dropped database;
         FORCE severs a backend the test opened itself.

    Both the clone and the drop go over the worker's one admin
    connection, opened before any test (``tests/_worker_database.py``,
    ruling#3900).  **The teardown runs under the test's own
    environment**: pytest-flask's autouse fixtures take the shared
    ``monkeypatch`` before this one, so whatever a test set with it is
    undone only after this teardown, and a connection opened here
    would read any libpq setting the test made.

    Why the worker DB name is stable across the session: the URL
    the Flask-SQLAlchemy engine binds to at app-creation time is
    derived from ``TEST_DATABASE_URL`` set by
    ``bootstrap_worker_database``; that URL remains valid across
    every test because each test's clone takes the same name,
    never a new URL.  ``engine.dispose()`` at each teardown forces
    the pool to reconnect on the next session access, and the
    connection re-establishes against the next test's clone at the
    same URL.

    The ``_profile_step`` wrappers below are no-ops when
    ``SHEKEL_TEST_FIXTURE_PROFILE`` is unset; when set they capture
    per-step elapsed time for the Phase 0 harness (see the block
    comment near ``_FIXTURE_PROFILE_ENABLED`` at the top of
    ``tests/_fixture_profile.py``).
    """
    if WORKER_DB_NAME is None:
        raise RuntimeError(
            "own_database invoked from a process that skipped "
            "bootstrap_worker_database (xdist master?).  The "
            "master should not run tests; check pytest-xdist's "
            "scheduling configuration."
        )

    timings = _profile_new_timings()
    # nodeid is only used by the profile CSV writer; skip the
    # attribute lookup when profiling is disabled so the default
    # path adds zero work beyond the existing fixture body.
    nodeid = request.node.nodeid if timings is not None else None

    with app.app_context():
        with _profile_step(timings, "setup_restore_ref_cache"):
            ref_cache.fill(setup_database)
            register_ref_id_globals(app)

        # WHICH database this test is cloned from -- the empty template, or
        # the snapshot of a world it declared (plan step balance:X-be-2).
        # Resolved BEFORE the clone because the first declaring test on this
        # worker builds every declared world here, and a build takes this
        # worker's database name as its scratch, which it needs free: with
        # this test's clone made first, the build's own clone would refuse
        # the name.  ``None`` clones the empty template.
        world = _declared_world(request)
        clone_source = None if world is None else world[0]

        with _profile_step(timings, "setup_clone_template"):
            clone_worker_database(WORKER_DB_NAME, clone_source)

        # ``try``/``finally`` from the clone on, so the drop runs however
        # the rest of setup or the test ends: the database lives exactly as
        # long as the test.  The teardown timer and the CSV row write run
        # in it too -- a profile harness that silently dropped rows for
        # failing tests would bias the summary toward the passing path.
        # The ``with _profile_step(..., "call")`` captures the elapsed time
        # of the ``yield`` (i.e. the test body itself); context manager
        # exit fires after pytest sends back to this generator, so the timer
        # covers the test exactly.
        try:
            with _profile_step(timings, "call"):
                yield
        finally:
            with _profile_step(timings, "teardown"):
                # Detach the scoped session and close the engine pool,
                # so the pool holds no connection to the database the
                # drop removes; FORCE severs any backend a test opened
                # outside the pool.  The drop is in a ``finally`` of its
                # own: a release that raises (a session rolling back a
                # connection its test severed) must not leave the
                # database standing for the next test's clone to refuse.
                try:
                    db.session.remove()
                    db.engine.dispose()
                finally:
                    drop_worker_database(WORKER_DB_NAME)
            _profile_write_row(nodeid, timings)


@pytest.fixture()
def below_the_old_credit_drop():
    """The case's database, stepped down below step#1034's column drop.

    For a case of a revision below ``b7bf7238c785`` that plants or reads the
    old Credit shape, requested as ``pytest.mark.usefixtures``;
    :func:`tests._test_helpers.step_down_through_the_old_credit_drop` says what
    it restores and why it does not come back up.
    """
    step_down_through_the_old_credit_drop(db.session)


@pytest.fixture()
def below_the_transfer_column_drop():
    """The case's database, stepped down below plan step ``balance:X-bi-6-5``'s column drop.

    For a migration case of a lower revision, requested as
    ``pytest.mark.usefixtures``;
    :func:`tests._test_helpers.step_down_through_the_transfer_column_drop`
    says what it restores and why it does not come back up.
    """
    step_down_through_the_transfer_column_drop(db.session)


@pytest.fixture()
def owner_client(client):
    """A client logged in as the seeded owner a WORLD already contains.

    The counterpart of ``auth_client`` for a test that declares a seeded start
    state: the owner is already in that world, so seeding a second one would
    collide on the unique email.  Both fixtures log in through the same
    :func:`log_in_seed_user`, so neither can drift into posting credentials
    the other does not write.

    Used on an ordinary test that declares no world, the login simply fails
    its assertion -- loud and immediate, naming the missing owner.

    Returns:
        The logged-in test client.
    """
    return log_in_seed_user(client)


@pytest.fixture()
def seeded_world(request):
    """The world this test declared, as the plain data its builder returned.

    ``own_database`` has run by then, as it does before anything a test asks
    for, so this test's own copy of the world exists; the worlds it reads were
    built before that copy was made, so asking costs nothing.

    Returns:
        A per-test copy of the builder's dict -- ids and scalars.  A copy, as
        the dict is built once and shared, and a test that mutated it would be
        editing every later test's view of the world;
        ``plain_data_or_raise`` is what makes a SHALLOW copy sufficient.

    Raises:
        LookupError: The test asked for a world without declaring one.  Not a
            defaulted empty dict: a test reading ids out of a world it never
            asked for would get ``KeyError`` on a name that IS registered, and
            the marker it is missing would be nowhere in that traceback.
    """
    world = _declared_world(request)
    if world is None:
        raise LookupError(
            f"{request.node.nodeid} asked for `seeded_world` without "
            f"declaring one. Add @pytest.mark.seeded_start_state(\"<name>\") "
            f"to the test or its class; known worlds: "
            f"{sorted(SEEDED_STATE_BUILDERS)}"
        )
    _snapshot, ids = world
    return dict(ids)


@pytest.fixture(name="client")
def _client(app):
    """Provide a Flask test client."""
    return app.test_client()


@pytest.fixture()
def tax_law(monkeypatch):
    """Return an installer that makes a test price under the tax law it names.

    **The ONE way a test changes the tax law** (ruling salary:R-SAL80, "Real
    law, tests may swap").  Every test prices under :data:`app.tax_law.LAW`,
    the law the app ships, unless it calls ``tax_law(law)``: a test whose
    figures were worked with no tax installs
    ``tests._test_helpers.NO_TAX_LAW``, and one worked on made-up figures
    installs those (the builders beside it), so its expected figures do not
    move when a new year of the real law is published.  The law a test
    installs must list its profiles' state, or the engine refuses them (plan
    step salary:X-at-3); ``EMPTY_TAX_LAW`` lists none and prices no profile.

    The installer replaces the module attribute, which is what the resolver
    (:mod:`app.services.tax_config_service`) and the Settings page read at
    call time; ``monkeypatch`` puts the shipped law back after the test.

    Returns:
        A function taking a :class:`app.tax_law.TaxLaw`, installing it, and
        returning it.
    """
    def install(law):
        monkeypatch.setattr(app_tax_law, "LAW", law)
        return law

    return install
