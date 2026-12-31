"""The app, the per-test database, and the fixtures every test runs under.

``tests/conftest.py`` loads this module as a plugin once the environment is set, so pytest
finds every fixture here by its own name, scope and autouse.
"""

from functools import partial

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
from tests._own_database import OwnDatabase
from tests._per_request_globals import PerRequestGlobalsClient
from tests._seed_owner_fixtures import log_in_seed_user
from tests._seeded_start_states import (
    SEEDED_STATE_BUILDERS,
    declared_seeded_state,
    prepared_states,
    states_asked_for,
)
from tests._test_helpers import bind_db_clock_rewriter
from tests._worker_database import WORKER_DB_NAME, drop_worker_database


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
    word should cost the word and not the page (:func:`_apps_own_jinja`).

    A truth test (``{% if x %}``, ``x or y``) answers as it does in the app: a page asks one
    about what its route may leave out.  **So two uses of a missing name are not refused**:
    ``x is none``, and the filters that ask ``if value:`` before they pick from a list
    (``select``, ``selectattr``, ``reject``, ``rejectattr``, ``map``), which yield nothing.

    Set on the ``Flask`` CLASS, as :func:`each_request_has_its_own_g` sets the client, so an
    app a test builds for itself in this process refuses one too.  Every test runs under this
    fixture (``own_database`` asks for it), so it stands before any test builds one.  It does
    not reach a process a test starts (``tests/figures/read.py``).
    """
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(StrictUndefined, "__bool__", Undefined.__bool__)
        patch.setattr(
            Flask, "jinja_options", {**Flask.jinja_options, "undefined": StrictUndefined},
        )
        yield create_app("testing")


@pytest.fixture(name="apps_own_jinja")
def _apps_own_jinja(app):
    """The app's Jinja by the rule the app itself has: a name nothing gave prints as nothing.

    For a test of what the APP does where a name is missing, such as raise and not draw a
    figure blank.  Drawn with ``app.jinja_env`` that test would pass whatever the page did,
    since the suite's own rule raises first (:func:`_app`).
    """
    return app.jinja_env.overlay(undefined=Undefined)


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
    test, and a test's database lives no longer than the test
    (ruling#3870): each test's is cloned under this worker's
    name with no drop before it, so the first one must find the name
    free, and a prepared state's build takes the name the same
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


@pytest.fixture(scope="session", name="start_states")
def _start_states(request, app, setup_database):
    """This worker's :class:`~tests._own_database.OwnDatabase`, on every state the run prepares.

    **Before any test's own set-up**, so no clock, key or stand-in a test sets reaches a state
    every test copies.  The first worker of the run builds them and the others read what it left
    (:func:`tests._seeded_start_states.prepared_states`).  It takes the worker's database name to
    build under, which ``setup_database`` has just freed, and the reference ids a builder reads.
    ``fast_bcrypt`` comes first, or an owner's password would be hashed at the app's own cost and
    checked at it by every test that signs in.
    """
    request.getfixturevalue("fast_bcrypt")
    with app.app_context():
        ref_cache.fill(setup_database)
        register_ref_id_globals(app)
    database = OwnDatabase(prepared_states(states_asked_for(request.session.items), app))
    database.made_at_the_first_connection()
    return database


@pytest.fixture(autouse=True)
def own_database(app, request, setup_database, start_states):
    """Give each test a database of its own, and hand back nothing.

    **It yields no value, and a test never names it** (step#7323).  It runs for
    every test by itself, and the object a test reads its database through is
    the one ``app.extensions`` holds, so whoever reads it imports it:
    ``from app.extensions import db``.  A fixture named ``db`` that yielded the
    same object gave it two names, and in most files the one hid the other.

    What a seeded start state's builder needs of the environment, the
    two-factor key and the breached-password check turned off, is written in
    ``tests/conftest.py`` before the app is imported, so no fixture order can
    miss it.

    **The database is a copy** (``CREATE DATABASE ... TEMPLATE``), of the empty
    template unless the test starts from a prepared state
    (:mod:`tests._seeded_start_states`): the world its marker names, or the
    seeded owner its fixtures ask for.  A copy of the template holds:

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

    A prepared state is itself a copy of the template with its rows added, so
    the reference data and the cached ids are the same there.

    **It is made at the test's first connection, and at the latest before the
    test's body** (step#7615, :mod:`tests._own_database`), and dropped when the
    test ends, so nothing a test writes is there for the next one (ruling#3870).
    It is made with no drop before it, onto the name the previous test's
    teardown (or ``setup_database``, or a state's build) left free.  A drop that
    failed leaves the name taken, and the next copy refuses it (``already
    exists``) rather than reuse the database standing there.

    Both the copy and the drop go over the worker's one admin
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
    every test because each test's copy takes the same name,
    never a new URL.  The teardown empties the engine's pool, so the next
    test's first statement connects anew, to its own copy at the same URL.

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

        start_states.begin(
            declared_seeded_state(request.node),
            partial(_profile_step, timings, "setup_clone_template"),
        )

        # The drop runs however the rest of setup or the test ends: the
        # database lives no longer than the test.  The teardown timer and the
        # CSV row write run in the ``finally`` too -- a profile harness that
        # silently dropped rows for failing tests would bias the summary toward
        # the passing path.  The ``with _profile_step(..., "call")`` captures
        # the elapsed time of the ``yield``: the rest of the test's setup, its
        # copy included, and its body.
        try:
            with _profile_step(timings, "call"):
                yield
        finally:
            with _profile_step(timings, "teardown"):
                start_states.end()
            _profile_write_row(nodeid, timings)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    """Make the test's database once its set-up has ended, if nothing in it connected.

    So a test's body always has one, for a connection SQLAlchemy does not open too: psycopg's
    own, or one of a program the test starts.
    """
    yield
    item.funcargs["start_states"].make()


@pytest.fixture()
def made_database(start_states):
    """Make this test's database now, for a fixture that hands its address to something else.

    SQLAlchemy makes it at its own first connection.  A fixture that connects some other way,
    or starts a program that will, asks for this first.
    """
    start_states.make()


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
def seeded_world(request, start_states):
    """What the builder of the world this test declared returned: its ids and scalars.

    Made anew for each test, so one that changes it changes its own.

    Raises:
        LookupError: The test asked for a world without declaring one.  Not a
            defaulted empty dict: a test reading ids out of a world it never
            asked for would get ``KeyError`` on a name that IS registered, and
            the marker it is missing would be nowhere in that traceback.
    """
    world = declared_seeded_state(request.node)
    if world is None:
        raise LookupError(
            f"{request.node.nodeid} asked for `seeded_world` without "
            f"declaring one. Add @pytest.mark.seeded_start_state(\"<name>\") "
            f"to the test or its class; known worlds: "
            f"{sorted(SEEDED_STATE_BUILDERS)}"
        )
    return start_states.states[world].answer()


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
