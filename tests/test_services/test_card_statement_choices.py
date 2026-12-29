"""
Shekel Budget App -- what a card's statement offers to pay: what pays it in full

Plan step **credit_card:CC-6**, its task#4185 (**ruling#4195**): each
amount a statement short by its due date offers is what a one-time payment
dated the due date must be for that amount to be paid in full by then,
counting what the card's own payment then drops by.  The card's own worked-out
rows count any other money sent (rule **R-CC22**), so a row whose window holds
the due date drops as the planned payment rises, and the figure still to pay
would plan less than its label says.  Each figure is computed by hand in the
test that asserts it.

**The calendar** is ``seed_periods``': paychecks from Fri Jan 2 2026, so Jan
16's covers Jan 16-29.  **The card** closes on the 5th and falls due on the
27th, its minimum 2% with a $25.00 floor.  **$800 goes on it Jan 3**, so the Jan 5
statement holds $800.00 and its minimum is ``max(25.00, 0.02 x 800.00 = 16.00)
= 25.00``, due Jan 27.  **Each pass is held at Jan 8** unless a test says
otherwise.
"""

from datetime import date
from decimal import Decimal

from app.enums import CardPaymentModeEnum
from app.services.balance_at._least_payment import _least_payment_paying_it
from app.services.balance_at import (
    BalanceContext,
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
)
from tests._card_terms import a_visa
from tests._empty import EMPTY_TUPLE
from tests._typed_balances import true_up_card

_ZERO = Decimal("0.00")
_JAN_3 = date(2026, 1, 3)
_JAN_8 = date(2026, 1, 8)
_JAN_16 = date(2026, 1, 16)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_FEB_27 = date(2026, 2, 27)

_MINIMUM = CardPaymentModeEnum.MINIMUM_PAYMENT
_STATEMENT = CardPaymentModeEnum.STATEMENT_BALANCE
_CARD = CardPaymentModeEnum.CARD_BALANCE


def _listed(card, as_of):
    """A fresh pass held at *as_of*, and the Jan 5 statement, due Jan 27, it lists."""
    ctx = BalanceContext.build(card.user_id, as_of=as_of)
    statement = statements_to_fall_due(card, ctx)[0]
    assert statement.due_on == _JAN_27
    return ctx, statement


def _jan_27(card, as_of=_JAN_8):
    """The Jan 5 statement, due Jan 27, as a fresh pass held at *as_of* lists it."""
    return _listed(card, as_of)[1]


def _offered(card, as_of=_JAN_8):
    """What a fresh pass held at *as_of* offers toward the Jan 5 statement."""
    ctx, statement = _listed(card, as_of)
    return statement_choices(card, ctx, statement)


def _left(statement):
    """*statement*'s still to pay as ``(minimum, statement balance, card)``."""
    return (
        statement.still_to_pay[_MINIMUM],
        statement.still_to_pay[_STATEMENT],
        statement.still_to_pay[_CARD],
    )


def _scheduled_minimum(seed_user, seed_periods):
    """The minimum scheduled on each due date, and $800 bought Jan 3: card, payment."""
    card = a_visa(seed_user)
    template = due_date_payment(seed_user, card, _MINIMUM)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card, template


def _payoff_shrunk_by(seed_user, seed_periods, amount):
    """Payoff rows each payday, $800 bought Jan 3, *amount* sent dated Jan 28.

    Jan 28 is in Jan 16's paycheck, so Jan 16's payoff row counts it and is
    ``800.00 - amount``; but it is after the due date, so none of it pays the
    Jan 5 statement.

    Returns:
        ``(card, the payoff's definition)``.
    """
    card = a_visa(seed_user)
    template = payday_payoff(seed_user, card)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    one_off_payment(seed_user, card, seed_periods[1], amount, _JAN_28)
    return card, template


class TestTheRulingsExample:
    """ruling#4195's example: a scheduled $25 minimum and an $800 statement."""

    def test_the_statement_balance_is_offered_at_800(self, seed_user, seed_periods):
        """$775.00 is left as the plan stands; the statement balance is offered at $800.00.

        The Jan 27 row is priced ``25.00`` and counts any money dated Jan 5-27,
        so a payment ``P`` planned Jan 27 leaves it ``max(0, 25.00 - P)``.  Of
        the statement then ``800.00 - P - max(0, 25.00 - P)`` is left:
        ``775.00`` while ``P`` is at most ``25.00``, then ``800.00 - P``, so
        ``0.00`` first at ``P = 800.00``.  Everything on the card at the end of
        Jan 26 is ``800.00`` less the same, so ``800.00`` too.  The minimum is
        met by the row, so it is no choice.
        """
        card, template = _scheduled_minimum(seed_user, seed_periods)

        jan_27 = _jan_27(card)
        offered = _offered(card)

        assert payment_price(template, _JAN_27, as_of=_JAN_8) == Decimal("25.00")
        assert _left(jan_27) == (_ZERO, Decimal("775.00"), Decimal("775.00"))
        assert offered.offered == (
            (_STATEMENT, Decimal("800.00")), (_CARD, Decimal("800.00")),
        )

    def test_800_planned_pays_it_and_the_minimum_row_reads_zero(
        self, seed_user, seed_periods,
    ):
        """$800 planned Jan 27: the scheduled row is $0.00 and nothing is left.

        The row ``max(0, 25.00 - 800.00) = 0.00``; the statement
        ``800.00 - 800.00 - 0.00 = 0.00``: paid in full, so nothing is offered.
        """
        card, template = _scheduled_minimum(seed_user, seed_periods)

        one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_27)

        jan_27 = _jan_27(card)
        assert payment_price(template, _JAN_27, as_of=_JAN_8) == _ZERO
        assert _left(jan_27) == (_ZERO, _ZERO, _ZERO)
        assert jan_27.shortfall is None
        assert _offered(card).offered == EMPTY_TUPLE

    def test_a_cent_less_leaves_a_cent(self, seed_user, seed_periods):
        """$799.99 planned Jan 27 leaves $0.01, so $800.00 is the least that pays it.

        The row ``max(0, 25.00 - 799.99) = 0.00``; the statement ``800.00 -
        799.99 = 0.01``, paid in part, and it then offers ``0.01`` each.
        """
        card, _template = _scheduled_minimum(seed_user, seed_periods)

        one_off_payment(seed_user, card, seed_periods[1], "799.99", _JAN_27)

        jan_27 = _jan_27(card)
        assert _left(jan_27) == (_ZERO, Decimal("0.01"), Decimal("0.01"))
        assert jan_27.shortfall is StatementShortfall.PAID_IN_PART
        assert _offered(card).offered == (
            (_STATEMENT, Decimal("0.01")), (_CARD, Decimal("0.01")),
        )


class TestAPayoffRowWhosePaycheckHoldsTheDueDate:
    """Jan 16's payoff row counts any money dated in its paycheck, Jan 27 among it."""

    def test_the_reviews_example_is_offered_at_800(self, seed_user, seed_periods):
        """$500 sent dated Jan 28: $500.00 is left, and the statement is offered at $800.00.

        Jan 16's row is ``800.00 - 500.00 = 300.00``, dated before the due
        date, so the statement has ``800.00 - 300.00 = 500.00`` left, and the
        card at the end of Jan 26 ``800.00 - 300.00 = 500.00``.  A payment ``P``
        dated Jan 27 is in Jan 16's paycheck too, so that row is ``max(0,
        300.00 - P)``, and ``800.00 - P - max(0, 300.00 - P)`` is left:
        ``500.00`` to ``P = 300.00``, then ``800.00 - P``, ``0.00`` at
        ``800.00``.  The minimum is met, ``25.00 - 300.00 < 0``.
        """
        card, template = _payoff_shrunk_by(seed_user, seed_periods, "500.00")

        assert payment_price(template, _JAN_16, as_of=_JAN_8) == Decimal("300.00")
        assert _left(_jan_27(card)) == (
            _ZERO, Decimal("500.00"), Decimal("500.00"),
        )
        assert _offered(card).offered == (
            (_STATEMENT, Decimal("800.00")), (_CARD, Decimal("800.00")),
        )

    def test_800_planned_drops_the_row_and_pays_it(self, seed_user, seed_periods):
        """$800 planned Jan 27: Jan 16's row is $0.00 and the statement is paid in full.

        The row ``max(0, 800.00 - 500.00 - 800.00) = 0.00``; the statement
        ``800.00 - 800.00 = 0.00``.  The $500 dated Jan 28 is the owner's own,
        after the due date, and is no part of what pays the statement.
        """
        card, template = _payoff_shrunk_by(seed_user, seed_periods, "500.00")

        one_off_payment(seed_user, card, seed_periods[1], "800.00", _JAN_27)

        assert payment_price(template, _JAN_16, as_of=_JAN_8) == _ZERO
        assert _jan_27(card).shortfall is None

    def test_a_row_that_absorbs_a_payment_one_for_one_is_searched_past(
        self, seed_user, seed_periods,
    ):
        """$1 sent dated Jan 28: $1.00 is left, and the statement is offered at $800.00.

        Jan 16's row is ``800.00 - 1.00 = 799.00``.  A payment ``P`` dated Jan
        27 drops it to ``max(0, 799.00 - P)``, so ``1.00`` is left for every
        ``P`` up to ``799.00``, then ``800.00 - P``: ``800.00``.  Stepping by
        what is left would take 800 steps, so the search doubles its step while
        what is left stays put, then halves back to the cent.  $799.99 planned
        leaves the cent.
        """
        card, _template = _payoff_shrunk_by(seed_user, seed_periods, "1.00")

        assert _left(_jan_27(card)) == (_ZERO, Decimal("1.00"), Decimal("1.00"))
        assert _offered(card).offered == (
            (_STATEMENT, Decimal("800.00")), (_CARD, Decimal("800.00")),
        )

        one_off_payment(seed_user, card, seed_periods[1], "799.99", _JAN_27)

        assert _left(_jan_27(card)) == (_ZERO, Decimal("0.01"), Decimal("0.01"))

    def test_the_minimum_counts_the_row_it_drops_too(self, seed_user, seed_periods):
        """$790 sent dated Jan 28: $15.00 of the minimum is left, offered at $25.00.

        Jan 16's row is ``800.00 - 790.00 = 10.00``, so ``25.00 - 10.00 =
        15.00`` of the minimum is left.  A payment ``P`` dated Jan 27 drops the
        row to ``max(0, 10.00 - P)``, so ``25.00 - P - max(0, 10.00 - P)`` is
        left: ``15.00`` to ``P = 10.00``, then ``25.00 - P``, ``0.00`` at
        ``25.00``.  The statement and the card each ``800.00`` the same way.
        """
        card, _template = _payoff_shrunk_by(seed_user, seed_periods, "790.00")

        jan_27 = _jan_27(card)

        assert _left(jan_27) == (
            Decimal("15.00"), Decimal("790.00"), Decimal("790.00"),
        )
        assert jan_27.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert _offered(card).offered == (
            (_MINIMUM, Decimal("25.00")),
            (_STATEMENT, Decimal("800.00")),
            (_CARD, Decimal("800.00")),
        )


class TestAPressMovesTheFigures:
    """Two payments dated one day count as one of their sum, so any press moves each figure."""

    def test_20_planned_moves_the_offer_where_what_is_left_stays(
        self, seed_user, seed_periods,
    ):
        """$20 planned Jan 27 beside the scheduled minimum: still $775.00 left, offered at $780.00.

        The row is ``max(0, 25.00 - 20.00) = 5.00``, so ``800.00 - 20.00 -
        5.00 = 775.00`` is left, as with nothing planned: what is left cannot
        tell a press happened.  What is offered can: ``800.00 - 20.00 - P -
        max(0, 5.00 - P)`` is ``0.00`` first at ``P = 780.00``, the ``800.00``
        offered before less the ``20.00``.
        """
        card, template = _scheduled_minimum(seed_user, seed_periods)

        one_off_payment(seed_user, card, seed_periods[1], "20.00", _JAN_27)

        assert payment_price(template, _JAN_27, as_of=_JAN_8) == Decimal("5.00")
        assert _left(_jan_27(card)) == (_ZERO, Decimal("775.00"), Decimal("775.00"))
        assert _offered(card).offered == (
            (_STATEMENT, Decimal("780.00")), (_CARD, Decimal("780.00")),
        )


class TestADueDateWhoseBalanceIsStated:
    """A planned payment is in no typed balance, so one can be planned (ruling#6699)."""

    def test_a_true_up_on_the_due_date_leaves_it_offered(self, seed_user, seed_periods):
        """$800 owed stated Jan 27 and read that day: below the minimum, each amount offered.

        Jan 16's payoff row is cancelled, so nothing pays the statement: the
        payment asked of Jan 27 lands Jan 28 (ruling R-G) and reads the true-up,
        ``800.00`` owed, so ``25.00``, ``800.00`` and ``800.00`` are left.  One
        planned dated Jan 27 comes off the ``800.00``, and nothing else counts
        it, so each offer is what is left.
        """
        card = a_visa(seed_user)
        template = payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        cancel_payment(payment_due(template, _JAN_16))
        true_up_card(card, "800.00", _JAN_27)

        jan_27 = _jan_27(card, as_of=_JAN_27)
        offered = _offered(card, as_of=_JAN_27)

        assert _left(jan_27) == (
            Decimal("25.00"), Decimal("800.00"), Decimal("800.00"),
        )
        assert jan_27.shortfall is StatementShortfall.BELOW_THE_MINIMUM
        assert offered.offered == (
            (_MINIMUM, Decimal("25.00")),
            (_STATEMENT, Decimal("800.00")),
            (_CARD, Decimal("800.00")),
        )

    def test_a_true_up_before_the_due_date_leaves_it_offered(
        self, seed_user, seed_periods,
    ):
        """$800 owed stated Jan 8, read Jan 8: the Jan 27 statement is offered as ever.

        A payment dated Jan 27 comes off what was stated: ``25.00``, ``800.00``
        and ``800.00``, as with no true-up.
        """
        card = a_visa(seed_user)
        template = payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        cancel_payment(payment_due(template, _JAN_16))
        true_up_card(card, "800.00", _JAN_8)

        offered = _offered(card)

        assert offered.offered == (
            (_MINIMUM, Decimal("25.00")),
            (_STATEMENT, Decimal("800.00")),
            (_CARD, Decimal("800.00")),
        )

    def test_read_on_the_due_date_with_no_true_up_then_it_is_offered(
        self, seed_user, seed_periods,
    ):
        """The control: read Jan 27 with no true-up that day, each amount is offered.

        The last statement of the balance is the books' opening, before Jan 27,
        so a payment dated Jan 27 lands Jan 28 (ruling R-G) after it.  Nothing
        else counts it, so each offer is what is left: ``25.00``, ``800.00``
        and ``800.00``.
        """
        card = a_visa(seed_user)
        template = payday_payoff(seed_user, card)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        cancel_payment(payment_due(template, _JAN_16))

        offered = _offered(card, as_of=_JAN_27)

        assert offered.offered == (
            (_MINIMUM, Decimal("25.00")),
            (_STATEMENT, Decimal("800.00")),
            (_CARD, Decimal("800.00")),
        )


class TestAFigureThatRises:
    """What is left can rise as the payment grows; the least amount is still found.

    The review of task#4185's case: the minimum scheduled on each due
    date, $800 bought Jan 3 and $1,000 Jan 20, $770 sent dated Jan 30 and not
    marked, read Feb 27, the due date of the Feb 5 statement.  Jan 27's
    minimum row is overdue and unmarked, so it lands Feb 28 (ruling R-G), as
    a payment planned today does, and its ceiling counts that payment.

    By hand, a payment ``P`` planned Feb 27: Jan 27's row is ``min(25.00,
    800.00 - 770.00 - P)`` (the Jan 5 minimum, or what is left of $800 once
    the money coming is counted), so ``25.00`` to ``P = 5.00``, then ``30.00 -
    P`` to ``0.00``.  The Feb 5 statement is ``1,800.00 - 770.00 - Jan 27's
    row``, its minimum on the $25.00 floor (``0.02 x 1,005.00 = 20.10``), so
    Feb 27's row is ``max(0, 25.00 - P)``.  Left of the statement:
    ``1,030.00 - Jan 27's row - Feb 27's row - P``.
    """

    @staticmethod
    def _built(seed_user, seed_periods):
        """The case, its Feb 5 statement listed by a pass held at Feb 27."""
        card = a_visa(seed_user)
        due_date_payment(seed_user, card, _MINIMUM)
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        plan_charge(seed_user, card, seed_periods[1], "1000.00", date(2026, 1, 20))
        one_off_payment(seed_user, card, seed_periods[2], "770.00", date(2026, 1, 30))
        return card

    @staticmethod
    def _feb_27(card):
        """A pass held at Feb 27, and the Feb 5 statement it lists first."""
        ctx = BalanceContext.build(card.user_id, as_of=_FEB_27)
        statement = statements_to_fall_due(card, ctx)[0]
        assert statement.due_on == _FEB_27
        return ctx, statement

    def test_left_is_980_and_the_offer_is_1030(self, seed_user, seed_periods):
        """``1,030.00 - 25.00 - 25.00 = 980.00`` is left; ``1,030.00`` is offered.

        At ``P = 30.00`` and above both rows are ``0.00``, so ``1,030.00 - P``
        is left, ``0.00`` first at ``1,030.00``.  The minimum is met by Feb
        27's row, so it is no choice.
        """
        card = self._built(seed_user, seed_periods)

        ctx, statement = self._feb_27(card)

        assert statement.balance == Decimal("1005.00")
        assert statement.still_to_pay[_STATEMENT] == Decimal("980.00")
        assert statement_choices(card, ctx, statement).offered == (
            (_STATEMENT, Decimal("1030.00")), (_CARD, Decimal("1030.00")),
        )

    def test_planning_10_leaves_more_than_planning_nothing(
        self, seed_user, seed_periods,
    ):
        """$10 planned Feb 27 leaves $985.00, more than the $980.00 with none.

        Jan 27's row ``30.00 - 10.00 = 20.00`` and Feb 27's ``25.00 - 10.00 =
        15.00``: ``1,030.00 - 20.00 - 15.00 - 10.00 = 985.00``.  Two rows drop
        $10 each for the $10 planned, and the offer counts that:
        ``1,030.00 - 10.00 = 1,020.00``.
        """
        card = self._built(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[4], "10.00", _FEB_27)

        ctx, statement = self._feb_27(card)

        assert statement.still_to_pay[_STATEMENT] == Decimal("985.00")
        assert statement_choices(card, ctx, statement).offered == (
            (_STATEMENT, Decimal("1020.00")), (_CARD, Decimal("1020.00")),
        )

    def test_a_cent_less_than_the_offer_leaves_a_cent(self, seed_user, seed_periods):
        """$1,029.99 planned Feb 27: both rows ``0.00``, ``0.01`` left; $1,030 pays it."""
        card = self._built(seed_user, seed_periods)
        one_off_payment(seed_user, card, seed_periods[4], "1029.99", _FEB_27)

        _ctx, statement = self._feb_27(card)

        assert statement.still_to_pay[_STATEMENT] == Decimal("0.01")


class TestTheSearch:
    """The least payment that leaves nothing, stepped to by what is planned plus what is left.

    That sum never falls as the payment grows; what is left can rise
    (:func:`~app.services.balance_at._least_payment._least_payment_paying_it`).
    """

    @staticmethod
    def _counted(figure):
        """*figure* as the search asks it, and the list of amounts it was asked at."""
        asked = []

        def left_once(amount):
            asked.append(amount)
            return figure(amount)

        return left_once, asked

    def test_nothing_left_with_nothing_planned_is_zero(self):
        """``0.00`` left at ``0.00`` planned: ``0.00``, asked once."""
        left_once, asked = self._counted(lambda amount: _ZERO)

        assert _least_payment_paying_it(left_once) == _ZERO
        assert asked == [_ZERO]

    def test_a_row_that_drops_once_takes_two_steps(self):
        """The ruling's shape: ``800.00 - P - max(0, 25.00 - P)``, ``800.00``.

        ``775.00`` left at ``0.00``; ``25.00`` at ``775.00``; ``0.00`` at
        ``800.00``.  Each step is what is left, so the last is exact.
        """
        left_once, asked = self._counted(lambda amount: max(
            _ZERO, Decimal("800.00") - amount - max(_ZERO, Decimal("25.00") - amount),
        ))

        assert _least_payment_paying_it(left_once) == Decimal("800.00")
        assert asked == [_ZERO, Decimal("775.00"), Decimal("800.00")]

    def test_a_flat_figure_is_doubled_past_and_halved_to_the_cent(self):
        """``800.37 - P - max(0, 799.36 - P)``: ``1.01`` left to ``799.36``, then ``800.37``.

        Stepping by ``1.01`` would ask about 790 times; doubling passes the
        least amount and halving finds it to the cent, in under 30 asks.
        """
        left_once, asked = self._counted(lambda amount: max(
            _ZERO,
            Decimal("800.37") - amount - max(_ZERO, Decimal("799.36") - amount),
        ))

        assert _least_payment_paying_it(left_once) == Decimal("800.37")
        assert len(asked) < 30
        assert left_once(Decimal("800.36")) == Decimal("0.01")
