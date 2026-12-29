"""
Shekel Budget App -- what is left of a card statement once the balance is updated

Step#6524: what is left of a statement is what it held, less the money in since,
less what the balance updates since have lowered the card by, added up.  A
purchase made since it closed is a later statement's (ruling#2888), and so is a
net rise by the updates, a purchase nobody recorded.  The payment rows, the page's
chips and the interest read the one figure.

**The card** opens owing $0.00 on Jan 2, closes on the 5th and falls due on the
27th, its minimum 2% of the balance with a $25.00 floor.  $800.00 is bought on
Jan 3 and $100.00 on Jan 12, both posted that day, unless a test says so: the Jan 5
statement is $800.00, and the card owes $900.00 from Jan 12.  Each figure is worked
by hand in the test that asserts it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.services.balance_at import (
    BalanceContext,
    TrueUpDrop,
    statement_choices,
    statement_closed_on,
    statements_to_fall_due,
)
from app.services.balance_at._card_cycle_doors import card_interest
from tests._card_charges import post_charge
from tests._card_payments import (
    due_date_payment,
    one_off_payment,
    payday_payoff,
    payment_price,
    settle_payment,
)
from tests._card_terms import a_visa, at_29_percent, visa_opened_owing
from tests._typed_balances import true_up_card
from tests.test_services.test_card_payment_follows_what_is_owed import _on_the_card

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_5 = date(2026, 1, 5)
_JAN_9 = date(2026, 1, 9)
_JAN_10 = date(2026, 1, 10)
_JAN_12 = date(2026, 1, 12)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_27 = date(2026, 1, 27)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_JAN_31 = date(2026, 1, 31)
_FEB_5 = date(2026, 2, 5)
_FEB_6 = date(2026, 2, 6)
_FEB_27 = date(2026, 2, 27)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


def _bought(seed_user, seed_periods, since="100.00"):
    """The card at 29%, $800.00 bought Jan 3 and *since* on Jan 12, both posted."""
    card = at_29_percent(a_visa(seed_user))
    post_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    if since is not None:
        post_charge(seed_user, card, seed_periods[0], since, _JAN_12)
    return card


def _pass(card, as_of):
    """A fresh read pass held at *as_of*."""
    return BalanceContext.build(card.user_id, as_of=as_of)


def _jan_5(card, as_of):
    """*card*'s Jan 5 statement, as a fresh pass held at *as_of* reads it."""
    return statement_closed_on(card, _pass(card, as_of), _JAN_5)


class TestAPurchaseSinceTheClose:
    """No part of the statement, whatever balance is typed after it."""

    @pytest.mark.parametrize("as_of", [_JAN_21, _JAN_31], ids=["before-due", "after-due"])
    def test_a_statement_paid_on_the_website_reads_paid(
        self, seed_user, seed_periods, as_of,
    ):
        """$800 paid there and not recorded, $100.00 typed Jan 20: nothing left, met, Kept.

        The update moved the card by 100 - 900 = -$800.00, so 800 - 800 = $0.00 of
        the statement is left, and the minimum is capped there.  Everything on the
        card is still the $100.00 it owes.  The page still names the drop.
        """
        card = _bought(seed_user, seed_periods)
        true_up_card(card, "100.00", _JAN_20)

        statement = _jan_5(card, as_of)

        assert statement.left_by_due_date == {
            _MINIMUM: _ZERO, _STATEMENT: _ZERO, _CARD: Decimal("100.00"),
        }
        assert (statement.minimum_met, statement.grace_kept) == (True, True)
        assert statement.shortfall is None
        assert statement.lowered_by_true_ups == TrueUpDrop(
            on=_JAN_20, by=Decimal("800.00"),
        )

    @pytest.mark.parametrize("as_of", [_JAN_21, _FEB_6])
    def test_it_is_charged_no_interest(self, seed_user, seed_periods, as_of):
        """The same card, the cycle closing Feb 5: paid in full, so $0.00."""
        card = _bought(seed_user, seed_periods)
        true_up_card(card, "100.00", _JAN_20)

        assert card_interest(card, _pass(card, as_of), _FEB_5) == _ZERO

    def test_a_scheduled_payment_asks_what_is_left_of_it(self, seed_user, seed_periods):
        """$600.00 typed Jan 20: Jan 27 asks 800 - 300 = $500.00, and Feb 27 the $100.00.

        The update moved the card by 600 - 900 = -$300.00.  The Feb 5 statement
        holds the $600.00 owed less Jan 27's $500.00.
        """
        card = _bought(seed_user, seed_periods)
        template = due_date_payment(seed_user, card)
        true_up_card(card, "600.00", _JAN_20)

        assert payment_price(template, _JAN_27, _JAN_21) == Decimal("500.00")
        assert payment_price(template, _FEB_27, _JAN_21) == Decimal("100.00")

    @pytest.mark.parametrize(("typed", "asked"), [
        ("400.00", "25.00"),
        ("110.00", "10.00"),
    ])
    def test_the_minimum_is_capped_at_what_is_left_of_it(
        self, seed_user, seed_periods, typed, asked,
    ):
        """$400.00 typed leaves 800 - 500 = $300.00, so $25.00 stands (ruling#4159).

        $110.00 typed leaves 800 - 790 = $10.00 of the statement, less than the
        minimum, though the card owes $110.00.
        """
        card = _bought(seed_user, seed_periods)
        template = due_date_payment(seed_user, card, _MINIMUM)
        true_up_card(card, typed, _JAN_20)

        assert payment_price(template, _JAN_27, _JAN_21) == Decimal(asked)

    def test_a_payoff_row_still_pays_everything_owed(self, seed_user, seed_periods):
        """$600.00 typed Jan 20: Jan 16's overdue row pays the $600.00, purchase and all.

        ruling#2888: that row covers what the card owes now.
        """
        card = _bought(seed_user, seed_periods)
        template = payday_payoff(seed_user, card)
        true_up_card(card, "600.00", _JAN_20)

        assert payment_price(template, _JAN_16, _JAN_21) == Decimal("600.00")
        assert payment_price(template, _JAN_30, _JAN_21) == _ZERO

    def test_nor_is_one_nobody_has_seen_post(self, seed_user, seed_periods):
        """$100 put on the card Jan 12 and not ticked, $800 paid there, $0.00 typed: $0.00 left.

        The site leaves a pending purchase out (ruling#5060), so the books held
        $800.00 against the $0.00 typed: 800 - 800 = $0.00.  The $100.00 on top is
        the next statement's.
        """
        card = _bought(seed_user, seed_periods, since=None)
        _on_the_card(seed_user, card, seed_periods[0], "100.00", _JAN_12)
        template = due_date_payment(seed_user, card)
        true_up_card(card, "0.00", _JAN_20)

        assert payment_price(template, _JAN_27, _JAN_21) == _ZERO
        assert payment_price(template, _FEB_27, _JAN_21) == Decimal("100.00")

    def test_what_is_offered_toward_it_is_what_is_left(self, seed_user, seed_periods):
        """$600.00 typed Jan 20, nothing planned: $25.00, $500.00 or the $600.00 owed."""
        card = _bought(seed_user, seed_periods)
        true_up_card(card, "600.00", _JAN_20)
        ctx = _pass(card, _JAN_21)
        statement = statements_to_fall_due(card, ctx)[0]

        assert statement_choices(card, ctx, statement).figures == {
            _MINIMUM: Decimal("25.00"),
            _STATEMENT: Decimal("500.00"),
            _CARD: Decimal("600.00"),
        }


class TestTheBooksOpenAfterTheClose:
    """What the card opened owing is what the statement held."""

    def test_a_purchase_since_is_still_no_part_of_it(self, seed_user, seed_periods):
        """Opened Jan 10 owing $500, $100 bought Jan 12, $400.00 typed Jan 20: $300.00 left.

        The Jan 5 statement held the $500.00, and the update moved the card by
        400 - 600 = -$200.00.
        """
        card = visa_opened_owing(seed_user, "500.00", _JAN_10)
        post_charge(seed_user, card, seed_periods[0], "100.00", _JAN_12)
        true_up_card(card, "400.00", _JAN_20)

        statement = _jan_5(card, _JAN_21)

        assert statement.balance == Decimal("500.00")
        assert statement.still_to_pay == {
            _MINIMUM: Decimal("25.00"),
            _STATEMENT: Decimal("300.00"),
            _CARD: Decimal("400.00"),
        }


class TestAnUpdateThatRaisesTheCard:
    """A purchase nobody recorded: a later statement's, whatever has come in since."""

    def test_nothing_paid_it_leaves_the_statement_as_it_was(self, seed_user, seed_periods):
        """$1,100.00 typed Jan 20, $200 more than recorded: Jan 27 asks $800.00, Feb 27 $300.00."""
        card = _bought(seed_user, seed_periods)
        template = due_date_payment(seed_user, card)
        true_up_card(card, "1100.00", _JAN_20)

        assert payment_price(template, _JAN_27, _JAN_21) == Decimal("800.00")
        assert payment_price(template, _FEB_27, _JAN_21) == Decimal("300.00")

    def test_it_takes_back_no_payment_made_since(self, seed_user, seed_periods):
        """$300 paid Jan 29, $800.00 typed Jan 30: Jan 27's row asks 800 - 300 = $500.00.

        The records say $500.00, so $300.00 more is new, and Feb 27's row asks it,
        800 - 500, with the $17.71 charged Feb 5 (step#1247).  Counted toward the
        statement it would take the payment back, and Jan 27 would ask $800.00.

        The balance shows Jan 27's row had not gone, so the statement was missed:
        23 days of $800.00, x 0.018434574 = 14.747659; 1 of $500.00, 514.747659 x
        0.000794521 = 0.408978; 2 of $800.00, 815.156637 x 0.001589672 = 1.295832; and,
        Jan 27's row gone from Feb 1, 5 of $300.00, 316.452469 x 0.003978920 =
        1.259139.  Together 17.711608.
        """
        card = _bought(seed_user, seed_periods, since=None)
        template = due_date_payment(seed_user, card)
        settle_payment(
            one_off_payment(seed_user, card, seed_periods[1], "300.00", _JAN_29), _JAN_29,
        )
        true_up_card(card, "800.00", _JAN_30)

        assert payment_price(template, _JAN_27, _JAN_31) == Decimal("500.00")
        assert payment_price(template, _FEB_27, _JAN_31) == Decimal("317.71")

    def test_a_statement_paid_late_has_nothing_left(self, seed_user, seed_periods):
        """$800 paid Jan 29, $150.00 typed Jan 30: missed on Jan 27, and $0.00 left now.

        By the end of Jan 27 nothing had come in: $25.00 and $800.00 were left.
        Since, 800 - 800 = $0.00 of it, and the $150.00 owed is the $100 of Jan 12
        and $50 nobody recorded.
        """
        card = _bought(seed_user, seed_periods)
        settle_payment(
            one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_29), _JAN_29,
        )
        true_up_card(card, "150.00", _JAN_30)

        statement = _jan_5(card, _JAN_31)

        assert statement.left_by_due_date[_MINIMUM] == Decimal("25.00")
        assert statement.left_by_due_date[_STATEMENT] == Decimal("800.00")
        assert statement.still_to_pay == {
            _MINIMUM: _ZERO, _STATEMENT: _ZERO, _CARD: Decimal("150.00"),
        }


class TestUpdatesAddedUp:
    """ruling#4178: a rise after a drop takes back as much of it."""

    @pytest.mark.parametrize(("then", "left"), [("800.00", "800.00"), ("400.00", "400.00")])
    def test_its_first_and_third_examples(self, seed_user, seed_periods, then, left):
        """$800 owed, $300.00 typed Jan 10, then a second balance on Jan 20.

        $800.00 puts the first right, a typo: 800 + (-500 + 500), all of it left.
        $400.00 is a $500 payment and a $100 purchase, neither recorded: 800 +
        (-500 + 100) = $400.00, too much by the purchase until the payment is
        recorded, since nothing tells it from a typo put half right.
        """
        card = _bought(seed_user, seed_periods, since=None)
        template = due_date_payment(seed_user, card)
        true_up_card(card, "300.00", _JAN_10)
        true_up_card(card, then, _JAN_20)

        assert payment_price(template, _JAN_27, _JAN_21) == Decimal(left)

    def test_the_payment_recorded_the_purchase_is_the_next_statements(
        self, seed_user, seed_periods,
    ):
        """The third example with the $500 recorded Jan 9: 800 - 500 = $300.00, and $100.00 in Feb.

        The records owe $300.00 on Jan 10, so that update moves nothing, and Jan 20's
        is a net rise of $100.00.
        """
        card = _bought(seed_user, seed_periods, since=None)
        template = due_date_payment(seed_user, card)
        settle_payment(one_off_payment(seed_user, card, seed_periods[0], "500.00", _JAN_9), _JAN_9)
        true_up_card(card, "300.00", _JAN_10)
        true_up_card(card, "400.00", _JAN_20)

        assert payment_price(template, _JAN_27, _JAN_21) == Decimal("300.00")
        assert payment_price(template, _FEB_27, _JAN_21) == Decimal("100.00")


class TestTheInterestReadsTheSameFigure:
    """What the Grace chip says is left is what accrues."""

    def test_paid_in_part_on_the_website(self, seed_user, seed_periods):
        """$400.00 typed Jan 20: $300.00 left, Lost, and $300.00 accrues, with the $100.

        800 + (400 - 900) = $300.00, from Jan 6 since the drop was in time, and the
        $100.00 bought Jan 12 from that day: 6 days of $300.00, x 0.004776602 =
        1.432981; then 25 of 401.432981 x 0.020053551 = 8.050157.  Together 9.483138.
        """
        card = _bought(seed_user, seed_periods)
        true_up_card(card, "400.00", _JAN_20)

        statement = _jan_5(card, _FEB_6)

        assert statement.left_by_due_date[_STATEMENT] == Decimal("300.00")
        assert (statement.minimum_met, statement.grace_kept) == (False, False)
        assert card_interest(card, _pass(card, _FEB_6), _FEB_5) == Decimal("9.48")
