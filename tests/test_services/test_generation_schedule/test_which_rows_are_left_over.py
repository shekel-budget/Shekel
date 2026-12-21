"""A row is left over by the paycheck that first funded it, whatever its dates are now.

Task plan#5092 (rulings **plan#4960** and **plan#5109**).  What an edit's pass does with the
answer is ``tests/test_routes/test_which_row_is_left_over.py``'s; this grades the question,
at the two ends of the owner's schedule no route reaches with such a row included.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule

#: Inside the paycheck of Feb 13, so an edit from this day fills that one and every later
#: one, and no earlier one.
_FEB_14 = date(2026, 2, 14)


def _left_over(seed_user, first, due, effective_from):
    """What a pass from *effective_from* says of a row first due *first* and due *due*."""
    schedule = GenerationSchedule.for_pass(BalanceContext.build(seed_user["user"].id))
    return schedule.is_left_over(
        Transaction(first_due_on=first, due_date=due), effective_from,
    )


@pytest.mark.usefixtures("app", "seed_periods")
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
        (date(2026, 1, 1), date(2026, 2, 14), True),
        (date(2026, 5, 22), date(2026, 2, 14), False),
    ])
    def test_an_edit_from_feb_14(self, seed_user, first, due, answer):
        """Each day beside what a pass that writes from Feb 14 on says of its row."""
        assert _left_over(seed_user, first, due, _FEB_14) is answer

    @pytest.mark.parametrize("first, answer", [
        (date(2026, 1, 2), False),
        (date(2026, 1, 1), True),
    ])
    def test_a_pass_with_no_bound(self, seed_user, first, answer):
        """It fills every saved paycheck, so nothing but a day before them all is left over."""
        assert _left_over(seed_user, first, first, None) is answer
