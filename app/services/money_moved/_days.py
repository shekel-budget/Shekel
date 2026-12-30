"""The two days of money that moved, each answered by one function.

A purchase made on Friday can reach the bank on Monday, so an event has the day
it happened and each of its sides the day the bank took the money
(``docs/design/event_model.md``, section 4).  Every reader of either day reads
these two functions' answers off a :class:`~._share.Share`, so step#6238, which gives a
payment a day of its own, changes what is here and no caller.
"""

from __future__ import annotations

from app.models.financial_event import EventSide
from app.services.settle_day import SettleDay
from app.utils.bank_line_days import bought_day
from app.utils.kinds_of_day import MovedOn

from ._share import DayKnown, HappenedDay


def _bank_day(given: SettleDay | None, worked_out: MovedOn | None) -> MovedOn | None:
    """Return the day the bank took a side's money and how that is known.

    Args:
        given: The day its bank, its owner or a ticked balance gives it
            (:func:`~._given.days_given`), or ``None``.
        worked_out: The day worked out for it, for a transfer's side nobody gave one
            (:func:`~._worked_out.days_nobody_said`); ``None`` for every other side.

    Returns:
        The day given, else the one worked out.  ``None`` while the bank has not been seen to
        take it, which only a purchase can say.
    """
    return worked_out if given is None else MovedOn(given.day, given.basis)


def _bought(purchase: EventSide, bank_day: MovedOn | None) -> HappenedDay:
    """Return the day a purchase was bought.

    **The day he gave, unless a bank line matched to it had taken the money before then**
    (``bank_line_days.bought_day``, step#7252).  Where he gave none, the day the line says its
    money was spent, and without a line the day of the balance it is ticked in.

    Args:
        purchase: The side its money moved through.
        bank_day: Its :func:`_bank_day`.
    """
    own = purchase.event.occurred_on
    if own is None:
        day = bank_day.civil if purchase.line_spent_on is None else purchase.line_spent_on
    elif purchase.line_day is None:
        day = own
    else:
        day = bought_day(
            own, posted_on=purchase.line_day, sent_on=purchase.line_spent_on,
        )
    return HappenedDay(day, DayKnown.OWN)


def _paid(bank_day: MovedOn) -> HappenedDay:
    """Return the day a payment happened: the day the bank took it **on the same side**.

    A bill's records no other, and a transfer's two sides can carry different bank days, each
    answering for its own account.

    Args:
        bank_day: Its :func:`_bank_day`, which every payment has: a bill's is given one as it is
            recorded, and a transfer's side is given one or has it worked out.
    """
    return HappenedDay(bank_day.civil, DayKnown.BY_THE_BANK)
