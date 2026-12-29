"""
Shekel Budget App -- The two days a bank line states, and the day its money was MADE

A bank line states the day the bank posted it and, where the bank gives one, the day the
money was spent or sent.  :class:`BankDays` holds the two and answers the second, two
functions answer it for several lines that are one movement, and :func:`bought_day` says what
the two make of the day he gave a purchase.

**Two packages ask it, on either side of the balance** (step#6768): the statement
matcher, which shows the day and dates what it records by it
(:mod:`app.services.statement_match`), and the reader of money that moved, which works
out the first balance a payment into a card is in and the day a matched purchase was
bought (:mod:`app.services.money_moved`).  The
stored line answers its own (:attr:`~app.models.statement_import.BankStatementLine.days`),
so the rule stands below the models.

Pure: values in, a day out.  No query, no Flask.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, kw_only=True)
class BankDays:
    """The two days a bank states of one line.

    Attributes:
        posted_on: The day the bank posted it.
        transaction_on: The day the bank says the money was spent or sent, or ``None``
            where it states none.
    """

    posted_on: date
    transaction_on: date | None

    @property
    def made_on(self) -> date:
        """Return the day the bank says the line's money was MADE.

        **THE ONE SPELLING** of the budget-clock day a bank line supports (ruling
        **bank_import:R-BI14**): the day the bank states, else the day it posted, the
        tightest bound the statement supports, since money cannot clear before it moves.
        **It is a fallback and not a claim of equality**: a reader that needs to know
        whether the bank OBSERVED the day reads :attr:`transaction_on`.
        """
        return self.posted_on if self.transaction_on is None else self.transaction_on


def first_day_made(lines: Iterable[BankDays]) -> date:
    """Return the day the bank says money it showed on *lines* together was made.

    The EARLIEST of theirs: money the bank split across several lines had moved, in the
    owner's own act, by the first of them.

    Args:
        lines: The days of the lines of one movement, at least one.

    Returns:
        The day.
    """
    return min(days.made_on for days in lines)


def first_day_sent(lines: Collection[BankDays]) -> date:
    """Return the day a payment into a card, shown on *lines*, was sent.

    :func:`first_day_made`, and never after the day the last of them posted: a line can
    state a day after its own posting, and the money is in the account by then.

    Args:
        lines: The days of the lines matched to the payment, at least one.

    Returns:
        The day.
    """
    return min(first_day_made(lines), max(days.posted_on for days in lines))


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
