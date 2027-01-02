"""Each balance moves by a planned item the day its money moves, not the day it is due (step#1253).

:mod:`tests.test_services.test_balance_at.test_the_day_an_items_money_moves` holds which day that
is.  This holds that each balance reads it: checking's and savings', saved rows and dates no
paycheck is saved for alike, and what a loan still owes.  **One its owner put in another
paycheck stays in it**, and counts on that paycheck's nearest day.

The schedule is the ``seed_periods`` fixture unless a case says otherwise: ten saved biweekly
paychecks from Friday, 2026-01-02, the last from May 8 to May 21.  An item every month from Feb 1
is due on two Sundays, Feb 1 and Mar 1, then on Wednesday, Apr 1, and Friday, May 1; past the
saved paychecks on Monday, Jun 1, Wednesday, Jul 1 and Saturday, Aug 1.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.balance_at import (
    BalanceContext,
    balance_at,
    cash_daily_balance_series,
    loan_closing_date,
)
from tests._recurring_items import (
    empty_savings, every_row_of, monthly_bill, monthly_transfer, row_answering,
)
from tests._test_helpers import (
    LoanSpec, create_loan_account, create_transfer, rebuild_calendar,
)

_FEB_1 = date(2026, 2, 1)
_JAN_2 = date(2026, 1, 2)

#: The day each month's money moves from February to August, by which way the item goes.
_DAYS = {
    True: [
        date(2026, 1, 30), date(2026, 2, 27), date(2026, 4, 1), date(2026, 5, 1),
        date(2026, 6, 1), date(2026, 7, 1), date(2026, 7, 31),
    ],
    False: [
        date(2026, 2, 2), date(2026, 3, 2), date(2026, 4, 1), date(2026, 5, 1),
        date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 3),
    ],
}


def _moves(account, through, since=_JAN_2):
    """``{day: what *account* changes by}`` from the day after *since*, on a pass of that day."""
    db.session.commit()
    series = cash_daily_balance_series(
        account, BalanceContext.build(account.user_id, since), since, through,
    )
    days = list(series)
    return {
        today: series[today] - series[yesterday] for yesterday, today in zip(days, days[1:])
        if series[today] != series[yesterday]
    }


def _loan(seed_user):
    """A loan of $10,000.00 with no interest from Jan 2, due the 1st of each month."""
    return create_loan_account(seed_user, db.session, LoanSpec(
        name="Van Loan", principal=Decimal("10000.00"), rate=Decimal("0"), term=50,
        origination_date=_JAN_2, payment_day=1,
    ))


def _owed_either_side(loan, ctx, days):
    """``[(what *loan* owes the day before, what it owes that day)]`` for each of *days*."""
    return [
        (
            abs(balance_at(loan, ctx, day - timedelta(days=1))),
            abs(balance_at(loan, ctx, day)),
        )
        for day in days
    ]


@pytest.mark.usefixtures("seed_periods")
@pytest.mark.parametrize("before", [True, False])
class TestTheWayAnItemGoes:
    """Seven months of it, four of them saved rows and three past the last saved paycheck."""

    def test_a_bill_leaves_checking(self, seed_user, before):
        """$100.00 each time, and nothing on the closed day it is due."""
        bill = monthly_bill(seed_user, seed_user["account"], _FEB_1)
        bill.business_day_before = before
        assert _moves(seed_user["account"], date(2026, 8, 5)) == dict.fromkeys(
            _DAYS[before], Decimal("-100.00"),
        )

    def test_a_transfer_leaves_one_and_reaches_the_other_the_same_day(self, seed_user, before):
        """$200.00 out of checking and into savings."""
        savings = empty_savings(seed_user)
        monthly_transfer(seed_user, savings, _FEB_1).business_day_before = before
        assert _moves(seed_user["account"], date(2026, 8, 5)) == dict.fromkeys(
            _DAYS[before], Decimal("-200.00"),
        )
        assert _moves(savings, date(2026, 8, 5)) == dict.fromkeys(
            _DAYS[before], Decimal("200.00"),
        )

    def test_a_loan_is_paid_down_that_day_and_by_the_same_amount(self, seed_user, before):
        """$10,000.00 with no interest, paid $200.00 a month from Feb 1.

        Each payment takes $200.00 off what it owes on the day its own money moves: from
        $10,000.00 to $9,800.00 the first time and from $8,800.00 to $8,600.00 the seventh,
        three of them past the last saved paycheck.  The payoff is the last due day, whichever
        way the payments go.
        """
        loan = _loan(seed_user)
        monthly_transfer(seed_user, loan, _FEB_1).business_day_before = before
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, _JAN_2)

        assert _owed_either_side(loan, ctx, _DAYS[before]) == [
            (Decimal("10000.00"), Decimal("9800.00")),
            (Decimal("9800.00"), Decimal("9600.00")),
            (Decimal("9600.00"), Decimal("9400.00")),
            (Decimal("9400.00"), Decimal("9200.00")),
            (Decimal("9200.00"), Decimal("9000.00")),
            (Decimal("9000.00"), Decimal("8800.00")),
            (Decimal("8800.00"), Decimal("8600.00")),
        ]
        assert loan_closing_date(loan, ctx) == date(2030, 3, 1)


def test_a_loan_payment_nobody_gave_a_day_counts_from_its_payday(seed_user, seed_periods):
    """$200.00 put in the paycheck of Jan 30 to Feb 12 with no day: due Friday, Jan 30.

    So the loan owes $9,800.00 from Jan 30.  It was Feb 1, the loan's own day, on a
    transfer of no item until step#1188 (Decision of 2027-01-01 on that card).
    """
    loan = _loan(seed_user)
    create_transfer(
        seed_user, seed_user["account"], loan, seed_periods[2], Decimal("200.00"),
    )
    db.session.commit()
    ctx = BalanceContext.build(seed_user["user"].id, _JAN_2)
    assert _owed_either_side(loan, ctx, [date(2026, 1, 30)]) == [
        (Decimal("10000.00"), Decimal("9800.00")),
    ]


@pytest.mark.parametrize("saved", [4, 3, 2])
@pytest.mark.parametrize("due, before, leaves_on", [
    (date(2026, 1, 18), True, date(2026, 1, 16)), (date(2026, 1, 18), False, date(2026, 1, 20)),
    (date(2026, 1, 19), True, date(2026, 1, 16)), (date(2026, 1, 19), False, date(2026, 1, 20)),
])
def test_one_due_where_two_paychecks_meet_leaves_once_and_on_that_day(
    seed_user, saved, due, before, leaves_on,
):
    """Paid each Monday, Jan 19 a bank holiday: due that day, or the Sunday the last one ends.

    Before, it leaves Jan 12's paycheck on Friday, Jan 16.  After, it leaves Jan 19's on
    Tuesday.  With four paychecks saved it has a row, with two it has none, and with three the
    last saved one ends that Sunday, so it has one only where it goes before.
    """
    rebuild_calendar(seed_user["user"].id, date(2025, 12, 29), saved, 7)
    bill = monthly_bill(seed_user, seed_user["account"], due, before=before)
    assert _moves(seed_user["account"], date(2026, 1, 31)) == {leaves_on: Decimal("-100.00")}
    assert len(every_row_of(bill)) == {4: 1, 3: int(before), 2: 0}[saved]


@pytest.mark.parametrize("pays", ["a bill", "savings", "a loan"])
def test_the_balance_as_a_paycheck_ends_has_all_it_pays(seed_user, pays):
    """$100.00 due on Monday, Jan 19, a payday and a bank holiday, leaves on Friday, Jan 16.

    Two paychecks are saved, so Jan 12's, which pays it and ends on Sunday, Jan 18, is still to
    come.  Asked for that Sunday and nothing later, checking has it gone: due after the day asked
    about, and taken before it.
    """
    checking = seed_user["account"]
    rebuild_calendar(seed_user["user"].id, date(2025, 12, 29), 2, 7)
    if pays == "a bill":
        monthly_bill(seed_user, checking, date(2026, 1, 19), before=True)
    else:
        monthly_transfer(
            seed_user, _loan(seed_user) if pays == "a loan" else empty_savings(seed_user),
            date(2026, 1, 19), price="100.00", before=True,
        )
    held = [
        balance_at(checking, BalanceContext.build(seed_user["user"].id, _JAN_2), day)
        for day in (date(2026, 1, 15), date(2026, 1, 18))
    ]
    assert held[1] - held[0] == Decimal("-100.00")


@pytest.mark.parametrize("before", [True, False])
@pytest.mark.parametrize("put_in, counts_on", [
    (1, date(2026, 1, 29)), (3, date(2026, 2, 13)),
])
def test_one_its_owner_put_in_another_paycheck_counts_on_its_nearest_day(
    seed_user, seed_periods, before, put_in, counts_on,
):
    """Due Sunday, Feb 1, and put in Jan 16's paycheck, or in Feb 13's.

    Its money moves in Jan 30's, whichever way it goes, so it counts on the last day of the one,
    Jan 29, or on the first of the other.
    """
    bill = monthly_bill(seed_user, seed_user["account"], _FEB_1, before=before)
    row = row_answering(bill, _FEB_1)
    row.pay_period_id = seed_periods[put_in].id
    row.is_override = True
    assert _moves(seed_user["account"], date(2026, 2, 20)) == {counts_on: Decimal("-100.00")}


@pytest.mark.usefixtures("seed_periods")
def test_one_a_closed_bank_has_not_taken_yet_is_not_late_money(seed_user):
    """Due Sunday, Feb 1 and read that day: it leaves on Monday, not "tomorrow" by default.

    Read on Tuesday, Feb 3, still unpaid, it leaves on Feb 4: an unpaid bill never counts
    before tomorrow.
    """
    monthly_bill(seed_user, seed_user["account"], _FEB_1)
    assert _moves(seed_user["account"], date(2026, 2, 10), since=_FEB_1) == {
        date(2026, 2, 2): Decimal("-100.00"),
    }
    assert _moves(seed_user["account"], date(2026, 2, 10), since=date(2026, 2, 3)) == {
        date(2026, 2, 4): Decimal("-100.00"),
    }
