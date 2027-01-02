"""The days whose records file under some paychecks: the filing rule turned round (step#6537).

Over ``BIWEEKLY``, four paychecks of two weeks from 2026-01-02, ids 10 to 13.
"""

from datetime import date, timedelta

import pytest

from app.services.pay_calendar import days_filed_under

from ._helpers import SHAPES, WITH_INTERIOR_UNSAVED, calendar, calendar_over


@pytest.mark.parametrize("asked, first, last", [
    ({11}, date(2026, 1, 16), date(2026, 1, 29)),
    ({11, 12}, date(2026, 1, 16), date(2026, 2, 12)),
    ({10}, date.min, date(2026, 1, 15)),
    ({13}, date(2026, 2, 13), date.max),
    ({10, 13}, date.min, date.max),
    ({12, 99}, date(2026, 1, 30), date(2026, 2, 12)),
], ids=[
    "one", "two in a row", "the first, and every day before it", "the last, and every day after",
    "two with others between them", "one the owner does not have is no part of it",
])
def test_the_days_of_some_paychecks(asked, first, last):
    """From the first one's payday to the day before the one after the last."""
    assert days_filed_under(calendar(), asked) == (first, last)


@pytest.mark.parametrize("asked", [set(), {99}], ids=["none", "one the owner does not have"])
def test_no_paycheck_has_no_days(asked):
    """So nothing is dated on one."""
    assert days_filed_under(calendar(), asked) is None


def test_a_payday_not_saved_yet_ends_no_paycheck():
    """Jan 16 is only proposed, so a record of Jan 20 files under Jan 2's, as its days say."""
    unsaved_between = calendar(WITH_INTERIOR_UNSAVED)

    assert unsaved_between.filing_period(date(2026, 1, 20)).period_id == 10
    assert days_filed_under(unsaved_between, {10}) == (date.min, date(2026, 1, 29))


@pytest.mark.parametrize(
    "paydays, eras", [(paydays, eras) for _name, paydays, eras in SHAPES],
    ids=[name for name, _paydays, _eras in SHAPES],
)
def test_they_are_the_days_the_filing_rule_files_there(paydays, eras):
    """Of each saved paycheck alone, on every day from a month before the first to one after."""
    owners = calendar_over(paydays, eras)
    start, end = paydays[0][1] - timedelta(days=31), paydays[-1][1] + timedelta(days=62)
    days = [start + timedelta(days=after) for after in range((end - start).days)]

    for period in owners.periods:
        if period.period_id is None:
            continue
        first, last = days_filed_under(owners, {period.period_id})
        assert [day for day in days if first <= day <= last] == [
            day for day in days if owners.filing_period(day).period_id == period.period_id
        ]
