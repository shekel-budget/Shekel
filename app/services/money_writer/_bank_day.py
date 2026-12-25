"""The day the bank took the money: the one function that states it on a record.

What must follow from a day is decided here, for a purchase, a bill's payment and a
transfer's two sides alike, each rule once with the kinds side by side.
"""

from collections.abc import Collection, Mapping

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transaction_entry import TransactionEntry
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.settle_day import SettleDay, is_evidence, recorded_settle_day

from ._records import raise_plans_version, records, transfer_of, which_payment


def state_bank_day(
    days: Mapping[int, SettleDay | None], *, follows_its_date: bool = False,
) -> frozenset[int]:
    """State the day the bank took each record's money, or that it has not been seen to.

    **A transfer's two sides are stated together**, so that a day the second account's books
    do not reach is refused before the first is written, and because a day one side borrows
    from the other is as good as the one it follows (:func:`_typed`).

    A record told what it already says is not written, and no version rises.

    Does not flush: a purchase's own day and its bank day reach the database together, or a
    constraint refuses the first of them.

    Args:
        days: ``{record id: its day}``, ``None`` for a purchase not seen at the bank.
        follows_its_date: Whether a purchase's day moves only because the owner corrected
            the day it was made, which its bank day repeats
            (``entry_service._details.day_with_a_new_date``).  Nobody has said the
            balance it was ticked in lacks it, so that balance holds it still.

    Returns:
        The records written.

    Raises:
        ValidationError: When a day is on or before its account's opening, naming the
            earliest such day of the first such account, and a transfer's payment.
            Nothing is written.
    """
    changed = [
        (record, day)
        for record, day in zip(records(days), days.values(), strict=True)
        if _says_more(record, day)
    ]
    for record, day in _earliest_of_each_account(changed):
        reject_movement_before_books_open(
            record.account_id, day.day, remedy=which_payment(transfer_of(record)),
        )
    for record, day in changed:
        _write(
            record, day, typed=_typed(day, days.values()),
            follows_its_date=follows_its_date,
        )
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


def _write(
    record: TransactionEntry, day: SettleDay | None, *,
    typed: bool, follows_its_date: bool,
) -> None:
    """Write *day* on *record*, and end what it says of a balance that *day* denies.

    A payment's own day is its bank day, a purchase's is not (ruling **R-BAL39**).

    Args:
        record: The record.
        day: Its day.
        typed: Whether the owner typed it (:func:`_typed`).
        follows_its_date: See :func:`state_bank_day`.
    """
    moves = day is None or record.settled_on != day.day
    if _leaves_its_balance(
        record, day, corrects=moves and not follows_its_date, typed=typed,
    ):
        record.reconciled_by_id = None
    if _was_out_by_then(record, day):
        record.after_balance_id = None
    record.settled_on = None if day is None else day.day
    record.settled_day_basis_id = None if day is None else day.basis_id
    if record.covers_settlement and moves:
        record.purchased_on = day.day


def _leaves_its_balance(
    record: TransactionEntry, day: SettleDay | None, *, corrects: bool, typed: bool,
) -> bool:
    """Return whether *day* denies the balance that was found to hold *record*.

    * **A purchase, or a bill's payment:** any new day does (ruling **R-FL**).  The balance
      showed the money ON the day it held, and a new one corrects that.  But not a day that
      moves with a purchase's own corrected date (finding#3043): a tick on a card says which
      balance has it, whatever its date (ruling#5060).  step#6891 owns this half.
    * **A side of a transfer:** only a day the OWNER typed after that balance (step#6768).
      Any new day did until then, so $200.00 in the $800.00 typed for Jan 17 came off a
      second time once the bank's line of Jan 18 was matched: $600.00 owed.

    Args:
        record: The record, before *day* is written.
        day: Its day.
        corrects: Whether the day itself changes, not only how it is known, and by more
            than a purchase's own date.
        typed: Whether the owner typed it.
    """
    if record.reconciled_by_id is None:
        return False
    if transfer_of(record) is None:
        return corrects
    named = db.session.get_one(AccountAnchorHistory, record.reconciled_by_id)
    return typed and day.day > named.observed_on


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
