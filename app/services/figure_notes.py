"""
Shekel Budget App -- What a grid cell says of the figure it draws

A figure Shekel worked out can need a word beside it: why a card's payment asks what it does
(:mod:`app.services.card_payment_notes`), or that a tax return's year is not worked out yet
(step#7648).  Each is a sentence, drawn as the tip on a small icon beside the figure.  A phone's
row has the icon alone: the item's window says the sentence under its amount (step#7758), and a
companion's row, which has no window, where it unfolds.

**Every surface that draws an item publishes this map**: the grid page (its cell, its phone
card and its Plan row), the companion's page, and the fragment a click swaps in; an item's window
asks for its own.  A template INDEXES it, so a surface that forgets it raises rather than drawing
no marker.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no write.
"""

from collections.abc import Hashable, Iterable
from dataclasses import dataclass

from app import ref_cache
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext
from app.services.card_payment_notes import PaymentNote, payment_notes_by_key
from app.services.cash_ledger import (
    AmountRule,
    DefinitionRow,
    amount_rule,
    is_worked_out,
)
from app.services.tax_refund import tax_year_settled_on
from app.services.transfer_legs import PlanItem, cell_key
from app.utils.balance_predicates import is_projected


@dataclass(frozen=True)
class NotWorkedOutNote:
    """That a tax return's row counts nothing because its year cannot be worked out.

    Attributes:
        sentence: Which return, which year, and that nothing is counted for it.
    """

    sentence: str


def figure_notes_by_key(
    items: Iterable[PlanItem], ctx: BalanceContext,
) -> "dict[Hashable, tuple[PaymentNote | NotWorkedOutNote, ...]]":
    """Return ``{cell_key(item): what its cell says of its figure}``.

    Args:
        items: The items being drawn, rows and transfer sides.
        ctx: The read pass that prices them.  Only a card's worked-out payment and a tax
            return's row ask it anything, each what it was priced from.

    Returns:
        One entry per item, ``()`` for one with nothing to say.

    Raises:
        ForeignAccountError: A payment's card belongs to another owner than *ctx*'s.
    """
    items = list(items)
    return {
        **payment_notes_by_key(items, ctx),
        **{
            cell_key(item): (_not_worked_out(item),)
            for item in items if _has_no_figure_yet(item, ctx)
        },
    }


def _has_no_figure_yet(item: PlanItem, ctx: BalanceContext) -> bool:
    """Whether *item* is an unpaid row of a tax return whose year cannot be worked out.

    One marked paid shows what it recorded, and one typed over its owner's figure, so neither
    waits for the year.
    """
    return (
        isinstance(item, Transaction)
        and is_projected(item)
        and amount_rule(item) is AmountRule.TAX_RETURN
        and not is_worked_out(DefinitionRow.of_record(item), ctx.amounts)
    )


def _not_worked_out(row: Transaction) -> NotWorkedOutNote:
    """Return the note on *row*, one of a tax return whose year cannot be worked out."""
    kind = ref_cache.tax_return_kind_member(row.template.tax_return_kind_id)
    return NotWorkedOutNote(
        f"The {kind.value} return for {tax_year_settled_on(row.occurs_on)} isn't worked out "
        "yet, so nothing is counted for it."
    )


__all__ = ["NotWorkedOutNote", "figure_notes_by_key"]
