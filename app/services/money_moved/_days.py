"""The two days of money that moved, each answered by one function.

A purchase made on Friday can reach the bank on Monday, so an event has the day
it happened and each of its sides the day the bank took the money
(``docs/design/event_model.md``, section 4).  Every reader of either day reads
these functions' answers off a :class:`~._share.Share`: a plan row's here, and a transfer's in
:mod:`._worked_out`, which has both its accounts to ask.
"""

from __future__ import annotations

from typing import NamedTuple

from app.models.financial_event import EventSide
from app.services.settle_day import SettleDay
from app.utils.bank_line_days import bought_day, paid_day
from app.utils.kinds_of_day import MovedOn

from ._share import DayKnown, HappenedDay


class Days(NamedTuple):
    """The two days of one share.

    Attributes:
        bank_day: The day the bank took the money on its account, and how that is known.
            ``None`` while it has not been seen to, which only a purchase can say.
        happened: The day it was bought or paid, and how that is known.
    """

    bank_day: MovedOn | None
    happened: HappenedDay


def days_of_a_rows(
    side: EventSide, given: SettleDay | None, *, is_purchase: bool,
) -> Days:
    """Return the two days of a purchase or a payment recorded for a plan row.

    Args:
        side: The side its money moved through.
        given: The day its bank, its owner or a ticked balance gives it
            (:func:`~._given.days_given`), or ``None``.
        is_purchase: Whether it is a purchase, and not a payment.
    """
    bank_day = None if given is None else MovedOn(given.day, given.basis)
    return Days(bank_day, (_bought if is_purchase else _paid)(side, bank_day))


def _bought(purchase: EventSide, bank_day: MovedOn | None) -> HappenedDay:
    """Return the day a purchase was bought.

    **The day he gave, unless a bank line matched to it had taken the money before then**
    (``bank_line_days.bought_day``, step#7252).  Where he gave none, the day the line says its
    money was spent, and without a line the day of the balance it is ticked in.

    Args:
        purchase: The side its money moved through.
        bank_day: The day the bank took it, or ``None``.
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


def _paid(payment: EventSide, bank_day: MovedOn) -> HappenedDay:
    """Return the day a bill was paid, or money coming in arrived.

    **The earlier of the day he gave and the day its bank line says the money was spent**
    (``bank_line_days.paid_day``, step#6537).  Where neither says, the day the bank took it:
    the one he typed for a card, or that of the balance it is ticked in.

    Args:
        payment: The side its money moved through.
        bank_day: The day the bank took it, which every payment is given as it is recorded.
    """
    own = payment.event.occurred_on
    day = paid_day(own, payment.line_spent_on)
    if day is None:
        day = bank_day.civil
    return HappenedDay(day, DayKnown.OWN if day == own else DayKnown.BY_THE_BANK)
