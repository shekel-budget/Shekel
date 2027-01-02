"""
Shekel Budget App -- The two days a bank line states, and the day its money was MADE

A bank line states the day the bank posted it and, where the bank gives one, the day the
money was spent or sent.  :class:`BankDays` holds the two and answers the second,
:func:`bought_day` says what the two make of the day he gave a purchase, and :func:`paid_day`
what the second makes of the day he gave a payment.

**Two packages ask it, on either side of the balance** (step#6768): the statement
matcher, which shows the day and dates what it records by it
(:mod:`app.services.statement_match`), and the reader of money that moved, which works
out the first balance a payment into a card is in and the day a matched purchase was
bought or a matched payment made (:mod:`app.services.money_moved`).  The
stored line answers its own (:attr:`~app.models.statement_import.BankStatementLine.days`),
so the rule stands below the models.

Pure: values in, a day out.  No query, no Flask.
"""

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

    @property
    def sent_on(self) -> date:
        """Return the day money the line shows was SENT.

        :attr:`made_on`, and never after the line posted: a bank can state a day after its
        own posting, and the money is in the account by then.
        """
        return min(self.made_on, self.posted_on)


def is_refuted(own: date, posted_on: date) -> bool:
    """Return whether the bank took a purchase's money before the day he says he bought it.

    Money cannot leave before it is spent, so only then does the bank contradict him
    (ruling **R-FW**).

    Args:
        own: The day he gave it.
        posted_on: The day its bank line posted.
    """
    return own > posted_on


def bought_day(own: date, *, posted_on: date, sent_on: date) -> date:
    """Return the day a purchase was bought, while a bank line is matched to it.

    **His own day, unless the bank refutes it** (:func:`is_refuted`, step#7252).  Bought
    Jan 12 by his word, on a line posted Jan 10 that says Jan 8: it was bought Jan 8.  Posted
    Jan 14, it was bought Jan 12, whatever day the line states.

    Read each time and written nowhere, so undoing the match gives his day back.

    Args:
        own: The day he gave it.
        posted_on: The day its line posted.
        sent_on: The day its line says the money was spent (:attr:`BankDays.sent_on`).

    Returns:
        The day.
    """
    return sent_on if is_refuted(own, posted_on) else own


def paid_day(own: date | None, spent_on: date | None) -> date | None:
    """Return the day a payment was made, by his word and by its bank line's.

    **The earlier of the two** (the Decision on step#6537): money is not paid after the bank
    says it was spent, and is not marked Paid before it is paid.  Paid Dec 1 and marked on
    Dec 3, the day its line posts saying Dec 1, it was paid Dec 1.  Paid Dec 15 by his word, on
    a line that says Dec 18 alone, it was paid Dec 15.

    Not :func:`bought_day`'s rule: the day he gives a purchase is the day he bought it, and the
    one he gives a payment is often the day he pressed Paid.

    Read each time and written nowhere, so undoing the match gives his day back.

    Args:
        own: The day he gave it, or ``None``.
        spent_on: The day its line says the money was spent (:attr:`BankDays.sent_on`), or
            ``None`` while no line shows it.

    Returns:
        The day, or ``None`` where neither says.
    """
    return min((day for day in (own, spent_on) if day is not None), default=None)
