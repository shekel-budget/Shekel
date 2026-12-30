"""The days a match shows, read off the two its bank line states.

A line states the day it posted and, on some, the day the money was spent.  A reader that
took them the wrong way round would mark a plan Paid, or put a purchase, on a wrong day.
"""

from datetime import date

import pytest

from app.services.statement_match import MatchDays
from app.utils.bank_line_days import BankDays


@pytest.mark.parametrize(("says", "made", "sent"), [
    (date(2026, 6, 9), date(2026, 6, 9), date(2026, 6, 9)),
    (None, date(2026, 6, 12), date(2026, 6, 12)),
    # A line can say a day after its own posting; the posting bounds the day it was sent.
    (date(2026, 6, 14), date(2026, 6, 14), date(2026, 6, 12)),
], ids=["made_before", "says_nothing", "says_a_later_day"])
def test_one_posted_jun_12(says, made, sent):
    """It moved on Jun 12, was made the day it says, and was sent no later than it posted."""
    days = MatchDays.of(BankDays(posted_on=date(2026, 6, 12), transaction_on=says))

    assert days == MatchDays(posts_on=date(2026, 6, 12), happened_on=made, sent_on=sent)
