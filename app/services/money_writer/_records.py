"""The rows behind the ids an act is given, which leave this package by no door."""

from collections.abc import Collection

from sqlalchemy.orm.util import identity_key

from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer


def records(side_ids: Collection[int]) -> list[TransactionEntry]:
    """Return these records, in the order given.

    Asks the database once at most, and only for what the session does not hold: a save has
    nearly always read the record it changes, and Reconcile ticks many at a time.

    Args:
        side_ids: Their ids (``money_moved.Side.id``), each proven the caller's.

    Returns:
        One row each.

    Raises:
        KeyError: For an id naming none: a programming error.
    """
    held = {
        side_id: row for side_id in side_ids
        if (row := db.session.identity_map.get(
            identity_key(TransactionEntry, side_id),
        )) is not None
    }
    absent = set(side_ids) - held.keys()
    if absent:
        held.update(
            (row.id, row) for row in
            db.session.query(TransactionEntry)
            .filter(TransactionEntry.id.in_(absent))
        )
    return [held[side_id] for side_id in side_ids]


def transfer_of(record: TransactionEntry) -> Transfer | None:
    """Return the transfer *record* is a side of; a purchase or a bill's payment has none."""
    return record.expense_transfer or record.income_transfer
