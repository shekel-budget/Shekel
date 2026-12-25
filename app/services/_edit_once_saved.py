"""
Shekel Budget App -- What saving an edit form would leave, worked out before it is saved

An edit page lists what is due next with the day the save gives each
(:mod:`app.services.coming_dates`).  :func:`once_saved` is the save that list is of: what the
schedule means then, how its pass dates each row it writes, and which rows it writes nothing
to.  Each half is the pass's own answer, so the page cannot promise what the save would not do
(step#5216, task#6758 and its Decisions).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain data out; no
Flask symbol, no write.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_recurrence
from app.services._line_dates import day_due
from app.services.card_row_dates import RowDating
from app.services.generation_schedule import GenerationSchedule, TakesEffect
from app.services.line_places import DefinitionLine
from app.services.line_start import owner_records_among
from app.services.off_schedule import unpaid_rows
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import (
    OccurrencePlacement,
    RecurrenceSubmission,
    ResolvedRecurrence,
    authored_line,
)
from app.services.recurring_definition import (
    UnsavedDefinition,
    resolved_submission,
    rows_an_edit_adds,
)


@dataclass(frozen=True)
class EditOnceSaved:
    """What a save still to be made leaves.

    Attributes:
        repeat: What the schedule means then, its stop and its books the ones the form's
            accounts give it.
        dating: How the save's pass dates each row it writes
            (:meth:`~app.services.card_row_dates.RowDating.once_saved`).
        schedule: The save's pass, which says the rows it reaches.
        rows: The unpaid rows by id, as they stand.
        not_written: The ids of those the pass writes nothing to (:func:`_not_written`).
    """

    repeat: ResolvedRecurrence
    dating: RowDating
    schedule: GenerationSchedule
    rows: Mapping[int, Transaction | Transfer]
    not_written: Collection[int]

    def day_of(
        self, row_id: int, paycheck: DerivedPeriod | None, place_in_line: int | None,
    ) -> date:
        """Return the day an unpaid row that answers the date it does now is due.

        Args:
            row_id: The row's id.
            paycheck: The one :attr:`repeat` funds its date in, or ``None`` where it keeps the
                day it has.  A row in a paycheck that has ended keeps it too, whichever its
                date is in (``recurrence_engine._pass._named_by``).
            place_in_line: The place the save leaves it at, whose terms date it in
                *paycheck*.

        Returns:
            The day, on the account the save leaves it on.
        """
        row = self.rows[row_id]
        if row_id in self.not_written:
            return day_due(row)
        if self.schedule.sits_out_of_reach(row, self.schedule.ctx.as_of):
            paycheck = None
        return self.dating.of_a_kept_row(row, paycheck, place_in_line).day_named(
            row.occurs_on, is_held=False,
        )

    def day_of_one_added(self, placement: OccurrencePlacement) -> date:
        """Return the day the row the save, or a later pass, writes for *placement* is due.

        Args:
            placement: One of :attr:`repeat`'s dates with the paycheck that funds it, or with
                none past the saved ones.

        Returns:
            The day.
        """
        day = placement.occurrence
        if placement.period is None:
            return day
        return self.dating.of_an_added_row(placement).day_named(day, is_held=False)


def once_saved(
    line: DefinitionLine, submission: RecurrenceSubmission, left: UnsavedDefinition,
    takes_effect_on: date,
) -> EditOnceSaved:
    """Return what is left once *submission*, its date settled, is saved.

    Args:
        line: The definition's line as it stands.
        submission: The settled submission.
        left: The accounts and the answer for money left over the save leaves it with.
        takes_effect_on: The first day whose paycheck's rows go to those accounts.

    Returns:
        The :class:`EditOnceSaved`.

    Raises:
        RecurrenceResolutionError: The form states a repeat the application cannot read.
        BaselineMissingError: See
            :func:`~app.services.recurring_definition.resolved_submission`.
    """
    template, ctx = line.template, line.ctx
    comes_on = rows_an_edit_adds(template, ctx, submission, line.today)
    rule = template.recurrence_rule
    repeat = resolved_submission(
        authored_line(rule, submission.applied_to(rule)), left, ctx, comes_on,
    )
    schedule = GenerationSchedule.for_pass(
        ctx, comes_on=comes_on, takes_effect=TakesEffect(on=takes_effect_on),
    )
    rows = unpaid_rows(template, ctx)
    return EditOnceSaved(
        repeat=repeat,
        dating=RowDating.once_saved(template, left, repeat, comes_on),
        schedule=schedule,
        rows={row.id: row for row in rows},
        not_written=_not_written(template, left, schedule, rows),
    )


def _not_written(
    template: object, left: UnsavedDefinition, schedule: GenerationSchedule,
    rows: Collection[Transaction | Transfer],
) -> frozenset[int]:
    """Return the ids of those of *rows* the save's pass writes nothing to where they are.

    Args:
        template: The definition, before the save.
        left: What the save leaves it with.
        schedule: The save's pass.
        rows: Its unpaid rows.

    Returns:
        One changed by hand: whether it goes to another account with the others is what the
        save asks (**ruling#3230**).  One in a paycheck that ends before the save takes effect
        (:meth:`~app.services.generation_schedule.GenerationSchedule.is_before_the_edit`).
        And a transfer that holds a note, between accounts the save changes
        (:func:`~app.services.transfer_recurrence.rows_the_definition_reattributes`).
    """
    held = {
        row.id for row in rows if row.is_override or schedule.is_before_the_edit(row)
    }
    if isinstance(template, TransferTemplate):
        held |= (
            transfer_recurrence.rows_the_definition_reattributes(rows, left)
            & owner_records_among(template, rows)
        )
    return frozenset(held)


__all__ = ["EditOnceSaved", "once_saved"]
