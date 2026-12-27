"""
Shekel Budget App -- Bringing back one month deleted from a repeating item

The one act that clears a deletion (step#5217, finding#1572).  A deleted month is a record on its
item (:mod:`app.services.deleted_occurrences`): :func:`bring_back` removes the record and plans
that one month, as the schedule plans any other.

**It comes back at the item's amount and date as they are now, and unpaid** (step#5217's
Decision): what was typed on the month alone went with its row, and so did a payment.  $165.30
due Feb 1, typed as $170.00 and deleted, is $180.00 back once the item is $180.00 from Jan 1.
One whose paycheck has ended comes back overdue, since it is owed.  One past the saved paychecks
gets its row when that paycheck is added, as the months around it do.

**On a card it is due the day it was before it was deleted, or today where the card's balance was
typed without it** (:func:`_comes_onto_its_card`, step#5217's Decision).  A card's balance holds
every bill dated on or before the day it was typed for (ruling#2926), so one dated too early is
taken for money already owed there, and never paid.  $40.00 of water due Dec 13 is deleted on
checking and its item moved to the card, whose balance is typed Dec 20: back on Dec 28 it is due
Dec 28, and the card owes $40.00 more.  $100.00 due Mar 10, inside a balance typed Mar 15, is
deleted and back on Mar 20: due Mar 10, inside it still.

**Only one the schedule still has can come back** (step#5217's Decision): the item is active, its
end does not stop the month, and no opening balance holds it.  $50.00 on the 10th with March
deleted, made every two months from Apr 10, has no Mar 10 to bring back.  The deletion is kept,
so the month is still deleted if the schedule has it again.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition and the caller's read
pass in, plain values out; no Flask symbol, and no commit.
"""

from dataclasses import replace
from datetime import date
from typing import NamedTuple

from app.exceptions import NotFoundError, ValidationError
from app.models.deleted_occurrence import DeletedOccurrence
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext
from app.services.card_row_dates import RowDating
from app.services.cash_ledger import cash_anchor_facts
from app.services.generation_schedule import GenerationSchedule
from app.services.line_places import dates_of_the_deleted
from app.services.recurrence import (
    OccurrencePlacement,
    ResolvedRecurrence,
    RowsComeOn,
    definition_recurs,
    occurrence_walk,
    projected_occurrence_placements,
)
from app.services.recurring_definition import resolved_definition
from app.utils.dates import display_today


class DeletedMonth(NamedTuple):
    """One deleted month its item's schedule still has, so it can come back.

    Attributes:
        id: Its record's (:class:`~app.models.deleted_occurrence.DeletedOccurrence`), which a
            press names.
        placement: The date and the paycheck the schedule has it on now.
    """

    id: int
    placement: OccurrencePlacement


def months_to_bring_back(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> tuple[DeletedMonth, ...]:
    """Return the months deleted from *template* that can come back, by date.

    Args:
        template: The definition, owner-checked by the caller.
        ctx: The caller's read pass.

    Returns:
        Each :class:`DeletedMonth`; none for an item that is archived or does not repeat, and
        none for an owner with no baseline scenario, who has no rows.
    """
    resolved = _as_if_none_were_deleted(template, ctx)
    if resolved is None:
        return ()
    # A month whose paycheck was removed is past the saved ones, where the saved walk stops.
    through = max(
        (*dates_of_the_deleted(template, ctx).values(), ctx.calendar().horizon()),
    )
    records = {
        month.place_in_line: month.id for month in template.deleted_occurrences
        if month.place_in_line is not None
    }
    return tuple(
        DeletedMonth(records[placement.place_in_line], placement)
        for placement in projected_occurrence_placements(
            resolved, ctx.calendar(), through=through,
        )
        if placement.place_in_line in records and placement.period is not None
    )


def bring_back(
    template: TransactionTemplate | TransferTemplate, record_id: int, ctx: BalanceContext,
) -> DeletedMonth:
    """Bring one month deleted from *template* back: it is planned again, unpaid.

    Removes the record and writes the month's row, unless its paycheck is not saved yet.
    Flushes and never commits.

    Args:
        template: The definition, owner-checked by the caller.
        record_id: The deletion's, as :attr:`DeletedMonth.id` names it.
        ctx: The caller's read pass.

    Returns:
        The month, on the date it is back on.

    Raises:
        NotFoundError: *template* has no such deletion: it is another item's, or already back.
        ValidationError: The month cannot come back as things stand; the sentence says why.
    """
    record = next((one for one in template.deleted_occurrences if one.id == record_id), None)
    if record is None:
        raise NotFoundError(f"Deleted month {record_id} not found.")
    month = next(
        (one for one in months_to_bring_back(template, ctx) if one.id == record_id), None,
    )
    if month is None:
        raise ValidationError(_why_it_cannot(template, record, ctx))
    template.deleted_occurrences.remove(record)
    if month.placement.period.is_projected:
        return month
    engine = (
        transfer_recurrence if isinstance(template, TransferTemplate) else recurrence_engine
    )
    engine.generate_for_template(
        template,
        GenerationSchedule.for_pass(
            ctx, comes_on=_comes_onto_its_card(template, record, month.placement),
            is_an_edit=False,
        ),
        ctx.scenario_id, only_place=month.placement.place_in_line,
    )
    return month


def _comes_onto_its_card(
    template: TransactionTemplate | TransferTemplate, record: DeletedOccurrence,
    placement: OccurrencePlacement,
) -> RowsComeOn | None:
    """Return the day the month's row comes onto the card it is back on.

    **Today for a bill whose day no balance of the card covered until after it was deleted**:
    each was typed without it.  A payment into the card is inside no balance until it is marked
    paid (ruling#6516), so it has the day it had.

    Args:
        template: The definition.
        record: The month's deletion.
        placement: The date it is back on.

    Returns:
        What the pass says of that one row; ``None`` where no card dates it.
    """
    dates = RowDating.of(template).of_one_brought_back(
        placement, record.on_card_id, record.on_card_from,
    )
    if dates.on_card_from is None:
        return None
    came_on = dates.on_card_from
    if isinstance(template, TransactionTemplate) and record.on_card_id is not None:
        typed_over_it = [
            balance.asserted_at for balance in cash_anchor_facts(record.on_card_id)
            if balance.observed_on.civil >= dates.due_date
        ]
        if typed_over_it and min(typed_over_it) > record.created_at:
            came_on = display_today()
    return RowsComeOn(came_on, is_a_month_back=True)


def _as_if_none_were_deleted(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> ResolvedRecurrence | None:
    """Return what *template*'s schedule means with no month of it deleted.

    Args:
        template: The definition.
        ctx: The caller's read pass.

    Returns:
        The :class:`~app.services.recurrence.ResolvedRecurrence`, or ``None`` where there is no
        deletion to ask it about or nothing to plan.
    """
    if (
        ctx.scenario is None or not template.deleted_occurrences
        or not definition_recurs(template)
    ):
        return None
    resolved = resolved_definition(template, ctx)
    return None if resolved is None else replace(resolved, deleted=frozenset())


def _why_it_cannot(
    template: TransactionTemplate | TransferTemplate, record: DeletedOccurrence,
    ctx: BalanceContext,
) -> str:
    """Return the sentence saying why *record*'s month cannot come back.

    Args:
        template: The definition.
        record: One of its deletions, which :func:`months_to_bring_back` leaves out.
        ctx: The caller's read pass.
    """
    if not template.is_active:
        return (
            f"{template.name} is archived. Bring it back from the archive first, then this "
            f"month."
        )
    resolved = _as_if_none_were_deleted(template, ctx)
    held: date | None = None if resolved is None else next(
        (
            one.occurrence
            for one in occurrence_walk(resolved, ctx.calendar()).below_the_books
            if one.place_in_line == record.place_in_line
        ),
        None,
    )
    if held is not None:
        return (
            f"An account's opening balance already includes {template.name} on "
            f"{held.isoformat()}, so it stays deleted."
        )
    return f"{template.name} is no longer due on that date, so there is nothing to bring back."


__all__ = ["DeletedMonth", "bring_back", "months_to_bring_back"]
