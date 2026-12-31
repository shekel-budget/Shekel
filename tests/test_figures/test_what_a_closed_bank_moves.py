"""What step#1253's module says a reading becomes once a closed bank takes a bill when it opens.

Graded as the runner asks it (:mod:`tests.figures.expect`), on made-up items and a made-up reading
of the version before, on Wednesday, January 7, 2026.  Paychecks come every other Friday from
January 2.  The banks are closed each weekend, and on Monday, January 19.
"""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import StatusEnum
from app.extensions import db
from tests._cadences import ANNUAL
from tests._cards import add_card, add_savings
from tests._held_clock import held_at
from tests._recurring_items import every_row_of, recurring_item
from tests._test_helpers import LoanSpec, add_txn, create_loan_account, create_transfer
from tests.test_figures._expecting import MODULES, expect

_SAYS = MODULES / "a_closed_bank_takes_a_bill_when_it_opens.py"
_TODAY = date(2026, 1, 7)
_JANUARY, _YEAR = "spending/month-2026-01", "spending/year-2026"
_TIMING = "hero/payment_timing"
_CALENDAR = "page/analytics/calendar"


@pytest.fixture(name="held", autouse=True)
def _held():
    """The day the reading is of, for the items made and for the module."""
    with held_at(_TODAY):
        yield


@pytest.fixture(name="checking")
def _checking(seed_user, seed_periods):
    """The figures every reading has: the reports' account, and its last paycheck's end."""
    account_id, last = seed_user["account"].id, seed_periods[-1].start_date + timedelta(days=13)
    return {
        f"{_JANUARY}/scope/account_id": str(account_id),
        f"cash/{account_id}/paycheck-end/{last}": "0.00",
    }


def _said(tmp_path, figures):
    """What the module makes of *figures*: each one that is not as it was."""
    done, written = expect(tmp_path, _SAYS.read_text(encoding="utf-8"), figures)

    assert done.returncode == 0, done.stderr
    became = json.loads(written.read_text(encoding="utf-8"))
    assert became.keys() == figures.keys()
    return {name: value for name, value in became.items() if value != figures[name]}


def _plan(side, amount):
    """What the reading says one side of a plan moves its account."""
    return {f"plan/{side}/held": amount, f"plan/{side}/counts": amount}


def _each_day(account, first, *amounts):
    """What the reading says *account* holds on *first* and each day after it."""
    return {
        f"cash/{account.id}/each-day/{first + timedelta(days=at)}": amount
        for at, amount in enumerate(amounts)
    }


def test_what_is_due_waits_for_the_bank(seed_user, seed_periods, checking, tmp_path):
    """Water, 40.00, is due Saturday the 10th and 500.00 comes in on Sunday: both move on Monday.

    So checking holds 1,000.00 till then: before, 960.00 on Saturday and 1,460.00 on Sunday.  Rent,
    900.00, due on the holiday, leaves on Tuesday the 20th.
    """
    first, second = seed_periods[:2]
    account = seed_user["account"]
    water = add_txn(db.session, seed_user, first, "Water", "40.00", due_date=date(2026, 1, 10))
    refund = add_txn(
        db.session, seed_user, first, "Refund", "500.00", due_date=date(2026, 1, 11),
        is_income=True,
    )
    rent = add_txn(db.session, seed_user, second, "Rent", "900.00", due_date=date(2026, 1, 19))
    db.session.commit()

    assert _said(tmp_path, {
        **checking,
        **_plan(f"row-{water.id}", "-40.00"), **_plan(f"row-{refund.id}", "500.00"),
        **_plan(f"row-{rent.id}", "-900.00"),
        **_each_day(account, date(2026, 1, 9), "1000.00", "960.00", "1460.00", "1460.00"),
        **_each_day(account, date(2026, 1, 18), "1460.00", "560.00", "560.00"),
    }) == {
        f"cash/{account.id}/each-day/2026-01-10": "1000.00",
        f"cash/{account.id}/each-day/2026-01-11": "1000.00",
        f"cash/{account.id}/each-day/2026-01-19": "1460.00",
    }


def test_a_transfer_waits_at_both_ends(seed_user, seed_periods, checking, tmp_path):
    """75.00 to Savings, due Saturday the 10th, leaves checking and arrives on Monday."""
    account, savings = seed_user["account"], add_savings(seed_user)
    saved = create_transfer(
        seed_user, account, savings, seed_periods[0], Decimal("75.00"), due_date=date(2026, 1, 10),
    )
    db.session.commit()
    friday = date(2026, 1, 9)

    assert _said(tmp_path, {
        **checking,
        **_plan(f"transfer-{saved.id}-on-{account.id}", "-75.00"),
        **_plan(f"transfer-{saved.id}-on-{savings.id}", "75.00"),
        **_each_day(account, friday, "1000.00", "925.00", "925.00", "925.00"),
        **_each_day(savings, friday, "200.00", "275.00", "275.00", "275.00"),
    }) == {
        f"cash/{account.id}/each-day/2026-01-10": "1000.00",
        f"cash/{account.id}/each-day/2026-01-11": "1000.00",
        f"cash/{savings.id}/each-day/2026-01-10": "200.00",
        f"cash/{savings.id}/each-day/2026-01-11": "200.00",
    }


def test_a_card_and_an_envelope_wait_for_no_bank(seed_user, seed_periods, checking, tmp_path):
    """Dues, 9.00 on a card, and Gas, 60.00 set aside, are due Saturday, beside a bill that waits.

    Checking drops by 60.00 and 40.00 before, so by the bill's 40.00 less now.  The card owes 9.00
    from Saturday, as it did.
    """
    saturday, visa = date(2026, 1, 10), add_card(seed_user)
    placed = {
        name: add_txn(
            db.session, seed_user, seed_periods[0], name, amount, due_date=saturday, **more,
        ).id for name, amount, more in (
            ("Water", "40.00", {}), ("Dues", "9.00", {"account": visa}),
            ("Gas", "60.00", {"is_envelope": True}),
        )
    }
    db.session.commit()
    checking_id = seed_user["account"].id

    assert _said(tmp_path, {
        **checking,
        **_plan(f"row-{placed['Water']}", "-40.00"), **_plan(f"row-{placed['Dues']}", "-9.00"),
        **_plan(f"row-{placed['Gas']}", "-60.00"),
        f"cash/{checking_id}/each-day/{saturday}": "900.00",
        f"balance/{visa.id}/{saturday}": "-9.00",
    }) == {f"cash/{checking_id}/each-day/{saturday}": "940.00"}


def test_a_loan_owes_what_it_did_until_its_payment_moves(
    seed_user, seed_periods, checking, tmp_path,
):
    """50.00 due Sunday, February 1 leaves on Monday: the loan owes 1,000.00 on Sunday still."""
    loan = create_loan_account(seed_user, db.session, LoanSpec(rate=Decimal("0.06000")))
    sent = create_transfer(
        seed_user, seed_user["account"], loan, seed_periods[2], Decimal("50.00"),
        due_date=date(2026, 2, 1),
    )
    db.session.commit()

    assert _said(tmp_path, {
        **checking,
        **_plan(f"transfer-{sent.id}-on-{seed_user['account'].id}", "-50.00"),
        **_plan(f"transfer-{sent.id}-on-{loan.id}", "50.00"),
        f"past/{loan.id}/2026-01-06/today": "-1000.00",
        f"loan/{loan.id}/2026-01-01/1/principal": "45.00",
        f"loan/{loan.id}/2026-01-01/1/interest": "5.00",
        f"balance/{loan.id}/2026-01-30": "-1000.00", f"balance/{loan.id}/2026-01-31": "-1000.00",
        f"balance/{loan.id}/2026-02-01": "-955.00", f"balance/{loan.id}/2026-02-02": "-955.00",
    }) == {f"balance/{loan.id}/2026-02-01": "-1000.00"}


def test_a_bill_paid_when_its_bank_opened_was_on_time(
    seed_user, seed_periods, checking, tmp_path,
):
    """Three bills: due Saturday the 3rd and paid Monday; due the 2nd and paid Monday; two early.

    Days early: -2, -3 and 2, so -1.00 on average.  The first was not late: 0, -3 and 2 is -1
    over three, -0.33.  The pages say it to a tenth.
    """
    for name, due, paid_on in (
        ("Water", date(2026, 1, 3), date(2026, 1, 5)),
        ("Rent", date(2026, 1, 2), date(2026, 1, 5)),
        ("Phone", date(2026, 1, 7), date(2026, 1, 5)),
    ):
        add_txn(
            db.session, seed_user, seed_periods[0], name, "40.00", due_date=due,
            status_enum=StatusEnum.DONE, settled_on=paid_on,
        )
    db.session.commit()
    page = "page/analytics/spending"
    before = {"paid_late": "2", "paid_on_time": "1", "total_bills_paid": "3"}
    became = {"paid_late": "1", "paid_on_time": "2"}

    assert _said(tmp_path, {
        **checking,
        **{f"{window}/{_TIMING}/{of}": said for window in (_JANUARY, _YEAR)
           for of, said in {**before, "avg_days_before_due": "-1.00"}.items()},
        f"{page}/opens-on": "month-2026-01", page: "120.00, 1.00, 88.00",
        f"{page}/month-2026-01": "120.00, 1.00, 88.00",
    }) == {
        **{f"{window}/{_TIMING}/{of}": said for window in (_JANUARY, _YEAR)
           for of, said in {**became, "avg_days_before_due": "-0.33"}.items()},
        page: "120.00, 0.30, 88.00", f"{page}/month-2026-01": "120.00, 0.30, 88.00",
    }


def _month(head, balances, drawn):
    """A month's page in whole dollars: its head, line and low mark, each day's cell, each item.

    *drawn* is each day's amounts, by its number.
    """
    cells = [
        amount for day, balance in enumerate(balances, 1)
        for amount in (*drawn.get(day, ()), balance)
    ]
    items = [amount for _, amounts in sorted(drawn.items()) for amount in amounts]
    return ", ".join([*head, *balances, "500.00", *cells, *items])


def _year(january, february, year):
    """A year's page: each month's in, out and what is left, then the year's."""
    return ", ".join([*january, *february, *["0.00"] * 30, *year])


def test_the_calendar_draws_a_bill_on_the_day_its_money_moves(
    seed_user, seed_periods, checking, tmp_path,
):
    """80.00 due Saturday, January 31 is February's, on Monday the 2nd.

    January, whose head says today's balance, in and out so far and to come, the end and the
    lowest, ends at 1,000.00.  February says its end, in, out and lowest.
    """
    account = seed_user["account"]
    bill = add_txn(
        db.session, seed_user, seed_periods[2], "Water", "80.00", due_date=date(2026, 1, 31),
    )
    db.session.commit()
    before = ["1000.00"] * 30 + ["920.00"]
    nothing = "0.00"
    drawn = _month(
        ["1000.00", nothing, nothing, nothing, "80.00", "920.00", "920.00"], before,
        {31: ["80.00"]},
    )
    still = _month(
        ["1000.00", nothing, nothing, nothing, nothing, "1000.00", "1000.00"],
        ["1000.00"] * 31, {},
    )

    assert _said(tmp_path, {
        **checking, **_plan(f"row-{bill.id}", "-80.00"),
        **_each_day(account, date(2026, 1, 1), *before, *["920.00"] * 28),
        f"{_CALENDAR}/opens-on": "month-2026-01", _CALENDAR: drawn,
        f"{_CALENDAR}/month-2026-01": drawn,
        f"{_CALENDAR}/month-2026-02": _month(
            ["920.00", nothing, nothing, "920.00"], ["920.00"] * 28, {},
        ),
        f"{_CALENDAR}/year-2026": _year(
            [nothing, "80.00", "-80.00"], [nothing] * 3, [nothing, "80.00", "-80.00"],
        ),
    }) == {
        f"cash/{account.id}/each-day/2026-01-31": "1000.00",
        f"cash/{account.id}/each-day/2026-02-01": "1000.00",
        _CALENDAR: still, f"{_CALENDAR}/month-2026-01": still,
        f"{_CALENDAR}/month-2026-02": _month(
            ["920.00", nothing, "80.00", "920.00"], ["1000.00"] + ["920.00"] * 27,
            {2: ["80.00"]},
        ),
        f"{_CALENDAR}/year-2026": _year(
            [nothing] * 3, [nothing, "80.00", "-80.00"], [nothing, "80.00", "-80.00"],
        ),
    }


def test_the_day_strip_draws_a_bill_after_what_a_card_takes(
    seed_user, seed_periods, checking, tmp_path,
):
    """Car, on checking, and Dues, on a card, are due Saturday: Dues comes first now."""
    saturday = date(2026, 1, 10)
    car = add_txn(db.session, seed_user, seed_periods[0], "Car", "50.00", due_date=saturday)
    dues = add_txn(
        db.session, seed_user, seed_periods[0], "Dues", "9.00", due_date=saturday,
        account=add_card(seed_user),
    )
    db.session.commit()
    pages = ("page/dashboard", "page/dashboard/pulse")

    assert _said(tmp_path, {
        **checking,
        f"plan/row-{car.id}/budgeted": "50.00", f"plan/row-{dues.id}/budgeted": "9.00",
        **dict.fromkeys(pages, "752.62, 50.00, 9.00, 402.62"),
    }) == dict.fromkeys(pages, "752.62, 9.00, 50.00, 402.62")


@pytest.mark.parametrize("today, points", [(_TODAY, 12), (date(2026, 12, 31), 11)])
def test_the_long_chart_holds_what_waits_past_its_paychecks_end(
    seed_user, seed_periods_52, tmp_path, today, points,
):
    """70.00 is due each New Year's Day, and the paycheck of December 31, 2036 ends on the next.

    So that point, the last, counts 70.00 more, in all and in the one band owned.  Nothing is owed.
    The points are today and each December 31 after it: twelve from January 7, 2026, and one fewer
    on December 31, 2026, whose own is today's.
    """
    account_id, last = seed_user["account"].id, date(2027, 12, 30)
    assert seed_periods_52[-1].start_date == last - timedelta(days=13)
    fee = recurring_item(seed_user, "bill", ANNUAL, date(2027, 1, 1), "70.00")
    [row_id] = every_row_of(fee)
    before = [f"{100 + point}.00" for point in range(points - 1)]
    pages = ("page/savings", "page/savings/cockpit")

    def _chart(at_the_end):
        """The page's text: a figure of its own, then what is held, twice, and what is owed."""
        held = [*before, at_the_end]
        return ", ".join(["5.00", *held, *held, *["0.00"] * points])

    with held_at(today):
        assert _said(tmp_path, {
            f"{_JANUARY}/scope/account_id": str(account_id),
            f"cash/{account_id}/paycheck-end/{last}": "0.00", **_plan(f"row-{row_id}", "-70.00"),
            **dict.fromkeys(pages, _chart("120.00")),
        }) == dict.fromkeys(pages, _chart("190.00"))


def test_a_calendar_that_does_not_draw_the_bill_ends_the_run(
    seed_user, seed_periods, checking, tmp_path,
):
    """January's page draws 81.00 where the bill is 80.00, so nothing is written."""
    bill = add_txn(
        db.session, seed_user, seed_periods[2], "Water", "80.00", due_date=date(2026, 1, 31),
    )
    db.session.commit()
    balances = ["1000.00"] * 30 + ["920.00"]

    done, written = expect(tmp_path, _SAYS.read_text(encoding="utf-8"), {
        **checking, **_plan(f"row-{bill.id}", "-80.00"),
        **_each_day(seed_user["account"], date(2026, 1, 1), *balances, "920.00"),
        f"{_CALENDAR}/month-2026-01": _month(
            ["1000.00", "0.00", "0.00", "0.00", "80.00", "920.00", "920.00"], balances,
            {31: ["81.00"]},
        ),
    })

    assert done.returncode == 1, done.stderr
    assert f"row-{bill.id} is not drawn on 2026-01-31" in done.stderr
    assert not written.exists()
