"""The day the bank took the money: the one function that states it on a record.

What must follow from a day is decided here, for a purchase, a bill's payment and a
transfer's two sides alike, each rule once with the kinds side by side.
"""

from collections.abc import Collection, Mapping
from datetime import date

from app.enums import SettledDayBasisEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.financial_event import EventSide
from app.services.cash_ledger import (
    account_opening_fact,
    reject_movement_before_books_open,
)
from app.services.money_moved import day_given
from app.services.settle_day import SettleDay
from app.services.transfer_legs import was_out_by_then

from ._balance_link import tick, untick
from ._matched import BanksWord, reject_unsaying_the_bank
from ._records import is_purchase, raise_versions, records, transfer_of, which_payment


def state_bank_day(days: Mapping[int, SettleDay | None]) -> frozenset[int]:
    """State the day the bank took each record's money, or that it has not been seen to.

    **A transfer's two sides are stated together**, so that a day the second account's books
    do not reach is refused before the first is written, and because a day typed for one is
    the owner's word of the other where nobody gave that one a day
    (:func:`_end_the_ticks_it_denies`).

    A record told what it already says is not written, and no version rises.  **While a bank
    line is matched to it, that is the line's day, which is never stored here** (step#7252):
    it is read off the line, and what the record stores is the day somebody gave.  **Nor is the
    day of a balance it is ticked in** (step#7254): the tick is stored, and says it.

    Does not flush.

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
    changed = [(side, day) for side, day in stated if _says_more(side, day)]
    reject_unsaying_the_bank(
        [
            side.id for side, day in changed
            if day is None or (day.balance_id is None and not _is_dated(side, day))
        ],
        BanksWord.DAY,
    )
    for side, day in _earliest_of_each_account(changed):
        reject_movement_before_books_open(
            side.account_id, day.day, about=which_payment(transfer_of(side)),
        )
    dated = []
    for side, day in changed:
        if day is None or day.balance_id is None:
            write_day(side, day)
            dated.append(side)
        else:
            tick(side, day.balance_id)
    dated += _end_the_ticks_it_denies(stated, changed)
    # After both sides: writing the second may read, and so save, the first.
    for side in dated:
        raise_versions(side)
    return frozenset(side.id for side, _ in changed) | {side.id for side in dated}


def _earliest_of_each_account(
    stated: Collection[tuple[EventSide, SettleDay | None]],
) -> list[tuple[EventSide, SettleDay]]:
    """Return the earliest day stated on each account and its record, accounts in order.

    An account's opening refuses every day up to it, so its earliest answers for all, and
    Reconcile ticks many purchases of one account at a time.

    Args:
        stated: Each record, and the day stated for it.
    """
    earliest: dict[int, tuple[EventSide, SettleDay]] = {}
    for side, day in stated:
        if day is None:
            continue
        first = earliest.get(side.account_id)
        if first is None or day.day < first[1].day:
            earliest[side.account_id] = (side, day)
    return list(earliest.values())


def _says_more(side: EventSide, day: SettleDay | None) -> bool:
    """Return whether *day* changes what *side* says.

    * **A bank line's day never does** (step#7252).  A match hands a paid transfer's own door
      the line's day before the line is joined, since what he answers there goes by it; from
      the join on, that day is read off the line.
    * **A tick does where it names another balance**, and the day he gave stays beside it.
    * **No day does where the side has one**, and takes it back.  A transfer's side that only
      a tick dates has none of its own to take back, and what ends its tick is a day of his
      that denies it (:func:`_end_the_ticks_it_denies`).
    * **A day of his does where the side is read by another**, or by none.  The same day known
      another way is his from now on for a purchase, and changes nothing for a payment, so a
      save that restates the day of one never claims it.

    Args:
        side: The record.
        day: The day stated for it.
    """
    if day is not None and day.basis is SettledDayBasisEnum.OBSERVED:
        return False
    if day is not None and day.balance_id is not None:
        return side.in_balance_id != day.balance_id
    held = day_given(side)
    if day is None:
        return held is not None and (held.balance_id is None or transfer_of(side) is None)
    if held is None:
        return True
    if day.day != held.day:
        return True
    return day.is_his and side.line_day is None and (
        side.stated_bank_day is None and is_purchase(side)
    )


def _is_dated(side: EventSide, day: SettleDay) -> bool:
    """Return whether *side* is dated *day*'s day already, however it is known."""
    held = day_given(side)
    return held is not None and held.day == day.day


def _end_the_ticks_it_denies(
    stated: Collection[tuple[EventSide, SettleDay | None]],
    changed: Collection[tuple[EventSide, SettleDay | None]],
) -> list[EventSide]:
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
        transfer.id: day for side, day in changed
        if day is not None and day.is_his and (transfer := transfer_of(side)) is not None
    }
    denied = [
        side for side, day in stated
        if day is None and (transfer := transfer_of(side)) is not None
        and transfer.id in typed
        and owner_denies(side.in_balance_id, typed[transfer.id].day)
        and side.in_balance_id != account_opening_fact(side.account_id).balance_id
    ]
    for side in denied:
        untick(side)
    return denied


def write_day(side: EventSide, day: SettleDay | None) -> None:
    """Write the day its owner gives *side*, and end what it says of a balance that denies.

    **It is the day a payment happened too**: a bill's or a paycheck's has no other until
    step#6238 (ruling **R-BAL39**), and of a transfer the day typed for the account it left is
    his word for when he sent it.  A purchase was made on a day of its own.

    Args:
        side: The record.
        day: The day, his own word; ``None`` where he takes the bank's day back.
    """
    side.stated_bank_day = None if day is None else day.day
    if day is not None and side.to_transfer_id is None and not is_purchase(side):
        side.event.occurred_on = day.day
    if owner_denies(side.in_balance_id, side.stated_bank_day):
        untick(side)
    if was_out_by_then(side.after_balance_id, side.stated_bank_day):
        side.after_balance_id = None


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
    # Asked part way through a save, which a flush would show the database half made.
    with db.session.no_autoflush:
        named = db.session.get_one(AccountAnchorHistory, balance_id)
    return day > named.observed_on
