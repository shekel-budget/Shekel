"""The paychecks these tests ask the report about."""

from datetime import date

import pytest

from tests._test_helpers import rebuild_calendar


@pytest.fixture(name="monthly_periods")
def _monthly_periods(seed_user):
    """The seeded owner paid ten times, each payday in a month of its own.

    Every 31 days from January 2, 2026: Jan 2, Feb 2, Mar 5, Apr 5, May 6, Jun 6, Jul 7, Aug 7,
    Sep 7 and Oct 8.  So what a case files in one paycheck is one month's report, the paycheck
    before it the month before, and the month before the first has no paycheck.

    Returns:
        The PayPeriod rows, payday ascending.
    """
    return rebuild_calendar(seed_user["user"].id, date(2026, 1, 2), 10, 31)
