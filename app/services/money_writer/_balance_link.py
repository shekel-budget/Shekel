"""Which typed balance had the money already, and which had not.

Said when a statement is ticked, or answered of a payment into a card.  The balance finds
each record by it before it asks the day.
"""

from collections.abc import Collection
from datetime import date

from sqlalchemy import or_

from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.financial_event import EventSide
from app.models.transfer import Transfer
from app.services.cash_ledger import cash_anchor_facts
from app.services.money_moved import day_given

from ._records import raise_versions, records, transfer_of


def in_balance(side_ids: Collection[int], balance_id: int) -> frozenset[int]:
    """Say that this balance already had these records' money.

    Per side, never carried to a transfer's other one: that account's statement is a
    document nobody read in this act.

    Args:
        side_ids: The records, on the balance's own account
            (``fk_financial_event_sides_in_balance``).
        balance_id: The ``budget.account_anchor_history`` row.

    Returns:
        The records written: those it was not already said of.
    """
    return frozenset(
        side.id for side in records(side_ids) if tick(side, balance_id)
    )


def tick(side: EventSide, balance_id: int) -> bool:
    """Say that a balance had *side*'s money; say whether that was news.

    Args:
        side: The record.
        balance_id: The balance.
    """
    if side.in_balance_id == balance_id:
        return False
    side.in_balance_id = balance_id
    if transfer_of(side) is None:
        # A bill's popup neither shows nor posts this, so its own version stands.
        side.event.bump_for_its_rows()
    else:
        raise_versions(side)
    return True


def untick(side: EventSide) -> None:
    """End what is said of the balance that had *side*'s money.

    **Money that would then have no day keeps the one the tick gave it** (step#7254), as his
    own: a bill ticked in the balance typed for Jan 20 and then paid from another account
    still left on Jan 20.

    Args:
        side: The record.
    """
    given = day_given(side)
    side.in_balance_id = None
    keep_a_day(side, None if given is None else given.day)


def keep_a_day(side: EventSide, otherwise: date | None) -> None:
    """Give *side*'s event a day of its own, where nothing says one any more.

    A transfer ticked in the balance an account was opened with had moved by that day, and
    such a tick gives it none (``money_moved``): it is kept as having moved on it.

    Args:
        side: One of the event's sides.
        otherwise: The day it was read by until now, or ``None``.
    """
    event = side.event
    if event.occurred_on is not None or any(
        one.stated_bank_day is not None or one.line_day is not None
        for one in event.sides
    ):
        return
    ticked = [one for one in event.sides if one.in_balance_id is not None]
    if any(day_given(one) is not None for one in ticked):
        return
    days = [
        db.session.get_one(AccountAnchorHistory, one.in_balance_id).observed_on
        for one in ticked
    ]
    if otherwise is not None:
        days.append(otherwise)
    event.occurred_on = min(days)
    if event.transfer_id is None:
        # A payment's one day is both of its days until step#6238.
        side.stated_bank_day = event.occurred_on


def not_in_balance(side_id: int, balance_id: int | None) -> bool:
    """Say the last balance this side of a transfer was NOT in, or that there is none.

    Money not in that balance is in none before it, so having been found in it, or in an
    earlier one, is forgotten.

    While a transfer is unpaid the same answer is said of a forecast, and the transfer
    service writes it (step#6235's Decision).

    Args:
        side_id: The record: a side of a transfer.
        balance_id: The balance, or ``None`` where the side's day alone places it.

    Returns:
        Whether anything was written.
    """
    (side,) = records([side_id])
    says = side.after_balance_id != balance_id
    # Read before anything is written: the read would flush a save half made.
    forgets = side.in_balance_id in _up_to(side.account_id, balance_id)
    if forgets:
        untick(side)
    if says:
        side.after_balance_id = balance_id
    if says or forgets:
        raise_versions(side)
    return says or forgets


def forget_unread(account_id: int) -> dict[int, bool]:
    """End what is said of balances an account's books no longer hold, and return it.

    What the account was opened with was typed again, and its balances start there
    (``typed_balances.from_the_opening_on_clause``), so one before it has nothing to say.

    **Only a transfer has any of it to forget.**  It is asked again, since the new figure may
    be right for the very reason that the old one had not got the money.  A purchase or a bill
    he ticked in a balance has a day by that balance's, a bank line or none, so an opening
    that would leave the balance unread is refused for that day first
    (``cash_ledger.reject_books_open_on_or_after_movements``).

    Args:
        account_id: The account.

    Returns:
        ``{transfer id: whether he had said such a balance had its money}``, of the
        transfers something was forgotten of, the unpaid ones among them.
    """
    read = [fact.anchor_id for fact in cash_anchor_facts(account_id)]
    said = {}
    for transfer in db.session.query(Transfer).filter(
        Transfer.to_account_id == account_id, Transfer.after_balance_id.not_in(read),
    ):
        said[transfer.id] = False
        transfer.after_balance_id = None
    for transfer in db.session.query(Transfer).filter(
        Transfer.from_account_id == account_id,
        Transfer.paying_after_balance_id.not_in(read),
    ):
        said[transfer.id] = False
        transfer.paying_after_balance_id = None
    for side in db.session.query(EventSide).filter(
        EventSide.account_id == account_id,
        or_(
            EventSide.in_balance_id.not_in(read), EventSide.after_balance_id.not_in(read),
        ),
    ):
        was_in = side.in_balance_id not in (None, *read)
        said[transfer_of(side).id] = was_in
        if was_in:
            untick(side)
        if side.after_balance_id not in (None, *read):
            side.after_balance_id = None
        raise_versions(side)
    return said


def _up_to(account_id: int, balance_id: int | None) -> list[int]:
    """Return the account's balances up to and with this one, oldest first: none for ``None``."""
    if balance_id is None:
        return []
    ids = [fact.anchor_id for fact in cash_anchor_facts(account_id)]
    return ids[: ids.index(balance_id) + 1]
