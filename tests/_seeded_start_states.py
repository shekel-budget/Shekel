"""The prepared states a test's database can start as a copy of, each built once a run.

A test's database is a copy: of the empty template, or of a PREPARED STATE, a database some
builder filled for the whole run.  Two things name one:

- **A fixture in the test's own list.**  The seeded owner, and that owner on the calendar of
  ``seed_periods`` (:mod:`tests._seed_owner_fixtures`), are what two thirds of the tests start
  from.  The fixture asks for its state as it runs, and gets it where nothing has reached the
  test's database yet (:meth:`tests._own_database.OwnDatabase.start_from`).
- **A marker**, ``@pytest.mark.seeded_start_state("name")``, for a world that one module's
  tests share.  The world is there before the test's first fixture runs.

**Built once a run, as the first test that names it begins** (step#7615).
:func:`prepared_states` holds one lock on the run's cluster while it builds what is missing.
Every other worker waits, then reads what the first one left.  A copy is as good for any
worker, and one for each worker held twelve of every state in memory: a database is 19 MB
(2026-12-30).

**Before that test's own set-up**, so no clock, key or stand-in it sets reaches rows that every
test copies.  A fixture wider than one test is set up earlier still, and a builder would run
under what it changes.  Only the app's own are (``tests/_app_fixtures.py``), and the deploy
tests', which name no state.

**A builder that breaks fails the tests that name its state, and no other**: the error is each
one's own.

**A state exists only whole.**  It is built under the worker's own database name, and given its
own name last, once its builder's answer is on it and it takes no more connections.  So no test
can write to it (ruling#3870), and a build that dies leaves nothing by that name.

**It is never kept for another run.**  Its rows are dated from the day it was built, and a
builder may since have changed, so its name carries the run's.  Nothing drops it: the run's
cluster goes with the run (``scripts/test.sh``).

**A test that starts from a world may not also ask for a fixture that seeds the same rows.**
``seed_user`` in a test whose world holds that owner inserts a second one, and PostgreSQL
refuses it on the email.  A test needing another owner declares no world.
"""

import os
import pickle
import uuid
from base64 import b64decode, b64encode
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import pytest
from flask import Flask
from psycopg import Cursor, sql
from sqlalchemy import inspect

from app.extensions import db
from tests._worker_database import (
    ADMIN_CONNECTION,
    TEST_DATABASE_PREFIX,
    WORKER_DB_NAME,
    clone_worker_database,
    drop_worker_database,
)

#: This run, as every worker of it knows it: pytest-xdist's own id, and one of this process's
#: where it runs alone.
_RUN = os.environ.get("PYTEST_XDIST_TESTRUNUID", uuid.uuid4().hex)[:8]

#: The longest name PostgreSQL keeps whole.  It cuts a longer one short, so two states whose
#: names part only after it would be one database.
_LONGEST_DATABASE_NAME = 63

#: The advisory lock one worker holds while it builds.  Nothing else in the suite takes one on
#: the ``postgres`` database, which the admin connection is on.
BUILD_LOCK = 7615


@dataclass(frozen=True)
class _Recipe:
    """How one prepared state is made.

    Attributes:
        build: Writes the state through ``db.session`` and returns what its askers are handed.
            It is given the answer of the state it is built onto, where there is one.
        onto: The state this one starts as a copy of; ``None`` for the empty template.
        fixture: The fixture that asks for it; ``None`` where a marker does.
    """

    build: Callable[..., Any]
    onto: str | None = None
    fixture: str | None = None


@dataclass(frozen=True)
class PreparedState:
    """One state that stands on the run's cluster, ready to be copied.

    Attributes:
        database: The database a test's own is a copy of.
        onto: The state it was built onto; ``None`` for the empty template.
        written: The builder's answer, as :func:`_written` put it.
    """

    database: str
    onto: str | None
    written: str

    def answer(self) -> Any:
        """The builder's answer, made anew for this test, each row of it in ``db.session``.

        A row it holds comes back as the builder left it, loaded or still to be read, and nothing
        is asked of the database for it.  What else the builder had read is not in the session.
        """
        return _into_session(pickle.loads(b64decode(self.written)))


#: Every state that can be prepared, by its name.
SEEDED_STATE_BUILDERS: dict[str, _Recipe] = {}


def state_database(name: str) -> str:
    """The database that holds the state *name* on this run's cluster."""
    return f"{TEST_DATABASE_PREFIX}_state_{_RUN}_{name}"


def register_seeded_state(
    name: str,
    build: Callable[..., Any],
    *,
    onto: str | None = None,
    fixture: str | None = None,
) -> str:
    """Name a state tests can start from.

    Called as the module that defines it is imported.  A world's module binds the name this
    returns and every marker reads that binding, so a test carrying the marker imports the
    module that registers its world, wherever the test sits.

    Args:
        name: What a marker, or the fixture, calls it.
        build: Writes it and returns what its askers are handed: ids for a world, rows for a
            fixture.  It runs ahead of any test's own set-up, so it sees no test's clock or
            environment, and depends on the day at most through ``display_today()``.
        onto: The state it starts as a copy of, whose answer *build* is given.
        fixture: The fixture that asks for it, where no marker does.

    Returns:
        *name*.

    Raises:
        ValueError: The name is another builder's already, or longer than PostgreSQL keeps.
    """
    known = SEEDED_STATE_BUILDERS.get(name)
    if known is not None and known.build is not build:
        raise ValueError(
            f"seeded start state {name!r} is already registered to "
            f"{known.build!r}: one name is one state."
        )
    if len(state_database(name)) > _LONGEST_DATABASE_NAME:
        raise ValueError(
            f"seeded start state {name!r} makes a database name longer than PostgreSQL's "
            f"{_LONGEST_DATABASE_NAME} characters, which it would cut short to one another "
            f"state may have. Give it {_LONGEST_DATABASE_NAME - len(state_database(''))} at most."
        )
    SEEDED_STATE_BUILDERS[name] = _Recipe(build, onto, fixture)
    return name


def declared_seeded_state(node: pytest.Item) -> str | None:
    """The world *node*'s marker names, or ``None``.

    Raises:
        ValueError: The marker is there and names no world.
    """
    marker = node.get_closest_marker("seeded_start_state")
    if marker is None:
        return None
    if not marker.args:
        raise ValueError(
            f"{node.nodeid} carries @pytest.mark.seeded_start_state with no world named. Pass "
            f"one: @pytest.mark.seeded_start_state(\"<name>\"); known states: "
            f"{sorted(SEEDED_STATE_BUILDERS)}"
        )
    return marker.args[0]


def states_asked_for(item: pytest.Item) -> set[str]:
    """The states *item* names: its marker's world, and those of the fixtures in its own list.

    A test may ask for a fixture only as it runs, which its list does not show.  That fixture
    builds its rows there and then.

    Raises:
        ValueError: The marker is there and names no world.
    """
    listed = set(item.fixturenames)
    named = {name for name, recipe in SEEDED_STATE_BUILDERS.items() if recipe.fixture in listed}
    world = declared_seeded_state(item)
    return named if world is None else named | {world}


def prepared_states(names: Iterable[str], app: Flask) -> dict[str, PreparedState]:
    """Every state of *names*, and each they are built onto, built now unless this run holds it.

    It takes this worker's database name to build under, so no database may stand by that name,
    and the worker's engine must be free.

    Raises:
        KeyError: No state is registered by one of *names*.
    """
    held: dict[str, PreparedState] = {}
    with ADMIN_CONNECTION.cursor() as cur, _one_worker_at_a_time(cur):
        for name in names:
            _hold(name, held, cur, app)
    return held


@contextmanager
def _one_worker_at_a_time(cur: Cursor) -> Iterator[None]:
    """Hold the run's one build lock; the wait for it has no limit but the test's own.

    The cluster gives a statement 10 seconds to get a lock, and a slow machine's first worker
    may take longer over all that the test in its hands names.
    """
    with ADMIN_CONNECTION.transaction():
        cur.execute("SET LOCAL lock_timeout = 0")
        cur.execute("SET LOCAL statement_timeout = 0")
        cur.execute("SELECT pg_advisory_lock(%s)", (BUILD_LOCK,))
    try:
        yield
    finally:
        cur.execute("SELECT pg_advisory_unlock(%s)", (BUILD_LOCK,))


def _hold(name: str, held: dict[str, PreparedState], cur: Cursor, app: Flask) -> PreparedState:
    """Put *name* in *held*, after the state it is built onto, building it where it is missing."""
    if name in held:
        return held[name]
    if name not in SEEDED_STATE_BUILDERS:
        raise KeyError(
            f"no seeded start state named {name!r} is registered. The module defining it must "
            f"call register_seeded_state({name!r}, ...) as it is imported; known states: "
            f"{sorted(SEEDED_STATE_BUILDERS)}"
        )
    recipe = SEEDED_STATE_BUILDERS[name]
    under = None if recipe.onto is None else _hold(recipe.onto, held, cur, app)
    database = state_database(name)
    cur.execute(
        "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s",
        (database,),
    )
    row = cur.fetchone()
    written = row[0] if row else _build(recipe, under, database, cur, app)
    held[name] = PreparedState(database, recipe.onto, written)
    return held[name]


def _build(
    recipe: _Recipe, under: PreparedState | None, database: str, cur: Cursor, app: Flask,
) -> str:
    """Build *recipe* into *database*, and return its builder's answer as it is written there.

    A world's own writes are cleared from the change log, as the template's are
    (``scripts/build_test_template.py``): its test asked for a place to start, and counts what it
    writes itself.  A fixture's are kept, since its test asked for the rows to be made and finds
    the log as it would have, had they been made there and then.
    """
    clone_worker_database(WORKER_DB_NAME, under and under.database)
    try:
        with app.app_context():
            try:
                written = _written(recipe.build(*([under.answer()] if under else [])))
                if recipe.fixture is None:
                    db.session.execute(db.text("TRUNCATE system.audit_log"))
                db.session.commit()
            finally:
                # PostgreSQL renames no database a session is connected to.
                db.session.remove()
                db.engine.dispose()
        own, named = sql.Identifier(WORKER_DB_NAME), sql.Identifier(database)
        cur.execute(sql.SQL("COMMENT ON DATABASE {} IS {}").format(own, sql.Literal(written)))
        cur.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS false").format(own))
        cur.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(own, named))
    finally:
        # Nothing, once it has its own name.
        drop_worker_database(WORKER_DB_NAME)
    return written


def _written(answer: Any) -> str:
    """*answer* as text for the database's comment, each row in it as SQLAlchemy pickles one."""
    return b64encode(pickle.dumps(answer)).decode("ascii")


def _into_session(answer: Any) -> Any:
    """*answer* with each row in it made ``db.session``'s, and nothing read."""
    if isinstance(answer, dict):
        return {key: _into_session(value) for key, value in answer.items()}
    if isinstance(answer, list):
        return [_into_session(value) for value in answer]
    if inspect(answer, raiseerr=False) is not None:
        return db.session.merge(answer, load=False)
    return answer
