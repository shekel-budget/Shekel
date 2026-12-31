"""
Shekel Budget App -- Everything a plan row or a transfer holds, to compare around a save

Two readers ask whether a save changed an item, and neither may keep a list of its fields
that a new column would be missing from: whether a person has changed what a match made
(:class:`~app.services.money_writer.HandEdit`, step#7253), and whether one press takes a press
back whole (:mod:`app.services.item_receipt`, step#7758).

Architecture: no Flask imports; an ORM row in, plain data out; writes nothing.
"""

from sqlalchemy import inspect

from app.models.transaction import Transaction
from app.models.transfer import Transfer

#: What a save's own bookkeeping moves, which says nothing of what the item holds.
KEPT_BY_THE_APP = frozenset({"version_id", "updated_at"})


def stored_fields(
    item: Transaction | Transfer, *, left_out: frozenset[str],
) -> dict[str, object]:
    """Return ``{column: value}`` for every column of its own that *item* holds.

    Args:
        item: The row or transfer.
        left_out: The columns the caller does not compare.
    """
    mapped = inspect(type(item))
    held = {}
    for stored in mapped.column_attrs:
        column = stored.columns[0]
        if mapped.local_table.columns.contains_column(column) and column.name not in left_out:
            held[column.name] = getattr(item, stored.key)
    return held
