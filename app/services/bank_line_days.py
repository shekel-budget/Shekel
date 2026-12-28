"""
Shekel Budget App -- The day a bank line's money was SENT, or SPENT

A bank line states two days: the day the bank posted it and, where the bank gives
one, the day the money was spent or sent.  This leaf holds the second, for one line and
for several that are one movement, and what the two say of the day he gave a purchase.

**Two packages ask it, on either side of the balance** (step#6768): the statement
matcher, which shows the day and dates what it records by it
(:mod:`app.services.statement_match`), and the reader of money that moved, which works
out the first balance a payment into a card is in and the day a matched purchase was
bought (:mod:`app.services.money_moved`).  The second stands below the first, so the rule
stands below both.

Pure: values in, a day out.  No query, no Flask.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import date
from typing import Protocol


class DatedLine(Protocol):
    """What this leaf reads of a bank line, in any shape that has it.

    :class:`~app.models.statement_import.BankStatementLine` and the matcher's
    :class:`~app.services.statement_match.BankLine` are each one.

    Attributes:
        posted_on: The day the bank posted it.
        transaction_on: The day the bank says the money was spent or sent, or ``None``
            where it states none.
    """

    posted_on: date
    transaction_on: date | None


def day_made(line: DatedLine) -> date:
    """Return the day the bank says *line*'s money was MADE.

    **THE ONE SPELLING** of the budget-clock day a bank line supports, since
    plan step ``bank_import:X-f6b-2`` (ruling **bank_import:R-BI14**).  The
    stated transaction day where the source states one, else the day it
    posted -- which is the tightest bound the statement supports, since
    money cannot clear before it moves.  **It is a fallback and not a claim
    of equality**, which is exactly the distinction a line's
    ``transaction_on`` is NULLABLE to express: callers that must write a day
    get an answer here, and callers that need to know whether the bank
    OBSERVED it read the fact itself.

    **Structurally typed**, so one rule serves the offer value the screen renders
    and the locked row the door writes from.  *It was spelled three times until
    X-f6b-2* -- on ``BankLine.happened_on``, inside ``MatchDays.of``, and as
    ``_create._made_on`` -- and that step compares the day the screen showed
    against the day the door derives, which is a comparison with no meaning
    unless both sides are ONE derivation.

    Args:
        line: A bank line, in any shape.

    Returns:
        Its budget-clock day.
    """
    return line.transaction_on or line.posted_on


def first_day_made(lines: Iterable[DatedLine]) -> date:
    """Return the day the bank says money it showed on *lines* together was made.

    The EARLIEST of theirs: money the bank split across several lines had moved, in the
    owner's own act, by the first of them.

    Args:
        lines: The lines of one movement, at least one.

    Returns:
        The day.
    """
    return min(day_made(line) for line in lines)


def first_day_sent(lines: Collection[DatedLine]) -> date:
    """Return the day a payment into a card, shown on *lines*, was sent.

    :func:`first_day_made`, and never after the day the last of them posted: a line can
    state a day after its own posting, and the money is in the account by then.

    Args:
        lines: The lines matched to the payment, at least one.

    Returns:
        The day.
    """
    return min(first_day_made(lines), max(line.posted_on for line in lines))


def is_refuted(own: date, posted_first: date) -> bool:
    """Return whether the bank took a purchase's money before the day he says he bought it.

    Money cannot leave before it is spent, so only then does the bank contradict him
    (ruling **R-FW**).

    Args:
        own: The day he gave it.
        posted_first: The day the first of its bank lines posted.  Not the last: money the
            bank took in two parts was spent by the first of them.
    """
    return own > posted_first


def bought_day(own: date, *, posted_first: date, made_on: date) -> date:
    """Return the day a purchase was bought, while bank lines are matched to it.

    **His own day, unless the bank refutes it** (:func:`is_refuted`, step#7252).  Bought
    Jan 12 by his word, on a line posted Jan 10 that says Jan 8: it was bought Jan 8.  Posted
    Jan 14, it was bought Jan 12, whatever day the line states.

    Read each time and written nowhere, so undoing the match gives his day back.

    Args:
        own: The day he gave it.
        posted_first: The day the first of its lines posted.
        made_on: The day its lines say it was made (:func:`first_day_sent`).

    Returns:
        The day.
    """
    return made_on if is_refuted(own, posted_first) else own
