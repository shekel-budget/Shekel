"""Balance-at-T seam -- a tax return's refunds, or taxes owed, still to come.

What the plan holds for such an item (step#7648).  Its amount is a different tax year's each
time, so no one figure is "what it costs".  The Recurring page shows the next one not yet
received or paid (:func:`next_on_tax_return`), as it shows a card's worked-out payment
(:func:`~._card_payment_doors.next_card_payment`); the Taxes tab shows the one for the year it
is on (:func:`tax_return_money_for`).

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
from app.services.tax_refund import tax_year_settled_on
from app.services.unpaid_item import UnpaidItem
from app.utils.dates import add_months
from app.utils.money import MONTHS_PER_YEAR

from ._cash_estimate import PricedOccurrence, priced_occurrences
from ._owner_definitions import definition_key
from ._unpaid import unpaid

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


@dataclass(frozen=True)
class TaxReturnMoney:
    """One refund, or tax owed, still to come.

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
) -> TaxReturnMoney | None:
    """Return the first of *template*'s refunds, or taxes owed, still to come.

    The first unpaid one due on or after the pass's day, so one already received is never it,
    even before its day.  Where no saved row is left, the first past the last saved paycheck.

    Args:
        template: A tax return's item, of the pass's owner.
        ctx: The read pass.

    Returns:
        The :class:`TaxReturnMoney`, or ``None`` with none to come: an archived item, and one
        whose schedule has ended.

    Raises:
        BaselineMissingError: This pass has no baseline scenario.
    """
    saved = [item for item in _saved(template, ctx) if item.days.due_date >= ctx.as_of]
    if saved:
        return _of_a_row(min(saved, key=lambda item: item.days.due_date), ctx)
    # It repeats once a year, so the first one past the saved paychecks is within a year of them.
    through = add_months(max(ctx.as_of, ctx.calendar().horizon()), int(MONTHS_PER_YEAR))
    for occurrence in _past_the_saved(template, ctx, through):
        if occurrence.unwritten.days.due_date >= ctx.as_of:
            return _of_an_occurrence(occurrence, ctx)
    return None


def tax_return_money_for(
    template: TransactionTemplate, ctx: "BalanceContext", year: int,
) -> TaxReturnMoney | None:
    """Return *template*'s refund, or tax owed, for tax year *year*, while it is still to come.

    One whose day is past and that nobody has marked received is still to come.  The year is
    the one its repeat's date says (:func:`~app.services.tax_refund.tax_year_settled_on`),
    whatever day it was moved to.

    Args:
        template: A tax return's item, of the pass's owner.
        ctx: The read pass.
        year: The tax year.

    Returns:
        The :class:`TaxReturnMoney`, or ``None`` where the plan holds none for the year: it was
        received or paid, its owner deleted it, or the item's dates do not reach it.

    Raises:
        BaselineMissingError: This pass has no baseline scenario.
    """
    for item in _saved(template, ctx):
        if _is_for(item, year):
            return _of_a_row(item, ctx)
    # A year is settled in the one after it.
    for occurrence in _past_the_saved(template, ctx, date(year + 1, 12, 31)):
        if _is_for(occurrence.unwritten, year):
            return _of_an_occurrence(occurrence, ctx)
    return None


def _saved(template: TransactionTemplate, ctx: "BalanceContext") -> list[UnpaidItem]:
    """Return *template*'s unpaid ones in the saved paychecks."""
    return [item for item in unpaid(ctx).items if item.definition is template]


def _past_the_saved(
    template: TransactionTemplate, ctx: "BalanceContext", through: date,
) -> list[PricedOccurrence]:
    """Return *template*'s own past the last saved paycheck, to *through*, soonest first."""
    if not definition_recurs(template):
        return []
    return priced_occurrences([template], ctx, through=through)[definition_key(template)]


def _is_for(item: UnpaidItem, year: int) -> bool:
    """Whether *item* is the money of tax year *year*; one no schedule names is of no year."""
    named_by = item.days.occurrence
    return named_by is not None and tax_year_settled_on(named_by) == year


def _of_a_row(item: UnpaidItem, ctx: "BalanceContext") -> TaxReturnMoney:
    """Return *item*, which has a saved row, at that row's own amount."""
    row = item.saved_row
    return TaxReturnMoney(
        dated_on=item.days.due_date,
        amount=amounts_by_key([row], ctx.amounts())[row.id],
        is_worked_out=(
            owns_its_amount(row) or is_worked_out(DefinitionRow.of_item(item), ctx.amounts)
        ),
    )


def _of_an_occurrence(
    occurrence: PricedOccurrence, ctx: "BalanceContext",
) -> TaxReturnMoney:
    """Return *occurrence*, which no row is saved for, at the figure its schedule gives it."""
    item = occurrence.unwritten
    return TaxReturnMoney(
        dated_on=item.days.due_date, amount=occurrence.cash,
        is_worked_out=is_worked_out(DefinitionRow.of_item(item), ctx.amounts),
    )


__all__ = ["TaxReturnMoney", "next_on_tax_return", "tax_return_money_for"]
