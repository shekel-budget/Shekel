"""What a one-time expense's page says of its paycheck's Unplanned money (step#6129, ruling#7574).

$350.00 is set aside in the running paycheck, and each figure is worked by hand from what the
case records: ``room`` is what everything else leaves of it, and what the expense comes to above
that is what later balances fall by.  The words are the route's to grade.

``seed_periods_today`` puts today in paycheck 4 of 10: 3 has ended and 5 has not begun.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.enums import OneTimeAnswerEnum
from app.extensions import db
from app.models.account import Account
from app.models.pay_period import PayPeriod
from app.services.balance_at import BalanceContext
from app.services.unplanned_answer import MoneyThere, answer_on, answer_to_add
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._carried_envelopes import envelope_item, press_carry_forward, spend_on_payday
from tests._events import paid
from tests._test_helpers import (
    add_txn,
    cancelled_by_hand,
    generate_row_of,
    made_to_repeat,
)
from tests._unplanned import bought_once, checking_after, set_aside
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY

_COMES_OUT, _ON_TOP, _LEFT_OUT = (
    OneTimeAnswerEnum.COMES_OUT, OneTimeAnswerEnum.ON_TOP, OneTimeAnswerEnum.LEFT_OUT,
)


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, seed_periods_today):
    """The $350.00 set aside in the running paycheck."""
    _item, (row,) = set_aside(seed_user, seed_periods_today[4])
    return row


def _said_of(row):
    """What *row*'s page says, read afresh."""
    db.session.expire_all()
    return answer_on(row, BalanceContext.build(row.user_id))


def _none_in(period):
    """The money of a paycheck with none set aside, which is named all the same."""
    return MoneyThere(period.start_date, amount=None, room=Decimal("0"), is_open=False)


def _found(said):
    """``(room, past)`` of what an expense's page says."""
    return said.money.room, said.past


@dataclass(frozen=True)
class _Form:
    """A form that adds a one-time item, open on an account and a paycheck."""

    account: Account
    period: PayPeriod

    def says(self, **more):
        """What it says now: *more* is ``is_income`` and what its owner ``picked``."""
        db.session.expire_all()
        ctx = BalanceContext.build(self.period.user_id)
        return answer_to_add(
            self.account, ctx.calendar().period_by_id(self.period.id), ctx,
            **{"is_income": False, **more},
        )


@pytest.mark.parametrize("answer", [_COMES_OUT, _ON_TOP, _LEFT_OUT])
@pytest.mark.parametrize("others_cost, found", [
    # 350.00 to take 80.00 from.
    pytest.param(((), "80.00"), ("350.00", "0"), id="nothing else"),
    # 400 - 350 = 50.00 past it.
    pytest.param(((), "400.00"), ("350.00", "50.00"), id="more than all of it"),
    # 350 - 120 - 80 = 150.00, and 300 - 150 = 150.00 past it.
    pytest.param(
        (("120.00", "80.00"), "300.00"), ("150.00", "150.00"), id="more than is left",
    ),
    pytest.param((("120.00", "80.00"), "150.00"), ("150.00", "0"), id="just what is left"),
    # 350 - 400 leaves nothing, never -50.00, and all 60.00 is past it.
    pytest.param((("400.00",), "60.00"), ("0", "60.00"), id="none is left"),
])
def test_what_everything_else_leaves(seed_user, unplanned, answer, others_cost, found):
    """The same whichever it says: its page says what the other answers would do too."""
    others, cost = others_cost
    for number, amount in enumerate(others):
        bought_once(seed_user, unplanned.pay_period, f"Order {number}", planned=amount)
    row = bought_once(seed_user, unplanned.pay_period, "Tires", planned=cost, answer=answer)

    said = _said_of(row)

    assert (said.answer, said.drawn) == (answer, answer)
    assert _found(said) == tuple(Decimal(figure) for figure in found)
    assert said.comes_to == Decimal(cost)


def test_each_is_counted_after_the_other(seed_user, unplanned):
    """$200.00 and $300.00 of $350.00, whichever was added first.

    The first finds 350 - 300 = $50.00 and goes $150.00 past it; the second finds 350 - 200 =
    $150.00 and goes $150.00 past it.  Later balances get $150.00 back if either goes.
    """
    first = bought_once(seed_user, unplanned.pay_period, "Tires", planned="200.00")
    second = bought_once(seed_user, unplanned.pay_period, "Dentist", planned="300.00")

    assert _found(_said_of(first)) == (Decimal("50.00"), Decimal("150.00"))
    assert _found(_said_of(second)) == (Decimal("150.00"), Decimal("150.00"))


def test_what_a_refund_added_is_there(seed_user, unplanned):
    """$34.40 back beside an $80.00 order: the order finds 350 + 34.40 = $384.40, all of it.

    The refund finds 350 - 80 = $270.00 of $350.00, brings its $34.40 back and goes past none.
    """
    refund = bought_once(seed_user, unplanned.pay_period, "Refund", "-34.40")
    paid(refund)
    order = bought_once(seed_user, unplanned.pay_period, "Order", planned="80.00")

    money = _said_of(order).money
    assert (money.amount, money.room, money.is_whole) == (Decimal("384.40"),) * 2 + (True,)
    assert _said_of(order).came_back == Decimal("0")
    said = _said_of(refund)
    assert (said.money.amount, said.money.room) == (Decimal("350.00"), Decimal("270.00"))
    assert (said.came_back, said.past) == (Decimal("34.40"), Decimal("0"))


def test_what_was_bought_straight_from_it_is_not_there(seed_user, unplanned):
    """$20.00 at the hardware store, put in the envelope itself: 350 - 20 = $330.00."""
    spend_on_payday(unplanned, "20.00")
    row = bought_once(seed_user, unplanned.pay_period, "Tires", planned="80.00")

    assert _said_of(row).money == MoneyThere(
        unplanned.payday, Decimal("350.00"), Decimal("330.00"), is_open=True,
    )


def test_money_carried_into_it_is_there(seed_user, seed_periods_today):
    """All of last paycheck's $350.00 carried on: 350 + 350 = $700.00, and all of it is there."""
    before, running = seed_periods_today[3:5]
    set_aside(seed_user, before, running)
    press_carry_forward(seed_user, before, running)

    row = bought_once(seed_user, running, "Tires", planned="80.00")

    money = _said_of(row).money
    assert (money.amount, money.room, money.is_whole) == (Decimal("700.00"),) * 2 + (True,)


def test_two_set_aside_in_one_paycheck_are_one_sum(seed_user, unplanned):
    """An older one archived with its $350.00 standing, and its successor's: $700.00.

    $80.00 is taken of the first and is given back, so all $700.00 is there for it.
    """
    unplanned.template.archive(display_today())
    set_aside(seed_user, unplanned.pay_period, name="Surprises")
    row = bought_once(seed_user, unplanned.pay_period, "Tires", planned="80.00")

    said = _said_of(row)

    assert (said.name, said.money.amount, said.money.room) == (
        "Surprises", Decimal("700.00"), Decimal("700.00"),
    )


def test_it_gives_back_what_the_others_would_have_taken(seed_user, unplanned):
    """Two of $350.00 again.  The tires take the first; the $750.00 order goes past the other.

    Without the tires the order takes both and goes 750 - 700 = $50.00 past them: nothing is
    there for the tires, where the row they came out of alone would say all $350.00 of it is.
    """
    unplanned.template.archive(display_today())
    set_aside(seed_user, unplanned.pay_period, name="Surprises")
    tires = bought_once(seed_user, unplanned.pay_period, "Tires", planned="350.00")
    bought_once(seed_user, unplanned.pay_period, "Order", planned="750.00")

    money = _said_of(tires).money

    assert (money.amount, money.room, money.over) == (
        Decimal("700.00"), Decimal("0"), Decimal("50.00"),
    )


@pytest.mark.parametrize("others, over_then_split", [
    ("80.00", ("0", "0", "34.40")),
    ("370.00", ("20.00", "20.00", "14.40")),
    ("384.40", ("34.40", "34.40", "0")),
    ("464.81", ("114.81", "34.40", "0")),
])
def test_what_a_refund_does_to_later_balances(seed_user, unplanned, others, over_then_split):
    """They rise by it as far as the others went past the money, and no further yet.

    *over_then_split* is how far that is, then what of the $34.40 raises them and what is left
    in the money.
    Held against the forecast itself: checking as the next paycheck begins, before the refund
    is written down and after.
    """
    bought_once(seed_user, unplanned.pay_period, "Order", planned=others)
    before = checking_after(seed_user, unplanned.pay_period)
    refund = bought_once(seed_user, unplanned.pay_period, "Refund", "-34.40")
    paid(refund)
    db.session.commit()

    said = _said_of(refund)

    over, at_once, into_it = (Decimal(figure) for figure in over_then_split)
    assert said.money.over == over
    assert (said.came_back_at_once, said.came_back_into_it) == (at_once, into_it)
    assert checking_after(seed_user, unplanned.pay_period) - before == at_once


class TestPaidAndClosed:
    """What it came to once it is paid, and money that has gone back."""

    def test_a_bill_before_and_after_it_is_paid(self, seed_user, unplanned):
        """Planned at $50.00 and paid at $65.00: the $65.00 is what it came to."""
        row = bought_once(seed_user, unplanned.pay_period, "Repair", is_envelope=False)
        planned = _said_of(row)
        assert (planned.comes_to, planned.is_paid) == (Decimal("50.00"), False)

        paid(row, amount=Decimal("65.00"))
        db.session.commit()

        after = _said_of(row)
        assert (after.comes_to, after.is_paid) == (Decimal("65.00"), True)

    def test_it_is_closed_with_some_left(self, seed_user, unplanned):
        """$80.00 came out before it closed: $350.00 was there for it, and none is now."""
        row = bought_once(seed_user, unplanned.pay_period, "Tires", "80.00", planned="80.00")
        paid(unplanned)
        db.session.commit()

        assert _said_of(row).money == MoneyThere(
            unplanned.payday, Decimal("350.00"), Decimal("350.00"), is_open=False,
        )


class TestWhoseMoneyItIs:
    """The paycheck it is spent from, which it need not be in."""

    def test_one_that_moved_on_unpaid(self, seed_user, seed_periods_today):
        """A $100.00 repair of last paycheck's, carried forward: last paycheck's money is named.

        That $350.00 is closed, its other $250.00 carried on.
        """
        before, running = seed_periods_today[3:5]
        set_aside(seed_user, before, running)
        repair = bought_once(seed_user, before, "Repair", planned="100.00", is_envelope=False)
        press_carry_forward(seed_user, before, running)
        assert repair.pay_period_id == running.id

        assert _said_of(repair).money == MoneyThere(
            before.start_date, Decimal("350.00"), Decimal("350.00"), is_open=False,
        )

    @pytest.mark.parametrize("paycheck", [3, 5])
    def test_a_paycheck_with_none(self, seed_user, seed_periods_today, unplanned, paycheck):
        """He sets money aside now, and this paycheck has none: he is told so."""
        period = seed_periods_today[paycheck]
        said = _said_of(bought_once(seed_user, period, "Tires", planned="80.00"))

        assert (said.name, said.money) == (
            unplanned.template.name, _none_in(period),
        )
        assert not said.money.is_there

    def test_one_on_a_card(self, seed_user, unplanned):
        """The card's payment pays it from checking, so it is asked like any other."""
        row = bought_once(
            seed_user, unplanned.pay_period, "Order", planned="60.00",
            account=add_card(seed_user),
        )

        assert _said_of(row).money.room == Decimal("350.00")


@pytest.mark.parametrize("paycheck, days_before, is_ahead", [
    pytest.param(4, 1, True, id="the day before its payday"),
    pytest.param(4, 0, False, id="on its payday"),
    pytest.param(3, -20, False, id="after its paycheck ended"),
])
def test_whether_it_was_added_before_its_paycheck_began(
    seed_user, seed_periods_today, *, paycheck, days_before, is_ahead,
):
    """A fact of the day it was added, whatever he has since said of it."""
    period = seed_periods_today[paycheck]
    set_aside(seed_user, period)
    row = bought_once(seed_user, period, "Tires", planned="80.00")
    added = period.start_date - timedelta(days=days_before)
    row.created_at = datetime(added.year, added.month, added.day, 17, tzinfo=timezone.utc)
    db.session.commit()

    said = _said_of(row)

    assert (said.is_ahead, said.answer) == (is_ahead, _COMES_OUT)


class TestWhichRowsAreNotAsked:
    """A page that says nothing of Unplanned."""

    def test_nobody_who_sets_nothing_aside(self, seed_user, seed_periods_today):
        """Every page is as it was."""
        row = bought_once(seed_user, seed_periods_today[4], "Tires", planned="80.00")

        assert _said_of(row) is None

    def test_an_archived_item_asks_where_it_still_stands_alone(
        self, seed_user, seed_periods_today, unplanned,
    ):
        """Its $350.00 of this paycheck can be used, and no other paycheck has any."""
        unplanned.template.archive(display_today())
        db.session.commit()
        here = bought_once(seed_user, unplanned.pay_period, "Tires", planned="80.00")
        before = bought_once(seed_user, seed_periods_today[3], "Paint", planned="80.00")

        assert _said_of(here).money.room == Decimal("350.00")
        assert _said_of(before) is None

    def test_one_on_savings(self, seed_user, unplanned):
        """Savings pays it, and no checking balance moves by it whatever it says."""
        row = bought_once(
            seed_user, unplanned.pay_period, "Sofa", planned="60.00",
            account=add_savings(seed_user),
        )

        assert _said_of(row) is None

    def test_income(self, seed_user, unplanned):
        """A refund cheque takes from nothing."""
        cheque = add_txn(
            db.session, seed_user, unplanned.pay_period, "Refund", "80.00", is_income=True,
        )
        db.session.commit()

        assert _said_of(cheque) is None

    def test_what_repeats(self, seed_user, unplanned):
        """Groceries, and the money set aside itself."""
        groceries = generate_row_of(envelope_item(seed_user), unplanned.pay_period)
        db.session.commit()

        assert (_said_of(groceries), _said_of(unplanned)) == (None, None)

    def test_one_that_repeats_now(self, seed_user, unplanned):
        """A tire rotation the schedule has taken in: what it said is of no matter."""
        row = bought_once(seed_user, unplanned.pay_period, "Tires", planned="80.00")
        made_to_repeat(row.template, EVERY_PERIOD)

        assert _said_of(row) is None

    def test_but_one_its_items_schedule_does_not_name_is(self, seed_user, unplanned):
        """Due the day before the schedule begins, it says what it said before."""
        row = bought_once(seed_user, unplanned.pay_period, "Tires", planned="80.00")
        before = _said_of(row)
        assert before is not None
        made_to_repeat(
            row.template, MONTHLY, starts_on=row.due_date + timedelta(days=1),
        )

        assert _said_of(row) == before

    def test_one_cancelled(self, seed_user, unplanned):
        """It costs nothing, so it takes nothing."""
        row = bought_once(
            seed_user, unplanned.pay_period, "Repair", planned="80.00", is_envelope=False,
        )

        assert _said_of(cancelled_by_hand(db.session, row)) is None


class TestAFormThatAddsOne:
    """What the expense will say once it is saved, before its amount is typed."""

    @pytest.mark.parametrize("paycheck, says", [
        pytest.param(3, _COMES_OUT, id="an ended paycheck"),
        pytest.param(4, _COMES_OUT, id="the running one"),
        pytest.param(5, _ON_TOP, id="one not begun"),
    ])
    def test_by_its_paycheck(self, seed_user, seed_periods_today, paycheck, says):
        """$120.00 of the $350.00 is spoken for: 350 - 120 = $230.00 is there."""
        period = seed_periods_today[paycheck]
        set_aside(seed_user, period)
        bought_once(seed_user, period, "Order", planned="120.00")

        said = _Form(seed_user["account"], period).says()

        assert (said.answer, said.drawn, said.is_ahead) == (says, says, says is _ON_TOP)
        assert (said.name, said.comes_to, said.is_paid) == ("Unplanned", None, False)
        assert said.money == MoneyThere(
            period.start_date, Decimal("350.00"), Decimal("230.00"), is_open=True,
        )

    @pytest.mark.parametrize("picked", list(OneTimeAnswerEnum))
    def test_an_answer_he_picked_is_kept(self, seed_user, unplanned, picked):
        """Beside the one it would say by itself, which the form sends back as drawn."""
        said = _Form(seed_user["account"], unplanned.pay_period).says(picked=picked)

        assert (said.answer, said.drawn) == (picked, _COMES_OUT)

    def test_a_paycheck_with_none(self, seed_user, seed_periods_today, unplanned):
        """The next one has nothing set aside."""
        said = _Form(seed_user["account"], seed_periods_today[5]).says()

        assert (said.name, said.money) == (
            unplanned.template.name, _none_in(seed_periods_today[5]),
        )

    def test_what_is_not_asked(self, seed_user, unplanned):
        """Income, whatever was picked before the type was changed, and an expense of savings."""
        period = unplanned.pay_period

        assert _Form(seed_user["account"], period).says(is_income=True, picked=_ON_TOP) is None
        assert _Form(add_savings(seed_user), period).says() is None

    def test_where_nothing_is_set_aside(self, seed_user, seed_periods_today):
        """The form is as it was."""
        assert _Form(seed_user["account"], seed_periods_today[4]).says() is None
