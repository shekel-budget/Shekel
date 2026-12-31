"""Architecture test: the seeded owner a test copies is the one it would have written.

**step#7615**.  Two thirds of the tests ask for ``seed_user``, and a third of all for
``seed_periods`` on it.  Each is a prepared state (``tests/_seeded_start_states.py``), made once a
run, and a test starts from a copy of it where nothing has reached the test's own database yet
(:meth:`tests._own_database.OwnDatabase.start_from`).  Everywhere else the same functions write
the same rows there and then.

So a test must not be able to tell which it was given.  Two things would let it, and each is
graded here: the two hold different rows; or a copy is taken though something had reached the
database, so that what the test wrote is not in it.
"""

import re

import pytest

from sqlalchemy import text

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.user import User
from tests import _worker_database as worker_database
from tests._own_database import OwnDatabase
from tests._seed_owner_fixtures import (
    SEED_USER_BOOTSTRAP_START,
    SEED_USER_EMAIL,
    SEEDED_OWNER,
)
from tests._seeded_start_states import (
    SEEDED_STATE_BUILDERS,
    PreparedState,
    prepared_states,
)

#: Every state a fixture asks for, by the fixture's name.
_BY_FIXTURE = {
    recipe.fixture: name for name, recipe in SEEDED_STATE_BUILDERS.items() if recipe.fixture
}

#: The columns that hold something random, whoever writes them: a hash's salt and a cipher's.
_RANDOM_COLUMNS = {"password_hash", "totp_secret_encrypted"}

#: A moment, as PostgreSQL writes one into JSON.
_MOMENT = re.compile(r"\d{4}-\d\d-\d\dT")


def _comparable(value, column=None):
    """*value* with what no two builds share taken out: random bytes, and the time of day.

    A moment is told only as on the owner's own day or not.  Not is the server's own clock,
    which stamps the change log and two columns more, and reads a few minutes later in a test
    than when the run's copy was made.
    """
    if isinstance(value, dict):
        return {key: _comparable(each, key) for key, each in value.items()}
    if isinstance(value, list):
        return [_comparable(each) for each in value]
    if column in _RANDOM_COLUMNS and value is not None:
        return "random"
    if isinstance(value, str) and _MOMENT.match(value):
        return "opening day" if value.startswith(f"{SEED_USER_BOOTSTRAP_START}T") else "now"
    return value


def _everything_in_it():
    """Every row of every table of this test's database, and where each sequence stands."""
    tables = db.session.execute(text(
        "SELECT format('%I.%I', table_schema, table_name) FROM information_schema.tables "
        "WHERE table_type = 'BASE TABLE' "
        "AND table_schema NOT IN ('pg_catalog', 'information_schema') ORDER BY 1",
    )).scalars().all()
    held = {
        table: _comparable(db.session.execute(
            text(f"SELECT to_jsonb(each) FROM {table} each ORDER BY ctid"),
        ).scalars().all())
        for table in tables
    }
    held["sequences"] = [tuple(row) for row in db.session.execute(text(
        "SELECT schemaname, sequencename, last_value FROM pg_sequences ORDER BY 1, 2",
    ))]
    return held


def _written_here(name):
    """Write the state *name*, and each it is built onto, into this test's database."""
    recipe = SEEDED_STATE_BUILDERS[name]
    under = [] if recipe.onto is None else [_written_here(recipe.onto)]
    return recipe.build(*under)


def _copied(own, name):
    """Have *own* start from the state *name*, asking first for each it is built onto."""
    def not_copied():
        raise AssertionError(f"{name} was to be written, and nothing had reached the database")

    onto = SEEDED_STATE_BUILDERS[name].onto
    if onto is not None:
        _copied(own, onto)
    own.start_from(name, not_copied)


@pytest.mark.parametrize("fixture", list(_BY_FIXTURE))
def test_the_copy_holds_what_the_builder_writes(app, start_states, fixture):
    """Every row, id and sequence of the run's copy is what writing it here leaves.

    A difference means the state is no stand-in for its builder: a builder that read
    something the run's first worker had otherwise, or a step of the build that touched the
    rows.
    """
    name = _BY_FIXTURE[fixture]
    start_states.end()
    own = OwnDatabase(prepared_states([name], app))
    own.begin(None)
    _copied(own, name)
    own.make()
    copied = _everything_in_it()
    own.end()

    start_states.begin(None)
    _written_here(name)
    written = _everything_in_it()

    assert len(copied["auth.users"]) == 1
    assert copied["auth.users"][0]["created_at"] == "opening day"
    assert {table for table in written if copied[table] != written[table]} == set()


@pytest.fixture(name="made_by_now")
def _made_by_now():
    """Whether this test's database had been made when this fixture was reached."""
    return worker_database.database_exists(worker_database.WORKER_DB_NAME)


@pytest.fixture()
def renamed_owner(seed_user):
    """The seeded owner under another name, saved."""
    seed_user["user"].display_name = "Renamed before the calendar"
    db.session.commit()


@pytest.fixture()
def rename_not_saved(seed_user):
    """The seeded owner under another name, waiting in the session: no statement sent for it."""
    seed_user["user"].display_name = "Renamed, not saved"


@pytest.fixture()
def a_statement():
    """A statement, sent before the owner is asked for."""
    db.session.execute(text("SELECT 1"))


def _paydays():
    """The paydays in this test's database, asked of it and not of the session."""
    return db.session.execute(
        db.select(PayPeriod.start_date).order_by(PayPeriod.start_date),
    ).scalars().all()


class TestACopyIsTakenOnlyWhileNothingHasReachedTheDatabase:
    """What a test did before it asked is still there, and what it asked for is there too."""

    def test_the_owner_and_a_calendar_are_there_unwritten(
        self, seed_user, seed_periods, made_by_now,
    ):
        """Asking for both, with nothing between, connects to nothing: both are copied."""
        assert not made_by_now, "asking for the owner and a calendar reached the database"
        assert db.session.execute(db.select(User.email)).scalars().all() == [SEED_USER_EMAIL]
        assert _paydays() == [period.start_date for period in seed_periods]
        assert len(seed_periods) == 10
        assert seed_periods[0].user_id == seed_user["user"].id

    @pytest.mark.usefixtures("a_statement", "seed_user")
    def test_an_owner_asked_for_after_a_statement_is_written(self):
        """The database was made empty for the statement, so the owner is written into it."""
        assert db.session.execute(db.select(User.email)).scalars().all() == [SEED_USER_EMAIL]

    @pytest.mark.usefixtures("renamed_owner", "seed_periods")
    def test_a_row_saved_between_the_two_is_kept(self):
        """The calendar is written beside it, onto the owner as the test had left them."""
        assert db.session.execute(
            db.select(User.display_name),
        ).scalars().all() == ["Renamed before the calendar"]
        assert len(_paydays()) == 10

    @pytest.mark.usefixtures("rename_not_saved", "seed_periods")
    def test_a_row_waiting_between_the_two_is_saved_first(self, made_by_now):
        """A row waiting in the session counts as the test's own act: the calendar is written.

        The session saves it with the calendar's first statement, as it does where no copy is
        ever taken.
        """
        assert made_by_now, "a calendar was copied over a row waiting to be saved"
        assert db.session.execute(
            db.select(User.display_name),
        ).scalars().all() == ["Renamed, not saved"]
        assert len(_paydays()) == 10

    def test_a_state_is_copied_only_onto_what_it_was_built_on(self):
        """A calendar asked for with no owner chosen is written, not copied with one."""
        own = OwnDatabase({"calendar": PreparedState("never_read", SEEDED_OWNER, "never_read")})
        own.begin(None)
        assert own.start_from("calendar", lambda: "written") == "written"

    def test_a_state_the_run_did_not_prepare_is_written(self):
        """One no collected test names in its own list is not there to copy."""
        own = OwnDatabase({})
        own.begin(None)
        assert own.start_from(SEEDED_OWNER, lambda: "written") == "written"
