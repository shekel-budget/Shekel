"""
Shekel Budget App -- what a card's typed balance is checked against leaves out what counts on top

Plan step **credit_card:CC-6**, its task#5064 (**ruling#5060**): a purchase on a
card counts on top of the balance typed until it is ticked or its posting day is recorded.
Each reading that checks a typed balance therefore leaves it out: the balance form's
preview, the Outstanding difference card and the balance history.

**The failing controls**, measured on this tree before the task with $250.00 of posted
records and a $55.00 purchase bought Jan 18:

* the form for Jan 20 read $305.00 before the save, and the history $250.00 after it;
* the Outstanding difference read $305.00 of books and $55.00 unexplained;
* a purchase ticked on Jan 22's balance was in the form's figure for Jan 20, and not in
  what a balance saved for Jan 20 was checked against;
* $200.00 sent to the card and not marked was out of the form's figure and in the save's; it
  is out of both now, until it is marked paid (ruling#6503).

**Paydays are Jan 2, Jan 16, Jan 30 and Feb 13.**  Every read is held at Jan 23.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services.balance_at import (
    BalanceContext,
    cash_anchor_history,
    cash_balance_at,
    cash_outstanding_difference,
    records_balance_at,
)
from tests._card_charges import groceries_envelope, plan_charge, swiped_from_checking
from tests._card_payments import one_off_payment
from tests._card_terms import a_visa
from tests._events import bought
from tests._reconcile_ticks import panel_of, tick_and_save
from tests._test_helpers import create_account_via_service
from tests._typed_balances import true_up_card
from tests.test_services.test_a_card_purchase_waits_for_its_tick import _posted
from tests.test_services.test_card_reconcile_tick_keeps_its_date import _checking_true_up

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_23 = date(2026, 1, 23)


def _pass(seed_user):
    """A read pass held at Jan 23."""
    return BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)


def _checked_against(seed_user, account, day):
    """``(balance, on top)``: what a balance typed for *day* is checked against."""
    records = records_balance_at(account, _pass(seed_user), day)
    return records.balance, records.on_top


def _history(seed_user, card, day):
    """``(ledger, correction)`` the history card prints for *day*'s balance."""
    row = next(
        row for row in cash_anchor_history(card, _pass(seed_user)).rows
        if row.observed_on == day
    )
    return row.ledger, row.correction


def _posted_250_and_a_pending_55(seed_user, seed_periods):
    """A card with a $250.00 bill dated Jan 17 and $55.00 bought on it Jan 18, not ticked."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[1], "250.00", _JAN_17)
    return card, swiped_from_checking(seed_user, seed_periods, card, _JAN_18)


class TestTheFormChecksWhatTheSaveWill:
    """The figure before the save is the one the save is measured against."""

    def test_an_unticked_purchase_is_left_out_and_named(self, seed_user, seed_periods):
        """$250.00 for Jan 20, before and after it is typed; $55.00 on top.

        The card itself owes 250 + 55 = $305.00 on Jan 20, which is what the form
        printed before the save.
        """
        card, _ = _posted_250_and_a_pending_55(seed_user, seed_periods)
        assert cash_balance_at(card, _pass(seed_user), _JAN_20) == Decimal("-305.00")
        before = _checked_against(seed_user, card, _JAN_20)

        true_up_card(card, "250.00", _JAN_20)

        assert before == (Decimal("-250.00"), Decimal("-55.00"))
        assert _checked_against(seed_user, card, _JAN_20) == before
        assert _history(seed_user, card, _JAN_20) == (Decimal("-250.00"), _ZERO)

    def test_a_purchase_ticked_on_a_later_balance_is_on_top_of_an_earlier_one(
        self, seed_user, seed_periods,
    ):
        """$305.00 typed Jan 22 and ticked there; Jan 20 is still $250.00 and $55.00 on top.

        Jan 22's own balance held it: 250 + 55 = $305.00, nothing on top.
        """
        card, purchase = _posted_250_and_a_pending_55(seed_user, seed_periods)
        true_up_card(card, "305.00", _JAN_22)
        assert tick_and_save(panel_of(seed_user, card), purchases={purchase.ref}) == 1
        assert _checked_against(seed_user, card, _JAN_22) == (Decimal("-305.00"), _ZERO)
        before = _checked_against(seed_user, card, _JAN_20)

        true_up_card(card, "250.00", _JAN_20)

        assert before == (Decimal("-250.00"), Decimal("-55.00"))
        assert _checked_against(seed_user, card, _JAN_20) == before
        assert _history(seed_user, card, _JAN_20) == (Decimal("-250.00"), _ZERO)

    @pytest.mark.parametrize(
        "day,checked",
        [
            (_JAN_20, (Decimal("-305.00"), _ZERO)),
            (_JAN_18, (Decimal("-250.00"), _ZERO)),
        ],
        ids=["posted_by_then", "not_posted_yet"],
    )
    def test_a_purchase_with_a_posting_day_goes_by_it(
        self, seed_user, seed_periods, day, checked,
    ):
        """Bought Jan 18, posted Jan 20: in Jan 20's figure, and not a line of Jan 18's.

        Its posting day is the day it is counted from, so it is not on top of Jan 18's
        either: the card owes $250.00 that day.
        """
        card, purchase = _posted_250_and_a_pending_55(seed_user, seed_periods)
        _posted(seed_user, purchase, _JAN_20)

        assert _checked_against(seed_user, card, day) == checked

    def test_a_payment_not_marked_paid_is_not_in_it(self, seed_user, seed_periods):
        """$800.00 owed, $200.00 dated Jan 5 and not marked: $800.00 on Jan 10, before and after.

        No typed balance holds the payment until it is marked paid (ruling#6503), so
        $600.00 typed is $200.00 off the $800.00.
        """
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)
        before = _checked_against(seed_user, card, _JAN_10)

        true_up_card(card, "600.00", _JAN_10)

        assert before == (Decimal("-800.00"), _ZERO)
        assert _checked_against(seed_user, card, _JAN_10) == before
        assert _history(seed_user, card, _JAN_10) == (
            Decimal("-800.00"), Decimal("200.00"),
        )

    def test_a_refund_not_yet_posted_is_on_top_the_other_way(
        self, seed_user, seed_periods,
    ):
        """$250.00 posted, $20.00 back Jan 18 not posted: $250.00, and $20.00 less on top."""
        card = a_visa(seed_user)
        plan_charge(seed_user, card, seed_periods[1], "250.00", _JAN_17)
        swiped_from_checking(seed_user, seed_periods, card, _JAN_18, amount="-20.00")

        assert _checked_against(seed_user, card, _JAN_20) == (
            Decimal("-250.00"), Decimal("20.00"),
        )

    def test_checking_takes_what_has_not_posted_off(self, seed_user, seed_periods):
        """$1,000.00, $80.00 gone Jan 17 and $55.00 bought Jan 18 not posted: $865.00.

        Checking holds ``1,000 - 80 = $920.00`` until the $55.00 posts, and what is typed
        for it is SECU's available balance, which has the $55.00 out already
        (step#1226's Decision): ``920 - 55 = $865.00``, with nothing on top.
        """
        checking = seed_user["account"]
        row = groceries_envelope(seed_user, seed_periods[1], "500.00")
        bought(row, Decimal("80.00"), _JAN_17, bank_day=_JAN_17)
        bought(row, Decimal("55.00"), _JAN_18)
        db.session.commit()

        assert _checked_against(seed_user, checking, _JAN_20) == (
            Decimal("865.00"), _ZERO,
        )
        assert cash_balance_at(checking, _pass(seed_user), _JAN_20) == Decimal("920.00")

    def test_a_line_ticked_on_a_days_second_balance_is_in_the_records(
        self, seed_user, seed_periods,
    ):
        """$1,000.00 typed Jan 20, $900.00 typed again, a $100.00 bill ticked there: $900.00.

        Until task#5093 the records stopped at the day's first balance, which the bill
        is not in: a third balance typed for Jan 20 was checked against $1,000.00, a $100.00
        bill he had just ticked read as spend not recorded.
        """
        checking = seed_user["account"]
        plan_charge(seed_user, checking, seed_periods[1], "100.00", _JAN_20)
        bill = db.session.query(Transaction).filter_by(account_id=checking.id).one()
        _checking_true_up(seed_user, "1000.00", _JAN_20)
        _checking_true_up(seed_user, "900.00", _JAN_20)
        assert tick_and_save(panel_of(seed_user, checking), rows={bill.id}) == 1

        assert _checked_against(seed_user, checking, _JAN_20) == (
            Decimal("900.00"), _ZERO,
        )


class TestTheOutstandingDifferenceLeavesItOut:
    """Typed over what posted, nothing is unexplained."""

    @pytest.mark.parametrize(
        "typed,amount",
        [("250.00", _ZERO), ("305.00", Decimal("-55.00"))],
        ids=["pending", "posted_and_forgotten"],
    )
    def test_the_books_hold_what_posted(self, seed_user, seed_periods, typed, amount):
        """Books $250.00, $55.00 left out; $250.00 typed leaves $0.00.

        $305.00 typed with the purchase inside and not ticked leaves -305 + 250 =
        -$55.00: the balance held $55.00 the books say it left out.
        """
        card, _ = _posted_250_and_a_pending_55(seed_user, seed_periods)
        true_up_card(card, typed, _JAN_20)

        read = cash_outstanding_difference(card, _pass(seed_user))

        assert (read.books, read.left_out.on_top, read.amount) == (
            Decimal("-250.00"), Decimal("-55.00"), amount,
        )
        assert read.leaves_purchases_out

    def test_ticked_it_is_in_the_books(self, seed_user, seed_periods):
        """$305.00 typed Jan 22 and ticked: books 250 + 55 = $305.00, nothing left out."""
        card, purchase = _posted_250_and_a_pending_55(seed_user, seed_periods)
        true_up_card(card, "305.00", _JAN_22)
        tick_and_save(panel_of(seed_user, card), purchases={purchase.ref})

        read = cash_outstanding_difference(card, _pass(seed_user))

        assert (read.books, read.left_out.on_top, read.amount) == (
            Decimal("-305.00"), _ZERO, _ZERO,
        )
        assert not read.leaves_purchases_out


class TestTheFirstDayABalanceCanBeTickedOn:
    """The day after the card's books open: its opening balance holds no tick."""

    def _opened(self, seed_user, kind):
        """A *kind* account at $250.00 whose books open Jan 20, committed."""
        held = {"Credit Card": Decimal("-250.00"), "Checking": Decimal("250.00")}[kind]
        account = create_account_via_service(
            seed_user, db.session, kind, "Second", held, _JAN_20,
        )
        db.session.commit()
        return account

    @pytest.mark.usefixtures("seed_periods")
    def test_a_cards_opening_balance_names_it(self, seed_user):
        """Opened Jan 20: Jan 21 on that day's list, and ``None`` once Jan 21 is typed."""
        card = self._opened(seed_user, "Credit Card")
        assert panel_of(seed_user, card).ticks_open_on == _JAN_21

        true_up_card(card, "250.00", _JAN_21)

        assert panel_of(seed_user, card).ticks_open_on is None

    @pytest.mark.usefixtures("seed_periods")
    def test_off_a_card_there_is_none(self, seed_user):
        """A checking account's opening-day list is as it was (step#5081 owns it)."""
        assert panel_of(
            seed_user, self._opened(seed_user, "Checking"),
        ).ticks_open_on is None
