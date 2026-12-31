"""One test's database: what it will be a copy of, and when it is made.

**It is made at its first connection, and at the latest before the test's body** (step#7615).
Until then nothing can be in it, since rows are written only through a connection.  So a
fixture that wants the seeded owner can still choose: the database becomes a copy of the one
that holds that owner already (:mod:`tests._seeded_start_states`), and nothing is written.
Once the database is made, the same fixture builds its rows in it, one by one.

**Either way the test finds the same rows, ids and sequences.**  What its session has read by
then is not the same, nor whether a transaction is open, so a test that counts statements, or
locks a row from a second connection, first settles both itself.  Which way it goes is the
test's own doing: what its list and its marker name, and what it did before it asked.  No
other test has a part in it.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from typing import Any

import pytest
from flask import Flask
from sqlalchemy import event
from sqlalchemy.dialects.postgresql.psycopg import PGDialect_psycopg

from app.extensions import db
from tests._seeded_start_states import (
    PreparedState,
    declared_seeded_state,
    prepared_states,
    states_asked_for,
)
from tests._worker_database import WORKER_DB_NAME, clone_worker_database, drop_worker_database


class OwnDatabase:
    """This worker's database, as the test in hand has it.

    One stands for the whole session, since every test's database takes the worker's one name.
    :meth:`begin` and :meth:`end` are each test's, by the ``own_database`` fixture.

    Attributes:
        states: The prepared states the test in hand names, by their names.
    """

    def __init__(self, app: Flask) -> None:
        """Begin with no test in hand; *app* is what a state is built with."""
        self.states: dict[str, PreparedState] = {}
        self._app = app
        self._held: dict[str, PreparedState] = {}
        self._from: str | None = None
        self._to_make = False
        self._timed: Callable[[], AbstractContextManager] = nullcontext

    def begin(
        self, test: pytest.Item, timed: Callable[[], AbstractContextManager] = nullcontext,
    ) -> None:
        """Take *test*, with every state it names prepared, and no database made for it yet.

        It is to be a copy of the world the test's marker names, or of the empty template.  This
        worker's database name is free now, which a build needs.

        Args:
            test: The test, whose marker and list of fixtures are read.
            timed: What the copy is made within, for the profile harness to time it.
        """
        named = states_asked_for(test)
        if missing := named - self._held.keys():
            self._held.update(prepared_states(missing, self._app))
        self.states = {name: self._held[name] for name in named}
        self._from, self._to_make, self._timed = declared_seeded_state(test), True, timed

    def make(self) -> None:
        """Make the database, if there is a test and it has none yet."""
        if self._to_make:
            self._to_make = False
            source = None if self._from is None else self.states[self._from].database
            with self._timed():
                clone_worker_database(WORKER_DB_NAME, source)

    def start_from(self, state: str, build: Callable[[], Any]) -> Any:
        """What *build* returns: from the run's copy of *state*, or built here and now.

        The copy is taken only where it is what *build* would leave: the database is not made
        yet, no row is waiting in the session to be written, and what the test has chosen so far
        is what *state* was built onto.

        Args:
            state: The prepared state; one the test does not name is built.
            build: Writes the same rows into the test's own database and returns them.
        """
        prepared = self.states.get(state)
        waiting = db.session.new or db.session.dirty or db.session.deleted
        if prepared is None or not self._to_make or waiting or self._from != prepared.onto:
            return build()
        self._from = state
        # As after the commit *build* would have ended in: what the session holds was read
        # before these rows were written, so it is read again when it is next asked for.
        db.session.expire_all()
        return prepared.answer()

    def end(self) -> None:
        """Let the test go: release its connections, and drop its database if one was made.

        Every pooled connection is closed before the drop, so none outlives its database.  The
        drop is ``WITH (FORCE)``, for one the test opened outside the pool, and it runs though a
        release raises (a session rolling back a connection its test severed): a database left
        standing is one the next test's copy refuses.
        """
        try:
            db.session.remove()
            db.engine.dispose()
        finally:
            if self._to_make:
                self._to_make = False
            else:
                drop_worker_database(WORKER_DB_NAME)

    def made_at_the_first_connection(self) -> None:
        """Have SQLAlchemy make the database when any engine first connects to it.

        Heard on the dialect's class, so an app a test builds for itself is covered.  A
        connection opened some other way, by psycopg itself or a program the test starts, finds
        the database there in the test's body.  In a fixture it may be too early, and is refused
        (``does not exist``): a statement through ``db.session`` before it makes the database.
        """
        @event.listens_for(PGDialect_psycopg, "do_connect")
        def _make_it_first(_dialect, _record, _positional, named):
            if named.get("dbname") == WORKER_DB_NAME:
                self.make()
