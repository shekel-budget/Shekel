"""Which typed balance had the money already, and which had not.

Said when a statement is ticked, or answered of a payment into a card.  The balance finds
each record by it before it asks the day.
"""

from collections.abc import Collection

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


def _up_to(account_id: int, balance_id: int | None) -> list[int]:
    """Return the account's balances up to and with this one, oldest first: none for ``None``."""
    if balance_id is None:
        return []
    ids = [fact.anchor_id for fact in cash_anchor_facts(account_id)]
    return ids[: ids.index(balance_id) + 1]
