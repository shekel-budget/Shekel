"""Architecture test: what a prepared start state guarantees.

Plan step **balance:X-be-2**, finding **N-387**.  The suite could express two
start states -- empty, or "build it yourself in a fixture" -- and nothing could
say *start from a prepared world*.  So a module whose every test needed the
same world rebuilt it per test: measured on the ``url_map`` sweep, 302 ms of
setup to make 22 ms of requests, 236 times over, 93% of that file.

``@pytest.mark.seeded_start_state("name")`` says it instead.  Every state a
test names is built ONCE a run, by whichever worker is first, into a
database of its own (step#7615); every test that starts from one still gets its
own private copy of it.

**No test here counts builds across tests** (step#2954, ruling#3767).
:func:`tests._seeded_start_states.prepared_states` is the only place a state is
built, and it finds one that stands on the run's cluster by its name.  What a
second worker does is what a second call does, since the two share nothing but
that cluster, so one process can ask it.

**No test here looks for another test's writes** (ruling#3870).  That a
test starts from the world is the FEATURE, graded here.  That it cannot see
another test's writes is PostgreSQL's to refuse, and this file grades the
refusal rather than looking for a leak: no one can connect to the template or to
a prepared state, so a test writes only to its own copy.  That a test's copy is
dropped when the test ends, and that the next under that name refuses one left
standing, needs no test of its own: every test makes that copy.

**A name a test here registers is that test's alone.**  The states of a run are
one set for all its workers, so two tests sharing a name would meet in one.
"""

import ast
import threading
from pathlib import Path

import psycopg
import pytest

from sqlalchemy import text

from app.extensions import db
from app.models.user import User
from tests import _app_fixtures as app_fixtures
from tests import _seeded_start_states as seeded_states
from tests import _worker_database as worker_database
from tests._empty import EMPTY_LIST
from tests._seed_owner_fixtures import SEED_USER_EMAIL, build_seed_user
from tests._seeded_start_states import prepared_states, register_seeded_state
from tests.test_arch._collected_test import CollectedTest


def _build_arch_probe_world():
    """A minimal world: the seeded owner and nothing else.

    Returns:
        dict with the owner's ``user_id`` and default ``account_id``.
    """
    seed_user = build_seed_user()
    return {
        "user_id": seed_user["user"].id,
        "account_id": seed_user["account"].id,
    }


def _build_arch_second_world():
    """A SECOND world, whose owner a test can tell from the first world's.

    The seam's whole argument against a wider fixture scope is that one
    database cannot hold two modules' states at once.  A database per world is
    the answer, so a test declaring this world must be given this one.

    Returns:
        dict carrying the owner's display name, which is what tells the two
        worlds apart from inside a test.
    """
    seed_user = build_seed_user()
    user = seed_user["user"]
    user.display_name = "Second World Owner"
    db.session.commit()
    return {"user_id": user.id, "display_name": user.display_name}


register_seeded_state("arch_probe", _build_arch_probe_world)
register_seeded_state("arch_probe_2", _build_arch_second_world)


@pytest.mark.seeded_start_state("arch_probe")
class TestADeclaredWorldIsPresentAndPrivate:
    """A declared world arrives built, and each test's copy is its own."""

    def test_the_world_is_there_without_the_test_building_it(self, seeded_world):
        """The owner exists, and the test asked for no fixture that made one."""
        user = db.session.get(User, seeded_world["user_id"])
        assert user is not None, (
            "a test declaring a world started without it: its database is a "
            "copy of the empty template instead of the world's"
        )
        assert user.email == SEED_USER_EMAIL

    def test_this_world_is_the_one_declared_not_the_other(self, seeded_world):
        """World one's owner, not the one world two renamed.

        This test's database is a copy of the world it declared, not of the other
        world this file declares.
        """
        user = db.session.get(User, seeded_world["user_id"])
        assert user.display_name == "Test User", (
            f"a test declaring 'arch_probe' was given {user.display_name!r}, "
            f"the second world's owner: it was copied from the wrong state"
        )

    @pytest.mark.usefixtures("seeded_world")
    def test_the_worlds_own_audit_rows_are_not_a_tests_to_see(self):
        """``system.audit_log`` starts empty, exactly as the template does.

        Seeding an owner fires the audit triggers.  Shipping those rows inside
        the world would silently change the meaning of every ``audit_log``
        count in any test that later adopts one, so the build truncates the log
        for the same reason ``scripts/build_test_template.py`` does.
        """
        count = db.session.execute(
            text("SELECT count(*) FROM system.audit_log")
        ).scalar()
        assert count == 0, (
            f"the world shipped {count} audit rows; a test adopting it would "
            f"be counting the SEED's writes as its own"
        )

    @pytest.mark.parametrize("seed", ["state", "template"])
    def test_no_one_can_connect_to_a_seed(self, start_states, seed):
        """PostgreSQL refuses a connection to this world's database and to the template.

        Every test's database is a copy of the one or the other, so a connection
        that wrote to either would change what every later test starts from.
        Each has connections switched off (ruling#3870): the state's by its
        build, the template's by ``scripts/build_test_template.py``
        as its last step.  Asked by connecting, as a leak would have to.
        """
        name = {
            "state": start_states.states["arch_probe"].database,
            "template": worker_database.TEST_TEMPLATE_DATABASE,
        }[seed]
        url = worker_database.database_url(worker_database.WORKER_ADMIN_URL, name)
        with pytest.raises(
            psycopg.OperationalError, match="is not currently accepting connections",
        ):
            psycopg.connect(url).close()

    def test_a_test_that_changes_what_it_was_handed_changes_its_own(self, start_states):
        """What the builder returned is made anew for each asker, not shared between them."""
        state = start_states.states["arch_probe"]
        first = state.answer()
        first["user_id"] = None
        assert state.answer()["user_id"] is not None, (
            "one test's change to the world it was handed reached the next test's"
        )


class TestAnUndeclaredTestIsUntouched:
    """A test that declares no world still starts from an empty database."""

    def test_no_world_leaks_into_a_test_that_did_not_ask(self):
        """The 11,700 tests that have not adopted this seam are unaffected.

        The worlds' owners stand on this cluster for the whole run; what must not
        exist is the row, in a database this test was given.
        """
        assert db.session.query(User).count() == 0, (
            "a seeded world reached a test that declared none: its database is "
            "not a copy of the empty template"
        )

    def test_asking_for_a_world_without_declaring_one_says_so(self, request):
        """``seeded_world`` REFUSES rather than handing back an empty dict.

        Asks for the fixture itself, which is the behaviour: an earlier draft
        called the private helper and asserted its return value, so the
        ``LookupError`` this grades was dead code and mutating the fixture to
        ``return ids or {}`` left the arm green.
        """
        with pytest.raises(LookupError, match="without declaring one"):
            request.getfixturevalue("seeded_world")

    def test_a_marker_naming_no_world_says_which_test_forgot(self):
        """The marker written with no argument names the test, not IndexError.

        Asked of a stand-in, since a real test carrying it could not start.
        """
        forgot = CollectedTest(
            nodeid="tests/x.py::test_forgot", decorator=pytest.mark.seeded_start_state,
        )
        with pytest.raises(ValueError, match="test_forgot.*no world named"):
            seeded_states.declared_seeded_state(forgot)


@pytest.mark.seeded_start_state("arch_probe_2")
class TestTwoWorldsCoexistInOneRun:
    """A second world in the same run is a second database, not a clash.

    **The case the whole design exists for.**  The seam's argument against a
    module- or class-scoped fixture is that one database cannot hold two
    modules' states while xdist interleaves them; a database per world is the
    answer.  Both of this file's worlds stand on the run's cluster at once, so a
    test here starts from the second, wherever the first world's tests run.
    """

    def test_this_world_is_the_one_declared_not_the_other(self, seeded_world):
        """The owner here is the SECOND world's, the one this class declared."""
        user = db.session.get(User, seeded_world["user_id"])
        assert user.display_name == "Second World Owner", (
            f"a test declaring 'arch_probe_2' was given a database holding "
            f"{user.display_name!r}: it was copied from the wrong state"
        )
        assert seeded_world["display_name"] == "Second World Owner"


@pytest.fixture()
def restore_registry():
    """Forget every state a test registers, and drop the database of each it built.

    Every worker of the run reads one registry's names on one cluster, so a state
    left behind would be there for the rest of the run.
    """
    builders = dict(seeded_states.SEEDED_STATE_BUILDERS)
    yield
    for name in seeded_states.SEEDED_STATE_BUILDERS.keys() - builders.keys():
        worker_database.drop_worker_database(seeded_states.state_database(name))
        del seeded_states.SEEDED_STATE_BUILDERS[name]


@pytest.mark.usefixtures("restore_registry")
class TestTheSeamRefusesWhatItCannotDeliver:
    """The registry's own preconditions, which fire at import time."""

    def test_two_states_may_not_share_one_name(self):
        """One name is one state: two would share one database."""
        register_seeded_state("x_be_2_dupe", lambda: {})
        with pytest.raises(ValueError, match="already registered"):
            register_seeded_state("x_be_2_dupe", lambda: {})

    def test_registering_the_same_builder_twice_is_not_a_conflict(self):
        """Re-import must not raise: a module can be imported more than once."""
        def builder():
            return {}

        register_seeded_state("x_be_2_same", builder)
        register_seeded_state("x_be_2_same", builder)

    def test_a_name_postgresql_would_cut_short_is_refused(self):
        """The longest name that fits is taken, and one letter more is refused.

        PostgreSQL cuts an identifier at 63 bytes, so two names parting only
        after it would name ONE database.  A pass that finds a state's database
        uses it, so the second name's tests would be served the first's rows.
        """
        room = 63 - len(seeded_states.state_database(""))
        assert register_seeded_state("w" * room, lambda: {}) == "w" * room
        with pytest.raises(ValueError, match=f"Give it {room} at most"):
            register_seeded_state("w" * (room + 1), lambda: {})

    @pytest.mark.usefixtures("own_name_free")
    def test_an_unregistered_state_names_the_ones_that_exist(self, app):
        """A typo in a marker fails with the list of names there are."""
        with pytest.raises(KeyError, match="no seeded start state.*arch_probe"):
            prepared_states(["x_be_2_never_registered"], app)


@pytest.fixture()
def own_name_free(start_states):
    """Let this test's own database go, for a build the test runs.

    A build takes the worker's database name, and drops nothing first, so its
    copy refuses the name while this test's database stands there.
    """
    start_states.end()


def _recorded(builds, name):
    """A builder that adds *name* to *builds* and returns it."""
    def build(*_under):
        builds.append(name)
        return {"built": name}
    return build


@pytest.mark.usefixtures("restore_registry")
class TestAStateIsBuiltOnce:
    """What a test names is built by the first worker that needs it, and found by the rest."""

    def test_a_worker_keeps_what_it_has_found(self):
        """The fixture that keeps it is session-scoped: once per worker process.

        A state is built once either way, so this is speed: each test would take the
        run's lock and look its states up again.  Read from the source
        because no test can watch a session's cache without depending on which
        tests ran before it in its process, and pytest keeps a fixture's scope
        only in private attributes.
        """
        tree = ast.parse(Path(app_fixtures.__file__).read_text(encoding="utf-8"))
        fixture = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "_start_states"
        )
        scopes = [
            keyword.value.value
            for decorator in fixture.decorator_list if isinstance(decorator, ast.Call)
            for keyword in decorator.keywords if keyword.arg == "scope"
        ]
        assert scopes == ["session"], (
            f"start_states is declared with scope {scopes}, not 'session': every "
            f"test would look the run's states up again"
        )

    def test_a_test_names_its_markers_world_and_its_fixtures_states(self):
        """Each by its own way, both together, and none where it names none."""
        register_seeded_state("x_be_2_named_world", lambda: {})
        register_seeded_state("x_be_2_named_fixture", lambda: {}, fixture="listed")
        world = pytest.mark.seeded_start_state("x_be_2_named_world")
        named = seeded_states.states_asked_for
        assert named(CollectedTest(["client"], decorator=world)) == {"x_be_2_named_world"}
        assert named(CollectedTest(["client", "listed"])) == {"x_be_2_named_fixture"}
        assert named(CollectedTest(["listed"], decorator=world)) == {
            "x_be_2_named_world", "x_be_2_named_fixture",
        }
        assert named(CollectedTest(["client"])) == set()

    @pytest.mark.usefixtures("own_name_free")
    def test_a_second_worker_finds_what_the_first_built(self, app):
        """The second pass builds nothing, and has the same databases and answers.

        The state built onto another is asked for alone, so the one under it is
        built with it, first.
        """
        builds = []
        register_seeded_state("x_be_2_first", _recorded(builds, "under"))
        register_seeded_state("x_be_2_onto", _recorded(builds, "onto"), onto="x_be_2_first")

        built = prepared_states(["x_be_2_onto"], app)
        assert builds == ["under", "onto"]
        assert all(worker_database.database_exists(each.database) for each in built.values())

        assert prepared_states(["x_be_2_onto"], app) == built
        assert builds == ["under", "onto"], (
            f"a second worker built {builds[2:]} again, which the first had left for it"
        )
        assert built["x_be_2_onto"].answer() == {"built": "onto"}

    @pytest.mark.usefixtures("own_name_free")
    def test_one_worker_builds_while_the_others_wait(self, app):
        """The run's lock is held for the length of a build, and given back after it.

        Without it two workers that start together would both find a state missing,
        and the slower one's rename would be refused.  During the build it is asked
        for on a connection of its own, as another worker would.  After it, the
        question is what this worker still holds: another may be building by then.
        """
        answers = []

        def asks_as_another_worker():
            with psycopg.connect(worker_database.WORKER_ADMIN_URL) as other:
                answers.extend(other.execute(
                    "SELECT pg_try_advisory_lock(%s)", (seeded_states.BUILD_LOCK,),
                ).fetchone())

        register_seeded_state("x_be_2_locked", asks_as_another_worker)
        prepared_states(["x_be_2_locked"], app)
        assert answers == [False], "a second worker could have built beside this one"
        held = worker_database.ADMIN_CONNECTION.execute(
            "SELECT count(*) FROM pg_locks "
            "WHERE locktype = 'advisory' AND pid = pg_backend_pid()",
        ).fetchone()[0]
        assert held == 0, "the build ended and kept the lock, so no other worker could build"

    @pytest.mark.usefixtures("own_name_free")
    def test_a_worker_waits_as_long_as_the_first_one_builds(self, app):
        """The cluster ends a statement's wait for a lock at a limit, and this wait has none.

        The limit is set to 50 ms here, and another worker holds the lock for six times that.
        """
        register_seeded_state("x_be_2_waited", lambda: {})
        ours = worker_database.ADMIN_CONNECTION
        with psycopg.connect(worker_database.WORKER_ADMIN_URL, autocommit=True) as other:
            other.execute("SELECT pg_advisory_lock(%s)", (seeded_states.BUILD_LOCK,))
            building = threading.Timer(0.3, other.execute, (
                "SELECT pg_advisory_unlock(%s)", (seeded_states.BUILD_LOCK,),
            ))
            ours.execute("SET lock_timeout = '50ms'")
            try:
                building.start()
                assert "x_be_2_waited" in prepared_states(["x_be_2_waited"], app)
            finally:
                ours.execute("RESET lock_timeout")
                building.join()

    def test_a_builder_that_breaks_fails_only_the_tests_that_name_it(self, start_states):
        """The test that names it errors with the builder's own words; the next has its database.

        One session or release at a time meets this: a change that breaks one builder must
        still show what else it breaks.
        """
        def refuses():
            raise RuntimeError("this builder refuses")

        register_seeded_state("x_be_2_broken", refuses, fixture="broken")
        start_states.end()
        with pytest.raises(RuntimeError, match="this builder refuses"):
            start_states.begin(CollectedTest(["broken"]))
        start_states.begin(CollectedTest(["client"]))
        assert db.session.execute(text("SELECT id FROM auth.users")).all() == EMPTY_LIST

    def test_a_test_is_given_no_state_another_named(self, start_states):
        """What this worker holds from another test's asking is not this test's to start from.

        Else the same test would start from a copy or write its own rows by what had run
        before it.
        """
        register_seeded_state("x_be_2_not_named", lambda: "copied", fixture="listed")
        start_states.end()
        start_states.begin(CollectedTest(["listed"]))
        assert start_states.start_from("x_be_2_not_named", lambda: "written") == "copied"
        start_states.end()
        start_states.begin(CollectedTest(["client"]))
        assert start_states.start_from("x_be_2_not_named", lambda: "written") == "written"

    @pytest.mark.usefixtures("own_name_free")
    def test_a_build_that_raises_leaves_nothing_by_its_name(self, app):
        """The state that failed has no database, and the one before it is whole and stays.

        A later pass finds a state by its database's name, so one left by a build
        that died would be used, half made.  The build's own scratch goes too, or
        the worker's next test could not have its database.
        """
        def refuses():
            raise RuntimeError("this builder refuses")

        register_seeded_state("x_be_2_whole", lambda: {})
        register_seeded_state("x_be_2_dies", refuses)
        with pytest.raises(RuntimeError, match="this builder refuses"):
            prepared_states(["x_be_2_whole", "x_be_2_dies"], app)

        standing = [name for name in (
            seeded_states.state_database("x_be_2_whole"),
            seeded_states.state_database("x_be_2_dies"),
            worker_database.WORKER_DB_NAME,
        ) if worker_database.database_exists(name)]
        assert standing == [seeded_states.state_database("x_be_2_whole")]


class TestATestsDatabaseIsMadeWhenItIsReached:
    """A test's database is made at its first connection, and at the latest before its body.

    A body asks about the time before its database was made by ending its own and
    beginning again, as its set-up did.
    """

    def test_it_is_there_before_the_body(self):
        """This test connects to nothing, and its database is there.

        A test may hand its database's address to a program, or open psycopg itself,
        and neither is a connection SQLAlchemy makes.
        """
        assert worker_database.database_exists(worker_database.WORKER_DB_NAME)

    def test_the_apps_first_statement_makes_it(self, start_states):
        """There is none until the session's first statement, and that one finds it."""
        start_states.end()
        start_states.begin(CollectedTest())
        assert not worker_database.database_exists(worker_database.WORKER_DB_NAME)
        users = db.session.execute(text("SELECT id FROM auth.users")).all()
        assert users == EMPTY_LIST

    def test_another_engine_makes_it_too(self, start_states):
        """An engine a test or a tool makes for itself is no way round it."""
        start_states.end()
        start_states.begin(CollectedTest())
        engine = db.create_engine(db.engine.url)
        try:
            with engine.connect() as connection:
                assert connection.execute(text("SELECT id FROM auth.users")).all() == EMPTY_LIST
        finally:
            engine.dispose()
