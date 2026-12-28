"""The day the bank took the money: the one function that states it on a record.

What must follow from a day is decided here, for a purchase, a bill's payment and a
transfer's two sides alike, each rule once with the kinds side by side.
"""

from collections.abc import Collection, Mapping
from datetime import date

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transaction_entry import TransactionEntry
from app.services.cash_ledger import (
    account_opening_fact,
    reject_movement_before_books_open,
)
from app.services.settle_day import SettleDay, recorded_settle_day

from ._matched import BanksWord, reject_unsaying_the_bank
from ._records import raise_plans_version, records, transfer_of, which_payment


def state_bank_day(days: Mapping[int, SettleDay | None]) -> frozenset[int]:
    """State the day the bank took each record's money, or that it has not been seen to.

    **A transfer's two sides are stated together**, so that a day the second account's books
    do not reach is refused before the first is written, and because a day typed for one is
    the owner's word of the other where nobody gave that one a day
    (:func:`_end_the_ticks_it_denies`).

    A record told what it already says is not written, and no version rises.

    Does not flush: a purchase's own day and its bank day reach the database together, or a
    constraint refuses the first of them.

    Args:
        days: ``{record id: its day}``, ``None`` for a purchase not seen at the bank, and
            for a transfer's side nobody gave a day, which is worked out as it is read
            (``money_moved``).

    Returns:
        The records written.

    Raises:
        ValidationError: When another day, or none, is stated for a record a bank line is
            matched to; or a day is on or before its account's opening, naming the
            earliest such day of the first such account, and a transfer's payment.
            Nothing is written.
    """
    stated = list(zip(records(days), days.values(), strict=True))
    changed = [(record, day) for record, day in stated if _says_more(record, day)]
    reject_unsaying_the_bank(
        [
            record.id for record, day in changed
            if day is None or not _is_dated(record, day)
        ],
        BanksWord.DAY,
    )
    for record, day in _earliest_of_each_account(changed):
        reject_movement_before_books_open(
            record.account_id, day.day, about=which_payment(transfer_of(record)),
        )
    for record, day in changed:
        _write(record, day)
    written = [record for record, _ in changed] + _end_the_ticks_it_denies(stated, changed)
    # After both sides: writing the second may read, and so save, the first.
    for record in written:
        raise_plans_version(record)
    return frozenset(record.id for record in written)


def _earliest_of_each_account(
    stated: Collection[tuple[TransactionEntry, SettleDay | None]],
) -> list[tuple[TransactionEntry, SettleDay]]:
    """Return the earliest day stated on each account and its record, accounts in order.

    An account's opening refuses every day up to it, so its earliest answers for all, and
    Reconcile ticks many purchases of one account at a time.

    Args:
        stated: Each record, and the day stated for it.
    """
    earliest: dict[int, tuple[TransactionEntry, SettleDay]] = {}
    for record, day in stated:
        if day is None:
            continue
        first = earliest.get(record.account_id)
        if first is None or day.day < first[1].day:
            earliest[record.account_id] = (record, day)
    return list(earliest.values())


def _says_more(record: TransactionEntry, day: SettleDay | None) -> bool:
    """Return whether *day* changes what *record* says.

    The same day known another way: a purchase takes it as stated.  A payment takes it only
    from a bank line, whose word is over any other, so what is known of a day is never
    lowered by a save that restates it.

    Args:
        record: The record.
        day: The day stated for it.
    """
    held = recorded_settle_day(record)
    if day is None or held is None:
        return day is not held
    if day.day != held.day:
        return True
    if day.basis is held.basis:
        return False
    return (
        not record.covers_settlement or day.basis is SettledDayBasisEnum.OBSERVED
    )


def _is_dated(record: TransactionEntry, day: SettleDay) -> bool:
    """Return whether *record* is dated *day*'s day already, however it is known."""
    held = recorded_settle_day(record)
    return held is not None and held.day == day.day


def _typed(day: SettleDay | None) -> bool:
    """Return whether *day* is one the owner typed."""
    return day is not None and day.basis is SettledDayBasisEnum.ENTERED


def _end_the_ticks_it_denies(
    stated: Collection[tuple[TransactionEntry, SettleDay | None]],
    changed: Collection[tuple[TransactionEntry, SettleDay | None]],
) -> list[TransactionEntry]:
    """End what a transfer's side with no day says of a balance a day typed for the other denies.

    Such a side moved on the day he typed for the other account (``money_moved``), a card's
    too, so that day speaks for both.  $300.00 said to be in the $500.00 typed for the card
    for Jan 19, and then Jan 20 typed for checking: it reached the card on Jan 20, and that
    balance had not got it.

    **Never of the balance the account was opened with** (step#7251).  Whether it was in that
    one is his own answer to a question the app asked of it, and checking's day says only when
    checking's bank took the money: $200.00 already in the $1,000.00 savings opened with on
    Oct 20, and Oct 21 typed for checking, leaves savings at $1,000.00.

    Args:
        stated: Every record the act names, with the day stated for it.
        changed: Those whose day it changes.

    Returns:
        The records written.
    """
    typed = {
        transfer.id: day for record, day in changed
        if _typed(day) and (transfer := transfer_of(record)) is not None
    }
    denied = [
        record for record, day in stated
        if day is None and (transfer := transfer_of(record)) is not None
        and transfer.id in typed
        and owner_denies(record.reconciled_by_id, typed[transfer.id].day)
        and record.reconciled_by_id != account_opening_fact(record.account_id).balance_id
    ]
    for record in denied:
        record.reconciled_by_id = None
    return denied


def _write(record: TransactionEntry, day: SettleDay | None) -> None:
    """Write *day* on *record*, and end what it says of a balance that *day* denies.

    Args:
        record: The record.
        day: Its day.
    """
    moves = day is None or record.settled_on != day.day
    if (day is None or _typed(day)) and owner_denies(
        record.reconciled_by_id, None if day is None else day.day,
    ):
        record.reconciled_by_id = None
    if was_out_by_then(record.after_balance_id, day):
        record.after_balance_id = None
    record.settled_on = None if day is None else day.day
    record.settled_day_basis_id = None if day is None else day.basis_id
    if record.covers_settlement and moves and day is not None:
        record.purchased_on = _paid_by(record, day)


def _paid_by(record: TransactionEntry, day: SettleDay) -> date:
    """Return the day a payment happened, once *day* is the day its account gives it.

    A bill's or a paycheck's is that day itself: it has no other (ruling **R-BAL39**).

    **A transfer keeps the day Paid was pressed** when its bank takes the money later: a card
    paid Jan 18 had the payment in the balance typed for it for Jan 19, though checking's line
    posts Jan 21 (``money_moved.CardDate``).  A bank that took it earlier says it had gone by
    then, and a day the owner types is his word for when he sent it.

    Args:
        record: The payment, before *day* is written.
        day: The day stated for it.
    """
    if record.transaction_id is not None or _typed(day):
        return day.day
    return min(record.purchased_on, day.day)


def owner_denies(balance_id: int | None, day: date | None) -> bool:
    """Return whether *day*, on the owner's word, says a typed balance had not got the money.

    **The one rule for what ends a tick, whatever kind of money it is on** (step#6891, the
    Decision of 2026-12-26): he takes the day back, or gives one after the balance's own.
    The day a line posted is never asked about: a bank posts money days after the figure it
    showed already had it.  $55.00 bought on a card Jan 18, ticked in the $305.00 typed for
    Jan 20, its line posted Jan 22: ended by the line, the tick left the card owing $360.00
    from Jan 22.  A day on or before the balance's says nothing against it either.

    Args:
        balance_id: The ``budget.account_anchor_history`` row said to have the money, or
            ``None`` for none.
        day: The day he gives: when the bank took it, or when a purchase was made, which a
            line that says it was made earlier may put right too.  ``None`` where he takes
            the bank's day back.

    Returns:
        Whether what is said of that balance ends.
    """
    if balance_id is None:
        return False
    if day is None:
        return True
    # A purchase's own date is written before the posting day that repeats it: a read that
    # flushed between them would show the database one without the other.
    with db.session.no_autoflush:
        named = db.session.get_one(AccountAnchorHistory, balance_id)
    return day > named.observed_on


def was_out_by_then(balance_id: int | None, day: SettleDay | None) -> bool:
    """Return whether *day* shows the money left before the balance it was not yet out of.

    $200.00 not yet out of the $2,000.00 typed for Jan 14, and the bank's own line then
    dates it Jan 13: the $2,000.00 had already lost it.  A line of Jan 14 itself does not
    say the hour, so what the owner said stands (ruling#6700's rule for a card).

    Args:
        balance_id: The balance the money is said not to be out of yet, or ``None``.
        day: The day its account gives the money, or ``None``.
    """
    if balance_id is None or day is None:
        return False
    # Asked of a record half made, which a flush would show the database as it stands.
    with db.session.no_autoflush:
        named = db.session.get_one(AccountAnchorHistory, balance_id)
    return day.day < named.observed_on
