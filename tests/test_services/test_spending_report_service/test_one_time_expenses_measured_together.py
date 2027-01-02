"""A paycheck's one-time expenses are one surprise, against its Unplanned money (step#6129).

ruling#7575: an expense that comes out of the $350.00 set aside is no surprise of its own, and
the $350.00 is one by what they took of it, once it is closed.  Every figure is worked by hand
from what the case records, in the paycheck of January 2, 2026.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.enums import OneTimeAnswerEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.spending_report_service import SpendingWindow, compute_spending_report
from tests._cards import add_card
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._empty import EMPTY_LIST
from tests._events import paid
from tests._test_helpers import capture_sql_statements, freeze_today, made_to_repeat
from tests._unplanned import bought_once, set_aside
from tests.oracles.recurrence_baseline import EVERY_PERIOD, MONTHLY

from ._helpers import _month_of


@pytest.fixture(name="unplanned")
def _unplanned(seed_user, monthly_periods):
    """The $350.00 set aside in the first paycheck, still open."""
    _item, (row,) = set_aside(seed_user, monthly_periods[0])
    return row


def _closed(row):
    """Close *row*, as its paycheck's end does."""
    paid(row)
    db.session.commit()
    return row


def _asked(period, window=None):
    """The report of *period*, or of *window*, read afresh."""
    db.session.expire_all()
    return compute_spending_report(
        BalanceContext.build(period.user_id), window or _month_of(period), user_settings=None,
    )


def _listed(report):
    """``[(name, planned, went on, how far past)]`` of its surprises, in their order."""
    return [(s.name, s.estimated, s.actual, s.delta) for s in report.surprises.rows]


def _once(seed_user, period, name, planned, cost, **said):
    """An expense planned at *planned* and paid at *cost*."""
    row = bought_once(seed_user, period, name, planned=planned, is_envelope=False, **said)
    paid(row, amount=Decimal(cost))
    db.session.commit()
    return row


def test_they_are_one_surprise(seed_user, unplanned):
    """120 + 90 + 200 = $410.00 of $350.00: $60.00 over.

    The tires were planned at $50.00 and cost $200.00, which is nobody's surprise by itself.
    One was put on the card, which checking pays.  The $410.00 spent is still each one's own,
    and none of it is said to be spent on the $350.00.
    """
    period = unplanned.pay_period
    bought_once(seed_user, period, "Order", "120.00", planned="120.00")
    _once(seed_user, period, "Paint", "90.00", "90.00", account=add_card(seed_user))
    _once(seed_user, period, "Tires", "50.00", "200.00")
    _closed(unplanned)

    report = _asked(period)

    assert _listed(report) == [
        ("Unplanned", Decimal("350.00"), Decimal("410.00"), Decimal("60.00")),
    ]
    assert report.surprises.rows[0].payday == period.start_date
    assert (report.surprises.net, report.surprises.all_matched) == (Decimal("60.00"), False)
    assert report.hero.spent_total == Decimal("410.00")
    assert sum(group.amount for group in report.breakdown) == Decimal("410.00")


@pytest.mark.parametrize("back, spent, past", [
    ("-80.00", "0.00", "-350.00"),
    # 80 - 114.40 = -$34.40, which is 384.40 short of the $350.00.
    ("-114.40", "-34.40", "-384.40"),
])
def test_a_refund_of_its_own_is_counted_in_it(seed_user, unplanned, back, spent, past):
    """What Unplanned went on is all that was spent in the month, refunds taken off."""
    period = unplanned.pay_period
    paid(bought_once(seed_user, period, "Boots", "80.00"))
    paid(bought_once(seed_user, period, "Boots back", back))
    _closed(unplanned)

    report = _asked(period)

    assert _listed(report) == [
        ("Unplanned", Decimal("350.00"), Decimal(spent), Decimal(past)),
    ]
    assert report.surprises.net == Decimal(past)
    assert report.hero.spent_total == Decimal(spent)


def test_what_was_bought_straight_from_it_counts_too(seed_user, unplanned):
    """$20.00 bought in it and a $100.00 order: 120 - 350 = $230.00 under."""
    spend_on_payday(unplanned, "20.00")
    bought_once(seed_user, unplanned.pay_period, "Order", "100.00", planned="100.00")
    _closed(unplanned)

    assert _listed(_asked(unplanned.pay_period)) == [
        ("Unplanned", Decimal("350.00"), Decimal("120.00"), Decimal("-230.00")),
    ]


@pytest.mark.parametrize("answer", [OneTimeAnswerEnum.ON_TOP, OneTimeAnswerEnum.LEFT_OUT])
def test_one_on_top_of_it_is_its_own(seed_user, unplanned, answer):
    """A fence planned at $400.00 costs $450.00, beside a $340.00 order out of the $350.00.

    50 over and 10 under: the net is +$40.00, and the fence is named by its category.
    """
    period = unplanned.pay_period
    _once(seed_user, period, "Fence", "400.00", "450.00", answer=answer)
    bought_once(seed_user, period, "Order", "340.00", planned="340.00")
    _closed(unplanned)

    report = _asked(period)

    assert _listed(report) == [
        ("Fence", Decimal("400.00"), Decimal("450.00"), Decimal("50.00")),
        ("Unplanned", Decimal("350.00"), Decimal("340.00"), Decimal("-10.00")),
    ]
    assert [s.payday for s in report.surprises.rows] == [None, period.start_date]
    assert report.surprises.net == Decimal("40.00")


@pytest.mark.parametrize("cost, all_matched", [("50.00", True), ("65.00", False)])
def test_while_it_is_open_there_is_none(seed_user, unplanned, cost, all_matched):
    """Tires planned at $50.00, paid at that or at $65.00: neither is listed.

    The list is empty either way, and only the first may say everything matched.
    """
    _once(seed_user, unplanned.pay_period, "Tires", "50.00", cost)

    surprises = _asked(unplanned.pay_period).surprises

    assert surprises.rows == EMPTY_LIST
    assert (surprises.net, surprises.all_matched) == (Decimal("0"), all_matched)


def test_where_nothing_is_set_aside_each_is_its_own(seed_user, monthly_periods):
    """The next paycheck holds the money, and this one's $15.00 over is a surprise as before."""
    set_aside(seed_user, monthly_periods[1])
    _once(seed_user, monthly_periods[0], "Tires", "50.00", "65.00")

    report = _asked(monthly_periods[0])

    assert _listed(report) == [
        ("Tires", Decimal("50.00"), Decimal("65.00"), Decimal("15.00")),
    ]
    assert report.surprises.rows[0].payday is None


def test_one_that_repeats_now_is_its_own(seed_user, unplanned):
    """Bought once and the schedule's since: it is out of the $350.00, and back on the list."""
    tires = _once(seed_user, unplanned.pay_period, "Tires", "50.00", "65.00")
    made_to_repeat(tires.template, EVERY_PERIOD)
    _closed(unplanned)

    assert _listed(_asked(unplanned.pay_period)) == [
        ("Unplanned", Decimal("350.00"), Decimal("0"), Decimal("-350.00")),
        ("Tires", Decimal("50.00"), Decimal("65.00"), Decimal("15.00")),
    ]


def test_one_its_items_schedule_does_not_name_still_comes_out(seed_user, unplanned):
    """Bought the day before the schedule begins: $65.00 of the $350.00, so 285 under."""
    tires = _once(seed_user, unplanned.pay_period, "Tires", "50.00", "65.00")
    made_to_repeat(
        tires.template, MONTHLY, starts_on=tires.due_date + timedelta(days=1),
    )
    _closed(unplanned)

    assert _listed(_asked(unplanned.pay_period)) == [
        ("Unplanned", Decimal("350.00"), Decimal("65.00"), Decimal("-285.00")),
    ]


def test_one_paid_in_a_later_paycheck_counts_where_it_comes_out(
    seed_user, monthly_periods, monkeypatch,
):
    """A repair planned at $100.00, unpaid when its paycheck ended, is paid at $130.00 in the next.

    It is 130 - 350 = $220.00 under for the paycheck it comes out of, and nothing in the one it
    was paid in, whose own money is still open.
    """
    before, running = monthly_periods[3:5]
    freeze_today(monkeypatch, running.start_date)
    _item, (held, _next) = set_aside(seed_user, before, running)
    repair = bought_once(seed_user, before, "Repair", planned="100.00", is_envelope=False)
    press_carry_forward(seed_user, before, running)
    paid(repair, amount=Decimal("130.00"))
    db.session.commit()

    assert _listed(_asked(before)) == [
        (held.template.name, Decimal("350.00"), Decimal("130.00"), Decimal("-220.00")),
    ]
    assert _listed(_asked(running)) == EMPTY_LIST


def test_a_month_names_each_paychecks(seed_user, seed_periods):
    """Two paychecks of January, $10.00 and $20.00 over, told apart by their paydays."""
    first, second = seed_periods[:2]
    _item, rows = set_aside(seed_user, first, second)
    for row, amount in zip(rows, ("360.00", "370.00"), strict=True):
        bought_once(seed_user, row.pay_period, f"Order {amount}", amount, planned=amount)
        _closed(row)

    report = _asked(first, SpendingWindow(window_type="month", year=2026, month=1))

    assert [(s.payday, s.delta) for s in report.surprises.rows] == [
        (second.start_date, Decimal("20.00")), (first.start_date, Decimal("10.00")),
    ]


def test_twenty_are_read_as_two_are(seed_user, unplanned):
    """As many statements for twenty orders as for two: none is asked about by itself."""
    period = unplanned.pay_period

    def statements():
        """How many the report issues."""
        db.session.expire_all()
        ctx = BalanceContext.build(period.user_id)
        _report, issued = capture_sql_statements(
            lambda: compute_spending_report(ctx, _month_of(period), user_settings=None),
        )
        return len(issued)

    for number in range(2):
        _once(seed_user, period, f"Order {number}", "5.00", "6.00")
    of_two = statements()
    for number in range(2, 20):
        _once(seed_user, period, f"Order {number}", "5.00", "6.00")

    assert statements() == of_two
