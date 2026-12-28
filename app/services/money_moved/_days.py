"""The two days of money that moved, each answered by one function.

A purchase made on Friday can reach the bank on Monday, so an event has the day
it happened and each of its sides the day the bank took the money
(``docs/design/event_model.md``, section 4).  Every reader of either day reads
these two functions' answers off a :class:`~._share.Share`, so step#6238, which gives a
payment a day of its own, changes what is here and no caller.
"""

from __future__ import annotations

from datetime import date

from app.models.transaction_entry import TransactionEntry
from app.services.bank_line_days import bought_day
from app.services.settle_day import recorded_settle_day
from app.utils.kinds_of_day import MovedOn

from ._share import DayKnown, HappenedDay


def _bank_day(
    entry: TransactionEntry, worked_out: MovedOn | None,
) -> MovedOn | None:
    """Return the day the bank took *entry*'s money and how that is known.

    Args:
        entry: The movement.
        worked_out: The day worked out for it, for a transfer's side nobody gave one
            (:func:`~._worked_out.days_nobody_said`); ``None`` for every other movement.

    Returns:
        The day its bank or its owner gave, else the one worked out.  ``None`` while the
        bank has not been seen to take it, which only a purchase can say.
    """
    stated = recorded_settle_day(entry)
    return worked_out if stated is None else MovedOn(stated.day, stated.basis)


def _happened(
    entry: TransactionEntry, bank_day: MovedOn | None,
) -> HappenedDay:
    """Return the day *entry*'s money was spent or paid, and how that is known.

    A purchase records the day it was bought, and that day answers unless a bank line matched
    to it had taken the money before then (:func:`~app.services.bank_line_days.bought_day`,
    step#7252).  A payment is taken to have happened
    on the day the bank took it **on the same side**: a bill's records no other,
    and a transfer's two sides can carry different bank days, each answering for
    its own account.

    Args:
        entry: The movement.
        bank_day: Its :func:`_bank_day`.

    Returns:
        The :class:`~._share.HappenedDay`.  A payment always has a bank day to
        answer with: a bill's is given one as it is recorded
        (``ck_transaction_entries_row_payment_is_dated``), and a transfer's side is given
        one or has it worked out.
    """
    if not entry.covers_settlement:
        return HappenedDay(_bought_on(entry), DayKnown.OWN)
    return HappenedDay(bank_day.civil, DayKnown.BY_THE_BANK)


def _bought_on(purchase: TransactionEntry) -> date:
    """Return the day *purchase* was bought, by its own word and its bank lines'.

    Args:
        purchase: The purchase, matched or not.
    """
    if purchase.line_posted_first is None:
        return purchase.purchased_on
    return bought_day(
        purchase.purchased_on,
        posted_first=purchase.line_posted_first, made_on=purchase.line_spent_on,
    )
