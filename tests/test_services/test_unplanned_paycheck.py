"""Where a paycheck's Unplanned money went, as its popup lists it (step#6129, ruling#7572).

$350.00 is set aside in the running paycheck.  Each list is worked by hand from what the case
records, and the expenses that came out of it add up to the figure over them.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LeftoverAnswerEnum, OneTimeAnswerEnum, StatusEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.unplanned_paycheck import OneTimeLine, unplanned_paycheck
from tests._cards import add_card
from tests._carried_envelopes import envelope_item, press_carry_forward, spend_on_payday
from tests._empty import EMPTY_TUPLE
from tests._events import bought, paid, payment_of, shown
from tests._test_helpers import cancelled_by_hand, capture_sql_statements, generate_row_of
from tests._unplanned import bought_once, set_aside


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods_today):
    """The $350.00 set aside in the running paycheck."""
    _item, (row,) = set_aside(seed_user, seed_periods_today[4])
    return row


def _said_of(row):
    """What the popup is told of *row*, read afresh."""
    db.session.expire_all()
    return unplanned_paycheck(row, BalanceContext.build(row.user_id))


def _listed(lines):
    """``[(name, amount)]`` of a list, in its order."""
    return [(line.name, line.amount) for line in lines]


def test_what_came_out_of_it_largest_first_and_what_was_on_top(seed_user, unplanned):
    """80 + 45.50 + 200 = $325.50 came out, and the $450.00 fence is on top of it.

    The $200.00 repair nobody has paid is still set aside for, so it took all of its $200.00.
    """
    period = unplanned.pay_period
    bought_once(seed_user, period, "Hatch", "80.00", planned="80.00")
    bought_once(seed_user, period, "Weights", "45.50", planned="45.50")
    bought_once(seed_user, period, "Repair", planned="200.00", is_envelope=False)
    bought_once(
        seed_user, period, "Fence", "450.00", planned="450.00", answer=OneTimeAnswerEnum.ON_TOP,
    )

    said = _said_of(unplanned)

    assert _listed(said.came_out) == [
        ("Repair", Decimal("200.00")), ("Hatch", Decimal("80.00")), ("Weights", Decimal("45.50")),
    ]
    assert said.money.taken == Decimal("325.50")
    assert _listed(said.on_top) == [("Fence", Decimal("450.00"))]


def test_one_left_out_of_the_average_is_on_top_too(seed_user, unplanned):
    """Both of the answers that keep it out of this money put it on the second list."""
    bought_once(
        seed_user, unplanned.pay_period, "Roof", "900.00", planned="900.00",
        answer=OneTimeAnswerEnum.LEFT_OUT,
    )

    said = _said_of(unplanned)

    assert _listed(said.on_top) == [("Roof", Decimal("900.00"))]
    assert said.came_out == EMPTY_TUPLE


@pytest.mark.parametrize("answer", [OneTimeAnswerEnum.COMES_OUT, OneTimeAnswerEnum.ON_TOP])
def test_a_refund_of_its_own_is_listed_last(seed_user, unplanned, answer):
    """24.49 - 34.40 = -$9.91, which the list adds up to, whichever list it is."""
    period = unplanned.pay_period
    paid(bought_once(seed_user, period, "Walmart refund", "-34.40", answer=answer))
    bought_once(seed_user, period, "Lamp", "24.49", planned="24.49", answer=answer)
    db.session.commit()

    said = _said_of(unplanned)

    comes_out = answer is OneTimeAnswerEnum.COMES_OUT
    assert _listed(said.came_out if comes_out else said.on_top) == [
        ("Lamp", Decimal("24.49")), ("Walmart refund", Decimal("-34.40")),
    ]
    assert (said.money.taken, said.money.left) == (
        (Decimal("-9.91"), Decimal("359.91")) if comes_out
        else (Decimal("0"), Decimal("350.00"))
    )


def test_two_that_cost_the_same_are_in_order_of_their_names(seed_user, unplanned):
    """The list is the same list each time it is drawn."""
    for name in ("Walmart", "Amazon"):
        bought_once(seed_user, unplanned.pay_period, name, "20.00", planned="20.00")

    assert [line.name for line in _said_of(unplanned).came_out] == ["Amazon", "Walmart"]


def test_one_filed_on_a_card_came_out_of_it(seed_user, unplanned):
    """The card's payment pays it from checking, so it is on the list like any other."""
    card = add_card(seed_user)
    bought_once(
        seed_user, unplanned.pay_period, "Order", "60.00", planned="60.00", account=card,
    )

    assert _listed(_said_of(unplanned).came_out) == [("Order", Decimal("60.00"))]


@pytest.mark.parametrize("answer", [OneTimeAnswerEnum.COMES_OUT, OneTimeAnswerEnum.ON_TOP])
def test_one_that_comes_to_nothing_is_on_neither_list(seed_user, unplanned, answer):
    """A repair cancelled, and an order sent back whole, whichever they said they were."""
    period = unplanned.pay_period
    repair = bought_once(
        seed_user, period, "Repair", planned="200.00", is_envelope=False, answer=answer,
    )
    cancelled_by_hand(db.session, repair)
    paid(bought_once(seed_user, period, "Shoes", "70.00", "-70.00", answer=answer))
    db.session.commit()

    said = _said_of(unplanned)

    assert (said.came_out, said.on_top) == (EMPTY_TUPLE, EMPTY_TUPLE)


def test_each_says_the_last_day_money_moved_or_the_day_it_is_due(seed_user, unplanned):
    """Bought on payday and again two days later; and a repair not yet paid, due on payday."""
    payday = unplanned.payday
    order = bought_once(seed_user, unplanned.pay_period, "Order", "30.00", planned="90.00")
    bought(order, Decimal("60.00"), payday + timedelta(days=2))
    bought_once(seed_user, unplanned.pay_period, "Repair", planned="50.00", is_envelope=False)
    db.session.commit()

    assert _said_of(unplanned).came_out == (
        OneTimeLine("Order", payday + timedelta(days=2), Decimal("90.00")),
        OneTimeLine("Repair", payday, Decimal("50.00")),
    )


def test_one_the_bank_took_later_says_the_day_it_was_paid(seed_user, unplanned):
    """A $50.00 repair paid the day after payday, its bank's line two days after that."""
    payday = unplanned.payday
    repair = bought_once(
        seed_user, unplanned.pay_period, "Repair", planned="50.00", is_envelope=False,
    )
    paid(repair, on=payday + timedelta(days=1))
    shown(payment_of(repair), Decimal("-50.00"), payday + timedelta(days=3))
    db.session.commit()

    assert _said_of(unplanned).came_out == (
        OneTimeLine("Repair", payday + timedelta(days=1), Decimal("50.00")),
    )


def test_twenty_are_read_as_two_are(seed_user, unplanned):
    """As many statements for twenty orders as for two: none is read by itself."""
    def statements():
        """How many a read of the popup's lists issues."""
        db.session.expire_all()
        ctx = BalanceContext.build(unplanned.user_id)
        _said, issued = capture_sql_statements(lambda: unplanned_paycheck(unplanned, ctx))
        return len(issued)

    for number in range(2):
        bought_once(seed_user, unplanned.pay_period, f"Order {number}", "5.00")
    of_two = statements()
    for number in range(2, 20):
        bought_once(seed_user, unplanned.pay_period, f"Order {number}", "5.00")

    assert statements() == of_two


class TestPuttingItBack:
    """Offered while it is under way and holds some."""

    def test_while_some_is_left_and_the_paycheck_has_begun(self, unplanned):
        """All $350.00 of it."""
        said = _said_of(unplanned)

        assert (said.can_be_put_back, said.is_open, said.has_begun) == (True, True, True)

    def test_not_with_nothing_left(self, seed_user, unplanned):
        """$20.00 bought in it and $330.00 taken: 350 - 350 = $0.00."""
        spend_on_payday(unplanned, "20.00")
        bought_once(seed_user, unplanned.pay_period, "Tires", "330.00", planned="330.00")

        said = _said_of(unplanned)

        assert said.money.left == Decimal("0")
        assert not said.can_be_put_back

    def test_not_before_its_paycheck_begins(self, seed_user, seed_periods_today):
        """Next paycheck's: leaving it out is its cancel."""
        _item, (ahead,) = set_aside(seed_user, seed_periods_today[5])

        said = _said_of(ahead)

        assert (said.can_be_put_back, said.is_open, said.has_begun) == (False, True, False)

    def test_not_once_it_is_closed(self, unplanned):
        """It is back already."""
        paid(unplanned)
        db.session.commit()

        said = _said_of(unplanned)

        assert (said.can_be_put_back, said.is_open) == (False, False)
        assert said.money.left == Decimal("350.00")


class TestWhichRowsHaveAnAnswer:
    """The money set aside for one-time expenses, while it holds any."""

    def test_an_ordinary_envelope_has_none(self, seed_user, seed_periods_today):
        """Groceries, whose popup is what it was."""
        row = generate_row_of(envelope_item(seed_user), seed_periods_today[4])
        db.session.commit()

        assert _said_of(row) is None

    def test_a_one_time_expense_has_none(self, seed_user, unplanned):
        """What came out of it is no such money itself."""
        assert _said_of(bought_once(seed_user, unplanned.pay_period, "Order", "80.00")) is None

    def test_one_cancelled_has_none(self, unplanned):
        """Nothing is set aside in this paycheck, so nothing can come out of it."""
        cancelled_by_hand(db.session, unplanned)
        db.session.commit()

        assert _said_of(unplanned) is None


def test_what_carry_forward_left_in_the_next_one(seed_user, seed_periods_today):
    """$100.00 taken of last paycheck's $350.00: this one is set aside at 350 + 250 = $600.00."""
    before, running = seed_periods_today[3:5]
    _item, (last, now) = set_aside(
        seed_user, before, running, left_over=LeftoverAnswerEnum.CARRIES_OVER,
    )
    bought_once(seed_user, before, "Order", "100.00", planned="100.00")

    press_carry_forward(seed_user, before, running)

    assert last.status_id == ref_cache.status_id(StatusEnum.DONE)
    assert _said_of(last).money.left == Decimal("250.00")
    assert _said_of(now).money.planned == Decimal("600.00")
    assert _said_of(now).came_out == EMPTY_TUPLE
