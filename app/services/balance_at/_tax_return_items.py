"""Balance-at-T seam -- the next of a tax return's refunds, or taxes owed, still to come.

What the Recurring page shows of such an item (step#7648).  Its amount is a different tax
year's each time, so no one figure is "what it costs"; the page shows the next one not yet
received or paid, its amount and its day from this one answer, as a card's worked-out payment
does (:func:`~._card_payment_doors.next_card_payment`).

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.transaction_template import TransactionTemplate
from app.services.amount_ownership import owns_its_amount
from app.services.cash_ledger import DefinitionRow, amounts_by_key, is_worked_out
from app.services.recurrence import definition_recurs
from app.services.unpaid_item import UnpaidItem
from app.utils.dates import add_months
from app.utils.money import MONTHS_PER_YEAR

from ._cash_estimate import priced_occurrences
from ._owner_definitions import definition_key
from ._unpaid import unpaid

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class NextOnTaxReturn:
    """The next refund, or tax owed, of one item.

    Attributes:
        dated_on: The day it is due.
        amount: What it is worth: the tax year's figure, or one its owner typed over it.
        is_worked_out: ``False`` where *amount* is the ``$0.00`` of a tax year that cannot be
            worked out, not of one that comes to nothing.
    """

    dated_on: date
    amount: Decimal
    is_worked_out: bool


def next_on_tax_return(
    template: TransactionTemplate, ctx: "BalanceContext",
) -> NextOnTaxReturn | None:
    """Return the first of *template*'s refunds, or taxes owed, still to come.

    The first unpaid one due on or after the pass's day, so one already received is never it,
    even before its day.  Where no saved row is left, the first past the last saved paycheck.

    Args:
        template: A tax return's item, of the pass's owner.
        ctx: The read pass.

    Returns:
        The :class:`NextOnTaxReturn`, or ``None`` with none to come: an archived item, and one
        whose schedule has ended.

    Raises:
        BaselineMissingError: This pass has no baseline scenario.
    """
    saved = [
        item for item in unpaid(ctx).items
        if item.definition is template and item.days.due_date >= ctx.as_of
    ]
    if saved:
        return _of_a_row(min(saved, key=lambda item: item.days.due_date), ctx)
    if not definition_recurs(template):
        return None
    # It repeats once a year, so the first one past the saved paychecks is within a year of them.
    through = add_months(max(ctx.as_of, ctx.calendar().horizon()), int(MONTHS_PER_YEAR))
    estimated = priced_occurrences([template], ctx, through=through)[definition_key(template)]
    for occurrence in estimated:
        item = occurrence.unwritten
        if item.days.due_date >= ctx.as_of:
            return NextOnTaxReturn(
                dated_on=item.days.due_date, amount=occurrence.cash,
                is_worked_out=is_worked_out(DefinitionRow.of_item(item), ctx.amounts),
            )
    return None


def _of_a_row(item: UnpaidItem, ctx: "BalanceContext") -> NextOnTaxReturn:
    """Return *item*, which has a saved row, at that row's own amount."""
    row = item.saved_row
    return NextOnTaxReturn(
        dated_on=item.days.due_date,
        amount=amounts_by_key([row], ctx.amounts())[row.id],
        is_worked_out=(
            owns_its_amount(row) or is_worked_out(DefinitionRow.of_item(item), ctx.amounts)
        ),
    )


__all__ = ["NextOnTaxReturn", "next_on_tax_return"]
