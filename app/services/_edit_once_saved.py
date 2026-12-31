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
from typing import NamedTuple

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services._line_dates import (
    comes_back_with_its_money,
    day_due,
    goes_with_its_money,
    keeps_its_cards_day,
)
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
from app.services.saved_money_day import money_day_going
from app.utils.by_day import ByDay


class DayLeft(NamedTuple):
    """The day a save leaves one occurrence due.

    Attributes:
        due: The day, as the item's edit page names it.
        moves_on: The day its money moves, where its bank is closed the day it is due
            (:mod:`app.utils.money_day`); ``None`` where it moves on the day it is due.
    """

    due: date
    moves_on: date | None


def _where_it_moves(due: date, money_day: date) -> date | None:
    """Return *money_day* where it is another than *due*: :attr:`DayLeft.moves_on`."""
    return None if money_day == due else money_day


@dataclass(frozen=True)
class EditOnceSaved:
    """What a save still to be made leaves.

    Attributes:
        was: What the schedule means as it stands.
        repeat: What it means then, its stop and its books the ones the form's accounts give it.
        dating: How the save's pass dates each row it writes
            (:meth:`~app.services.card_row_dates.RowDating.once_saved`).
        schedule: The save's pass, which says the rows it reaches.
        rows: The unpaid rows by id, as they stand.
        accounts: The ones the save leaves the definition on, by the day.
    """

    was: ResolvedRecurrence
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

    def goes_with_its_money(self, row_id: int, one: Occurrence) -> bool:
        """Whether the save takes an unpaid row that keeps its date to another paycheck.

        Args:
            row_id: The row's id.
            one: What :attr:`repeat` gives the place it has once saved.

        Returns:
            :func:`~app.services._line_dates.goes_with_its_money`'s answer; for a row of an
            archived item, what bringing the item back does
            (:func:`~app.services._line_dates.comes_back_with_its_money`).
        """
        row, calendar = self.rows[row_id], self.schedule.calendar
        if not row.template.is_active:
            return comes_back_with_its_money(row, self.repeat, calendar, one)
        return goes_with_its_money(row, self.repeat, calendar, one, was=(self.was,))

    def day_of(
        self, row_id: int, paycheck: DerivedPeriod | None, place_in_line: int | None,
    ) -> DayLeft:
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
            return self.day_left_alone(row_id)
        return DayLeft(
            dates.day_named(row.occurs_on, is_held=False),
            self._moves_on(dates.off_a_card, place_in_line, row.payday),
        )

    def day_left_alone(self, row_id: int) -> DayLeft:
        """Return the day an unpaid row the save writes nothing to is due.

        **Its money moves by what the row is now**, its account among it, and by the way the
        save says a closed bank sends it, which no row stores.

        Args:
            row_id: The row's id.
        """
        row = self.rows[row_id]
        return DayLeft(day_due(row), _where_it_moves(
            row.due_date, money_day_going(row, before=self.repeat.closed_days.before),
        ))

    def _moves_on(self, due: date, place_in_line: int | None, payday: date) -> date | None:
        """Return :attr:`DayLeft.moves_on` for one the save plans, or writes a row for.

        Args:
            due: The day its terms give it, before any card dates it later.
            place_in_line: Its place, or ``None`` for a row with none, which the newest terms
                date.
            payday: The first day of the paycheck it is in, or *due* past the saved ones.
        """
        repeat = self.repeat
        terms = repeat.newest if place_in_line is None else repeat.terms_at(place_in_line)
        return _where_it_moves(due, repeat.money_day_of_one_due(due, terms, payday=payday))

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

    def day_of_one_moved(self, placement: OccurrencePlacement) -> DayLeft:
        """Return the day a row the save, or a later pass, puts on *placement*'s date is due.

        Args:
            placement: See :meth:`day_of_one_added`.

        Returns:
            Its date, and where its money moves then.
        """
        day, paycheck = placement.occurrence, placement.period
        return DayLeft(day, self._moves_on(
            day, placement.place_in_line, day if paycheck is None else paycheck.start_date,
        ))

    def day_of_one_added(self, placement: OccurrencePlacement) -> DayLeft:
        """Return the day the row the save, or a later pass, writes for *placement* is due.

        Args:
            placement: One of :attr:`repeat`'s dates with the paycheck that funds it, or with
                none past the saved ones.

        Returns:
            The day.
        """
        on_its_date = self.day_of_one_moved(placement)
        if placement.period is None:
            return on_its_date
        return on_its_date._replace(due=self.dating.of_an_added_row(placement).day_named(
            placement.occurrence, is_held=False,
        ))


def once_saved(
    line: DefinitionLine, submission: RecurrenceSubmission, left: UnsavedDefinition,
    takes_effect_on: date,
) -> EditOnceSaved:
    """Return what is left once *submission*, its date settled, is saved.

    Args:
        line: The definition's line as it stands.
        submission: The settled submission.
        left: The accounts, the answer for money left over and the way a closed bank sends it
            the save leaves it with.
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
        was=line.resolved,
        repeat=repeat,
        dating=RowDating.once_saved(template, left, repeat, comes_on),
        schedule=schedule,
        rows={row.id: row for row in unpaid_rows(template, ctx)},
        accounts=accounts_of(left),
    )


__all__ = ["DayLeft", "EditOnceSaved", "once_saved"]
