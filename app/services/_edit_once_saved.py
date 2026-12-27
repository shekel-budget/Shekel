"""
Shekel Budget App -- What saving an edit form would leave, worked out before it is saved

An edit page lists what is due next with the day the save gives each
(:mod:`app.services.coming_dates`).  :func:`once_saved` is the save that list is of: what the
schedule means then, and the day its pass leaves each row on, those it writes nothing to
included.  Each half is the pass's own answer, so the page cannot promise what the save would
not do (step#5216, task#6758 and its Decisions).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, plain data out; no
Flask symbol, no write.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services._line_dates import day_due, keeps_its_cards_day
from app.services.card_line_left import on_the_days_they_had
from app.services.card_row_dates import RowDates, RowDating
from app.services.definition_accounts import (
    MoneyAccounts,
    accounts_of,
    keeps_its_accounts,
)
from app.services.generation_schedule import GenerationSchedule, TakesEffect
from app.services.line_places import DefinitionLine
from app.services.off_schedule import unpaid_rows
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import (
    Occurrence,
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
from app.utils.by_day import ByDay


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
        accounts: The ones the save leaves the definition on, by the day.
    """

    repeat: ResolvedRecurrence
    dating: RowDating
    schedule: GenerationSchedule
    rows: Mapping[int, Transaction | Transfer]
    accounts: ByDay[MoneyAccounts]

    def keeps_its_cards_day(self, row_id: int, one: Occurrence) -> bool:
        """Whether an unpaid row stays on the due date of a card the rest leave.

        Args:
            row_id: The row's id.
            one: What :attr:`repeat` gives the place it has once saved.

        Returns:
            :func:`~app.services._line_dates.keeps_its_cards_day`'s answer.
        """
        return keeps_its_cards_day(
            self.rows[row_id], self.accounts,
            self.repeat.terms_at(one.place_in_line).unit, one.day,
        )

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
        if self.schedule.sits_out_of_reach(row, self.schedule.ctx.as_of):
            paycheck = None
        dates = self.dating.of_a_kept_row(row, paycheck, place_in_line)
        if not self._is_written(row, dates):
            return day_due(row)
        return dates.day_named(row.occurs_on, is_held=False)

    def _is_written(self, row: Transaction | Transfer, dates: RowDates) -> bool:
        """Whether the save's pass writes *dates* onto *row*.

        Args:
            row: An unpaid row that answers the date it does now.
            dates: What the pass would leave it with.

        Returns:
            ``False`` for one changed by hand: whether it goes to another account with the
            others is what the save asks (**ruling#3230**).  ``False`` for a transfer that
            holds a note, where the save gives its day other accounts
            (:func:`~app.services.definition_accounts.keeps_its_accounts`).  And ``False``
            for one in a paycheck that ends before the save takes effect
            (:meth:`~app.services.generation_schedule.GenerationSchedule.is_before_the_edit`),
            but where its day has other accounts now (**ruling#5375**).
        """
        if row.is_override:
            return False
        if self.dating.moves(row, dates):
            return not keeps_its_accounts(row)
        return not self.schedule.is_before_the_edit(row)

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
        takes_effect_on: The first day whose paycheck's rows take the rest of what it says:
            the "Amount effective from" date, or today.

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
        on_the_days_they_had(
            authored_line(rule, submission.applied_to(rule)),
            accounts_of(template), accounts_of(left), ctx.calendar(),
            begins=submission.begins_at,
        ),
        left, ctx, comes_on,
    )
    schedule = GenerationSchedule.for_pass(
        ctx, comes_on=comes_on, takes_effect=TakesEffect(on=takes_effect_on),
    )
    return EditOnceSaved(
        repeat=repeat,
        dating=RowDating.once_saved(template, left, repeat, comes_on),
        schedule=schedule,
        rows={row.id: row for row in unpaid_rows(template, ctx)},
        accounts=accounts_of(left),
    )


__all__ = ["EditOnceSaved", "once_saved"]
