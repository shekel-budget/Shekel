"""What each budget has really come to, beside the amount planned now (step#7650, task#7911).

``seed_periods_today`` puts today in paycheck 4 of 10, so 0 to 3 have ended, and with no bank
file they have finished.  An item that comes every paycheck comes 26 times a year.
"""

from datetime import timedelta
from decimal import Decimal
from itertools import pairwise

import pytest

from app import ref_cache
from app.enums import (
    LeftoverAnswerEnum,
    OneTimeAnswerEnum,
    TaxReturnKindEnum,
    TxnTypeEnum,
)
from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.budget_check import BudgetKind, Came, SameName, budget_check
from app.services.budget_rounds import RoundState
from app.services.one_time_average import one_time_average
from app.services.template_amount_service import open_next_series, set_amount
from app.utils.dates import add_months
from tests._budgets import (
    a_budget,
    came_round,
    cancelled,
    charged,
    checked,
    line_of,
    transfer_cancelled,
)
from tests._cadences import ANNUAL, EVERY_N_PERIODS
from tests._card_payments import cancel_payment
from tests._cards import add_card_with_its_payoff, add_savings
from tests._carried_envelopes import answer_from, press_carry_forward, spend_on_payday
from tests._empty import EMPTY_TUPLE
from tests._events import paid
from tests._statement_rows import an_import
from tests._tax_returns import tax_return_item
from tests._test_helpers import (
    capture_sql_statements,
    generate_row_of,
    make_income_template,
    make_transfer_template,
    one_off_row_of,
    repriced_by_the_owner,
    state_end,
)
from tests._unplanned import bought_once, set_aside


@pytest.fixture(name="two_years")
def _two_years(seed_schedule_at_cadence):
    """Sixty paychecks, today in the fifth: room for a yearly item's next round and the next."""
    return seed_schedule_at_cadence(14, num_periods=60)


_BILL = {"left_over": LeftoverAnswerEnum.UNPAID_UNTIL_PAID}
_KEEPS = {"left_over": LeftoverAnswerEnum.CARRIES_OVER}


def _bought(seed_user, periods, *spent, planned="100.00", name="Food", **said):
    """*name*, planned at *planned*, with each of *spent* bought in the paychecks in turn."""
    item = a_budget(seed_user, name, planned, **said)
    for period, amount in zip(periods, spent, strict=False):
        came_round(item, period, amount)
    return item


def _a_year_on(periods, years=1):
    """The paycheck of *periods* holding the day *years* after the first of them began."""
    day = add_months(periods[0].start_date, 12 * years)
    return max(
        (one for one in periods if one.start_date <= day), key=lambda one: one.start_date,
    )


def _amounts(line):
    """What each counted round of *line* came to."""
    return [one.amount for one in line.came]


class TestTheFigures:
    """The average, how often, and how far, beside the amount planned now."""

    def test_over(self, seed_user, seed_periods_today):
        """110, 120, 130 and 100 on $100.00: 115.00, over in 3 of 4, 15 x 26 = $390 a year."""
        _bought(seed_user, seed_periods_today, "110.00", "120.00", "130.00", "100.00")

        line = line_of(seed_user, "Food")

        assert line.average == Decimal("115.00")
        assert line.gap == Decimal("15.00")
        assert (line.is_over, line.is_off) == (True, True)
        assert (line.same_side, len(line.came)) == (3, 4)
        assert line.effect_in_a_year == Decimal("390.00")
        assert line.kind is BudgetKind.BOUGHT
        assert line.came[0] == Came(seed_periods_today[0].start_date, Decimal("110.00"))

    def test_under(self, seed_user, seed_periods_today):
        """40, 60, 110 and 90 on $100.00: 75.00, under in 3 of 4."""
        _bought(seed_user, seed_periods_today, "40.00", "60.00", "110.00", "90.00")

        line = line_of(seed_user, "Food")

        assert (line.average, line.gap) == (Decimal("75.00"), Decimal("-25.00"))
        assert (line.is_over, line.is_off, line.same_side) == (False, True, 3)

    @pytest.mark.parametrize("spent, is_off", [
        ("104.99", False), ("105.00", True), ("95.01", False), ("95.00", True),
        ("100.00", False),
    ])
    def test_off_is_from_5_percent(self, seed_user, seed_periods_today, spent, is_off):
        """Either way, and the line is among the rest until then."""
        _bought(seed_user, seed_periods_today, spent, spent)

        found = checked(seed_user)

        assert [line.is_off for line in found.off + found.rest] == [is_off]
        assert len(found.off) == is_off

    def test_the_largest_effect_in_a_year_first(self, seed_user, two_years):
        """$10 x 26 before $150 once a year, and $20 x 26 before both."""
        _bought(seed_user, two_years, "110.00", name="Gas")
        _bought(seed_user, two_years, "120.00", name="Food")
        _bought(
            seed_user, two_years, "250.00", name="Birthday", cadence=ANNUAL,
            starts_on=two_years[0].start_date,
        )

        assert [line.item.name for line in checked(seed_user).off] == [
            "Food", "Gas", "Birthday",
        ]

    def test_one_round_alone(self, seed_user, seed_periods_today):
        """100, 100, 100 and 180 average 120.00; without the 180 it is as planned.

        100, 130, 130 and 180 average 135.00, and without the 180, 120.00: still over.
        """
        _bought(seed_user, seed_periods_today, "100.00", "100.00", "180.00", "100.00")
        _bought(seed_user, seed_periods_today, "100.00", "130.00", "130.00", "180.00", name="Gas")
        _bought(seed_user, seed_periods_today, "180.00", "100.00", name="Toys")

        assert line_of(seed_user, "Food").alone == Came(
            seed_periods_today[2].start_date, Decimal("180.00"),
        )
        assert line_of(seed_user, "Gas").alone is None
        # Two rounds cannot say which of them is the odd one.
        assert line_of(seed_user, "Toys").alone is None

    def test_one_round_alone_against_the_others(self, seed_user, seed_periods_today):
        """80, 80 and 200 average 120.00, over; without the 200 it is 80.00, under."""
        _bought(seed_user, seed_periods_today, "80.00", "200.00", "80.00")

        assert line_of(seed_user, "Food").alone == Came(
            seed_periods_today[1].start_date, Decimal("200.00"),
        )


class TestThePlan:
    """What the next round will use, never the row's own."""

    def test_is_what_the_next_round_uses(self, seed_user, seed_periods_today):
        """Raised to $120.00 from the next payday, 120.00 is as planned today already."""
        item = _bought(seed_user, seed_periods_today, "120.00", "120.00")
        set_amount(item, Decimal("120.00"), effective_on=seed_periods_today[5].start_date)
        db.session.commit()

        line = line_of(seed_user, "Food")

        assert (line.planned.amount, line.gap) == (Decimal("120.00"), Decimal("0.00"))
        assert line.planned.due == seed_periods_today[5].start_date
        assert line.planned.set_on == seed_periods_today[5].start_date
        assert line.planned.a_year == Decimal("26")

    def test_is_not_todays_round(self, seed_user, seed_periods_today):
        """On paycheck 5's payday, which began at $100.00, 6's $120.00 is the next."""
        item = _bought(seed_user, seed_periods_today, "120.00")
        set_amount(item, Decimal("120.00"), effective_on=seed_periods_today[6].start_date)
        db.session.commit()

        planned = line_of(
            seed_user, "Food", as_of=seed_periods_today[5].start_date,
        ).planned

        assert (planned.amount, planned.due) == (
            Decimal("120.00"), seed_periods_today[6].start_date,
        )

    def test_is_not_the_amount_typed_over_a_row(self, seed_user, seed_periods_today):
        """A $140.00 bill typed over the row agrees with itself, and is 40.00 over the plan."""
        power = a_budget(seed_user, "Power", "100.00", **_BILL)
        row = generate_row_of(power, seed_periods_today[1])
        repriced_by_the_owner(row, "140.00")
        db.session.commit()
        paid(row, on=row.due_date)
        db.session.commit()

        assert line_of(seed_user, "Power").gap == Decimal("40.00")


class TestWhichRoundsCount:
    """A matter of what the figure depends on."""

    def test_what_is_bought_counts_whatever_was_planned(self, seed_user, seed_periods_today):
        """Raised from $100.00 to $120.00 at paycheck 2: all four say what food costs."""
        item = _bought(
            seed_user, seed_periods_today, "118.00", "122.00", "119.00", "121.00",
        )
        set_amount(item, Decimal("120.00"), effective_on=seed_periods_today[2].start_date)
        db.session.commit()

        assert line_of(seed_user, "Food").average == Decimal("120.00")
        assert len(line_of(seed_user, "Food").came) == 4

    def test_a_bill_counts_from_when_its_amount_was_set(self, seed_user, seed_periods_today):
        """$80.00 twice and then $100.00 twice, at $100.00 since paycheck 2: as planned."""
        phone = a_budget(seed_user, "Phone", "80.00", **_BILL)
        set_amount(phone, Decimal("100.00"), effective_on=seed_periods_today[2].start_date)
        db.session.commit()
        for period, amount in zip(
            seed_periods_today, ("80.00", "80.00", "100.00", "100.00"), strict=False,
        ):
            charged(phone, period, amount)

        line = line_of(seed_user, "Phone")

        assert line.kind is BudgetKind.BILL
        assert _amounts(line) == [Decimal("100.00"), Decimal("100.00")]
        assert (line.gap, line.is_off) == (Decimal("0.00"), False)

        set_amount(phone, Decimal("110.00"), effective_on=seed_periods_today[5].start_date)
        db.session.commit()

        assert line_of(seed_user, "Phone").average is None
        assert line_of(seed_user, "Phone").is_off is False

    def test_a_bill_charged_the_same_twice_running_has_a_price(
        self, seed_user, seed_periods_today,
    ):
        """90, 90, 104 and 104 on $100.00 average 97.00, as planned; its price is 104.00.

        4.00 x 26 = $104 a year.  Charged 100.00 in between it has none, and its average, 99.50,
        is as planned.
        """
        phone = a_budget(seed_user, "Phone", "100.00", **_BILL)
        rows = [
            charged(phone, period, amount) for period, amount in zip(
                seed_periods_today, ("90.00", "90.00", "104.00", "104.00"), strict=False,
            )
        ]

        line = line_of(seed_user, "Phone")

        assert (line.average, line.price) == (Decimal("97.00"), Decimal("104.00"))
        assert (line.comes_to, line.gap) == (Decimal("104.00"), Decimal("4.00"))
        assert (line.is_off, line.same_side, line.alone) == (True, 2, None)
        assert line.effect_in_a_year == Decimal("104.00")

        phone = a_budget(seed_user, "Water", "100.00", **_BILL)
        for row, amount in zip(rows, ("90.00", "104.00", "100.00", "104.00"), strict=True):
            charged(phone, row.pay_period, amount)

        assert line_of(seed_user, "Water").price is None
        assert line_of(seed_user, "Water").is_off is False

    def test_a_yearly_bills_price_is_a_year_old(self, seed_user, seed_schedule_at_cadence):
        """$120.00 a year apart is its price, though the year counted holds the second alone."""
        periods = seed_schedule_at_cadence(14, num_periods=60, periods_before=30)
        dues = a_budget(
            seed_user, "Dues", "100.00", cadence=ANNUAL, starts_on=periods[0].start_date, **_BILL,
        )
        charged(dues, periods[0], "120.00")
        assert line_of(seed_user, "Dues").price is None

        charged(dues, _a_year_on(periods), "120.00")

        line = line_of(seed_user, "Dues")
        assert (len(line.came), line.price) == (1, Decimal("120.00"))

    def test_a_bill_counts_none_of_its_schedule_before(self, seed_user, seed_periods_today):
        """Set to come at another rhythm, what one charge of the old one was says nothing."""
        phone = a_budget(seed_user, "Phone", "80.00", **_BILL)
        charged(phone, seed_periods_today[1], "80.00")
        open_next_series(phone)
        db.session.commit()

        assert line_of(seed_user, "Phone").came == EMPTY_TUPLE

    def test_a_bill_counts_once_it_is_paid_and_what_is_bought_once_the_files_say(
        self, seed_user, seed_periods_today,
    ):
        """Files stop on paycheck 3's first day: its food waits, and its phone bill does not."""
        _bought(seed_user, seed_periods_today, "90.00", "90.00", "90.00", "20.00")
        phone = a_budget(seed_user, "Phone", "40.00", **_BILL)
        charged(phone, seed_periods_today[3], "44.00")
        an_import(seed_user, declared=(
            seed_periods_today[0].start_date,
            seed_periods_today[3].start_date + timedelta(days=4),
        ))
        db.session.commit()

        assert _amounts(line_of(seed_user, "Food")) == [Decimal("90.00")] * 3
        assert _amounts(line_of(seed_user, "Phone")) == [Decimal("44.00")]
        assert checked(seed_user).counted_through == (
            seed_periods_today[3].start_date - timedelta(days=1)
        )

    def test_one_account_waits_for_the_files_of_another(self, seed_user, seed_periods_today):
        """Checking's reach past paycheck 3 and Savings' past 2: neither's budget counts 3.

        What is bought for either can be on the other.  Savings' books open in paycheck 0, so
        its own has 1 and 2 alone.
        """
        began = seed_periods_today[0].start_date
        savings = add_savings(seed_user, observed_on=began)
        _bought(seed_user, seed_periods_today, *["90.00"] * 4)
        _bought(seed_user, seed_periods_today[1:], *["40.00"] * 3, name="Pool", account=savings)
        for account, last in ((seed_user["account"], 4), (savings, 3)):
            an_import(seed_user, account, declared=(
                began, seed_periods_today[last].start_date + timedelta(days=4),
            ))
        db.session.commit()

        assert _amounts(line_of(seed_user, "Food")) == [Decimal("90.00")] * 3
        assert _amounts(line_of(seed_user, "Pool")) == [Decimal("40.00")] * 2
        assert checked(seed_user).counted_through == (
            seed_periods_today[3].start_date - timedelta(days=1)
        )

    def test_money_topped_up_counts_where_it_was_given_what_is_planned_now(
        self, seed_user, seed_periods_today,
    ):
        """Four rounds of $50.00, each spent or saved: raised to $75.00 none of them counts.

        Each came to 50.00, which would call $75.00 a third too high the day it is typed.
        """
        hers = _bought(
            seed_user, seed_periods_today, "50.00", "50.00", "50.00", "50.00",
            planned="50.00", name="Spending money", **_KEEPS,
        )
        assert line_of(seed_user, "Spending money").kind is BudgetKind.TOPPED_UP
        assert len(line_of(seed_user, "Spending money").came) == 4

        set_amount(hers, Decimal("75.00"), effective_on=seed_periods_today[5].start_date)
        db.session.commit()

        assert line_of(seed_user, "Spending money").came == EMPTY_TUPLE

    def test_money_topped_up_is_off_only_when_it_runs_over(self, seed_user, seed_periods_today):
        """Closed at 20 of $50.00 the rest went back: 35.00 on average, and not too high."""
        _bought(
            seed_user, seed_periods_today, "20.00", "50.00",
            planned="50.00", name="Hers", **_KEEPS,
        )
        _bought(
            seed_user, seed_periods_today, "70.00", "50.00",
            planned="50.00", name="His", **_KEEPS,
        )

        assert line_of(seed_user, "Hers").average == Decimal("35.00")
        assert line_of(seed_user, "Hers").is_off is False
        assert line_of(seed_user, "His").average == Decimal("60.00")
        assert line_of(seed_user, "His").is_off is True

    def test_what_was_saved_counts_only_where_money_builds_up(
        self, seed_user, seed_schedule_at_cadence,
    ):
        """$300.00 of clothes every five paychecks, 80.00 and then 120.00 spent, the rest kept.

        100.00 on average, 200.00 under in 2 of 2, though 220.00 and 400.00 went to the next.
        A third, with nothing spent and its 700.00 kept, is 0.00: 200 / 3 = 66.67.

        Hers, every paycheck: 20.00 and then 80.00 of $50.00, 30.00 saved in between, is 50.00
        each, as planned.
        """
        periods = seed_schedule_at_cadence(14, num_periods=40, periods_before=25)
        clothes = a_budget(
            seed_user, "Clothes", "300.00", cadence=EVERY_N_PERIODS, interval_n=5,
            starts_on=periods[0].start_date, **_KEEPS,
        )
        due = periods[:20:5]
        rows = [generate_row_of(clothes, period) for period in due]
        db.session.commit()
        for row, spent in zip(rows, ("80.00", "120.00"), strict=False):
            spend_on_payday(row, spent)
        for period, after in pairwise(due[:3]):
            press_carry_forward(seed_user, period, after)
        hers = a_budget(seed_user, "Hers", "50.00", **_KEEPS)
        for period, spent in zip(periods, ("20.00", "80.00"), strict=False):
            spend_on_payday(generate_row_of(hers, period), spent)
        for period, after in pairwise(periods[:3]):
            press_carry_forward(seed_user, period, after)

        line = line_of(seed_user, "Clothes")

        assert line.kind is BudgetKind.BOUGHT
        assert _amounts(line) == [Decimal("80.00"), Decimal("120.00")]
        assert (line.average, line.is_off, line.same_side) == (Decimal("100.00"), True, 2)
        assert _amounts(line_of(seed_user, "Hers")) == [Decimal("50.00"), Decimal("50.00")]

        press_carry_forward(seed_user, due[2], due[3])

        assert line_of(seed_user, "Clothes").average == Decimal("66.67")

    def test_what_was_saved_is_no_spending_once_the_rest_goes_back(
        self, seed_user, seed_periods_today,
    ):
        """$20.00 spent and 30.00 saved of $50.00 each time, then cut to $25.00 and sent back.

        20.00 is what it costs.  Counting what it saved would call $25.00 half of what it takes.
        """
        lunch = a_budget(seed_user, "Lunch", "50.00", **_KEEPS)
        rows = [generate_row_of(lunch, period) for period in seed_periods_today[:4]]
        db.session.commit()
        for row, (period, after) in zip(rows, pairwise(seed_periods_today[:4]), strict=False):
            spend_on_payday(row, "20.00")
            press_carry_forward(seed_user, period, after)
        assert _amounts(line_of(seed_user, "Lunch")) == [Decimal("50.00")] * 3

        answer_from(lunch, LeftoverAnswerEnum.BACK_TO_CHECKING, seed_periods_today[4])
        set_amount(lunch, Decimal("25.00"), effective_on=seed_periods_today[4].start_date)
        db.session.commit()

        line = line_of(seed_user, "Lunch")
        assert line.kind is BudgetKind.BOUGHT
        assert _amounts(line) == [Decimal("20.00")] * 3
        assert (line.gap, line.is_over) == (Decimal("-5.00"), False)

    def test_one_that_comes_seldom_is_no_top_up(self, seed_user, two_years):
        """Once a year, carried over: 30.00 of $90.00 is under, and still is at $80.00."""
        gift = _bought(
            seed_user, two_years[1:], "30.00", planned="90.00", name="Gift",
            cadence=ANNUAL, starts_on=two_years[1].start_date, **_KEEPS,
        )
        assert line_of(seed_user, "Gift").kind is BudgetKind.BOUGHT
        assert line_of(seed_user, "Gift").is_off is True

        set_amount(gift, Decimal("80.00"), effective_on=two_years[2].start_date)
        db.session.commit()

        assert line_of(seed_user, "Gift").gap == Decimal("-50.00")

    def test_one_still_open_waits(self, seed_user, seed_periods_today):
        """Paycheck 1's food was never closed, so what it came to is not known."""
        item = _bought(seed_user, seed_periods_today, "90.00")
        came_round(item, seed_periods_today[1], "10.00", closed=False)

        assert _amounts(line_of(seed_user, "Food")) == [Decimal("90.00")]

    def test_what_comes_seldom_keeps_its_last_time(self, seed_user, seed_schedule_at_cadence):
        """Once a year, 80.00 and then 120.00 on $90.00: 120.00, until the next is finished.

        Read first on the day the last year stops holding its paycheck, which the next is in.
        """
        periods = seed_schedule_at_cadence(14, num_periods=84, periods_before=56)
        began = periods[0].start_date
        gift = _bought(
            seed_user, periods, "80.00", planned="90.00", name="Gift", cadence=ANNUAL,
            starts_on=began,
        )
        came_round(gift, _a_year_on(periods), "120.00")
        came_round(gift, _a_year_on(periods, years=2), "95.00")

        line = line_of(seed_user, "Gift", as_of=add_months(began, 24) + timedelta(days=1))

        assert line.came == (Came(add_months(began, 12), Decimal("120.00")),)
        assert (line.is_off, line.gap) == (True, Decimal("30.00"))
        assert _amounts(line_of(seed_user, "Gift")) == [Decimal("95.00")]

    def test_a_yearly_bill_keeps_its_last_time_since_its_amount_was_set(
        self, seed_user, two_years,
    ):
        """60.00 on $55.00 a year ago and more; once it is raised to $60.00, none."""
        began = two_years[0].start_date
        dues = a_budget(seed_user, "Dues", "55.00", cadence=ANNUAL, starts_on=began, **_BILL)
        charged(dues, two_years[0], "60.00")
        later = add_months(began, 12) + timedelta(days=1)

        assert _amounts(line_of(seed_user, "Dues", as_of=later)) == [Decimal("60.00")]

        set_amount(dues, Decimal("60.00"), effective_on=two_years[20].start_date)
        db.session.commit()

        assert line_of(seed_user, "Dues", as_of=later).came == EMPTY_TUPLE

    def test_none_from_before_the_last_year(self, seed_user, two_years):
        """Read a year after paycheck 1 began: 0's 500.00 is out, and 1's 90.00 is in."""
        _bought(seed_user, two_years, "500.00", "90.00")

        line = line_of(seed_user, "Food", as_of=add_months(two_years[1].start_date, 12))

        assert _amounts(line) == [Decimal("90.00")]


class TestRoundsNothingCameOf:
    """Counted beside the average, and never in it."""

    def test_are_beside_the_average(self, seed_user, seed_periods_today):
        """80, one cancelled, one closed with nothing, 100: 90.00 over two, two skipped."""
        item = _bought(seed_user, seed_periods_today, "80.00")
        cancelled(came_round(item, seed_periods_today[1], closed=False))
        came_round(item, seed_periods_today[2])
        came_round(item, seed_periods_today[3], "100.00")

        line = line_of(seed_user, "Food")

        assert (line.average, len(line.came)) == (Decimal("90.00"), 2)
        assert line.skips == (2, (), True)

    def test_the_last_two_name_it(self, seed_user, seed_periods_today):
        """One cancelled is a line of its own still, and the second names it, at its amount."""
        item = _bought(seed_user, seed_periods_today, "80.00", "120.00")
        cancelled(came_round(item, seed_periods_today[2], closed=False))

        assert checked(seed_user).cancelled == EMPTY_TUPLE
        assert line_of(seed_user, "Food").skips == (1, (RoundState.CANCELLED,), True)

        came_round(item, seed_periods_today[3])
        found = checked(seed_user)

        [named] = found.cancelled
        assert (named.item.name, named.schedule) == ("Food", "Every paycheck")
        assert (named.amount, named.in_a_row) == (
            Decimal("100.00"), (RoundState.CANCELLED, RoundState.UNUSED),
        )
        assert found.off + found.rest == EMPTY_TUPLE

    def test_two_years_running_name_a_yearly_one(self, seed_user, two_years):
        """Its last two rounds are a year apart, and the first is in no paycheck of this year."""
        began = two_years[0].start_date
        gift = a_budget(seed_user, "Gift", "90.00", cadence=ANNUAL, starts_on=began)
        for period in (two_years[0], _a_year_on(two_years)):
            cancelled(came_round(gift, period, closed=False))

        found = checked(seed_user, as_of=add_months(began, 12) + timedelta(days=1))

        assert [(one.item.name, one.in_a_row) for one in found.cancelled] == [
            ("Gift", (RoundState.CANCELLED,) * 2),
        ]

    def test_one_from_before_the_last_year_is_not_counted_in_it(self, seed_user, two_years):
        """A yearly gift cancelled over a year ago, and waited for this time."""
        began = two_years[0].start_date
        gift = a_budget(seed_user, "Gift", "90.00", cadence=ANNUAL, starts_on=began)
        cancelled(came_round(gift, two_years[0], closed=False))

        line = line_of(seed_user, "Gift", as_of=add_months(began, 12) + timedelta(days=1))

        assert line.skips == (0, (RoundState.CANCELLED,), False)

    def test_a_transfer_is_named_too(self, seed_user, seed_periods_today):
        """$200.00 to savings, cancelled twice running; once says nothing."""
        savings = add_savings(seed_user, observed_on=seed_periods_today[0].start_date)
        saved = make_transfer_template(db.session, seed_user, savings)
        transfer_cancelled(saved, seed_periods_today[2])
        assert checked(seed_user).cancelled == EMPTY_TUPLE

        transfer_cancelled(saved, seed_periods_today[3])

        [named] = checked(seed_user).cancelled
        assert (named.item, named.amount, named.in_a_row, named.same_name) == (
            saved, Decimal("200.00"), (RoundState.CANCELLED,) * 2, None,
        )

    def test_a_cards_payment_is_not(self, seed_user, seed_periods_today):
        """What it asks is the card's to say, and one cancelled is asked again with the next."""
        add_card_with_its_payoff(seed_user, added_on=seed_periods_today[0].start_date)
        db.session.commit()
        for payment in db.session.query(Transfer).filter(
            Transfer.pay_period_id.in_([period.id for period in seed_periods_today[1:4]]),
        ):
            cancel_payment(payment)

        assert checked(seed_user).cancelled == EMPTY_TUPLE


class TestOneTimeItemsOfItsName:
    """Named with what they came to, and no part of the average."""

    def test_are_named(self, seed_user, seed_periods_today):
        """Two bought for 15.00 and 7.50.

        Not one nothing was spent on, one of nearly its name, or $60.00 somebody paid for food.
        """
        _bought(seed_user, seed_periods_today, "90.00")
        bought_once(seed_user, seed_periods_today[1], "Food", "15.00")
        bought_once(seed_user, seed_periods_today[2], "Food", "9.50", "-2.00")
        bought_once(seed_user, seed_periods_today[2], "Food")
        bought_once(seed_user, seed_periods_today[2], "Food for the dog", "30.00")
        paid(one_off_row_of(
            seed_periods_today[2], name="Food", amount="60.00",
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.INCOME),
        ))
        db.session.commit()

        line = line_of(seed_user, "Food")

        assert line.same_name == SameName(2, Decimal("22.50"))
        assert line.average == Decimal("90.00")

    def test_one_in_the_repeating_items_own_row_is_counted(
        self, seed_user, seed_periods_today,
    ):
        """One name is one item (step#6532), so 7.50 more of Food is in its row: still one-time.

        The 90.00 it comes to each time is the schedule's rounds alone.
        """
        food = _bought(seed_user, seed_periods_today, "90.00", "90.00")
        bought_once(seed_user, seed_periods_today[1], "Food", "7.50")
        assert {row.name for row in food.transactions} == {"Food"}
        assert db.session.query(TransactionTemplate).filter_by(name="Food").count() == 1

        line = line_of(seed_user, "Food")

        assert line.same_name == SameName(1, Decimal("7.50"))
        assert line.average == Decimal("90.00")

    def test_are_of_the_last_year(self, seed_user, two_years):
        """Read a year after paycheck 1 began: 0's 15.00 is out, and 1's 7.50 is in."""
        _bought(seed_user, two_years[1:], "90.00")
        bought_once(seed_user, two_years[0], "Food", "15.00")
        bought_once(seed_user, two_years[1], "Food", "7.50")

        line = line_of(seed_user, "Food", as_of=add_months(two_years[1].start_date, 12))

        assert line.same_name == SameName(1, Decimal("7.50"))

    def test_none_says_nothing(self, seed_user, seed_periods_today):
        """An item with none of its name."""
        _bought(seed_user, seed_periods_today, "90.00")

        assert line_of(seed_user, "Food").same_name is None


class TestTheMoneySetAside:
    """The line of what is set aside for one-time expenses (ruling#7921)."""

    def test_is_its_forms_own_average(self, seed_user, seed_periods_today):
        """$60.00 a paycheck; 200, 30 and nothing twice: 57.50, more than 60 in 1 of 4.

        What he left out is out of it, and what was on top is in it.
        """
        set_aside(seed_user, *seed_periods_today[:5], amount="60.00")
        bought_once(seed_user, seed_periods_today[0], "Tire", "200.00")
        bought_once(
            seed_user, seed_periods_today[1], "Fine", "30.00", answer=OneTimeAnswerEnum.ON_TOP,
        )
        bought_once(
            seed_user, seed_periods_today[1], "Roof", "900.00",
            answer=OneTimeAnswerEnum.LEFT_OUT,
        )

        line = line_of(seed_user, "Unplanned")

        assert line.kind is BudgetKind.ONE_TIME
        assert line.average == Decimal("57.50")
        assert line.average == one_time_average(
            seed_user["account"], BalanceContext.build(seed_user["user"].id),
        ).figure
        assert line.planned.amount == Decimal("60.00")
        assert _amounts(line) == [
            Decimal("200.00"), Decimal("30.00"), Decimal("0"), Decimal("0"),
        ]

    def test_is_over_the_last_year(self, seed_user, two_years):
        """Read a year after paycheck 1 began: 0's 500.00 is out, and 26.00 over 26 is 1.00."""
        set_aside(seed_user, two_years[4], amount="60.00")
        bought_once(seed_user, two_years[0], "Roof", "500.00")
        bought_once(seed_user, two_years[1], "Tire", "26.00")

        line = line_of(seed_user, "Unplanned", as_of=add_months(two_years[1].start_date, 12))

        assert (line.average, len(line.came)) == (Decimal("1.00"), 26)

    def test_over(self, seed_user, seed_periods_today):
        """$20.00 a paycheck and 90.00 in one of four: 22.50, more than 20 in 1 of 4."""
        set_aside(seed_user, seed_periods_today[4], amount="20.00")
        bought_once(seed_user, seed_periods_today[2], "Tire", "90.00")

        line = line_of(seed_user, "Unplanned")

        assert (line.average, line.is_off, line.same_side) == (Decimal("22.50"), True, 1)
        assert line.effect_in_a_year == Decimal("65.00")


class TestWhatIsListed:
    """A live expense that repeats, has come round and has an amount to change."""

    def test_not_these(self, seed_user, two_years):
        """One archived, one that has ended, one still to come, income, and taxes owed."""
        today = two_years[4].start_date
        _bought(seed_user, two_years, "90.00", name="Archived").archived_on = today
        ended = _bought(seed_user, two_years, "90.00", name="Ended")
        state_end(ended.recurrence_rule, end_date=today)
        a_budget(
            seed_user, "To come", "90.00", cadence=ANNUAL, starts_on=two_years[6].start_date,
        )
        paid(generate_row_of(make_income_template(db.session, seed_user), two_years[1]))
        owed = tax_return_item(
            seed_user, TaxReturnKindEnum.FEDERAL, two_years[1].start_date,
            txn_type=TxnTypeEnum.EXPENSE,
        )
        paid(owed.transactions[0], amount=Decimal("80.00"))
        _bought(seed_user, two_years, "90.00")
        db.session.commit()

        found = checked(seed_user)

        assert [line.item.name for line in found.off + found.rest] == ["Food"]

    @pytest.mark.usefixtures("seed_periods_today")
    def test_nothing_for_an_owner_with_no_budget(self, seed_user):
        """Empty lists, and no day counted through."""
        found = checked(seed_user)

        assert (found.off, found.rest, found.cancelled) == ((), (), ())
        assert found.counted_through is None

    def test_no_one_elses(self, seed_user, seed_periods_today, second_user):
        """Another owner's pass holds none of it."""
        _bought(seed_user, seed_periods_today, "90.00")

        found = budget_check(BalanceContext.build(second_user["user"].id))

        assert found.off + found.rest == EMPTY_TUPLE

    def test_one_open_for_the_first_time(self, seed_user, seed_periods_today):
        """It is a line with nothing counted, and nothing has come until something is bought."""
        item = a_budget(seed_user, "Food", "90.00")
        row = came_round(item, seed_periods_today[4], closed=False)

        line = line_of(seed_user, "Food")

        assert (line.came, line.average, line.gap) == ((), None, Decimal("0"))
        assert line.skips == (0, (), False)

        spend_on_payday(row, "20.00")

        assert line_of(seed_user, "Food").came == EMPTY_TUPLE
        assert line_of(seed_user, "Food").skips == (0, (), True)


def test_more_budgets_cost_no_more_reads(seed_user, seed_periods_today):
    """Six items are read in as many statements as two of them."""
    user_id = seed_user["user"].id
    items = [
        _bought(seed_user, seed_periods_today, "110.00", "90.00", "95.00", "130.00", name=name)
        for name in ("Food", "Gas", "Toys", "Books", "Shoes", "Plants")
    ]
    some = [item.id for item in items[2:]]

    def reads(archived_on):
        """``(lines, statements run)`` with four archived that day, the session holding nothing."""
        for item_id in some:
            db.session.get(TransactionTemplate, item_id).archived_on = archived_on
        db.session.commit()
        db.session.expunge_all()
        found, statements = capture_sql_statements(
            lambda: budget_check(BalanceContext.build(user_id)),
        )
        return len(found.off + found.rest), len(statements)

    few = reads(seed_periods_today[4].start_date)

    assert few[0] == 2
    assert reads(None) == (6, few[1])
