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
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.settle_day import SettleDay, is_evidence, recorded_settle_day

from ._matched import BanksWord, reject_unsaying_the_bank
from ._records import raise_plans_version, records, transfer_of, which_payment


def state_bank_day(days: Mapping[int, SettleDay | None]) -> frozenset[int]:
    """State the day the bank took each record's money, or that it has not been seen to.

    **A transfer's two sides are stated together**, so that a day the second account's books
    do not reach is refused before the first is written, and because a day one side borrows
    from the other is as good as the one it follows (:func:`_typed`).

    A record told what it already says is not written, and no version rises.

    Does not flush: a purchase's own day and its bank day reach the database together, or a
    constraint refuses the first of them.

    Args:
        days: ``{record id: its day}``, ``None`` for a purchase not seen at the bank.

    Returns:
        The records written.

    Raises:
        ValidationError: When another day, or none, is stated for a record a bank line is
            matched to; or a day is on or before its account's opening, naming the
            earliest such day of the first such account, and a transfer's payment.
            Nothing is written.
    """
    changed = [
        (record, day)
        for record, day in zip(records(days), days.values(), strict=True)
        if _says_more(record, day)
    ]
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
        _write(record, day, typed=_typed(day, days.values()))
    # After both sides: writing the second may read, and so save, the first.
    for record, _ in changed:
        raise_plans_version(record)
    return frozenset(record.id for record, _ in changed)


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
    when it is better known, a bank line's word over any other, or any word over a day
    borrowed from elsewhere, so evidence is never lowered by a save that restates the day.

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
        not record.covers_settlement
        or day.basis is SettledDayBasisEnum.OBSERVED
        or not is_evidence(held)
    )


def _is_dated(record: TransactionEntry, day: SettleDay) -> bool:
    """Return whether *record* is dated *day*'s day already, however it is known."""
    held = recorded_settle_day(record)
    return held is not None and held.day == day.day


def _typed(day: SettleDay | None, days: Collection[SettleDay | None]) -> bool:
    """Return whether *day* is one the owner typed, for its own side or the other.

    A borrowed day is as good as the one it follows: a card's side with no day of its own
    takes the bank's day for checking, or the one he typed for checking.

    Args:
        day: One record's day.
        days: Every day stated with it, which say whose a borrowed one is.
    """
    word = SettledDayBasisEnum.ENTERED
    if day is None or day.basis is not SettledDayBasisEnum.BORROWED:
        return day is not None and day.basis is word
    return any(other is not None and other.basis is word for other in days)


def _write(record: TransactionEntry, day: SettleDay | None, *, typed: bool) -> None:
    """Write *day* on *record*, and end what it says of a balance that *day* denies.

    A payment's own day is its bank day, a purchase's is not (ruling **R-BAL39**).

    Args:
        record: The record.
        day: Its day.
        typed: Whether the owner typed it (:func:`_typed`).
    """
    moves = day is None or record.settled_on != day.day
    if (day is None or typed) and owner_denies(
        record.reconciled_by_id, None if day is None else day.day,
    ):
        record.reconciled_by_id = None
    if _was_out_by_then(record, day):
        record.after_balance_id = None
    record.settled_on = None if day is None else day.day
    record.settled_day_basis_id = None if day is None else day.basis_id
    if record.covers_settlement and moves:
        record.purchased_on = day.day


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


def _was_out_by_then(record: TransactionEntry, day: SettleDay | None) -> bool:
    """Return whether *day* shows the money left before the balance it was not yet out of.

    $200.00 not yet out of the $2,000.00 typed for Jan 14, and the bank's own line then
    dates it Jan 13: the $2,000.00 had already lost it.  A line of Jan 14 itself does not
    say the hour, so what the owner said stands (ruling#6700's rule for a card), and a day
    borrowed from the card's side says nothing of this account's bank.

    Args:
        record: The record, before *day* is written.
        day: Its day.
    """
    if record.after_balance_id is None or day is None or not is_evidence(day):
        return False
    named = db.session.get_one(AccountAnchorHistory, record.after_balance_id)
    return day.day < named.observed_on
