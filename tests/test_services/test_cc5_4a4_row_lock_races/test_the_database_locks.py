"""The database's own locks: on the row, on the transfer, and the owner's lock taken first."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Callable

from sqlalchemy import event, text
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.services import entry_service
from app.utils.dates import display_today
from tests._request_race import signed_in_clients
from tests._test_helpers import (
    advisory_lock_keys,
    an_entered_day,
    create_account_of_type,
    create_transfer,
    owner_lock_key,
)
from tests._cards import add_card
from tests._settle_days import press_paid_on_transfer

from ._helpers import (
    _WAIT,
    _state,
    _groceries,
    _hotel,
    _dinner,
    _paid_hotel,
    _purchase,
    _delete,
    _mark_paid,
    _archive,
    _mark_credit,
    _save_an_actual,
)


#: The keys no money of a deleted plan, and none of a deleted transfer, gets past.
_ROW_KEY = "fk_financial_event_shares_plan_not_deleted"
_TRANSFER_KEY = "fk_financial_events_transfer_not_deleted"


@dataclass
class _Outcome:
    """What one raw click came to: ``"committed"``, or the exception it raised."""

    result: object = None
    waited: bool = False

    @property
    def committed(self) -> bool:
        """Whether the click's transaction committed."""
        return self.result == "committed"


def _race_statements(
    app, first: Callable[[], None], second: Callable[[], None],
):
    """Run raw *first* uncommitted here, raw *second* in another session, then commit in that
    order.

    The harness for :class:`TestTheDatabaseLocksTheRow` and
    :class:`TestTheDatabaseLocksTheTransfer`, whose clicks are raw statements
    rather than requests.  Returns ``(first_outcome, second_outcome)``; the
    second records whether PostgreSQL showed it WAITING on a lock before the
    first committed (``waited``).
    """
    acted, go = threading.Event(), threading.Event()
    pid_box = {}

    def second_click():
        """*second*'s statements, then its commit once the first has had its turn."""
        with app.app_context():
            try:
                pid_box["pid"] = db.session.execute(
                    text("SELECT pg_backend_pid()"),
                ).scalar_one()
                second()
            finally:
                acted.set()
            go.wait(_WAIT)
            db.session.commit()

    first()
    with ThreadPoolExecutor(max_workers=1) as threads:
        try:
            pending = threads.submit(second_click)
            waited = _seen_waiting(pid_box, acted)
            assert waited or acted.is_set(), (
                "the second click neither waited on a lock nor finished -- the "
                "harness is not measuring the race"
            )
            try:
                db.session.commit()
                first_outcome = _Outcome("committed")
            except SQLAlchemyError as exc:
                # The first click's commit can itself be the loser (a deferred
                # key refusing at COMMIT), for the assertion to say which.
                first_outcome = _Outcome(exc)
        finally:
            # Before the pool's exit joins the thread, which would otherwise
            # wait on what this session holds.  A no-op after the commit.
            db.session.rollback()
            go.set()
    # Whatever the second click raised, the trigger's raw error above all.
    second_outcome = _Outcome(pending.exception() or "committed", waited)
    db.session.expire_all()
    return first_outcome, second_outcome


def _seen_waiting(pid_box, acted):
    """Whether the session named in *pid_box* waits on a lock before it has *acted*."""
    deadline = time.monotonic() + _WAIT
    while time.monotonic() < deadline and not acted.is_set():
        pid = pid_box.get("pid")
        if pid is not None and db.session.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_locks "
                 "WHERE pid = :pid AND NOT granted)"),
            {"pid": pid},
        ).scalar_one():
            return True
        time.sleep(0.02)
    return False


def _posted_groceries(seed_user):
    """Groceries ($300.00) holding a DATED $40.00 KROGER purchase; returns its id.

    Dated so its stored postings existed for the delete to reverse inside the
    measured statements, until task#3097 deleted that reversal.
    """
    _template, row_id = _groceries(seed_user)
    day = seed_user["bootstrap_period"].start_date + timedelta(days=1)
    entry_service.create_entry(
        row_id, seed_user["user"].id,
        entry_service.EntryDetails(
            figure=Decimal("40.00"), description="KROGER",
            purchased_on=day,
            settle_day=an_entered_day(day),
        ),
    )
    db.session.commit()
    return row_id


def _raw_purchase(row_id):
    """Return a click recording a $12.34 KROGER purchase under *row_id*, raw, in one statement."""
    def click():
        db.session.execute(
            text(
                "WITH plan AS ("
                "  SELECT id, user_id, account_id FROM budget.transactions WHERE id = :i"
                "), bought AS ("
                "  INSERT INTO budget.financial_events "
                "  (owner_id, recorded_by_id, occurred_on, description) "
                "  SELECT user_id, user_id, :day, 'KROGER' FROM plan RETURNING id"
                "), side AS ("
                "  INSERT INTO budget.financial_event_sides (event_id, owner_id, account_id) "
                "  SELECT bought.id, plan.user_id, plan.account_id FROM bought, plan"
                ") "
                "INSERT INTO budget.financial_event_shares "
                "(event_id, owner_id, transaction_id, amount, is_purchase) "
                "SELECT bought.id, plan.user_id, plan.id, 12.34, TRUE FROM bought, plan"
            ),
            {"i": row_id, "day": display_today()},
        )
    return click


class TestTheDatabaseLocksTheRow:
    """A purchase and a delete at once, raced with raw statements: the writer nobody enumerated.

    A share's key to its plan locks the plan's row as it arrives, so either waits for the
    other, and the key that a deleted plan holds no money refuses the later at its commit.
    """

    @staticmethod
    def _raw_hide(row_id):
        """Return a click hiding *row_id* with a raw ``UPDATE``."""
        def click():
            db.session.execute(
                text("UPDATE budget.transactions SET is_deleted = TRUE "
                     "WHERE id = :i"),
                {"i": row_id},
            )
        return click

    def test_hide_first_the_insert_waits_and_is_refused(self, app, seed_user):
        """Hide open, insert arrives: it waits for the hide, then it is refused."""
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            hide, insert = _race_statements(
                app, self._raw_hide(row_id), _raw_purchase(row_id),
            )
            assert hide.committed
            assert insert.waited, "the arrival did not wait for the open hide"
            assert _ROW_KEY in str(insert.result)
            assert _state(row_id) == (True, 0)

    def test_insert_first_the_hide_waits_and_is_refused(self, app, seed_user):
        """Insert open, hide arrives: it waits for the insert, then it is refused."""
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            insert, hide = _race_statements(
                app, _raw_purchase(row_id), self._raw_hide(row_id),
            )
            assert insert.committed
            assert hide.waited
            assert _ROW_KEY in str(hide.result)
            assert _state(row_id) == (False, 1)


class TestTheDatabaseLocksTheTransfer:
    """A transfer's event and its delete, raced the same way.

    Without the lock each order would end with a hidden transfer holding its event, the state
    ruling R-CC92 forbids.
    """

    @staticmethod
    def _transfer(seed_user):
        """A $500.00 Checking -> Savings transfer paid at $0.00: ``(id, from, to, owner)`` ids.

        Paid, and holding nothing: one not marked Paid takes no event at all.
        """
        savings = create_account_of_type(
            seed_user, db.session, "Savings", "Race Savings",
        )
        db.session.commit()
        xfer = create_transfer(
            seed_user, seed_user["account"], savings,
            seed_user["bootstrap_period"], amount=Decimal("500.00"),
        )
        press_paid_on_transfer(xfer, settled_amount=Decimal("0.00"))
        db.session.commit()
        return xfer.id, xfer.from_account_id, xfer.to_account_id, xfer.user_id

    @staticmethod
    def _raw_event(transfer_id, from_account_id, to_account_id, owner_id):
        """Return a click recording the transfer's $500.00 as moved today, raw, in one go."""
        def click():
            db.session.execute(
                text(
                    "WITH moved AS ("
                    "  INSERT INTO budget.financial_events "
                    "  (owner_id, recorded_by_id, transfer_id, occurred_on) "
                    "  VALUES (:o, :o, :t, :day) RETURNING id"
                    "), sides AS ("
                    "  INSERT INTO budget.financial_event_sides "
                    "  (event_id, owner_id, account_id, from_transfer_id, to_transfer_id) "
                    "  SELECT id, :o, CAST(:f AS integer), CAST(:t AS integer), NULL FROM moved "
                    "  UNION ALL SELECT id, :o, :to, NULL, :t FROM moved"
                    ") "
                    "INSERT INTO budget.financial_event_shares "
                    "(event_id, owner_id, amount, is_purchase) "
                    "SELECT id, :o, 500.00, FALSE FROM moved"
                ),
                {
                    "t": transfer_id, "f": from_account_id, "to": to_account_id,
                    "o": owner_id, "day": display_today(),
                },
            )
        return click

    @staticmethod
    def _raw_hide(transfer_id):
        """Return a click hiding the transfer with a raw ``UPDATE``."""
        def click():
            db.session.execute(
                text("UPDATE budget.transfers SET is_deleted = TRUE WHERE id = :t"),
                {"t": transfer_id},
            )
        return click

    @staticmethod
    def _state(transfer_id):
        """Return ``(is_deleted, events held)`` for the transfer, read fresh."""
        return tuple(db.session.execute(
            text("SELECT x.is_deleted, (SELECT count(*) FROM "
                 "budget.financial_events e WHERE e.transfer_id = x.id) "
                 "FROM budget.transfers x WHERE x.id = :t"),
            {"t": transfer_id},
        ).one())

    def test_hide_first_the_insert_waits_and_is_refused(self, app, seed_user):
        """Hide open, the event arrives: it waits for the hide, then it is refused."""
        with app.app_context():
            transfer_id, from_id, to_id, owner_id = self._transfer(seed_user)
            hide, insert = _race_statements(
                app, self._raw_hide(transfer_id),
                self._raw_event(transfer_id, from_id, to_id, owner_id),
            )
            assert hide.committed
            assert insert.waited, "the arrival did not wait for the open hide"
            assert _TRANSFER_KEY in str(insert.result)
            assert self._state(transfer_id) == (True, 0)

    def test_insert_first_the_hide_waits_and_is_refused(self, app, seed_user):
        """The event open, hide arrives: it waits for the event, then it is refused."""
        with app.app_context():
            transfer_id, from_id, to_id, owner_id = self._transfer(seed_user)
            insert, hide = _race_statements(
                app, self._raw_event(transfer_id, from_id, to_id, owner_id),
                self._raw_hide(transfer_id),
            )
            assert insert.committed
            assert hide.waited
            assert _TRANSFER_KEY in str(hide.result)
            assert self._state(transfer_id) == (False, 1)


class TestTheOwnersLockComesFirst:
    """Every door this module races takes the owner's write lock before it reads the owner's data.

    Ruling **R-CC100** (developer 2026-09-23, "Write lock first here"):
    *"Every door this step locks (add purchase, Mark Paid, the popover's
    Actual, Delete, Archive, Mark Credit) takes the owner's write lock before
    the row's lock"* -- and since plan step ``balance:X-bn`` (ruling
    **R-CC106**) the door takes no row lock at all: the REQUEST takes the
    owner's lock where its transaction begins (:mod:`app.db_transaction`).
    Review 5 (M1) measured the cycle the order closes: a Delete holding its
    row and then asking for the owner's lock against the reconcile tick
    holding the owner's lock and then asking for the row ended
    ``DeadlockDetected``.

    Graded on each door's REAL request, run on a thread of its own so it has
    its own session: the owner's key is locked, it is the first advisory lock
    the request takes, and no statement before it reads or writes a budget or
    salary table -- the only rows read before it are the signed-in user's own.
    """

    @staticmethod
    def _statements(click):
        """Run *click* on a thread of its own; return its response and every
        ``(statement, params)`` it issued.
        """
        seen, box = [], {}

        def record(_conn, _cursor, statement, params, _ctx, _many):
            if threading.get_ident() == box.get("thread"):
                seen.append((statement, params))

        def run():
            """*click*, its thread named so that its statements are the ones kept."""
            box["thread"] = threading.get_ident()
            return click()

        event.listen(db.engine, "before_cursor_execute", record)
        try:
            with ThreadPoolExecutor(max_workers=1) as threads:
                response = threads.submit(run).result()
        finally:
            event.remove(db.engine, "before_cursor_execute", record)
        return response, seen

    @classmethod
    def _assert_the_owners_lock_first(cls, owner_id, click, status):
        """Assert *click*'s request answers *status*, locking the owner before any owner's data."""
        response, statements = cls._statements(click)
        assert response.status_code == status, response.status_code
        keys = advisory_lock_keys(statements)
        assert keys, "the request took no advisory lock"
        assert keys[0] == owner_lock_key(owner_id), keys
        first_lock = next(
            i for i, (sql, _params) in enumerate(statements)
            if "pg_advisory_xact_lock" in sql
        )
        touched = [
            sql for sql, _params in statements[:first_lock]
            if "budget." in sql or "salary." in sql
            or sql.lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE"))
            or " FOR " in sql.upper()
        ]
        assert not touched, touched
        assert any(
            "budget." in sql for sql, _params in statements[first_lock:]
        ), "the door read no budget row -- nothing was measured"

    def test_the_purchase_door(self, app, seed_user):
        """A $12.34 purchase on Groceries locks the owner before it reads the row."""
        with app.app_context():
            _template, row_id = _groceries(seed_user)
            (client,) = signed_in_clients(app, 1)
            self._assert_the_owners_lock_first(
                seed_user["user"].id, _purchase(client, row_id), 200,
            )

    def test_mark_paid(self, app, seed_user):
        """Mark Paid on the $120.00 Hotel locks the owner before it reads the row."""
        with app.app_context():
            _template, row_id = _hotel(seed_user)
            (client,) = signed_in_clients(app, 1)
            self._assert_the_owners_lock_first(
                seed_user["user"].id, _mark_paid(client, row_id), 200,
            )

    def test_the_popover_actual(self, app, seed_user):
        """A $125.00 Actual saved on a Paid Hotel locks the owner before it reads the row.

        Through the popover's own Save, so the route's field writes -- a typed
        note flushed before the status arm (review 6, M1) -- are inside the
        measurement: none precedes the owner's lock.
        """
        with app.app_context():
            row_id = _paid_hotel(seed_user)
            (client,) = signed_in_clients(app, 1)
            self._assert_the_owners_lock_first(
                seed_user["user"].id,
                _save_an_actual(client, row_id, "125.00"), 200,
            )

    def test_delete(self, app, seed_user):
        """Delete of a posted Groceries locks the owner before it reads the row."""
        with app.app_context():
            row_id = _posted_groceries(seed_user)
            (client,) = signed_in_clients(app, 1)
            self._assert_the_owners_lock_first(
                seed_user["user"].id, _delete(client, row_id), 200,
            )

    def test_archive(self, app, seed_user):
        """Archive locks the owner before it reads the item or its rows."""
        with app.app_context():
            template, _row_id = _groceries(seed_user)
            (client,) = signed_in_clients(app, 1)
            self._assert_the_owners_lock_first(
                seed_user["user"].id, _archive(client, template.id), 302,
            )

    def test_mark_credit(self, app, seed_user, seed_periods):
        """Mark Credit on an $80.00 Dinner locks the owner before it reads the row.

        The press puts the row on the owner's card since task#2929,
        so the fixture adds one.
        """
        with app.app_context():
            add_card(seed_user)
            row_id = _dinner(seed_user, seed_periods)
            (client,) = signed_in_clients(app, 1)
            self._assert_the_owners_lock_first(
                seed_user["user"].id, _mark_credit(client, row_id), 200,
            )
