"""Undoing the match of a transfer that was recorded before it (step#7253, Decision 6072).

Paid by the match alone, it is unpaid again.  It stays paid wherever somebody else says it moved:
its other account's line, a day of his, or a tick in a balance he typed.  Then the side whose
line is gone keeps nothing the bank said: it is worked out from the other one again.  A tick on
a card's side is ``test_card_payment_marked_from_checking_keeps_its_date.py``'s.

**The example**: $500.00 planned from Checking to Savings, five days into the paycheck.  Checking's
bank shows it that day and Savings' two days later.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services.statement_match import Afterwards
from app.services.transfer_service import SideDay
from tests._by_hand import saved_by_hand
from tests._events import (
    BankDay, HowKnown, event_of, events_of, in_balance, shown, transferred, unmatched,
)
from tests._ledger_rows import an_assertion
from tests._made_transfers import MOVED, a_savings
from tests._plans import day_of
from tests._test_helpers import an_entered_day, create_transfer
from tests._undo_outcomes import outcomes

from ._helpers import balance_of, bank_day_on

_FROM_CHECKING, _TO_SAVINGS = "Transfer to Rainy Day", "Transfer from Checking"
_UNPAID, _BACK, _STAYS = Afterwards.UNPAID, Afterwards.BACK, Afterwards.STAYS


@pytest.fixture(name="planned")
def _planned(seed_user):
    """``(the transfer, Savings)``, nothing said of it yet."""
    savings = a_savings(seed_user)
    transfer = create_transfer(
        seed_user, seed_user["account"], savings, seed_user["bootstrap_period"], MOVED,
        due_date=day_of(seed_user, 5),
    )
    db.session.commit()
    return transfer, savings


def _on_checking(seed_user, transfer):
    """Checking's -$500.00 line of day 5, matched."""
    return shown(transfer, -MOVED, day_of(seed_user, 5), account=seed_user["account"])


def _on_savings(seed_user, transfer, savings):
    """Savings' +$500.00 line of day 7, matched."""
    return shown(transfer, MOVED, day_of(seed_user, 7), account=savings)


def _undone(match):
    """Undo *match* as a request of its own does, and return what it did."""
    done = unmatched(match)
    db.session.commit()
    db.session.expire_all()
    return outcomes(done)


def _is_unpaid(transfer):
    """Whether *transfer* is waiting to be paid, with nothing recorded as moved."""
    return (
        transfer.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        and not events_of(transfer)
    )


class TestOnlyTheMatchSaidIt:
    """It is waiting to be paid again, and both accounts have their money back."""

    def test_it_is_unpaid(self, seed_user, planned):
        """Checking's line alone: nothing moved out of either account once it is undone."""
        transfer, savings = planned
        match = _on_checking(seed_user, transfer)
        assert balance_of(seed_user, savings, day_of(seed_user, 8)) == Decimal("1500.00")

        assert _undone(match) == {_UNPAID: [(_FROM_CHECKING, -MOVED)]}

        assert _is_unpaid(transfer)
        assert balance_of(seed_user, savings, day_of(seed_user, 8)) == Decimal("1000.00")

    def test_with_both_lines_it_is_unpaid_once_the_last_goes(self, seed_user, planned):
        """Savings' line keeps it paid, on that line's day alone; then nothing does."""
        transfer, savings = planned
        checking = _on_checking(seed_user, transfer)
        theirs = _on_savings(seed_user, transfer, savings)

        assert _undone(checking) == {_STAYS: [(_FROM_CHECKING, -MOVED)]}
        assert bank_day_on(transfer, savings) == BankDay(day_of(seed_user, 7), HowKnown.BANK)
        assert bank_day_on(transfer, seed_user["account"]).known is HowKnown.WORKED_OUT

        assert _undone(theirs) == {_UNPAID: [(_TO_SAVINGS, MOVED)]}
        assert _is_unpaid(transfer)

    def test_the_other_order_ends_the_same(self, seed_user, planned):
        """Savings' line undone first: checking's still has it, and then nothing does."""
        transfer, savings = planned
        checking = _on_checking(seed_user, transfer)
        theirs = _on_savings(seed_user, transfer, savings)

        assert _undone(theirs) == {_STAYS: [(_TO_SAVINGS, MOVED)]}
        assert bank_day_on(transfer, seed_user["account"]) == BankDay(
            day_of(seed_user, 5), HowKnown.BANK,
        )

        assert _undone(checking) == {_UNPAID: [(_FROM_CHECKING, -MOVED)]}
        assert _is_unpaid(transfer)


class TestSomebodyElseSaidIt:
    """It stays paid on that word, and the freed side holds no day of the bank's."""

    def test_he_marked_it_paid_first(self, seed_user, planned):
        """Paid on day 4 by him, then matched to day 5's line: day 4 again."""
        transfer, _ = planned
        transferred(transfer, on=day_of(seed_user, 4))
        db.session.commit()
        before = event_of(transfer)

        assert _undone(_on_checking(seed_user, transfer)) == {_BACK: [(_FROM_CHECKING, -MOVED)]}

        assert event_of(transfer) == before

    def test_he_gave_the_matched_side_a_day_before_the_match(self, seed_user, planned):
        """That side's own day, not the line's, once the line is gone."""
        transfer, _ = planned
        transferred(transfer, on=day_of(seed_user, 4))
        saved_by_hand(transfer, side_days=(
            SideDay(seed_user["account"].id, an_entered_day(day_of(seed_user, 6))),
        ))

        assert _undone(_on_checking(seed_user, transfer)) == {_BACK: [(_FROM_CHECKING, -MOVED)]}

        assert bank_day_on(transfer, seed_user["account"]) == BankDay(
            day_of(seed_user, 6), HowKnown.OWNER,
        )

    def test_he_gave_the_other_side_a_day_after_the_match(self, seed_user, planned):
        """Savings had it on day 8, he says, with checking's line matched: that keeps it paid."""
        transfer, savings = planned
        match = _on_checking(seed_user, transfer)
        saved_by_hand(transfer, side_days=(
            SideDay(savings.id, an_entered_day(day_of(seed_user, 8))),
        ))

        assert _undone(match) == {_BACK: [(_FROM_CHECKING, -MOVED)]}

        assert bank_day_on(transfer, savings) == BankDay(day_of(seed_user, 8), HowKnown.OWNER)
        assert bank_day_on(transfer, seed_user["account"]).known is HowKnown.WORKED_OUT
        assert event_of(transfer).amount == MOVED

    def test_a_tick_on_the_matched_side_before_the_match(self, seed_user, planned):
        """In the $500.00 he typed for Checking, and then its line: the tick is still his."""
        transfer, _ = planned
        typed = an_assertion(seed_user, observed_on=day_of(seed_user, 6), balance="500.00")
        in_balance(typed, transfer)
        db.session.commit()
        before = event_of(transfer)

        assert _undone(_on_checking(seed_user, transfer)) == {_BACK: [(_FROM_CHECKING, -MOVED)]}

        assert event_of(transfer) == before
        assert balance_of(seed_user, seed_user["account"], day_of(seed_user, 6)) == (
            Decimal("500.00")
        )
