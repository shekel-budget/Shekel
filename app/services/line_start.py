"""
Shekel Budget App -- Which row answers each date of a schedule's line when the line begins

A recurring definition's line begins when a definition that did not repeat is given a
schedule, and when how often it repeats changes (step#5216, **ruling#5684**).  The rows it
has then hold no place in the new line: those somebody added, a cleared schedule's, and those
a change of rhythm took out of the old line
(:func:`~app.services.new_rhythm.end_the_old_line`).
One on a date the new line names is that occurrence's row, and the rest are off the schedule.

**A purchase somebody added is taken in by an item's first schedule alone** (task#8006), by the
day it is due.  $50.00 planned for Dec 18 and made monthly from that day is the schedule's
first, and one on a day the schedule does not name stays beside it, whatever its state.  Once
the item repeats, one added to it is a purchase of its own (ruling#7985), which no later change
of rhythm takes: a second $30.00 on the 5th is not the 5th's bill.

**It is settled once, here, and stored** (:func:`begin_the_line`): the row taken in gets its
place, and a dated row with none is off the schedule from then on, whatever later saves do to
the dates.  Asked again on every save, a $100.00 bill its owner chose to keep on Jul 24 became
the monthly $250.00 the day a date typed put that on Jul 24 too, and one bill was lost
(task#6406).  **So a door that writes a rule over rows a definition already has calls this
beside it**, or the pass that follows writes a second bill on every date a row answers.

**One row takes each date, though several can be on it** (:func:`_answering`), in every
scenario, in this order:

1. one still to be paid ahead of one paid, credited or cancelled: it is the one a later date
   typed moves;
2. one leaving the old line in this save ahead of one an earlier save left off the schedule.
   A kept row takes a date only where no other row answers it, which is most often a change of
   repeat put back: rent of $1,200.00 with April typed as $1,250.00, made $600.00 a paycheck
   and then monthly again, has April at $1,250.00 once;
3. one its owner changed by hand, or that holds their records, ahead of one nobody touched:
   the pass that follows removes an untouched row left over and never one of these;
4. the oldest.

On an archived definition the rows its archive hid are asked as any other, since unarchiving
brings them back.

**A card's payment on paydays takes a row only where it still sits on the payday it answers**
(step#4601): one its owner moved is not that paycheck's payment, which asks for what the card
owes when the paycheck starts (**ruling#4909**).  A cancelled one an earlier switch left off
the line is taken in like any other, and the switch plans it again
(:func:`app.services.card_payoff.switch_payment`).

**A month its owner deleted takes a date no row answers, and is not owed again**
(**ruling#5204**, :func:`_deleted_answering`): Mar 10 deleted from a monthly bill is deleted from
one every 2 weeks that has a Mar 10.  **Never the date typed** (step#5216's task#6408,
``typed_place``): with "Mar 10" typed, a new one is due that day (**ruling#5860**), and the deleted
one is off the schedule.

**The dates are walked as if the schedule had no end**, so an end set later finds the row that
was there.

**A line that begins has prices of its own**
(:func:`~app.services.template_amount_service.open_next_series`, task#6205 and task#6441), a
copy of the ones before it until an amount is stated.  So an amount set beside the schedule is
the new schedule's, and a row it has nothing for keeps the price it had: a $100.00 transfer due
Apr 3, stopped and then made $250.00 a month on the 25th, still costs $100.00 on Apr 3.  **A
one-time bill's item has none before it** (step#6532): each of its purchases has an amount of its
own, and the schedule's first price is the one typed beside it.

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

from app.enums import AmountSourceEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence, transfer_service
from app.services._line_dates import endless
from app.services.amount_ownership import declare_derived
from app.services.balance_at import BalanceContext
from app.services.definition_accounts import MoneyAccounts
from app.services.deleted_occurrences import (
    dates_deleted,
    places_deleted,
    take_into_the_line,
)
from app.services.line_places import DefinitionLine, dated_rows, dates_of_the_deleted
from app.services.new_rhythm import TakesOver, deleted_replaced, rows_replaced
from app.services.payoff_row import is_paid_each_payday, sits_on_its_payday
from app.services.recurrence import (
    AuthoredLine,
    ResolvedRecurrence,
    is_its_own_place,
    occurrences,
    read_prices_from,
    recurrence_spec,
)
from app.services.recurring_definition import UnsavedDefinition
from app.services.template_amount_service import current_series, open_next_series
from app.utils.by_day import ByDay
from app.utils.dates import to_display_date


class _TakenRow(NamedTuple):
    """A row a line takes in as it begins, and the place it takes."""

    row: Transaction | Transfer
    place_in_line: int


@dataclass(frozen=True)
class BeginningLine:
    """The rows of a line a save would begin, worked out before it is made.

    Attributes:
        takes_over: Where the new line does, which says which rows leave the old one.
        rows: ``{place: row}`` for each date of the new line a row there is now will answer.
        deleted: The places of the whole line whose month its owner deleted.
    """

    takes_over: TakesOver
    rows: Mapping[int, Transaction | Transfer]
    deleted: frozenset[int]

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
        if row.place_in_line is None or self.takes_over.replaces(
            row.place_in_line, row.occurs_on, is_paid=row.status.is_immutable,
        ):
            return None
        return row.place_in_line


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


def _off_any_line(
    template: TransactionTemplate | TransferTemplate,
) -> list[Transaction | Transfer]:
    """Return *template*'s dated rows that hold no place, which a line that begins could take.

    Args:
        template: The definition, owner-checked by the caller.

    Returns:
        The rows, in any state and in every scenario.
    """
    return [row for row in dated_rows(template) if row.place_in_line is None]


def _added_to(template: TransactionTemplate) -> list[Transaction]:
    """Return every row of *template* no schedule wrote, in any state and in every scenario.

    Args:
        template: The definition, owner-checked by the caller.
    """
    return db.session.query(Transaction).filter(
        Transaction.template_id == template.id,
        Transaction.user_id == template.user_id,
        Transaction.first_due_on.is_(None),
    ).order_by(Transaction.id).all()


def _day_matched(row: Transaction | Transfer) -> date:
    """Return the day a line that begins looks for *row* on.

    The date its schedule gave it, or the day one somebody added is due.
    """
    return row.due_date if row.occurs_on is None else row.occurs_on


def _answering(
    template: TransactionTemplate | TransferTemplate,
    rows: Collection[Transaction | Transfer], place_on: Mapping[date, int], *,
    leaving: Collection[int],
) -> tuple[_TakenRow, ...]:
    """Return the one row that answers each date of a line that begins, per scenario.

    Args:
        template: The definition.
        rows: The rows it could take, which hold no place in the new line.
        place_on: The line's dates and their places, as far as *rows* reach
            (:func:`_places_by_date`).
        leaving: The ids of those of *rows* that leave the old line in this save.

    Returns:
        Each row taken in, by the module docstring's order.
    """
    # A card's payoff row is its paycheck's and no other's, so one its owner moved off the
    # payday it answers is no answer to it: that paycheck gets a payment of its own, and the
    # one moved is not a second one in the paycheck it is in (step#4601, ruling#4909).
    each_payday = isinstance(template, TransferTemplate) and is_paid_each_payday(template)
    on_a_date = [
        row for row in rows
        if _day_matched(row) in place_on
        and (not each_payday or sits_on_its_payday(row))
    ]
    if not on_a_date:
        return ()
    with_records = owner_records_among(template, on_a_date)

    def takes_first(row: Transaction | Transfer) -> tuple[bool, bool, bool, int]:
        """Return *row*'s order among those on its date, the first taking it."""
        return (
            row.status is not None and row.status.is_immutable,
            row.id not in leaving,
            not row.is_override and row.id not in with_records,
            row.id,
        )

    taken: dict[tuple[int, int], Transaction | Transfer] = {}
    for row in sorted(on_a_date, key=takes_first):
        taken.setdefault((row.scenario_id, place_on[_day_matched(row)]), row)
    return tuple(_TakenRow(row, place) for (_scenario, place), row in taken.items())


def _deleted_answering(
    dates: Collection[date], place_on: Mapping[date, int], rows: Collection[_TakenRow],
    typed_place: int | None,
) -> dict[date, int]:
    """Return the dates of a line that begins on which its owner deleted a month, and the places.

    Args:
        dates: The dates of the months deleted that the new line has no place for yet.
        place_on: The line's dates and their places (:func:`_places_by_date`).
        rows: The rows it takes in (:func:`_answering`), each ahead of a month deleted on its
            date.
        typed_place: The place of the date the owner typed or picked for the line to start
            on, or ``None`` where the application worked it out.

    Returns:
        ``{date: place}``, by the module docstring's rule.
    """
    spoken_for = {typed_place, *(row.place_in_line for row in rows)}
    return {
        day: place_on[day] for day in dates
        if day in place_on and place_on[day] not in spoken_for
    }


def _places_by_date(
    resolved: ResolvedRecurrence, ctx: BalanceContext, days: Collection[date],
) -> dict[date, int]:
    """Return ``{date: place}`` of *resolved*'s newest terms, no end asked, as far as *days* reach.

    The line that begins is theirs alone: an older repeat's bills keep the rows they have.
    """
    if not days:
        return {}
    return {
        occurrence.day: occurrence.place_in_line
        for occurrence in occurrences(
            endless(resolved), ctx.calendar(), through=max(days),
        )
        if occurrence.place_in_line >= resolved.newest.from_place
    }


def once_it_begins(
    line: DefinitionLine, saved: ResolvedRecurrence, *, typed_place: int | None,
) -> BeginningLine:
    """Return the rows of the line a change of how often *line* repeats would begin.

    :func:`begin_the_line`'s own answer, before the save.

    Args:
        line: The definition's line as it stands.
        saved: What its schedule means once saved, its first place the new line's.
        typed_place: See :func:`_deleted_answering`.

    Returns:
        The :class:`BeginningLine` of the read pass's scenario; one with no row for an owner
        with no baseline scenario.
    """
    template, ctx = line.template, line.ctx
    takes_over = TakesOver(saved.newest.from_place, saved.newest.starts_on)
    ended = deleted_replaced(template, takes_over, dates_of_the_deleted(template, ctx))
    deleted = dates_deleted(template) | {day for day in ended.values() if day is not None}
    leaving = rows_replaced(template, takes_over)
    rows = [*_off_any_line(template), *leaving]
    place_on = _places_by_date(saved, ctx, {*deleted, *(row.occurs_on for row in rows)})
    taken = _answering(
        template, rows, place_on, leaving={row.id for row in leaving},
    )
    return BeginningLine(
        takes_over,
        rows={
            place: row for row, place in taken
            if ctx.scenario is not None and row.scenario_id == ctx.scenario_id
        },
        deleted=places_deleted(template).difference(ended).union(
            _deleted_answering(deleted, place_on, taken, typed_place).values(),
        ),
    )


def begin_the_line(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext, *,
    accounts: ByDay[MoneyAccounts], typed_place: int | None, left: frozenset[int] | None,
) -> frozenset[int]:
    """Open *template*'s next prices, and give each date of its new line the row that answers it.

    Called beside the write of the rule that begins the line, and on no other save.  The place
    is what a later date typed carries with it, so a paid row takes one too, and so does a
    month deleted (:func:`~app.services.deleted_occurrences.take_into_the_line`).

    **A row already due keeps the price it had** (:func:`_keeps_its_price`), and one due
    today or later reads the new schedule's: rent made
    $2,400.00 every two months on Dec 10 has Jan 1's at the new amount, whatever day it
    starts.  It is judged on the day the row is due before the save, which is when it became
    an old bill, though the save may move it onto a card or into a later paycheck.

    Args:
        template: The definition, its rule written.  Its rows are written through the ORM.
        ctx: The caller's read pass, which may be older than the rule: a rule's meaning is
            kept by what it says, never by its id.  Its day says which rows are due already.
        accounts: The ones the save leaves it on, by the day.  **Not read off** *template*,
            whose accounts an edit writes after its
            rule: a repeat on each statement's due date takes its dates from the terms of the
            card a transfer pays.  Owner-checked by the caller.
        typed_place: See :func:`_deleted_answering`.
        left: The ids of the rows a change of rhythm just took out of the old line.
            ``None`` where *template* did not repeat until this save, and then what somebody
            added to it is taken in too (:func:`_added_to`).

    Returns:
        The ids of the rows taken in, in every scenario.
    """
    series_number = open_next_series(template)
    rule = template.recurrence_rule
    read_prices_from(rule, series_number)
    # Its new repeat alone: the older terms name none of the new line's dates, and those on
    # the due dates of a card this save leaves have none until its accounts are written.
    resolved = ctx.resolved_for(
        AuthoredLine(recurrence_spec(rule)), UnsavedDefinition.on(accounts),
    )
    if resolved is None:
        return frozenset()
    rows, deleted = _off_any_line(template), dates_deleted(template)
    if left is None and isinstance(template, TransactionTemplate):
        rows += _added_to(template)
    place_on = _places_by_date(resolved, ctx, {*deleted, *map(_day_matched, rows)})
    taken = _answering(template, rows, place_on, leaving=left or ())
    take_into_the_line(
        template, _deleted_answering(deleted, place_on, taken, typed_place),
    )
    for row, place in taken:
        _take_in(
            row, place,
            row.series_number if _keeps_its_price(row, ctx.as_of) else series_number,
        )
    return frozenset(row.id for row, _place in taken)


def _keeps_its_price(row: Transaction | Transfer, today: date) -> bool:
    """Whether *row* was due before its item's new schedule, and so costs what it did.

    Task#6205, **ruling#4960**: an old bill costs what it did.  **But for a purchase added
    today**: a figure typed today and put right today was typed wrong (step#5313).  A
    one-time $162.25 added today, due yesterday and made to repeat at $200.00, is $200.00.

    Args:
        row: A row the new schedule takes in, before any write.
        today: The day of the save.
    """
    if row.due_date >= today:
        return False
    return row.series_number is not None or to_display_date(row.created_at) != today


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
    rule = template.recurrence_rule
    for row in dated_rows(template):
        if (
            is_its_own_place(rule, row.place_in_line)
            and row.due_date >= typed_from and row.series_number != series_number
        ):
            _take_in(row, row.place_in_line, series_number)


def _take_in(
    row: Transaction | Transfer, place_in_line: int, series_number: int | None,
) -> None:
    """Write *place_in_line* onto *row*, with the price series it reads there.

    **A purchase that reads one is priced by its item from then on**, its own amount gone
    (step#6532).  A row that read one already keeps whichever it had, an amount its owner
    typed over it among them.

    A row no repeat wrote takes the day it is due as its first
    (``ck_transactions_place_has_a_first_day`` and its transfer twin), which has stood for it
    until now (:meth:`~app.services.generation_schedule.GenerationSchedule.is_left_over`),
    and as the date it answers.  One nobody gave a day is given it too: a repeating item's
    rows are known by their dates.

    Args:
        row: A row in any state.  A transfer is written by the transfer service.
        place_in_line: Its place.
        series_number: Which of its definition's price series prices it; ``None`` for a
            purchase that keeps an amount of its own.
    """
    if isinstance(row, Transfer):
        transfer_service.take_into_the_line(row, place_in_line, series_number)
        return
    row.place_in_line = place_in_line
    if row.series_number is None and series_number is not None:
        declare_derived(row, AmountSourceEnum.TEMPLATE)
    row.series_number = series_number
    if row.first_due_on is None:
        day = row.due_date
        row.first_due_on = row.occurs_on = row.stated_due_date = day


__all__ = [
    "BeginningLine",
    "begin_the_line",
    "once_it_begins",
    "owner_records_among",
    "price_those_taken_from",
]
