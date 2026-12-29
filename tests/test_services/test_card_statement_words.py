"""
Shekel Budget App -- what a card's statement says of itself beside its warning

Plan step **credit_card:CC-6**, its task#4189: the figures the card's page
words a statement paid short with, each the seam's.  The payments by its due
date apart from a refund (L4); the first payment after its due date, which pays
it late (L3, task#4119's spec: "the payment that pays it falls after the due
date"); what meets its minimum where a true-up or a refund left the card owing
less of it than is left of the minimum (M1); and how much a choice's figure is above what
is left, the card's own payment then paying less (task#4185's review, L2).
Each figure is computed by hand in the test that asserts it.

**The calendar** is ``seed_periods``': paychecks from Fri Jan 2 2026, so Jan
16's covers Jan 16-29 and Jan 30's Jan 30-Feb 12.  **The card** closes on the
5th and falls due on the 27th, its minimum 2% with a $25.00 floor.  **$800 goes
on it Jan 3**, so the Jan 5 statement holds $800.00 and its minimum is
``max(25.00, 0.02 x 800.00 = 16.00) = 25.00``, due Jan 27.  **Each pass is held
at Jan 8** unless a test says otherwise.
"""

from datetime import date
from decimal import Decimal

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services.balance_at import (
    BalanceContext,
    NextCardPayment,
    StatementShortfall,
    statement_choices,
    statements_to_fall_due,
)
from tests._card_charges import plan_charge
from tests._card_payments import (
    cancel_payment,
    due_date_payment,
    one_off_payment,
    payday_payoff,
    payment_due,
    payment_price,
    type_over_payment,
)
from tests._card_terms import a_visa
from tests._empty import EMPTY_DICT
from tests._test_helpers import add_txn
from tests._typed_balances import true_up_card
from tests.test_services.test_card_statements_to_fall_due import (
    _paid_off_by_payoff_rows,
)

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_8 = date(2026, 1, 8)
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_30 = date(2026, 1, 30)
_FEB_27 = date(2026, 2, 27)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


def _unpaid(seed_user, seed_periods):
    """Payoff rows each payday, $800 bought Jan 3, Jan 16's row cancelled: card, payment.

    Nothing pays the Jan 5 statement by Jan 27, as ruling#4116's example has it.
    """
    card, template = _paid_off_by_payoff_rows(seed_user, seed_periods)
    cancel_payment(payment_due(template, _JAN_16))
    return card, template


def _jan_27(card, as_of=_JAN_8):
    """A fresh pass held at *as_of*, and the Jan 5 statement, due Jan 27, it lists."""
    ctx = BalanceContext.build(card.user_id, as_of=as_of)
    statement = statements_to_fall_due(card, ctx)[0]
    assert statement.due_on == _JAN_27
    return ctx, statement


class TestTheMoneyInByTheDueDate:
    """L4: the payments by the due date, apart from the money in that is no payment."""

    def test_a_refund_is_no_payment(self, seed_user, seed_periods):
        """A $10 refund on the card Jan 10: $0.00 of payments, $10.00 of credits.

        The refund lowers what is owed, ``800.00 - 10.00 = 790.00`` of the
        statement left, but is no payment, so the whole ``25.00`` minimum is
        still to pay (ruling#4258).
        """
        card, _template = _unpaid(seed_user, seed_periods)
        add_txn(
            db.session, seed_user, seed_periods[0], "Visa refund",
            Decimal("10.00"), is_income=True, due_date=_JAN_10, account=card,
        )
        db.session.commit()

        _ctx, statement = _jan_27(card)

        assert statement.paid_with.payments == _ZERO
        assert statement.paid_with.credits == Decimal("10.00")
        assert statement.still_to_pay[_MINIMUM] == Decimal("25.00")
        assert statement.still_to_pay[_STATEMENT] == Decimal("790.00")

    def test_a_payment_is_no_credit(self, seed_user, seed_periods):
        """$10 typed over Jan 16's payoff row: $10.00 of payments, $0.00 of credits.

        ``25.00 - 10.00 = 15.00`` of the minimum is still to pay.
        """
        card = a_visa(seed_user)
        template = payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        type_over_payment(payment_due(template, _JAN_16), "10.00")

        _ctx, statement = _jan_27(card)

        assert statement.paid_with.payments == Decimal("10.00")
        assert statement.paid_with.credits == _ZERO
        assert statement.still_to_pay[_MINIMUM] == Decimal("15.00")


class TestARefundIsNoPaymentTowardTheMinimum:
    """ruling#4258: a refund lowers what is owed but is no payment.

    A scheduled minimum on each due date, $800 bought Jan 3, so the Jan 27
    row is the Jan 5 statement's minimum, ``25.00``, less the payments dated
    Jan 5-27, no higher than what is left of the statement.
    """

    @staticmethod
    def _refunded(seed_user, seed_periods, amount, on):
        """The scheduled minimum and $800, and *amount* refunded on the card *on*."""
        card = a_visa(seed_user)
        template = due_date_payment(seed_user, card, _MINIMUM)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        add_txn(
            db.session, seed_user, seed_periods[0], "Visa refund",
            Decimal(amount), is_income=True, due_date=on, account=card,
        )
        db.session.commit()
        return card, template

    def test_the_rulings_example_keeps_the_25(self, seed_user, seed_periods):
        """A $50 refund Jan 10: the scheduled minimum stays $25.00, not $0.00.

        ``min(25.00 - 0.00, 800.00 - 50.00) = 25.00``: the refund is in the
        ceiling, what is left of the statement, but not in X.
        """
        _, template = self._refunded(seed_user, seed_periods, "50.00", _JAN_10)

        assert payment_price(template, _JAN_27, as_of=_JAN_8) == Decimal("25.00")

    def test_a_refund_clearing_the_card_leaves_nothing(self, seed_user, seed_periods):
        """An $800 refund Jan 10: nothing is owed, so the minimum asks $0.00.

        ``min(25.00 - 0.00, 800.00 - 800.00) = 0.00``.
        """
        _, template = self._refunded(seed_user, seed_periods, "800.00", _JAN_10)

        assert payment_price(template, _JAN_27, as_of=_JAN_8) == _ZERO

    def test_a_refund_on_the_closing_day_lowers_the_minimum(
        self, seed_user, seed_periods,
    ):
        """A $790 refund Jan 5: the Jan 5 statement is $10.00, its minimum $10.00.

        Dated by the close, it is inside the statement: ``800.00 - 790.00 =
        10.00``, and the minimum is clamped to it, ``min(25.00, 10.00)``.
        """
        card, template = self._refunded(
            seed_user, seed_periods, "790.00", date(2026, 1, 5),
        )

        _ctx, statement = _jan_27(card)

        assert statement.balance == Decimal("10.00")
        assert statement.minimum == Decimal("10.00")
        assert payment_price(template, _JAN_27, as_of=_JAN_8) == Decimal("10.00")


class TestTheNextPaymentAfterTheDueDate:
    """L3: the first payment into the card dated after the due date, which is late."""

    def test_the_payoff_row_after_it(self, seed_user, seed_periods):
        """ruling#4116's example: Jan 30's payoff row, the $800.00 owed at the end of Jan 29."""
        card, _template = _unpaid(seed_user, seed_periods)

        _ctx, statement = _jan_27(card)

        assert statement.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert statement.paid_with.next_payment == NextCardPayment(
            dated_on=_JAN_30, amount=Decimal("800.00"),
        )

    def test_a_one_off_after_it_and_not_the_row_it_empties(
        self, seed_user, seed_periods,
    ):
        """$800 sent dated Jan 28: that is next, and Jan 30's $0.00 row is no payment.

        Jan 30's row is the card at the end of Jan 29, ``800.00 - 800.00 =
        0.00``, so asking the card payment's own next row would name it.
        """
        card, template = _unpaid(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_28)

        _ctx, statement = _jan_27(card)

        assert statement.paid_with.next_payment == NextCardPayment(
            dated_on=_JAN_28, amount=Decimal("800.00"),
        )
        assert payment_price(template, _JAN_30, as_of=_JAN_8) == _ZERO

    def test_a_0_row_before_it_is_no_payment(self, seed_user, seed_periods):
        """$800 sent dated Feb 2: Jan 30's row reads $0.00, so Feb 2's $800.00 is next.

        Feb 2 is in Jan 30's paycheck, so Jan 30's row counts it: ``800.00 -
        800.00 = 0.00``, which pays nothing (ruling#3854).
        """
        card, template = _unpaid(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[2], "800.00", date(2026, 2, 2))

        _ctx, statement = _jan_27(card)

        assert payment_price(template, _JAN_30, as_of=_JAN_8) == _ZERO
        assert statement.paid_with.next_payment == NextCardPayment(
            dated_on=date(2026, 2, 2), amount=Decimal("800.00"),
        )

    def test_a_payment_on_the_due_date_is_not_after_it(self, seed_user, seed_periods):
        """$10 sent dated Jan 27 pays by the due date; Jan 30's $790.00 is next.

        ``25.00 - 10.00 = 15.00`` of the minimum is left, and Jan 30's row is
        the card at the end of Jan 29, ``800.00 - 10.00 = 790.00``.
        """
        card, _template = _unpaid(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[1], "10.00", _JAN_27)

        _ctx, statement = _jan_27(card)

        assert statement.paid_with.payments == Decimal("10.00")
        assert statement.paid_with.next_payment == NextCardPayment(
            dated_on=_JAN_30, amount=Decimal("790.00"),
        )

    def test_a_refund_after_it_is_no_payment(self, seed_user, seed_periods):
        """A $50 refund dated Jan 28: Jan 30's $750.00 row is next, not the refund.

        The refund is inside the card at the end of Jan 29: ``800.00 - 50.00 =
        750.00``.
        """
        card, _template = _unpaid(seed_user, seed_periods)
        add_txn(
            db.session, seed_user, seed_periods[1], "Visa refund",
            Decimal("50.00"), is_income=True, due_date=_JAN_28, account=card,
        )
        db.session.commit()

        _ctx, statement = _jan_27(card)

        assert statement.paid_with.next_payment == NextCardPayment(
            dated_on=_JAN_30, amount=Decimal("750.00"),
        )

    def test_two_payments_on_one_day_are_one(self, seed_user, seed_periods):
        """$100 sent dated Jan 30 beside Jan 30's row: $800.00 that day together.

        Jan 30's row counts money dated in its own paycheck, so it is ``800.00
        - 100.00 = 700.00``, and ``700.00 + 100.00 = 800.00`` is paid Jan 30.
        """
        card, _template = _unpaid(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[2], "100.00", _JAN_30)

        _ctx, statement = _jan_27(card)

        assert statement.paid_with.next_payment == NextCardPayment(
            dated_on=_JAN_30, amount=Decimal("800.00"),
        )

    def test_every_saved_row_cancelled_names_the_estimate(
        self, seed_user, seed_periods,
    ):
        """Every payoff row cancelled: the first projected payday, May 22, pays $800.00.

        Nothing saved pays the card after Jan 27, to the last saved paycheck's
        end, May 21, so the estimate is read (ruling#4546 and
        ruling#4556): May 22's payoff is the card at the end of May 21, the
        $800.00 bought Jan 3 with nothing paid.  ``None`` until task#4551,
        which read saved payments alone.
        """
        card, template = _unpaid(seed_user, seed_periods)
        for row in db.session.query(Transfer).filter(
            Transfer.transfer_template_id == template.id,
            Transfer.due_date > _JAN_16,
        ).all():
            cancel_payment(row)

        _ctx, statement = _jan_27(card)

        assert statement.paid_with.next_payment == NextCardPayment(
            dated_on=date(2026, 5, 22), amount=Decimal("800.00"),
        )


class TestWhatMeetsTheMinimum:
    """M1: less of the statement owed now than is left of its minimum, by a true-up or a refund."""

    def test_a_true_up_to_10(self, seed_user, seed_periods):
        """Trued up to $10 on Jan 8: the minimum stands at $25.00; $10.00 meets it.

        ruling#4159: the minimum is the statement's, ``25.00``, and nothing
        is paid by Jan 27; but the ceiling, what is left now, is the ``10.00``
        stated, so ``min(25.00 - 0.00, 10.00) = 10.00`` is still to pay of it,
        and no worked-out row counts a payment planned Jan 27, so ``10.00`` is
        offered.
        """
        card, _template = _unpaid(seed_user, seed_periods)
        true_up_card(card, "10.00", _JAN_8)

        ctx, statement = _jan_27(card)

        assert statement.minimum == Decimal("25.00")
        assert (statement.paid_with.payments, statement.paid_with.credits) == (
            _ZERO, _ZERO,
        )
        assert statement.still_to_pay[_MINIMUM] == Decimal("10.00")
        assert statement_choices(card, ctx, statement).enough_for_the_minimum == (
            Decimal("10.00")
        )

    def test_a_refund_after_the_close(self, seed_user, seed_periods):
        """A $790 refund Jan 10: the minimum stands at $25.00; $10.00 meets it.

        ruling#4258: the refund lowers what is owed but is no payment, so
        ``25.00 - 0.00 = 25.00`` of the minimum is left by the payments, and
        ``800.00 - 790.00 = 10.00`` of the statement is still owed, the lower;
        no worked-out row counts a payment planned Jan 27, so ``10.00`` is
        offered, below the ``25.00`` the payments leave.  Counted as a payment,
        the refund would leave ``25.00 - 790.00 < 0`` of the minimum: nothing
        to meet, and no offer.
        """
        card, _template = _unpaid(seed_user, seed_periods)
        add_txn(
            db.session, seed_user, seed_periods[0], "Visa refund",
            Decimal("790.00"), is_income=True, due_date=_JAN_10, account=card,
        )
        db.session.commit()

        ctx, statement = _jan_27(card)

        assert statement.minimum == Decimal("25.00")
        assert statement.paid_with.payments == _ZERO
        assert statement.paid_with.credits == Decimal("790.00")
        assert statement.still_to_pay[_MINIMUM] == Decimal("10.00")
        assert statement_choices(card, ctx, statement).enough_for_the_minimum == (
            Decimal("10.00")
        )

    def test_a_true_up_to_10_and_5_sent(self, seed_user, seed_periods):
        """Trued up to $10 on Jan 8, $5 sent dated Jan 20: $5.00 more meets it.

        ``25.00 - 5.00 = 20.00`` of the minimum is left by the payments, and
        ``10.00 - 5.00 = 5.00`` of the statement is still owed, the lower.
        """
        card, _template = _unpaid(seed_user, seed_periods)
        true_up_card(card, "10.00", _JAN_8)
        one_off_payment(seed_user, card, seed_periods[1], "5.00", _JAN_20)

        ctx, statement = _jan_27(card)

        assert statement.paid_with.payments == Decimal("5.00")
        assert statement_choices(card, ctx, statement).enough_for_the_minimum == (
            Decimal("5.00")
        )

    def test_the_offer_and_not_what_is_left_meets_it(self, seed_user, seed_periods):
        """The review's case: payoff rows, trued up to $10, $7 sent dated Jan 28: $10.00.

        Jan 16's row counts the $7 in its paycheck: ``10.00 - 7.00 = 3.00``.
        Of the minimum ``min(25.00 - 3.00, 10.00 - 3.00) = 7.00`` is left, but
        a payment ``P`` planned Jan 27 is in Jan 16's paycheck too, so that row
        is ``max(0, 3.00 - P)`` and ``7.00`` planned leaves ``3.00``: the row
        drops to ``0.00`` first at ``P = 10.00``, which meets the minimum.
        """
        card = a_visa(seed_user)
        payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        true_up_card(card, "10.00", _JAN_8)
        one_off_payment(seed_user, card, seed_periods[1], "7.00", _JAN_28)

        ctx, statement = _jan_27(card)
        choices = statement_choices(card, ctx, statement)

        assert statement.paid_with.payments == Decimal("3.00")
        assert statement.still_to_pay[_MINIMUM] == Decimal("7.00")
        assert choices.enough_for_the_minimum == Decimal("10.00")
        assert choices.above_what_is_left[_MINIMUM] == Decimal("3.00")

    def test_none_with_no_true_up(self, seed_user, seed_periods):
        """Nothing stated since the close: the $25.00 offered is the minimum less nothing paid."""
        card, _template = _unpaid(seed_user, seed_periods)

        ctx, statement = _jan_27(card)

        assert statement.still_to_pay[_MINIMUM] == Decimal("25.00")
        assert statement_choices(card, ctx, statement).enough_for_the_minimum is None

    def test_none_where_the_true_up_leaves_more(self, seed_user, seed_periods):
        """Trued up to $300 on Jan 8: ``min(25.00, 300.00) = 25.00``, the minimum's."""
        card, _template = _unpaid(seed_user, seed_periods)
        true_up_card(card, "300.00", _JAN_8)

        ctx, statement = _jan_27(card)

        assert statement.still_to_pay[_MINIMUM] == Decimal("25.00")
        assert statement_choices(card, ctx, statement).enough_for_the_minimum is None


class TestAnOfferAboveWhatIsLeft:
    """task#4185's review (L2): how much a choice's figure is above what is left."""

    def test_a_scheduled_minimum(self, seed_user, seed_periods):
        """ruling#4195's example: $800.00 offered, $775.00 left: $25.00 above.

        Planned, the Jan 27 row is ``max(0, 25.00 - 800.00) = 0.00``.
        """
        card = a_visa(seed_user)
        due_date_payment(seed_user, card, _MINIMUM)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)

        ctx, statement = _jan_27(card)
        choices = statement_choices(card, ctx, statement)

        assert choices.offered == (
            (_STATEMENT, Decimal("800.00")), (_CARD, Decimal("800.00")),
        )
        assert choices.above_what_is_left == {
            _STATEMENT: Decimal("25.00"), _CARD: Decimal("25.00"),
        }

    def test_a_payoff_row_whose_paycheck_holds_the_due_date(
        self, seed_user, seed_periods,
    ):
        """$500 sent dated Jan 28: $500.00 left, $800.00 offered, $300.00 above.

        ``800.00 - 500.00 = 300.00``, Jan 16's whole figure, which drops to
        ``0.00`` once $800 is planned.
        """
        card = a_visa(seed_user)
        payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        one_off_payment(seed_user, card, seed_periods[1], "500.00", _JAN_28)

        ctx, statement = _jan_27(card)
        choices = statement_choices(card, ctx, statement)

        assert statement.still_to_pay[_STATEMENT] == Decimal("500.00")
        assert choices.above_what_is_left == {
            _STATEMENT: Decimal("300.00"), _CARD: Decimal("300.00"),
        }

    @staticmethod
    def _rising(seed_user, seed_periods):
        """task#4185's review case, its card and payment: the minimum on each due date.

        $800 bought Jan 3 and $1,000 Jan 20, $770 sent dated Jan 30 unmarked
        (``test_card_statement_choices.TestAFigureThatRises``).
        """
        card = a_visa(seed_user)
        template = due_date_payment(seed_user, card, _MINIMUM)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        plan_charge(seed_user, card, seed_periods[1], "1000.00", _JAN_20)
        one_off_payment(seed_user, card, seed_periods[2], "770.00", _JAN_30)
        return card, template

    @staticmethod
    def _feb_27(card):
        """A pass held at Feb 27, and the Feb 5 statement it lists first."""
        ctx = BalanceContext.build(card.user_id, as_of=_FEB_27)
        statement = statements_to_fall_due(card, ctx)[0]
        assert statement.due_on == _FEB_27
        return ctx, statement

    def test_two_rows_paying_less(self, seed_user, seed_periods):
        """Read Feb 27: $1,030.00 offered, $980.00 left: $50.00 above the rest.

        Planned, Jan 27's $25.00 row and Feb 27's each read ``0.00``, and
        ``980.00 + 50.00 = 1,030.00``, above the ``1,005.00`` statement.
        """
        card, _template = self._rising(seed_user, seed_periods)

        ctx, statement = self._feb_27(card)
        choices = statement_choices(card, ctx, statement)

        assert statement.balance == Decimal("1005.00")
        assert statement.still_to_pay[_STATEMENT] == Decimal("980.00")
        assert choices.above_what_is_left == {
            _STATEMENT: Decimal("50.00"), _CARD: Decimal("50.00"),
        }

    def test_a_minimum_offered_at_what_is_left_says_nothing(
        self, seed_user, seed_periods,
    ):
        """The review's case: Feb 27's row cancelled, so the minimum is offered at $25.00.

        Jan 27's overdue row is inside the Feb 5 balance and drops ``25.00``
        once a payment is planned, but the minimum is on its $25.00 floor
        (``0.02 x 1,030.00 = 20.60``), so it does not rise: ``25.00`` is left
        and ``25.00`` offered, and nothing is said.  The statement is offered
        at ``1,005.00 + 25.00 = 1,030.00``, ``25.00`` above.
        """
        card, template = self._rising(seed_user, seed_periods)
        cancel_payment(payment_due(template, _FEB_27))

        ctx, statement = self._feb_27(card)
        choices = statement_choices(card, ctx, statement)

        assert statement.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert dict(choices.offered)[_MINIMUM] == Decimal("25.00")
        assert choices.above_what_is_left == {
            _STATEMENT: Decimal("25.00"), _CARD: Decimal("25.00"),
        }

    def test_nothing_where_no_row_counts_it(self, seed_user, seed_periods):
        """Jan 16's row cancelled: each figure is what is left, and none is above it."""
        card, _template = _unpaid(seed_user, seed_periods)

        ctx, statement = _jan_27(card)
        choices = statement_choices(card, ctx, statement)

        assert choices.offered == (
            (_MINIMUM, Decimal("25.00")), (_STATEMENT, Decimal("800.00")),
            (_CARD, Decimal("800.00")),
        )
        assert choices.above_what_is_left == EMPTY_DICT
