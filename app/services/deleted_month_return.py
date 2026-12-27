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

**It is planned whatever other row of the item is in its paycheck** (step#5217's Decision,
:meth:`~app.services.recurrence_engine.GenerationPlan.answering`): $500.00 of groceries comes back
beside $60.00 typed on the row that $40.00 left over was carried onto.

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
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app.exceptions import NotFoundError, ValidationError
from app.models.deleted_occurrence import DeletedOccurrence
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services.balance_at import BalanceContext, cash_if_planned
from app.services.card_row_dates import RowDates, RowDating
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
from app.utils.due_days import day_on_a_card


class DeletedMonth(NamedTuple):
    """One deleted month its item's schedule still has, so it can come back.

    Attributes:
        id: Its record's (:class:`~app.models.deleted_occurrence.DeletedOccurrence`), which a
            press names.
        placement: The date and the paycheck the schedule has it on now.
    """

    id: int
    placement: OccurrencePlacement


class OfferedMonth(NamedTuple):
    """One of them as its item's edit page lists it (**ruling#7230**).

    Attributes:
        id: :attr:`DeletedMonth.id`.
        was_due: The day it was due, by the schedule as it is now.
        amount: What it comes back at, or ``None`` for a card's worked-out payment, which has no
            figure until it is planned (:func:`~app.services.balance_at.cash_if_planned`).
    """

    id: int
    was_due: date
    amount: Decimal | None


class BroughtBack(NamedTuple):
    """One month brought back.

    Attributes:
        was_due: :attr:`OfferedMonth.was_due`.
        due_on: The day it is due now, later where it comes onto a card today.
    """

    was_due: date
    due_on: date


def offered(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> tuple[OfferedMonth, ...]:
    """Return the months of *template* that can come back, as its edit page lists them, by date.

    Args:
        template: The definition, owner-checked by the caller.
        ctx: The caller's read pass.

    Returns:
        Each :class:`OfferedMonth` of :func:`months_to_bring_back`'s.

    Raises:
        AmountUnresolvable: The item states no price for one, as its row would refuse.
    """
    months = months_to_bring_back(template, ctx)
    if not months:
        return ()
    records = {record.id: record for record in template.deleted_occurrences}
    dated = [_once_back(template, records[one.id], one.placement)[1] for one in months]
    amounts = cash_if_planned(
        template,
        [(one.placement, dates.due_date) for one, dates in zip(months, dated, strict=True)],
        ctx,
    )
    return tuple(
        OfferedMonth(one.id, _was_due(records[one.id], dates), amount)
        for one, dates, amount in zip(months, dated, amounts, strict=True)
    )


def could_come_back(row: Transaction, ctx: BalanceContext) -> bool:
    """Whether the month *row* is could be brought back, were it deleted now.

    What the delete's question may promise (**ruling#7231**): a bill a change of its schedule left
    behind is one the schedule has no date for, and deleting it is for good (**ruling#7240**).

    Args:
        row: A live row of a repeating item.
        ctx: The caller's read pass.
    """
    resolved = _as_if_none_were_deleted(row.template, ctx)
    return resolved is not None and row.place_in_line is not None and any(
        placement.place_in_line == row.place_in_line
        for placement in _planned(resolved, ctx, row.occurs_on)
    )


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
    records = {
        month.place_in_line: month.id for month in template.deleted_occurrences
        if month.place_in_line is not None
    }
    resolved = _as_if_none_were_deleted(template, ctx) if records else None
    if resolved is None:
        return ()
    return tuple(
        DeletedMonth(records[placement.place_in_line], placement)
        for placement in _planned(
            resolved, ctx, max(dates_of_the_deleted(template, ctx).values(), default=date.min),
        )
        if placement.place_in_line in records
    )


def bring_back(
    template: TransactionTemplate | TransferTemplate, record_id: int, ctx: BalanceContext,
) -> BroughtBack:
    """Bring one month deleted from *template* back: it is planned again, unpaid.

    Removes the record and writes the month's row, unless its paycheck is not saved yet.
    Flushes and never commits.

    Args:
        template: The definition, owner-checked by the caller.
        record_id: The deletion's, as :attr:`DeletedMonth.id` names it.
        ctx: The caller's read pass.

    Returns:
        The :class:`BroughtBack`.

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
    comes_on, dates = _once_back(template, record, month.placement)
    back = BroughtBack(_was_due(record, dates), dates.due_date)
    template.deleted_occurrences.remove(record)
    if month.placement.period.is_projected:
        return back
    engine = (
        transfer_recurrence if isinstance(template, TransferTemplate) else recurrence_engine
    )
    engine.generate_for_template(
        template,
        GenerationSchedule.for_pass(
            ctx, comes_on=comes_on, is_an_edit=False,
        ),
        ctx.scenario_id, only_place=month.placement.place_in_line,
    )
    return back


def _once_back(
    template: TransactionTemplate | TransferTemplate, record: DeletedOccurrence,
    placement: OccurrencePlacement,
) -> tuple[RowsComeOn | None, RowDates]:
    """Return what the pass is told of *record*'s month, and the dates it then writes on it."""
    comes_on = _comes_onto_its_card(template, record, placement)
    return comes_on, RowDating.of(template, comes_on=comes_on).of_an_added_row(placement)


def _was_due(record: DeletedOccurrence, dates: RowDates) -> date:
    """Return the day *record*'s month was due, by the schedule as it is now.

    Its owner looks for the bill they deleted, so it is never the day a card would date it once
    back: two bills deleted off checking whose item is on a card since would both read as today.

    Args:
        record: The month's deletion, which knows the day it had come onto a card.
        dates: What it has once back.
    """
    if record.on_card_from is None:
        return dates.first_due_on
    return day_on_a_card(dates.first_due_on, record.on_card_from)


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
        The :class:`~app.services.recurrence.ResolvedRecurrence`, or ``None`` where there is
        nothing to plan: an archived item, or one that does not repeat.
    """
    if ctx.scenario is None or not definition_recurs(template):
        return None
    resolved = resolved_definition(template, ctx)
    return None if resolved is None else replace(resolved, deleted=frozenset())


def _planned(
    resolved: ResolvedRecurrence, ctx: BalanceContext, through: date,
) -> Iterator[OccurrencePlacement]:
    """Yield each date *resolved* has that a paycheck, saved or to come, pays for.

    Args:
        resolved: What a schedule means.
        ctx: The caller's read pass.
        through: A day to reach where the saved paychecks stop before it: a month whose paycheck
            was removed is past them.
    """
    return (
        placement for placement in projected_occurrence_placements(
            resolved, ctx.calendar(), through=max(through, ctx.calendar().horizon()),
        )
        if placement.period is not None
    )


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
            f"{held:%b %-d, %Y}, so it stays deleted."
        )
    return f"{template.name} is no longer due on that date, so there is nothing to bring back."


__all__ = [
    "BroughtBack", "DeletedMonth", "OfferedMonth", "bring_back", "could_come_back",
    "months_to_bring_back", "offered",
]
