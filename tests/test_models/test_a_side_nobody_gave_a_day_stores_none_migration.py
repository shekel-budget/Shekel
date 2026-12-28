"""step#7250: a transfer's side nobody gave a day stores none, and going back stores one.

Migration ``c5e08d3f6a41`` clears the days the app had guessed, since it works each one out as
the money is read.  Its downgrade works them out in SQL for the app before it, which stores
them.  That is two spellings of one rule, so they are compared over every state a card's side
can be in: what the downgrade stores is what :mod:`tests._events` works out, and
``test_a_transfers_day_nobody_gave.py`` holds the app to the same.

**The app has changed the rule since, in one state** (step#7251's Decision, against
ruling#4906): where the owner typed checking's day and said the payment was not in a later
balance of the card, the card's side counted from checking's day and now counts from the
balance's.  The downgrade stores a day for the app of its own revision, which read the first.
"""

from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from tests._events import HowKnown, Plan, event_of
from tests._test_helpers import (
    constraint_name_from,
    create_account_of_type,
    create_settled_transfer,
    load_migration_module,
    plant_sides_with_no_day,
    refused_by_database_rule,
    run_migration_callable,
)

_MIGRATION = load_migration_module("c5e08d3f6a41_a_side_nobody_gave_a_day_stores_none.py")


def _stored():
    """Each transfer's sides as stored: ``{transfer id: [(day, how, the day paid), ...]}``.

    The side the money left first.
    """
    held = {}
    for row in db.session.execute(text(
        "SELECT coalesce(e.expense_transfer_id, e.income_transfer_id) AS transfer_id, "
        "e.settled_on, b.name AS how, e.purchased_on FROM budget.transaction_entries e "
        "LEFT JOIN ref.settled_day_bases b ON b.id = e.settled_day_basis_id "
        "WHERE e.transaction_id IS NULL ORDER BY e.income_transfer_id IS NOT NULL, e.id"
    )):
        held.setdefault(row.transfer_id, []).append(
            (row.settled_on, row.how, row.purchased_on),
        )
    return held


def _read():
    """The day each side of each transfer moved, as the test package reads it."""
    return {
        transfer_id: [
            side.held_bank_day
            for side in event_of(Plan(transfer_id, is_transfer=True)).sides
        ]
        for transfer_id in _stored()
    }


def _at_this_revision(paying, arriving):
    """The two sides' days as the app of this revision read them.

    A day the owner typed for checking was the card's day too, whatever he had said of a
    balance.
    """
    if arriving.known is HowKnown.WORKED_OUT and paying.known is HowKnown.OWNER:
        return paying.day, paying.day
    return paying.day, arriving.day


class TestEveryState:
    """Down and up again over every state a card's side can be in."""

    def test_down_stores_the_day_it_is_read_on_and_up_reads_the_same(
        self, app, seed_user, seed_periods,
    ):
        """315 payments into a card: a guess stored where none was given, a given day kept."""
        del app
        planted = plant_sides_with_no_day(seed_user, seed_periods[1])
        given, read = _stored(), _read()
        guessed = [
            day for days in read.values() for day in days
            if day.known is HowKnown.WORKED_OUT
        ]
        assert len(guessed) > len(planted.transfer_ids)

        run_migration_callable(_MIGRATION.downgrade, db.session)
        for transfer_id, sides in _stored().items():
            assert sides == [
                (day, "borrowed", day) if held[0] is None else held
                for day, held in zip(
                    _at_this_revision(*read[transfer_id]), given[transfer_id], strict=True,
                )
            ], transfer_id

        run_migration_callable(_MIGRATION.upgrade, db.session)
        assert {
            transfer_id: [side[:2] for side in sides]
            for transfer_id, sides in _stored().items()
        } == {
            transfer_id: [side[:2] for side in sides]
            for transfer_id, sides in given.items()
        }
        assert _read() == read

    def test_the_word_for_a_guess_goes_and_comes_back(self, app, seed_user):
        """``ref.settled_day_bases`` holds ``borrowed`` below this revision and not at it."""
        del app, seed_user
        named = text("SELECT count(*) FROM ref.settled_day_bases WHERE name = 'borrowed'")
        assert db.session.execute(named).scalar_one() == 0
        run_migration_callable(_MIGRATION.downgrade, db.session)
        assert db.session.execute(named).scalar_one() == 1
        run_migration_callable(_MIGRATION.upgrade, db.session)
        assert db.session.execute(named).scalar_one() == 0


def _a_transfer(seed_user):
    """A paid transfer from checking to savings that nobody gave a day."""
    savings = create_account_of_type(seed_user, db.session, "Savings", "Rainy day")
    made = create_settled_transfer(
        seed_user, db.session, seed_user["account"], savings, seed_user["bootstrap_period"],
        amount=Decimal("500.00"),
    )
    db.session.commit()
    return made.id


class TestTheRulesOnEachSideOfIt:
    """What each revision refuses, asked of the database after the trip."""

    def test_below_it_a_side_with_no_day_is_refused(self, app, seed_user):
        """The older rule: a payment's record states a day, a transfer's too."""
        del app
        transfer_id = _a_transfer(seed_user)
        run_migration_callable(_MIGRATION.downgrade, db.session)
        with pytest.raises(IntegrityError) as refused:
            db.session.execute(text(
                "UPDATE budget.transaction_entries SET settled_on = NULL, "
                "settled_day_basis_id = NULL WHERE income_transfer_id = :id"
            ), {"id": transfer_id})
        assert constraint_name_from(refused.value) == (
            "ck_transaction_entries_payment_record_is_dated"
        )
        db.session.rollback()

    def test_back_at_it_a_paid_transfer_still_holds_both_records(self, app, seed_user):
        """The rule that asked for two DAYS asks for two records, dated or not."""
        del app
        transfer_id = _a_transfer(seed_user)
        run_migration_callable(_MIGRATION.downgrade, db.session)
        run_migration_callable(_MIGRATION.upgrade, db.session)
        db.session.execute(
            text("DELETE FROM budget.transaction_entries WHERE income_transfer_id = :id"),
            {"id": transfer_id},
        )
        with refused_by_database_rule(
            rf"transfer {transfer_id} is settled but holds 1 payment record",
        ):
            db.session.commit()
        db.session.rollback()
