"""Which typed balance had the money already, and which had not.

Said when a statement is ticked, or answered of a payment into a card.  The balance finds
each record by it before it asks the day.
"""

from collections.abc import Collection

from sqlalchemy import or_

from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services.cash_ledger import cash_anchor_facts

from ._records import raise_plans_version, records, transfer_of


def in_balance(side_ids: Collection[int], balance_id: int) -> frozenset[int]:
    """Say that this balance already had these records' money.

    Per side, never carried to a transfer's other one: that account's statement is a
    document nobody read in this act.

    Args:
        side_ids: The records, on the balance's own account
            (``fk_transaction_entries_reconciled_by``).
        balance_id: The ``budget.account_anchor_history`` row.

    Returns:
        The records written: those it was not already said of.
    """
    changed = [
        record for record in records(side_ids) if record.reconciled_by_id != balance_id
    ]
    for record in changed:
        record.reconciled_by_id = balance_id
        if transfer_of(record) is not None:
            # A bill's popup neither shows nor posts this, so its version stands.
            raise_plans_version(record)
    return frozenset(record.id for record in changed)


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
    (record,) = records([side_id])
    # The card's side keeps it on the transfer until step#6237.
    kept_on = record.income_transfer or record
    says = kept_on.after_balance_id != balance_id
    # Read before anything is written: the read would flush a save half made.
    forgets = record.reconciled_by_id in _up_to(record.account_id, balance_id)
    if says:
        kept_on.after_balance_id = balance_id
    if forgets:
        record.reconciled_by_id = None
    if says or forgets:
        raise_plans_version(record)
    return says or forgets


def forget_unread(account_id: int, opened_with: int) -> dict[int, bool]:
    """End what is said of balances an account's books no longer hold, and return it.

    What the account was opened with was typed again, and its balances start there
    (``typed_balances.from_the_opening_on_clause``), so one before it has nothing to say.

    **What he ticked of a purchase or a bill moves to the new one**: the bank had taken it by
    the day of the balance it was in, and the new one is for that day or later.  **Of a
    transfer it is asked again**, since the new figure may be right for the very reason that
    the old one had not got the money.

    Args:
        account_id: The account.
        opened_with: The balance its opening names now.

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
    for record in db.session.query(TransactionEntry).filter(
        TransactionEntry.account_id == account_id,
        or_(
            TransactionEntry.reconciled_by_id.not_in(read),
            TransactionEntry.after_balance_id.not_in(read),
        ),
    ):
        transfer = transfer_of(record)
        if transfer is None:
            record.reconciled_by_id = opened_with
            continue
        was_in = record.reconciled_by_id not in (None, *read)
        said[transfer.id] = was_in
        if was_in:
            record.reconciled_by_id = None
        if record.after_balance_id not in (None, *read):
            record.after_balance_id = None
        raise_plans_version(record)
    return said


def _up_to(account_id: int, balance_id: int | None) -> list[int]:
    """Return the account's balances up to and with this one, oldest first: none for ``None``."""
    if balance_id is None:
        return []
    ids = [fact.anchor_id for fact in cash_anchor_facts(account_id)]
    return ids[: ids.index(balance_id) + 1]
