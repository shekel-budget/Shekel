"""
Shekel Budget App -- The row of a card's own item that one entry goes under

A card's item (:mod:`app.services.card_item`) holds one row a paycheck, placed
by the first entry dated in it, and that row stays paid
(``status_seam.card_item_refusal``), so none is ever moved in beside another.
Two writers put entries under an item: the one that records cash back
(:mod:`app.services.card_cash_back`), and the Reconcile page's, which records the
interest and the fees a statement shows
(:mod:`app.services.statement_match`, ruling#6720).  Which row takes the entry,
and whether the act placed it, is one question for both, so it is answered here
once: with two answers, one of them would place a second row in a paycheck that
holds one.

**Above** :mod:`app.services.card_item`, **which is a leaf**: placing a row is
``one_off``'s work, and what reads which item a row is of stands beneath it.

Boundary discipline (``CLAUDE.md`` Architecture): ORM rows in, a frozen
dataclass out, no Flask import, no clock read.  It MUTATES and FLUSHES, through
the producers it calls, and does NOT commit.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.enums import CardItemKindEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.card_item import NO_PRICE, card_item_for
from app.services.one_off import RowToPlace, place_row_of
from app.services.one_time_answer import NOT_ASKED
from app.services.pay_calendar import DerivedPeriod


@dataclass(frozen=True)
class ItemRow:
    """The row an entry goes under, and whether this act placed it.

    Attributes:
        row: The item's row for the paycheck.
        placed: Whether this act placed it, being the paycheck's first entry.
            The writer closes a row it placed, on the day its entry states,
            and leaves one already there on its own close day; and an undo of
            the act can take an emptied row it placed back too.
    """

    row: Transaction
    placed: bool


def item_row_for(
    card: Account, kind: CardItemKindEnum, period: DerivedPeriod,
    *, scenario_id: int,
) -> ItemRow:
    """Return *card*'s row of *kind* in *period*, placing it where the paycheck has none.

    The item itself is made here too, the first time the card needs it
    (:func:`~app.services.card_item.card_item_for`).

    Args:
        card: The card, owner-checked by the caller.
        kind: Which of its items.
        period: The paycheck the entry is budgeted in, as the owner's calendar
            derived it.
        scenario_id: The scenario the row is in.

    Returns:
        The :class:`ItemRow`.  A row it placed is still Projected: the writer
        closes it once its entry is on it.

    Raises:
        ValidationError: When *card* is not a credit card, before anything is
            written.
    """
    item = card_item_for(card, kind)
    held = (
        db.session.query(Transaction)
        .filter(
            Transaction.template_id == item.id,
            Transaction.scenario_id == scenario_id,
            Transaction.pay_period_id == period.period_id,
            Transaction.is_deleted.is_(False),
        )
        .one_or_none()
    )
    if held is not None:
        return ItemRow(row=held, placed=False)
    return ItemRow(
        row=place_row_of(
            item, period, RowToPlace(NO_PRICE, NOT_ASKED), scenario_id=scenario_id,
        ),
        placed=True,
    )


__all__ = ["ItemRow", "item_row_for"]
