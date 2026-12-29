"""
Shekel Budget App -- an unmarked card payment, asked whether it was in by a past day

Step#6524's decision on it, as recorded again after its review, and finding#6531.
Once a due date has passed, a payment the app works out and nobody has marked paid
counts toward the statement:

1. for nothing, where a balance was typed for that day: it says what had gone;
2. with one typed later, for what it asked by that day, reading no balance and no
   money after it, and for no more, together and oldest first, than the first
   day after it with a balance typed shows the card went down by;
3. with none typed since, for what it asks today: from its own date, or from the
   day after today where a balance typed on or after that date shows it had not
   gone (finding#6661).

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
from app.services.balance_at import (
    BalanceContext,
    NextCardPayment,
    cash_balance_at,
    statement_closed_on,
)
from app.services.balance_at._card_cycle_doors import card_interest
from tests._card_charges import post_charge
from tests._card_payments import (
    cancel_payment,
    due_date_payment,
    one_off_payment,
    payday_payoff,
    payment_due,
    payment_price,
    settle_payment,
    type_over_payment,
)
from tests._card_terms import a_visa, at_29_percent
from tests._typed_balances import true_up_card
from tests.test_services.test_card_payment_dates import _bought_and_refunded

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
_FEB_1 = date(2026, 2, 1)
_FEB_2 = date(2026, 2, 2)
_FEB_3 = date(2026, 2, 3)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_10 = date(2026, 2, 10)
_FEB_20 = date(2026, 2, 20)
_FEB_28 = date(2026, 2, 28)
_MAR_5 = date(2026, 3, 5)
_MAR_20 = date(2026, 3, 20)
_MAR_21 = date(2026, 3, 21)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


@pytest.fixture(name="paid_each_payday")
def _paid_each_payday(seed_user, seed_periods):
    """The module's card at 29% and its payment's definition: ``(card, template)``."""
    card = at_29_percent(a_visa(seed_user))
    post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    post_charge(seed_user, card, seed_periods[0], "100.00", _JAN_12)
    return card, payday_payoff(seed_user, card)


def _statement(card, as_of, closes=_JAN_5):
    """*card*'s statement closing on *closes*, as a fresh pass held at *as_of* reads it."""
    return statement_closed_on(
        card, BalanceContext.build(card.user_id, as_of=as_of), closes,
    )


def _interest(card, as_of):
    """What the cycle closing Feb 5 charges, as a fresh pass held at *as_of* reads it."""
    return card_interest(
        card, BalanceContext.build(card.user_id, as_of=as_of), _FEB_5,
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
        true_up_card(card, typed, _JAN_28)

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
        true_up_card(card, "0.00", _JAN_28)
        true_up_card(card, "50.00", _FEB_20)
        true_up_card(card, "120.00", _MAR_20)

        statement = _statement(card, _MAR_21)

        assert statement.paid_with.payments == Decimal("900.00")
        assert (statement.minimum_met, statement.grace_kept) == (True, True)

    def test_two_typed_that_day_are_one(self, paid_each_payday):
        """$900.00 typed by mistake on Jan 28 and $0.00 after it: all $900.00 went."""
        card, _template = paid_each_payday
        true_up_card(card, "900.00", _JAN_28)
        true_up_card(card, "0.00", _JAN_28)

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
        post_charge(seed_user, card, seed_periods[2], "200.00", _FEB_3)
        true_up_card(card, "300.00", _FEB_28)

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
        true_up_card(card, "900.00", _JAN_27)

        statement = _statement(card, _JAN_28)

        assert payment_price(template, _JAN_16, _JAN_28) == Decimal("900.00")
        assert statement.left_by_due_date == _left("25.00", "800.00", "900.00")
        assert (statement.minimum_met, statement.grace_kept) == (False, False)
        assert statement.paid_with.payments == _ZERO

    def test_a_later_drop_was_late(self, paid_each_payday):
        """$900.00 typed for Jan 27 and $0.00 on Jan 30: it went after the due date."""
        card, _template = paid_each_payday
        true_up_card(card, "900.00", _JAN_27)
        true_up_card(card, "0.00", _JAN_30)

        statement = _statement(card, _JAN_31)

        assert (statement.minimum_met, statement.grace_kept) == (False, False)
        assert statement.still_to_pay == _left("0.00", "0.00", "0.00")

    def test_what_it_shows_went_is_enough(self, paid_each_payday):
        """$0.00 typed for Jan 27: 800 - 900 leaves nothing, met and Kept."""
        card, _template = paid_each_payday
        true_up_card(card, "0.00", _JAN_27)

        assert _statement(card, _JAN_28).left_by_due_date == _left("0.00", "0.00", "0.00")


class TestMoneyRecordedSince:
    """The books a later balance is measured against hold it, so the payment does not drop by it
    too.
    """

    def test_a_payment_for_newer_purchases_is_not_taken_off_it(
        self, seed_user, seed_periods,
    ):
        """$900 bought Jan 28 and paid by Jan 30's row, $0.00 typed Jan 31: Jan 16's $800 went.

        $800.00 bought Jan 3 is the whole Jan 5 statement.  The records owe 800 + 900 -
        900 = $800.00 on Jan 31, so all $800.00 of Jan 16's row went.  Taken off it,
        Jan 30's $900.00 left it $0.00, and the statement read missed and Lost.
        """
        card = at_29_percent(a_visa(seed_user))
        post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        template = payday_payoff(seed_user, card)
        post_charge(seed_user, card, seed_periods[1], "900.00", _JAN_28)
        settle_payment(payment_due(template, _JAN_30), _JAN_30)
        true_up_card(card, "0.00", _JAN_31)

        statement = _statement(card, _FEB_1)

        assert statement.paid_with.payments == Decimal("800.00")
        assert (statement.minimum_met, statement.grace_kept) == (True, True)
        assert _interest(card, _FEB_6) == _ZERO

    def test_nor_is_one_in_its_own_paycheck(
        self, seed_user, seed_periods, paid_each_payday,
    ):
        """$400 bought Jan 28 and paid Jan 29, $0.00 typed Jan 31: Jan 16's $900.00 went.

        Jan 29 is in Jan 16's paycheck, so today that row asks $400.00 less.  The
        records owe 900 + 400 - 400 = $900.00 on Jan 31, and by Jan 27 it asked it all.
        """
        card, _template = paid_each_payday
        post_charge(seed_user, card, seed_periods[1], "400.00", _JAN_28)
        settle_payment(
            one_off_payment(seed_user, card, seed_periods[1], "400.00", _JAN_29), _JAN_29,
        )
        true_up_card(card, "0.00", _JAN_31)

        statement = _statement(card, _FEB_1)

        assert statement.paid_with.payments == Decimal("900.00")
        assert statement.grace_kept is True

    def test_nor_is_a_refund(self, seed_user, seed_periods):
        """$25 refunded Feb 1, the card in credit by it on Feb 2: Jan 16's $800.00 went.

        The records owe 800 - 25 = $775.00, so 775 + 25 = $800.00 went besides.
        """
        card = at_29_percent(a_visa(seed_user))
        _bought_and_refunded(
            seed_user, card, seed_periods[0],
            bought=("800.00", _JAN_3), refund=("25.00", _FEB_1, _FEB_1),
        )
        payday_payoff(seed_user, card)
        true_up_card(card, "-25.00", _FEB_2)

        statement = _statement(card, _FEB_3)

        assert statement.paid_with.payments == Decimal("800.00")
        assert statement.grace_kept is True

    @pytest.mark.parametrize("typed", [None, "100.00", "900.00"])
    def test_a_late_payment_in_its_place_leaves_it_nothing_on_time(
        self, seed_user, seed_periods, paid_each_payday, typed,
    ):
        """Jan 16's never sent, $900 paid Jan 29 and recorded: nothing was in by Jan 27.

        With no balance typed, Jan 16's row asks 900 - 900 = $0.00 now.  Typed Feb 1,
        the records owe $0.00, so no balance shows anything else went.
        """
        card, _template = paid_each_payday
        settle_payment(
            one_off_payment(seed_user, card, seed_periods[1], "900.00", _JAN_29), _JAN_29,
        )
        if typed is not None:
            true_up_card(card, typed, _FEB_1)

        statement = _statement(card, _FEB_2)

        assert statement.left_by_due_date == _left("25.00", "800.00", "900.00")
        assert (statement.minimum_met, statement.grace_kept) == (False, False)

    def test_what_went_besides_a_late_payment_is_the_unmarked_ones(
        self, seed_user, seed_periods, paid_each_payday,
    ):
        """$800 paid Jan 29 and $200.00 in credit typed Jan 30: $300.00 of Jan 16's went.

        The records owe 900 - 800 = $100.00, so 100 + 200 = $300.00 went besides, and
        800 - 300 = $500.00 was left of the statement on Jan 27.
        """
        card, _template = paid_each_payday
        settle_payment(
            one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_29), _JAN_29,
        )
        true_up_card(card, "-200.00", _JAN_30)

        statement = _statement(card, _JAN_31)

        assert statement.paid_with.payments == Decimal("300.00")
        assert statement.left_by_due_date[_STATEMENT] == Decimal("500.00")
        assert (statement.minimum_met, statement.grace_kept) == (True, False)

    def test_it_counts_for_no_more_than_it_asked(self, paid_each_payday):
        """$100.00 in credit typed Jan 28: $1,000.00 went, and Jan 16's row asked $900.00."""
        card, _template = paid_each_payday
        true_up_card(card, "-100.00", _JAN_28)

        assert _statement(card, _JAN_29).paid_with.payments == Decimal("900.00")


class TestAScheduledPayment:
    """A payment of the statement on its due date is read as a payday's is."""

    @pytest.mark.parametrize(("typed", "went", "kept"), [
        ("100.00", "800.00", True), ("900.00", "0.00", False),
    ])
    def test_the_first_balance_after_it_says_what_went(
        self, seed_user, seed_periods, typed, went, kept,
    ):
        """Jan 27's $800.00 unmarked, over $900.00 of records: $100.00 typed Jan 28 is all of
        it.
        """
        card = at_29_percent(a_visa(seed_user))
        post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        post_charge(seed_user, card, seed_periods[0], "100.00", _JAN_12)
        due_date_payment(seed_user, card)
        true_up_card(card, typed, _JAN_28)

        statement = _statement(card, _JAN_29)

        assert statement.paid_with.payments == Decimal(went)
        assert (statement.minimum_met, statement.grace_kept) == (kept, kept)


class TestThePaymentThatComesNext:
    """One dated after the due date is named at what it asks today."""

    def test_it_is_still_named_once_a_balance_is_typed(self, paid_each_payday):
        """Jan 16's row cancelled, $900.00 typed Jan 28: Jan 30's $900.00 comes next."""
        card, template = paid_each_payday
        cancel_payment(payment_due(template, _JAN_16))
        true_up_card(card, "900.00", _JAN_28)

        assert _statement(card, _JAN_29).paid_with.next_payment == NextCardPayment(
            dated_on=_JAN_30, amount=Decimal("900.00"),
        )


class TestAPaymentTypedOver:
    """The owner's own figure counts in full, whatever is typed after it (ruling#6516)."""

    @pytest.mark.parametrize("typed", ["0.00", "900.00"])
    def test_it_counts_in_full(self, paid_each_payday, typed):
        """Jan 16's row typed over at $900.00: 800 - 900, so nothing was left on Jan 27."""
        card, template = paid_each_payday
        type_over_payment(payment_due(template, _JAN_16), "900.00")
        true_up_card(card, typed, _JAN_28)

        statement = _statement(card, _JAN_29)

        assert statement.paid_with.payments == Decimal("900.00")
        assert (statement.minimum_met, statement.grace_kept) == (True, True)


class TestTheInterest:
    """Each day of a cycle reads the unmarked payments the way its due date does."""

    @pytest.mark.parametrize("as_of", [_JAN_29, _FEB_6])
    def test_a_payment_the_balance_confirms_is_charged_none(self, paid_each_payday, as_of):
        """$0.00 typed Jan 28, the cycle closing Feb 5: paid in full, so $0.00 ($15.49 before)."""
        card, _template = paid_each_payday
        true_up_card(card, "0.00", _JAN_28)

        assert _interest(card, as_of) == _ZERO

    def test_one_it_shows_short_is_charged_on_the_rest(self, paid_each_payday):
        """$300.00 typed Jan 28: $200.00 was left on Jan 27, and $6.99 accrues.

        Jan 6 to 11, $200.00 for 6 days x 0.004776602 = 0.955320.  From Jan 12 to 28
        the $100.00 bought joins it: 17 days of 300.955320 x 0.013593043 = 4.090899.
        Jan 16's row, still unmarked, asks the $300.00 left, which that balance
        shows had not gone, so it is owed to the close: 8 days of 305.046219 x
        0.006373868 = 1.944324.  Together 6.990543.
        """
        card, _template = paid_each_payday
        true_up_card(card, "300.00", _JAN_28)

        assert _interest(card, _FEB_6) == Decimal("6.99")


class TestAPaymentABalanceShowsHadNotGone:
    """finding#6661: with none typed since, it is unpaid until the plan lands it, tomorrow.

    $800.00 bought Jan 3 at 29%, a payment of the statement on each due date, Jan
    27's never sent and unmarked, and $800.00 typed Feb 10.

    Feb 5's statement holds the $19.94 charged that day (step#1247), $819.94, and the
    balance typed shows $19.94 of it gone: all of Jan 27's row that can have been sent,
    so it counts from the first day and $800.00 accrues throughout.
    """

    @pytest.fixture(name="never_sent")
    def _never_sent(self, seed_user, seed_periods):
        """The card, its $800.00 typed on Feb 10 as still owed."""
        card = at_29_percent(a_visa(seed_user))
        post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        due_date_payment(seed_user, card)
        true_up_card(card, "800.00", _FEB_10)
        return card

    @pytest.mark.parametrize(("as_of", "charge"), [
        # Feb 6 to 20, 15 days: 800 x 0.011984319 = 9.587455, then 13 days on that
        # interest alone: x 0.010378149 = 0.099500.  Together 9.686955.
        (_FEB_20, "9.69"),
        # Feb 6 to 28, 23 days: 800 x 0.018434574 = 14.747659, then 5 days on it:
        # x 0.003978920 = 0.058680.  Together 14.806339.
        (_FEB_28, "14.81"),
        # All 28 days: 800 x 0.022486844 = 17.989475.
        (_MAR_20, "17.99"),
    ])
    def test_it_goes_on_accruing_until_today(self, never_sent, as_of, charge):
        """Mar 5's charge counts $800.00 to the end of the day it is read on: $3.24 before."""
        ctx = BalanceContext.build(never_sent.user_id, as_of=as_of)

        assert card_interest(never_sent, ctx, _MAR_5) == Decimal(charge)

    def test_the_cards_balance_owes_it_as_long(self, never_sent):
        """Read Feb 20, the balance owes $800.00 through Feb 20, as the interest does."""
        ctx = BalanceContext.build(never_sent.user_id, as_of=_FEB_20)

        assert cash_balance_at(never_sent, ctx, _FEB_20) == Decimal("-800.00")
        assert cash_balance_at(never_sent, ctx, date(2026, 2, 21)) == _ZERO

    def test_a_due_date_passed_since_was_missed(self, never_sent):
        """Feb 5's statement, due Feb 27 and read Mar 20: $800.00 left, as the card owes."""
        statement = _statement(never_sent, _MAR_20, closes=_FEB_5)

        assert statement.left_by_due_date == _left("25.00", "800.00", "800.00")
        assert (statement.minimum_met, statement.grace_kept) == (False, False)

    def test_a_balance_typed_since_that_shows_it_went_is_believed(self, never_sent):
        """$0.00 typed Feb 28: it went by then, so Feb 5's statement was paid by Feb 27."""
        true_up_card(never_sent, "0.00", _FEB_28)

        statement = _statement(never_sent, _MAR_20, closes=_FEB_5)

        assert (statement.minimum_met, statement.grace_kept) == (True, True)

    def test_a_balance_typed_before_its_date_says_nothing_of_it(
        self, seed_user, seed_periods,
    ):
        """$800.00 typed Jan 20, Jan 27's row unmarked, read Feb 2: made on time, $0.00."""
        card = at_29_percent(a_visa(seed_user))
        post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        due_date_payment(seed_user, card)
        true_up_card(card, "800.00", date(2026, 1, 20))

        assert _interest(card, _FEB_2) == _ZERO
