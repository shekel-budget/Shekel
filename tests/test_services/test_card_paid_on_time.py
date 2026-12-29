"""
Shekel Budget App -- a card's statement is paid on time by the day its money arrived

Step#1246's task#6115, finding#6106 and ruling#5785: once a statement's due date
has passed, whether its minimum was met and its grace kept reads the day each
recorded payment reached the card, never the earlier day its row was planned
for.  A refund counts from the day it was made.  What is left to pay now, and
every payment row's price, still read a payment's earlier day, so one made late
is not paid twice.

**The card** opens owing $0.00 on Jan 2, closes on the 5th and falls due on the
27th, its minimum 2% of the balance with a $25.00 floor.  $800.00 is bought on
Jan 3 and has posted, and nothing else is on it, unless a test says so.  Each
page is read on Jan 31, after the Jan 5 statement's due date and before the next
close.  Each figure is worked by hand in the test that asserts it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.services.balance_at import (
    BalanceContext,
    NextCardPayment,
    StatementShortfall,
    statement_closed_on,
)
from tests._card_charges import post_charge
from tests._card_payments import one_off_payment, payment_price, settle_payment, worked_out_payment
from tests._card_terms import a_visa
from tests.test_services.test_card_payment_dates import _bought_and_refunded

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_4 = date(2026, 1, 4)
_JAN_5 = date(2026, 1, 5)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_30 = date(2026, 1, 30)
_JAN_31 = date(2026, 1, 31)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE

_NOTHING_LEFT = {_MINIMUM: _ZERO, _STATEMENT: _ZERO, _CARD: _ZERO}
_ALL_LEFT = {
    _MINIMUM: Decimal("25.00"),
    _STATEMENT: Decimal("800.00"),
    _CARD: Decimal("800.00"),
}


def _bought(seed_user, seed_periods):
    """The card, $800.00 bought on it Jan 3 and posted that day."""
    card = a_visa(seed_user)
    post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


def _paid(seed_user, card, period, payment):
    """A *payment* into *card*: ``(amount, the day it is dated, the day it moved)``."""
    amount, dated, moved = payment
    settle_payment(one_off_payment(seed_user, card, period, amount, dated), moved)


def _jan_5(card, as_of=_JAN_31):
    """*card*'s Jan 5 statement, as a fresh pass held at *as_of* reads it."""
    return statement_closed_on(
        card, BalanceContext.build(card.user_id, as_of=as_of), _JAN_5,
    )


class TestAPaymentPlannedByTheDueDate:
    """On time by the day its money moved (finding#6106)."""

    def test_moved_after_it_the_payment_is_late(self, seed_user, seed_periods):
        """$800 dated Jan 27, moved Jan 30: minimum missed, grace lost, nothing left now.

        By the end of Jan 27 nothing had reached the card: 2% of $800 is $16.00,
        so $25.00 of the minimum was left and all $800.00.  Now it has: $800 -
        $800 = $0.00 three ways.  The payments by the due date come to $0.00,
        and the first after it is the $800.00 of Jan 30.
        """
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("800.00", _JAN_27, _JAN_30))

        statement = _jan_5(card)

        assert statement.left_by_due_date == _ALL_LEFT
        assert (statement.minimum_met, statement.grace_kept) == (False, False)
        assert statement.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert statement.still_to_pay == _NOTHING_LEFT
        assert statement.paid_with.payments == _ZERO
        assert statement.paid_with.next_payment == NextCardPayment(
            dated_on=_JAN_30, amount=Decimal("800.00"),
        )

    def test_moved_on_it_the_payment_is_on_time(self, seed_user, seed_periods):
        """The same $800 moved Jan 27, the due date itself: minimum met, grace kept."""
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("800.00", _JAN_27, _JAN_27))

        statement = _jan_5(card)

        assert statement.left_by_due_date == _NOTHING_LEFT
        assert (statement.minimum_met, statement.grace_kept) == (True, True)
        assert statement.paid_with.payments == Decimal("800.00")
        assert statement.paid_with.next_payment is None

    def test_a_day_late_is_late(self, seed_user, seed_periods):
        """Moved Jan 28, the day after the due date: missed and lost."""
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("800.00", _JAN_27, _JAN_28))

        assert _jan_5(card).left_by_due_date == _ALL_LEFT

    def test_moved_before_its_own_day_it_is_on_time(self, seed_user, seed_periods):
        """Planned for Jan 30, after the due date, and moved Jan 20: met and kept."""
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[2], ("800.00", _JAN_30, _JAN_20))

        assert _jan_5(card).left_by_due_date == _NOTHING_LEFT

    def test_unmarked_it_goes_by_its_own_day(self, seed_user, seed_periods):
        """Dated Jan 27 and never marked: no day it moved is known, so it reads as planned."""
        card = _bought(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_27)

        assert _jan_5(card).left_by_due_date == _NOTHING_LEFT

    def test_only_the_part_that_came_in_time_counts(self, seed_user, seed_periods):
        """$300 moved Jan 20 and $500 dated Jan 27, moved Jan 30: met, and $500.00 short.

        $800 - $300 = $500.00 of the statement was left at the end of Jan 27,
        and the $300 met the $25.00 minimum.
        """
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[1], ("300.00", _JAN_20, _JAN_20))
        _paid(seed_user, card, seed_periods[1], ("500.00", _JAN_27, _JAN_30))

        statement = _jan_5(card)

        assert statement.left_by_due_date == {
            _MINIMUM: _ZERO,
            _STATEMENT: Decimal("500.00"),
            _CARD: Decimal("500.00"),
        }
        assert statement.shortfall is StatementShortfall.PAID_IN_PART
        assert statement.paid_with.payments == Decimal("300.00")


class TestAPaymentPlannedByTheClose:
    """Dated before the statement closed, and moved after it (Jan 4 against Jan 5).

    The statement's balance counts it by its row's day (ruling#2910), so the
    page states the balance without it; whether it was on time still reads the
    day it moved, against what the card then owed.
    """

    def test_moved_after_the_due_date_it_is_late(self, seed_user, seed_periods):
        """$800 dated Jan 4, moved Jan 30: the bank billed $800.00 and had none by Jan 27."""
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[0], ("800.00", _JAN_4, _JAN_30))

        statement = _jan_5(card)

        assert statement.balance == _ZERO
        assert statement.left_by_due_date == _ALL_LEFT
        assert statement.still_to_pay == _NOTHING_LEFT

    def test_moved_before_the_due_date_it_meets_the_minimum(
        self, seed_user, seed_periods,
    ):
        """$500 dated Jan 4, moved Jan 20: the minimum met, $300.00 left, grace lost.

        The card owed $800.00 at the end of Jan 5, so its minimum was $25.00,
        and the $500 that came in after the close met it.
        """
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[0], ("500.00", _JAN_4, _JAN_20))

        statement = _jan_5(card)

        assert statement.balance == Decimal("300.00")
        assert statement.left_by_due_date == {
            _MINIMUM: _ZERO,
            _STATEMENT: Decimal("300.00"),
            _CARD: Decimal("300.00"),
        }
        assert statement.grace_kept is False

    def test_until_the_due_date_has_passed_it_is_what_a_row_asks(
        self, seed_user, seed_periods,
    ):
        """The same $500 read Jan 27: a minimum paid that day asks $25.00, and so does this.

        A payment row counts the $500 by its own day, inside the statement, so
        $25.00 of the $300.00 is asked; the page and the row read one figure
        until the day is over.
        """
        card = _bought(seed_user, seed_periods)
        _paid(seed_user, card, seed_periods[0], ("500.00", _JAN_4, _JAN_20))

        statement = _jan_5(card, _JAN_27)

        assert statement.left_by_due_date == statement.still_to_pay
        assert statement.left_by_due_date[_MINIMUM] == Decimal("25.00")


class TestARefund:
    """A refund lowers the statement from the day it was made, whatever day it posts."""

    @pytest.mark.parametrize(("made_on", "posted_on", "left"), [
        (_JAN_20, None, "0.00"),
        (_JAN_20, _JAN_27, "0.00"),
        (_JAN_20, _JAN_30, "0.00"),
        (_JAN_28, None, "100.00"),
        (_JAN_28, _JAN_30, "100.00"),
    ], ids=[
        "made-in-time-in-flight", "made-and-posted-in-time", "made-in-time-posted-late",
        "made-late-in-flight", "made-and-posted-late",
    ])
    def test_it_counts_from_the_day_it_was_made(
        self, seed_user, seed_periods, made_on, posted_on, left,
    ):
        """$800 bought, $700 paid and $100 refunded: kept when it was made by Jan 27.

        ruling#5785 counts a refund dated by the due date.  $800 - $700 = $100.00
        was left without it, and $0.00 with it.
        """
        card = a_visa(seed_user)
        _bought_and_refunded(
            seed_user, card, seed_periods[0],
            bought=("800.00", _JAN_3), refund=("100.00", made_on, posted_on),
        )
        _paid(seed_user, card, seed_periods[1], ("700.00", _JAN_20, _JAN_20))

        statement = _jan_5(card)

        assert statement.left_by_due_date[_STATEMENT] == Decimal(left)
        assert statement.minimum_met is True
        assert statement.grace_kept is (left == "0.00")
        assert statement.still_to_pay[_STATEMENT] == _ZERO


class TestNoPriceMoves:
    """A payment row is priced by the earlier day still, so a late payment is paid once."""

    def test_the_next_rows_ask_for_none_of_a_late_payment(
        self, seed_user, seed_periods,
    ):
        """Scheduled on due dates, $800 of Jan 27 moved Jan 30: neither row asks for it again.

        Jan 27's own row counts the one-off dated its day, whatever day it
        moved: $800 - $800 = $0.00.  The Feb 5 statement holds it: $0.00.
        """
        card = _bought(seed_user, seed_periods)
        template = worked_out_payment(seed_user, card, _STATEMENT, on_due_dates=True)
        _paid(seed_user, card, seed_periods[1], ("800.00", _JAN_27, _JAN_30))

        assert payment_price(template, _JAN_27, _JAN_31) == _ZERO
        assert payment_price(template, date(2026, 2, 27), _JAN_31) == _ZERO
