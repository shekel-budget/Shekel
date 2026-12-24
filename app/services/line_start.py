"""
Shekel Budget App -- Which row answers each date of a schedule's line when the line begins

A recurring definition's line begins when a definition that did not repeat is given a
schedule, and when how often it repeats changes (step#5216, **ruling#5684**).  The rows it
has then hold no place in the new line: a one-off's, a cleared schedule's, and those a
change of rhythm took out of the old line (:func:`~app.services.new_rhythm.end_the_old_line`).
One on a date the new line names is that occurrence's row, and the rest are off the schedule.

**It is settled once, here, and stored** (:func:`begin_the_line`): the row taken in gets its
place, and a dated row with none is off the schedule from then on, whatever later saves do to
the dates.  Asked again on every save, a $100.00 bill its owner chose to keep on Jul 24 became
the monthly $250.00 the day a date typed put that on Jul 24 too, and one bill was lost
(task#6406).  **So a door that writes a rule over rows a definition already has calls this
beside it**, or the pass that follows writes a second bill on every date a row answers.

**One row takes each date, though several can be on it** (:func:`_answering`), in every
scenario, in this order:

1. a live one ahead of a deleted one.  On an archived definition a hidden row counts as live,
   since unarchiving brings it back;
2. one still to be paid ahead of one paid, credited or cancelled: it is the one a later date
   typed moves;
3. one leaving the old line in this save ahead of one an earlier save left off the schedule.
   A kept row takes a date only where no other row answers it, which is most often a change of
   repeat put back: rent of $1,200.00 with April typed as $1,250.00, made $600.00 a paycheck
   and then monthly again, has April at $1,250.00 once;
4. one its owner changed by hand, or that holds their records, ahead of one nobody touched:
   the pass that follows removes an untouched row left over and never one of these;
5. the oldest.

**A deleted one never takes the date typed** (step#5216's task#6408, ``typed_place``).  Mar 10
deleted and "Mar 10" typed beside "every 2 months": a new one is due that day (**ruling#5860**),
and the deleted one is off the schedule.  On any other date a deleted one keeps its place and
is not owed again (**ruling#5204**).

**The dates are walked as if the schedule had no end**, so an end set later finds the row that
was there.

**A line that begins has prices of its own**
(:func:`~app.services.template_amount_service.open_next_series`, task#6205 and task#6441), a
copy of the ones before it until an amount is stated.  So an amount set beside the schedule is
the new schedule's, and a row it has nothing for keeps the price it had: a $100.00 transfer due
Apr 3, stopped and then made $250.00 a month on the 25th, still costs $100.00 on Apr 3.

**The edit page's list asks the same question before the save** (:func:`once_it_begins`), so it
shows the row each date will have.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition and the caller's read
pass in, plain values out; no Flask symbol.  :func:`begin_the_line` and
:func:`price_those_taken_from` alone write, and flush nothing of their own.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from typing import NamedTuple

from sqlalchemy import or_

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence, transfer_service
from app.services._line_dates import endless
from app.services.balance_at import BalanceContext
from app.services.line_places import DefinitionLine
from app.services.recurrence import ResolvedRecurrence, occurrences, recurrence_spec
from app.services.recurring_definition import UnsavedDefinition
from app.services.template_amount_service import current_series, open_next_series


class _TakenRow(NamedTuple):
    """A row a line takes in as it begins, and the place it takes."""

    row: Transaction | Transfer
    place_in_line: int


@dataclass(frozen=True)
class BeginningLine:
    """The rows of a line a save would begin, worked out before it is made.

    Attributes:
        starts_at_place: The new line's first place.  A row at it or after leaves the old one.
        rows: ``{place: row}`` for each date of the new line a row there is now will answer.
    """

    starts_at_place: int
    rows: Mapping[int, Transaction | Transfer]

    def place_of(self, row: Transaction | Transfer) -> int | None:
        """Return the place *row* holds once the save is made, or ``None`` for none.

        Args:
            row: A row of the definition, before any write.

        Returns:
            Its place in the new line where it is taken in, the one it has where it stays
            in the old line, and ``None`` where the save leaves it off the schedule.
        """
        for place, taken in self.rows.items():
            if taken.id == row.id:
                return place
        stays = row.place_in_line is not None and row.place_in_line < self.starts_at_place
        return row.place_in_line if stays else None


def owner_records_among(
    template: TransactionTemplate | TransferTemplate,
    rows: Collection[Transaction | Transfer],
) -> set[int]:
    """Return the ids of those of *rows*, all *template*'s, that hold their owner's records.

    Args:
        template: The definition, whose kind says which table's records are read.
        rows: Its rows.

    Returns:
        What the definition's own engine answers
        (:func:`app.services.recurrence_engine.rows_holding_owner_records` or its transfer
        twin): a note, a purchase, a payment kept, money carried in.
    """
    engine = (
        transfer_recurrence if isinstance(template, TransferTemplate)
        else recurrence_engine
    )
    return engine.rows_holding_owner_records(rows)


def _rows_a_line_could_take(
    template: TransactionTemplate | TransferTemplate, from_place: int,
) -> list[Transaction | Transfer]:
    """Return *template*'s dated rows that hold no place before *from_place*.

    Args:
        template: The definition, owner-checked by the caller.
        from_place: The first place of the line that begins.

    Returns:
        Those with no place, and those the change of rhythm takes out of the old line where
        it has not yet, in any state and in every scenario.
    """
    model, definition_id = (
        (Transfer, Transfer.transfer_template_id)
        if isinstance(template, TransferTemplate)
        else (Transaction, Transaction.template_id)
    )
    return db.session.query(model).filter(
        definition_id == template.id,
        model.user_id == template.user_id,
        model.occurs_on.isnot(None),
        or_(model.place_in_line.is_(None), model.place_in_line >= from_place),
    ).all()


def _answering(
    template: TransactionTemplate | TransferTemplate,
    rows: Collection[Transaction | Transfer], place_on: Mapping[date, int], *,
    leaving: Collection[int], typed_place: int | None,
) -> tuple[_TakenRow, ...]:
    """Return the one row that answers each date of a line that begins, per scenario.

    Args:
        template: The definition.
        rows: What :func:`_rows_a_line_could_take` read.
        place_on: The line's dates and their places, as far as *rows* reach
            (:func:`_places_by_date`).
        leaving: The ids of those of *rows* that leave the old line in this save.
        typed_place: The place of the date the owner typed or picked for the line to start
            on, or ``None`` where the application worked it out.

    Returns:
        Each row taken in, by the module docstring's order.
    """
    def is_deleted(row: Transaction | Transfer) -> bool:
        """Whether *row*'s owner deleted it, which an archived definition's is not."""
        return row.is_deleted and template.is_active

    on_a_date = [
        row for row in rows
        if row.occurs_on in place_on
        and not (is_deleted(row) and place_on[row.occurs_on] == typed_place)
    ]
    if not on_a_date:
        return ()
    with_records = owner_records_among(template, on_a_date)

    def takes_first(row: Transaction | Transfer) -> tuple[bool, bool, bool, bool, int]:
        """Return *row*'s order among those on its date, the first taking it."""
        return (
            is_deleted(row),
            row.status is not None and row.status.is_immutable,
            row.id not in leaving,
            not row.is_override and row.id not in with_records,
            row.id,
        )

    taken: dict[tuple[int, int], Transaction | Transfer] = {}
    for row in sorted(on_a_date, key=takes_first):
        taken.setdefault((row.scenario_id, place_on[row.occurs_on]), row)
    return tuple(_TakenRow(row, place) for (_scenario, place), row in taken.items())


def _places_by_date(
    resolved: ResolvedRecurrence, ctx: BalanceContext,
    rows: Collection[Transaction | Transfer],
) -> dict[date, int]:
    """Return ``{date: place}`` of *resolved*'s line, no end asked, as far as *rows* reach."""
    if not rows:
        return {}
    return {
        occurrence.day: occurrence.place_in_line
        for occurrence in occurrences(
            endless(resolved), ctx.calendar(),
            through=max(row.occurs_on for row in rows),
        )
    }


def once_it_begins(
    line: DefinitionLine, saved: ResolvedRecurrence, *, typed_place: int | None,
) -> BeginningLine:
    """Return the rows of the line a change of how often *line* repeats would begin.

    :func:`begin_the_line`'s own answer, before the save.

    Args:
        line: The definition's line as it stands.
        saved: What its schedule means once saved, its first place the new line's.
        typed_place: See :func:`_answering`.

    Returns:
        The :class:`BeginningLine` of the read pass's scenario; one with no row for an owner
        with no baseline scenario.
    """
    template, ctx = line.template, line.ctx
    if ctx.scenario is None:
        return BeginningLine(saved.starts_at_place, {})
    rows = _rows_a_line_could_take(template, saved.starts_at_place)
    taken = _answering(
        template, rows, _places_by_date(saved, ctx, rows),
        leaving={row.id for row in rows if row.place_in_line is not None},
        typed_place=typed_place,
    )
    return BeginningLine(saved.starts_at_place, {
        place: row for row, place in taken if row.scenario_id == ctx.scenario_id
    })


def begin_the_line(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext, *,
    pays_into: int | None, typed_place: int | None, left: frozenset[int] = frozenset(),
) -> frozenset[int]:
    """Open *template*'s next prices, and give each date of its new line the row that answers it.

    Called beside the write of the rule that begins the line, and on no other save.  The place
    is what a later date typed carries with it, so a paid or a deleted row takes one too.

    **A row already due keeps the price it had** (task#6205, **ruling#4960**: an old
    bill costs what it did), and one due today or later reads the new schedule's: rent made
    $2,400.00 every two months on Dec 10 has Jan 1's at the new amount, whatever day it
    starts.  It is judged on the day the row is due before the save, which is when it became
    an old bill, though the save may move it onto a card or into a later paycheck.

    Args:
        template: The definition, its rule written.  Its rows are written through the ORM.
        ctx: The caller's read pass, which may be older than the rule: a rule's meaning is
            kept by what it says, never by its id.  Its day says which rows are due already.
        pays_into: The account the save leaves a transfer paying into, ``None`` for a bill or
            a paycheck.  **Not read off** *template*, whose accounts an edit writes after its
            rule: a repeat on each statement's due date takes its dates from that card's
            terms.  Owner-checked by the caller.
        typed_place: See :func:`_answering`.
        left: The ids of the rows a change of rhythm just took out of the old line.

    Returns:
        The ids of the rows taken in, in every scenario.
    """
    series_number = open_next_series(template)
    rule = template.recurrence_rule
    resolved = ctx.resolved_for(
        recurrence_spec(rule), UnsavedDefinition(to_account_id=pays_into),
    )
    if resolved is None:
        return frozenset()
    rows = _rows_a_line_could_take(template, rule.starts_at_place)
    taken = _answering(
        template, rows, _places_by_date(resolved, ctx, rows),
        leaving=left, typed_place=typed_place,
    )
    for row, place in taken:
        _take_in(
            row, place,
            row.series_number if row.due_date < ctx.as_of else series_number,
        )
    return frozenset(row.id for row, _place in taken)


def price_those_taken_from(
    template: TransactionTemplate | TransferTemplate, typed_from: date,
) -> None:
    """Price the old bills a line just took in by the amount its save states from *typed_from*.

    :func:`begin_the_line` left each bill already due on the price it had, and its owner can
    state the new amount from a day gone by that reaches one.  **Only their own day does**
    (task#6441): the new schedule's prices can start sooner than today, on a first date just
    gone, and an old bill there still costs what it did (**ruling#4960**).  A $500.00 transfer
    due Dec 5, made monthly from that day at $300.00 on Dec 10, is $500.00.

    Args:
        template: The definition, whose line this save began, so every row of its current
            repeat was taken in by it.  Its rows are written through the ORM.
        typed_from: The form's "Amount effective from", or today where it was left blank,
            which reaches no bill already due.
    """
    series_number = current_series(template)
    begins = template.recurrence_rule.rhythm_starts_at_place
    for row in _rows_a_line_could_take(template, begins):
        if (
            row.place_in_line is not None and row.due_date >= typed_from
            and row.series_number != series_number
        ):
            _take_in(row, row.place_in_line, series_number)


def _take_in(
    row: Transaction | Transfer, place_in_line: int, series_number: int,
) -> None:
    """Write *place_in_line* onto *row*, with the price series it reads there.

    A row no repeat wrote takes the day it is due as its first
    (``ck_transactions_place_has_a_first_day`` and its transfer twin), which has stood for it
    until now (:meth:`~app.services.generation_schedule.GenerationSchedule.is_left_over`).

    Args:
        row: A dated row, in any state.  A transfer is written by the transfer service.
        place_in_line: Its place.
        series_number: Which of its definition's price series prices it.
    """
    if isinstance(row, Transfer):
        transfer_service.take_into_the_line(row, place_in_line, series_number)
        return
    row.place_in_line = place_in_line
    row.series_number = series_number
    if row.first_due_on is None:
        row.first_due_on = row.due_date


__all__ = [
    "BeginningLine",
    "begin_the_line",
    "once_it_begins",
    "owner_records_among",
    "price_those_taken_from",
]
