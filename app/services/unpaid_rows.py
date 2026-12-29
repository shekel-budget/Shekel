"""
Shekel Budget App -- the saved rows of what is unpaid

What is unpaid is one answer, :func:`app.services.balance_at.unpaid` (step#5219), and it
answers items.  A list that draws a button for one, or settles it, acts on the row it is saved
as: the row's id and version, and its purchases.  :func:`unpaid_rows` is how such a reader
goes from the items it took to their rows, for every reader that takes several; one item's own
is :attr:`~app.services.unpaid_item.UnpaidItem.saved_row`.

Services-boundary discipline (``CLAUDE.md`` Architecture): one read; no write and no Flask
symbol.
"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy.orm.interfaces import LoaderOption

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.unpaid_item import UnpaidSide


def unpaid_rows[Row: (Transaction, Transfer)](
    sides: Iterable[UnpaidSide], model: type[Row], loads: tuple[LoaderOption, ...] = (),
) -> list[Row]:
    """Return the saved rows of those of *sides* that are *model*'s, each once, by id.

    Args:
        sides: The sides a reader took from the pass's list.
        model: ``Transaction`` for its bills and income, ``Transfer`` for its transfers.
        loads: What the reader reads off each beside its own columns and its definition, which
            the list holds loaded.

    Returns:
        The rows.  One statement more, with what *loads* select in, where any is asked for;
        none otherwise.

    Raises:
        ValueError: One of them has no saved row.
    """
    found = {
        side.item.saved_row.id: side.item.saved_row
        for side in sides if side.item.key.table == model.__tablename__
    }
    if found and loads:
        return (
            db.session.query(model).options(*loads)
            .filter(model.id.in_(list(found))).order_by(model.id).all()
        )
    return [found[row_id] for row_id in sorted(found)]


__all__ = ["unpaid_rows"]
