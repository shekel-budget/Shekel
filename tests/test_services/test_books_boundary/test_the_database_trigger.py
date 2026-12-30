"""The constraint trigger on the writers no ORM guard reaches."""

from datetime import timedelta
from decimal import Decimal

import pytest
import sqlalchemy as sa

from app.extensions import db
from app.models.account_opening import AccountOpening
from app.services.cash_ledger import account_opening_fact
from tests._test_helpers import (
    create_settled_cash_transaction,
    refused_by_database_rule,
    restate_account_opening,
)

from ._helpers import _ONE_DAY, _books_open_on


def _redated(row, day):
    """Say the payment of *row* was on *day*, by statements no Python guard sees."""
    of_the_row = (
        "(SELECT event_id FROM budget.financial_event_shares WHERE transaction_id = :row)"
    )
    for statement in (
        f"UPDATE budget.financial_events SET occurred_on = :day WHERE id IN {of_the_row}",
        "UPDATE budget.financial_event_sides SET stated_bank_day = :day "
        f"WHERE event_id IN {of_the_row}",
    ):
        db.session.execute(sa.text(statement), {"day": day, "row": row.id})


class TestTheDatabaseSeesWhatTheOrmCannot:
    """The constraint trigger, graded on the writers no ORM guard reaches.

    Each case here goes through raw SQL or a bulk ``UPDATE`` on purpose: an ORM
    call would prove only that the service refusal fires, which
    ``test_the_boundary_and_its_writers.py``'s :class:`TestTheWritersOfADay`
    already grades.
    """

    def test_a_bulk_update_onto_the_opening_day_aborts_at_commit(
        self, app, seed_user, seed_periods,
    ):
        """A bare ``UPDATE`` bypasses every Python guard and is still refused."""
        with app.app_context():
            account = seed_user["account"]
            row = create_settled_cash_transaction(
                seed_user, seed_periods[0], Decimal("25.00"),
                settled_on=_books_open_on(account) + _ONE_DAY,
                name="bulk-probe",
            )
            db.session.commit()
            _redated(row, _books_open_on(account))
            with refused_by_database_rule("books open"):
                db.session.commit()
            db.session.rollback()

    def test_an_opening_cannot_be_restated_forward_past_a_movement(
        self, app, seed_user, seed_periods,
    ):
        """The OTHER direction, which no write-door refusal can see.

        Moving the books forward is how an account acquires a pre-opening
        movement without anybody writing one, so the invariant needs both arms
        or it holds only against the writer that happens to be guarded.
        """
        with app.app_context():
            account = seed_user["account"]
            moved_on = _books_open_on(account) + _ONE_DAY
            create_settled_cash_transaction(
                seed_user, seed_periods[0], Decimal("25.00"),
                settled_on=moved_on, name="in-the-way",
            )
            db.session.commit()
            db.session.add(AccountOpening(
                account_id=account.id,
                opened_on=moved_on,
                opening_equity=Decimal("1000.00"),
                source_id=account_opening_fact(account.id).source_id,
            ))
            with refused_by_database_rule("cannot open its books"):
                db.session.commit()
            db.session.rollback()

    @pytest.mark.usefixtures("seed_periods")
    def test_an_opening_restated_backward_is_accepted(self, app, seed_user):
        """Which is the repair the refusal's own message tells an owner to make."""
        with app.app_context():
            account = seed_user["account"]
            earlier = _books_open_on(account) - timedelta(days=30)
            restate_account_opening(db.session, account, earlier)
            db.session.commit()
            assert _books_open_on(account) == earlier

    def test_the_check_is_deferred_so_one_transaction_may_do_both(
        self, app, seed_user, seed_periods,
    ):
        """Re-date the movements and move the books forward in ONE commit.

        **This is why the trigger is ``DEFERRABLE INITIALLY DEFERRED`` and not a
        statement-level check.**  The account-10 repair (**N-379**) does exactly
        this: the opening moves forward to the bank's own day while the rows in
        its way move out of it, and an immediate check would refuse the pair by
        statement order alone.

        **THE ORDER OF THE TWO STATEMENTS IS THE WHOLE MEASUREMENT.**  Writing
        the movement first and the opening second is a case a NON-deferrable
        trigger also accepts -- each statement is individually legal at the
        moment it runs -- so it grades nothing.  This writes the OPENING first,
        which is illegal at that instant and legal at COMMIT, and is the only
        order the deferral decides.  Measured by stripping
        ``DEFERRABLE INITIALLY DEFERRED``: the old order still committed, this
        one is refused (adversarial review, 2026-08-28).
        """
        with app.app_context():
            account = seed_user["account"]
            opened_on = _books_open_on(account)
            row = create_settled_cash_transaction(
                seed_user, seed_periods[0], Decimal("25.00"),
                settled_on=opened_on + _ONE_DAY, name="moves-with-the-books",
            )
            db.session.commit()

            later = opened_on + timedelta(days=10)
            # The books move FORWARD past the movement that is still standing.
            db.session.add(AccountOpening(
                account_id=account.id,
                opened_on=later,
                opening_equity=Decimal("1000.00"),
                source_id=account_opening_fact(account.id).source_id,
            ))
            db.session.flush()
            # ... and only now does the movement leave the opening it is inside.
            _redated(row, later + _ONE_DAY)
            db.session.commit()
            assert _books_open_on(account) == later

    def test_a_superseded_restatement_is_history_and_not_a_violation(
        self, app, seed_user, seed_periods,
    ):
        """Only the GOVERNING row constrains anything.

        The table is append-only precisely so what the opening USED to be
        survives; a superseded row that the live data now contradicts is a
        record, not a defect.  Both rows land in ONE transaction, so the check
        is made against the one that wins.
        """
        with app.app_context():
            account = seed_user["account"]
            opened_on = _books_open_on(account)
            create_settled_cash_transaction(
                seed_user, seed_periods[0], Decimal("25.00"),
                settled_on=opened_on + _ONE_DAY, name="after-the-books",
            )
            db.session.commit()

            source_id = account_opening_fact(account.id).source_id
            db.session.execute(sa.text("""
                INSERT INTO budget.account_openings
                       (account_id, opened_on, opening_equity, source_id,
                        created_at)
                VALUES (:a, :bad, 1000.00, :s, now()),
                       (:a, :good, 1000.00, :s, now() + interval '1 second')
            """), {
                "a": account.id,
                "bad": opened_on + timedelta(days=90),
                "good": opened_on,
                "s": source_id,
            })
            db.session.commit()
            assert _books_open_on(account) == opened_on
