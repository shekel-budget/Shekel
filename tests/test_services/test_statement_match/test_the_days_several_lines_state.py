"""The days one match writes, read off the two days each of its lines states.

A bank line states the day it posted and, on some, the day the money was spent.  A match
of several lines takes the latest of one and the earliest of the other, so a reader that
took them the wrong way round would write a wrong day on a row the owner matched.
"""

from datetime import date

from app.services.statement_match import MatchDays
from app.utils.bank_line_days import BankDays


def test_several_lines_give_the_last_posting_and_the_first_spending():
    """Two lines of one purchase, one stating the day it was made.

    The first posted Jun 12 and says Jun 9; the second posted Jun 10 and says nothing, so
    its money was made no later than Jun 10.  Settled Jun 12, the last posting.  Made and
    sent Jun 9, the earlier of Jun 9 and Jun 10.  Nothing left before Jun 10, the first
    posting.
    """
    days = MatchDays.of([
        BankDays(posted_on=date(2026, 6, 12), transaction_on=date(2026, 6, 9)),
        BankDays(posted_on=date(2026, 6, 10), transaction_on=None),
    ])

    assert days == MatchDays(
        posts_on=date(2026, 6, 12), happened_on=date(2026, 6, 9),
        posted_first=date(2026, 6, 10), sent_on=date(2026, 6, 9),
    )


def test_money_is_never_sent_after_its_last_line_posted():
    """A line can say a day after its own posting; the last posting bounds the day sent.

    Posted Jun 10 and saying Jun 12: the money was in the account by Jun 10.  With a second
    line posted Jun 14 that says Jun 13, the money was not all there until Jun 14, so
    Jun 12, the earlier of the two days they say, stands.
    """
    early = BankDays(posted_on=date(2026, 6, 10), transaction_on=date(2026, 6, 12))
    late = BankDays(posted_on=date(2026, 6, 14), transaction_on=date(2026, 6, 13))

    alone, together = MatchDays.of([early]), MatchDays.of([early, late])

    assert (alone.happened_on, alone.sent_on) == (date(2026, 6, 12), date(2026, 6, 10))
    assert (together.happened_on, together.sent_on) == (date(2026, 6, 12), date(2026, 6, 12))
