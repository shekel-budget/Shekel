"""
Shekel Budget App -- an unmarked card payment, asked whether it was in by a past day

Step#6524's second decision, and finding#6531.  Once a due date has passed, a payment
the app works out and nobody has marked paid counts toward the statement:

1. for nothing, where a balance was typed for that day: it says what had gone;
2. otherwise at its price, reading no balance typed after that day, while money
   recorded since still counts;
3. for no more, together and oldest first, than the first day after it with a
   balance typed shows the card went down by.

Until then it was read at today's price, which that later balance lowers: the
update that confirmed a payment erased it, and the statement read as missed.
Each day of the interest a cycle is charged reads them the same way.

**The card** opens owing $0.00 on Jan 2, closes on the 5th and falls due on the
27th, its minimum 2% of the balance with a $25.00 floor.  $800.00 is bought on
Jan 3 and $100.00 on Jan 12, both posted that day, and a payment of everything on
the card repeats each payday: Jan 16's asks 800 + 100 = $900.00, and stays
unmarked.  Each figure is worked by hand in the test that asserts it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.services.balance_at import BalanceContext, statement_closed_on
from app.services.balance_at._card_interest import card_interest
from tests.test_services.test_card_interest_for_a_cycle import _at_29
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _true_up,
)
from tests.test_services.test_card_payment_price import (
    _card,
    _one_off,
    _price,
    _row,
    _settle,
    _spent,
    _type_over,
)

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_12 = date(2026, 1, 12)
_JAN_16 = date(2026, 1, 16)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_JAN_31 = date(2026, 1, 31)
_FEB_3 = date(2026, 2, 3)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_20 = date(2026, 2, 20)
_FEB_28 = date(2026, 2, 28)
_MAR_20 = date(2026, 3, 20)
_MAR_21 = date(2026, 3, 21)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


@pytest.fixture(name="paid_each_payday")
def _paid_each_payday(seed_user, seed_periods):
    """The module's card at 29% and its payment's definition: ``(card, template)``."""
    card = _at_29(_card(seed_user))
    _spent(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    _spent(seed_user, card, seed_periods[0], "100.00", _JAN_12)
    return card, _payoff(seed_user, card)


def _statement(card, as_of, closes=_JAN_5):
    """*card*'s statement closing on *closes*, as a fresh pass held at *as_of* reads it."""
    return statement_closed_on(
        card, BalanceContext.build(card.user_id, as_of=as_of), closes,
    )


def _left(minimum, statement, card):
    """What was left at a due date's end, by amount."""
    return {
        _MINIMUM: Decimal(minimum),
        _STATEMENT: Decimal(statement),
        _CARD: Decimal(card),
    }


class TestTheFirstBalanceTypedAfterIt:
    """It says how much of the unmarked payment went."""

    def test_with_none_typed_the_payment_reads_as_made(self, paid_each_payday):
        """The control: $900.00 dated Jan 16, so nothing is left on Jan 27."""
        card, _template = paid_each_payday

        statement = _statement(card, _JAN_29)

        assert statement.left_by_due_date == _left("0.00", "0.00", "0.00")
        assert (statement.minimum_met, statement.grace_kept) == (True, True)
        assert statement.paid_with.payments == Decimal("900.00")

    @pytest.mark.parametrize("as_of", [_JAN_28, _JAN_29, _FEB_6])
    @pytest.mark.parametrize(("typed", "went", "left", "met_and_kept"), [
        ("0.00", "900.00", ("0.00", "0.00", "0.00"), (True, True)),
        ("300.00", "600.00", ("0.00", "200.00", "300.00"), (True, False)),
        ("500.00", "400.00", ("0.00", "400.00", "500.00"), (True, False)),
        ("900.00", "0.00", ("25.00", "800.00", "900.00"), (False, False)),
        ("1000.00", "0.00", ("25.00", "800.00", "900.00"), (False, False)),
    ])
    def test_it_counts_for_what_that_balance_shows_went(
        self, paid_each_payday, as_of, typed, went, left, met_and_kept,
    ):
        """Typed on Jan 28, over $900.00 of records: 900 less it went, and never below $0.00.

        $0.00 typed is all $900.00 (finding#6531's state, which read missed and Lost),
        $300.00 is $600.00, so 800 - 600 = $200.00 of the statement is left, and
        $900.00 is none of it.  $1,000.00 is none either: the $100.00 more is a
        purchase nobody recorded.
        """
        card, _template = paid_each_payday
        _true_up(card, typed, _JAN_28)

        statement = _statement(card, as_of)

        assert statement.paid_with.payments == Decimal(went)
        assert statement.left_by_due_date == _left(*left)
        assert (statement.minimum_met, statement.grace_kept) == met_and_kept

    def test_a_later_balance_says_nothing_of_it(self, paid_each_payday):
        """$0.00 typed Jan 28, $50.00 Feb 20 and $120.00 Mar 20: still paid in full.

        Those two are purchases nobody recorded.  Added up with the first, 900 - 120
        = $780.00 would have gone, and $20.00 of the $800.00 would be left.
        """
        card, _template = paid_each_payday
        _true_up(card, "0.00", _JAN_28)
        _true_up(card, "50.00", _FEB_20)
        _true_up(card, "120.00", _MAR_20)

        statement = _statement(card, _MAR_21)

        assert statement.paid_with.payments == Decimal("900.00")
        assert (statement.minimum_met, statement.grace_kept) == (True, True)

    def test_two_typed_that_day_are_one(self, paid_each_payday):
        """$900.00 typed by mistake on Jan 28 and $0.00 after it: all $900.00 went."""
        card, _template = paid_each_payday
        _true_up(card, "900.00", _JAN_28)
        _true_up(card, "0.00", _JAN_28)

        statement = _statement(card, _JAN_29)

        assert statement.paid_with.payments == Decimal("900.00")
        assert statement.grace_kept is True

    def test_two_payments_share_it_the_older_first(
        self, seed_user, seed_periods, paid_each_payday,
    ):
        """$200 bought Feb 3, nothing marked, $300.00 typed Feb 28: $800.00 went.

        By Feb 27 the rows ask $900.00 (Jan 16) and 1,100 - 900 = $200.00 (Feb 13),
        and the records hold $1,100.00, so 1,100 - 300 = $800.00 went: all of it Jan
        16's.  The Feb 5 statement held 1,100 - 800 = $300.00 and none of it was
        paid by Feb 27, its $25.00 minimum missed.  Shared the newer first, Feb 13's
        $200.00 would meet that minimum; capped one by one, they come to $1,000.00.
        The Jan 5 statement, due Jan 27, was paid by the same $800.00.
        """
        card, _template = paid_each_payday
        _spent(seed_user, card, seed_periods[2], "200.00", _FEB_3)
        _true_up(card, "300.00", _FEB_28)

        february = _statement(card, _FEB_28, closes=_FEB_5)
        january = _statement(card, _FEB_28)

        assert february.left_by_due_date == _left("25.00", "300.00", "300.00")
        assert february.paid_with.payments == _ZERO
        assert january.paid_with.payments == Decimal("800.00")
        assert january.grace_kept is True


class TestABalanceTypedForTheDayItself:
    """It says what had gone by then, so an unmarked payment had not."""

    def test_the_payment_counts_for_nothing(self, paid_each_payday):
        """$900.00 typed for Jan 27: nothing had come in, though Jan 16's row asks $900.00."""
        card, template = paid_each_payday
        _true_up(card, "900.00", _JAN_27)

        statement = _statement(card, _JAN_28)

        assert _price(template, _JAN_16, _JAN_28) == Decimal("900.00")
        assert statement.left_by_due_date == _left("25.00", "800.00", "900.00")
        assert (statement.minimum_met, statement.grace_kept) == (False, False)
        assert statement.paid_with.payments == _ZERO

    def test_a_later_drop_was_late(self, paid_each_payday):
        """$900.00 typed for Jan 27 and $0.00 on Jan 30: it went after the due date."""
        card, _template = paid_each_payday
        _true_up(card, "900.00", _JAN_27)
        _true_up(card, "0.00", _JAN_30)

        statement = _statement(card, _JAN_31)

        assert (statement.minimum_met, statement.grace_kept) == (False, False)
        assert statement.still_to_pay == _left("0.00", "0.00", "0.00")

    def test_what_it_shows_went_is_enough(self, paid_each_payday):
        """$0.00 typed for Jan 27: 800 - 900 leaves nothing, met and Kept."""
        card, _template = paid_each_payday
        _true_up(card, "0.00", _JAN_27)

        assert _statement(card, _JAN_28).left_by_due_date == _left("0.00", "0.00", "0.00")


class TestMoneyRecordedSince:
    """A payment recorded after the due date takes the unmarked one's place."""

    def test_the_unmarked_payment_drops_by_it(
        self, seed_user, seed_periods, paid_each_payday,
    ):
        """$800 paid Jan 29 and $200.00 in credit typed Jan 30: Jan 16's row was $100.00.

        It asks the $900.00 less the $800.00 recorded in its paycheck.  The records say
        $100.00 owed, so $300.00 more went than they hold, and the row counts for no
        more than it asks: 800 - 100 = $700.00 was left of the statement on Jan 27.
        """
        card, _template = paid_each_payday
        _settle(_one_off(seed_user, card, seed_periods[1], "800.00", _JAN_29), _JAN_29)
        _true_up(card, "-200.00", _JAN_30)

        statement = _statement(card, _JAN_31)

        assert statement.paid_with.payments == Decimal("100.00")
        assert statement.left_by_due_date[_STATEMENT] == Decimal("700.00")
        assert (statement.minimum_met, statement.grace_kept) == (True, False)


class TestAPaymentTypedOver:
    """The owner's own figure is taken as made, whatever is typed after (ruling#2963)."""

    @pytest.mark.parametrize("typed", ["0.00", "900.00"])
    def test_it_counts_in_full(self, paid_each_payday, typed):
        """Jan 16's row typed over at $900.00: 800 - 900, so nothing was left on Jan 27."""
        card, template = paid_each_payday
        _type_over(_row(template, _JAN_16), "900.00")
        _true_up(card, typed, _JAN_28)

        statement = _statement(card, _JAN_29)

        assert statement.paid_with.payments == Decimal("900.00")
        assert (statement.minimum_met, statement.grace_kept) == (True, True)


class TestTheInterest:
    """Each day of a cycle reads the unmarked payments the way its due date does."""

    @pytest.mark.parametrize("as_of", [_JAN_29, _FEB_6])
    def test_a_payment_the_balance_confirms_is_charged_none(self, paid_each_payday, as_of):
        """$0.00 typed Jan 28, the cycle closing Feb 5: paid in full, so $0.00 ($15.49 before)."""
        card, _template = paid_each_payday
        _true_up(card, "0.00", _JAN_28)

        assert card_interest(
            card, BalanceContext.build(card.user_id, as_of=as_of), _FEB_5,
        ) == _ZERO

    def test_one_it_shows_short_is_charged_on_the_rest(self, paid_each_payday):
        """$300.00 typed Jan 28: $200.00 was left on Jan 27, and $5.08 accrues.

        Jan 6 to 11, $200.00 for 6 days x 0.004776602 = 0.955320.  From Jan 12 to 28
        the $100.00 bought joins it: 17 days of 300.955320 x 0.013593043 = 4.090899.
        From Jan 29 Jan 16's row, still unmarked, asks the $300.00 left and reads as
        made: 8 days of the 5.046219 of interest alone x 0.006373868 = 0.032164.
        Together 5.078383.
        """
        card, _template = paid_each_payday
        _true_up(card, "300.00", _JAN_28)

        assert card_interest(
            card, BalanceContext.build(card.user_id, as_of=_FEB_6), _FEB_5,
        ) == Decimal("5.08")
