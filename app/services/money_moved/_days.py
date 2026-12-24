"""The two days of money that moved, each answered by one function.

A purchase made on Friday can reach the bank on Monday, so an event has the day
it happened and each of its sides the day the bank took the money
(``docs/design/event_model.md``, section 4).  Every reader of either day reads
these two functions' answers off a :class:`~._share.Share`, so step#6238, which
gives a payment a day of its own, and step#6240, which works a side's bank day
out from its evidence, change what is here and no caller.
"""

from __future__ import annotations

from app.models.transaction_entry import TransactionEntry
from app.services.settle_day import recorded_settle_day
from app.utils.kinds_of_day import MovedOn

from ._share import DayKnown, HappenedDay


def _bank_day(entry: TransactionEntry) -> MovedOn | None:
    """Return the day the bank took *entry*'s money and how that is known.

    Args:
        entry: The movement.

    Returns:
        The day with its basis, or ``None`` while the bank has not been seen to
        take it, which only a purchase can say.
    """
    stated = recorded_settle_day(entry)
    return None if stated is None else MovedOn(stated.day, stated.basis)


def _happened(
    entry: TransactionEntry, bank_day: MovedOn | None,
) -> HappenedDay:
    """Return the day *entry*'s money was spent or paid, and how that is known.

    A purchase records the day it was made.  A payment records no day but the
    bank's, so it is taken to have happened on the day the bank took it **on the
    same side**: a transfer's two sides can carry different bank days, and each
    answers for its own account.

    Args:
        entry: The movement.
        bank_day: Its :func:`_bank_day`.

    Returns:
        The :class:`~._share.HappenedDay`.  A payment always has a bank day to
        answer with (``ck_transaction_entries_payment_record_is_dated``,
        step#6229).
    """
    if not entry.covers_settlement:
        return HappenedDay(entry.purchased_on, DayKnown.OWN)
    return HappenedDay(bank_day.civil, DayKnown.BY_THE_BANK)
