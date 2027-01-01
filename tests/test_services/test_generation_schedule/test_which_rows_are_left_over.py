"""A row is left over by the paycheck that first funded it, or by the one it sits in.

task#5092 and task#6722 (**ruling#4960** and **ruling#5109**).  What an edit's pass does with the
answer is ``tests/test_routes/test_which_row_is_left_over.py``'s; this grades the question,
at the two ends of the owner's schedule no route reaches with such a row included.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from tests._recurring_items import monthly_bill, recurring_item, row_answering
from tests._test_helpers import leftover_answer_for, rebuild_calendar
from tests.oracles.recurrence_baseline import EVERY_PERIOD

#: Inside the paycheck of Feb 13, so an edit from this day fills that one and every later
#: one, and no earlier one.
_FEB_14 = date(2026, 2, 14)


def _left_over(seed_user, first, due, effective_from, sits_on=_FEB_14):
    """What a pass from *effective_from* says of a row first due *first* and due *due*.

    It sits in the paycheck covering *sits_on*, Feb 14's open one unless a case says.
    """
    ctx = BalanceContext.build(seed_user["user"].id)
    row = Transaction(
        first_due_on=first, stated_due_date=due,
        pay_period_id=ctx.calendar().period_containing(sits_on).period_id,
    )
    return GenerationSchedule.for_pass(ctx).is_left_over(row, effective_from)


@pytest.mark.usefixtures("seed_periods")
class TestWhichRowsAreLeftOver:
    """``seed_periods``' paydays run from Jan 2 every two weeks, the last paycheck to May 21."""

    @pytest.mark.parametrize("first, due, answer", [
        # The last day of Jan 30's paycheck, which has ended, and the first of Feb 13's.
        (date(2026, 2, 12), date(2026, 2, 12), True),
        (date(2026, 2, 13), date(2026, 2, 13), False),
        # The day it was FIRST due answers, wherever a card or a later edit has put it.
        (date(2026, 1, 20), date(2026, 2, 14), True),
        (date(2026, 2, 13), date(2026, 1, 20), False),
        # No repeat wrote it: its own date stands for that day.
        (None, date(2026, 1, 20), True),
        (None, date(2026, 2, 20), False),
        # Before the first payday no pass ever writes; past the last, an extension will.
        (date(2025, 12, 31), date(2026, 2, 14), True),
        (date(2026, 5, 22), date(2026, 2, 14), False),
    ])
    def test_an_edit_from_feb_14(self, seed_user, first, due, answer):
        """Each day beside what a pass that writes from Feb 14 on says of its row."""
        assert _left_over(seed_user, first, due, _FEB_14) is answer

    @pytest.mark.parametrize("sits_on, answer", [
        # Jan 30's paycheck, which ended Feb 12, and Feb 13's.
        (date(2026, 2, 12), True),
        (date(2026, 2, 13), False),
    ])
    def test_one_its_owner_moved(self, seed_user, sits_on, answer):
        """Due Mar 10, an open paycheck's day: left over where it sits in an ended one."""
        mar_10 = date(2026, 3, 10)
        assert _left_over(seed_user, mar_10, mar_10, _FEB_14, sits_on) is answer

    @pytest.mark.parametrize("first, answer", [
        (date(2026, 1, 2), False),
        # New Year's Day: the bank takes it on the first payday, so that paycheck pays it.
        (date(2026, 1, 1), False),
        (date(2025, 12, 31), True),
    ])
    def test_a_pass_with_no_bound(self, seed_user, first, answer):
        """It fills every saved paycheck, so nothing but a day before them all is left over."""
        assert _left_over(seed_user, first, first, None) is answer


@pytest.mark.parametrize("due", [date(2026, 1, 18), date(2026, 1, 19)])
@pytest.mark.parametrize("before, answer", [(True, True), (False, False)])
def test_one_due_on_a_closed_day_is_asked_of_the_paycheck_that_pays_it(
    seed_user, due, before, answer,
):
    """Paid each Monday, an edit from Jan 19, a payday and a bank holiday, fills its paycheck.

    Due that day or the Sunday before it, a bill that goes before left Jan 12's on Friday, Jan
    16: that one has ended, though the row is moved into Jan 19's here.  One that goes after
    leaves Jan 19's on Tuesday, so the edit fills the paycheck it is in.
    """
    paychecks = rebuild_calendar(seed_user["user"].id, date(2025, 12, 29), 6, 7)
    row = row_answering(
        monthly_bill(seed_user, seed_user["account"], due, before=before), due,
    )
    row.pay_period_id = paychecks[3].id
    schedule = GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id))
    assert paychecks[3].start_date == date(2026, 1, 19)
    assert schedule.is_left_over(row, date(2026, 1, 19)) is answer


@pytest.mark.parametrize("due, before, answer", [
    (date(2026, 1, 18), False, True), (date(2026, 1, 19), True, False),
])
def test_an_envelope_due_on_a_closed_day_is_asked_of_the_paycheck_of_that_day(
    seed_user, due, before, answer,
):
    """Money set aside is not taken on one day: the case above, its answers the other way round.

    Due Sunday, Jan 18, it is Jan 12's, which has ended.  Due Monday, Jan 19, it is that day's.
    """
    paychecks = rebuild_calendar(seed_user["user"].id, date(2025, 12, 29), 6, 7)
    groceries = monthly_bill(seed_user, seed_user["account"], due, before=before)
    groceries.leftover_answer_id = leftover_answer_for(is_envelope=True)
    db.session.commit()
    row = row_answering(groceries, due)
    row.pay_period_id = paychecks[3].id
    schedule = GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id))
    assert schedule.is_left_over(row, date(2026, 1, 19)) is answer


@pytest.mark.parametrize("kind", ["bill", "transfer"])
def test_one_every_paycheck_is_asked_of_its_own(seed_user, kind):
    """Due on Jan 19's payday, a bank holiday, and going before: it is that paycheck's still."""
    rebuild_calendar(seed_user["user"].id, date(2025, 12, 29), 6, 7)
    item = recurring_item(seed_user, kind, EVERY_PERIOD, date(2025, 12, 29), "100.00")
    item.business_day_before = True
    db.session.commit()
    schedule = GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id))
    assert [
        schedule.is_left_over(row_answering(item, due), date(2026, 1, 19))
        for due in (date(2026, 1, 12), date(2026, 1, 19))
    ] == [True, False]
