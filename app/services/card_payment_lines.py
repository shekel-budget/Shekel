"""
Shekel Budget App -- What a change of a card's terms does to the payments on its due dates

A payment that repeats on each statement's due date is known by its place in its line
(step#5216, **ruling#5682**), and its dates are worked out from the card's terms, so
correcting the closing or the due day changes them with nothing written on the payment.  "If
I change the closing date for the statement I'm not creating a new statement": every payment
keeps its statement, a paid one is not owed again and a deleted one stays deleted.

**What has to be written is where the line starts.**  A rule stores one date and the place
it holds (``starts_on``, ``starts_at_place``), and under new terms the first due date from
that day on can be another statement's: due the 15th, from Dec 4, the first is Dec 15; due
the 1st it is Jan 1, though Dec 15's statement is now due Dec 1.  :func:`restated` pairs a
statement either side of the change and stores its new date with the place it already had.

**A payment from before the line's current dates is dated by its own row**
(**ruling#5685**), so it is that row's day that says which statement it is for, and it moves
with it as the others do (:func:`_older_changing`, :func:`_move_the_older`).

:func:`follow_the_terms` restates every payment into the card, archived ones too, brings the
rows of each active one into line by the pass no edit runs, and says what became of what
their owner had changed (:class:`FollowedPayment`).  It asks nothing (step#5216's record on
task#5692): moving a payment loses nothing typed on it, and leaving it makes no second one.

Services-boundary discipline (``CLAUDE.md`` Architecture): a card and the caller's read pass
in, plain values out; no Flask symbol.  It flushes and never commits.
"""

import enum
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import islice

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_recurrence, transfer_service
from app.services._line_dates import (
    LineDates,
    end_that_follows,
    last_admitted,
    put_by_hand,
    without_its_end,
)
from app.services._recurrence_maintain import rows_re_dated
from app.services.amount_ownership import owns_its_amount
from app.services.balance_at import BalanceContext
from app.services.card_row_dates import RowDating
from app.services.card_statement import DueDateSchedule, close_of_statement_paid_on
from app.services.line_places import rows_by_place
from app.services.pay_calendar import PayCalendar
from app.services.period_population import retained_by_the_unedited_pass
from app.services.recurrence import (
    EndsOnDate,
    OccurrencePlacement,
    RecurrenceSpec,
    authored_line,
    definition_recurs,
    ends_before_its_first,
    place,
    reauthor_rule,
    recurrence_spec,
)
from app.services.recurring_transfer_query import due_date_repeats_into
from app.utils.balance_predicates import is_projected_clause

#: How many places before the first payment due today or later the statement paired across
#: the change is.  Far enough back that the payment due next and an unpaid one before it are
#: both dated from their own statement.  From one place back, 17 of 400 random changes from a
#: date on did not come back when undone, against 7 from two (task#5692's simulation,
#: 2026-12-23).
_PLACES_BACK = 2

#: How far either side of a statement's due date its new one is looked for.  A statement
#: closes within 31 days of any day, and falls due 1 to 28 days after its close, so the
#: nearest one's two dates are together at most 89 days away: 31 for the close and 58 for the
#: due date.  Several versions of the terms in a row can each skip a close and leave a longer
#: gap, so the search ends on the first due date past this and not before it.
_FURTHEST_PAIR = timedelta(days=89)


@dataclass(frozen=True)
class DueDateMove:
    """A card's due dates either side of one change of its terms.

    Attributes:
        before: The due dates the old terms decide.
        after: The ones the new terms decide.
    """

    before: DueDateSchedule
    after: DueDateSchedule

    def taken_by(self, day: date) -> date:
        """Return the due date that *day*'s statement has under the new terms.

        The statement whose closing date and due date are together the fewest days from
        the ones it had, the earlier of two as near.  Both are read because either alone
        can name a neighbour.  Closing on the 5th, a due day moved from the 27th to the 8th:
        Jan 27's own statement is due Jan 8, 19 days away, and the next one Feb 8, 12 days
        away but 31 days from its close.

        Args:
            day: A due date under the old terms.

        Returns:
            Its new due date; *day* itself for a statement the change leaves alone.
        """
        closed = close_of_statement_paid_on(self.before.terms, day)

        def apart(due: date) -> tuple[int, date]:
            closes = close_of_statement_paid_on(self.after.terms, due)
            return abs((closes - closed).days) + abs((due - day).days), due

        near = []
        for due in self.after.on_or_after(day - _FURTHEST_PAIR):
            near.append(due)
            if due >= day + _FURTHEST_PAIR:
                break
        return min(near, key=apart)


def restated(
    spec: RecurrenceSpec, move: DueDateMove, calendar: PayCalendar, today: date,
) -> RecurrenceSpec:
    """Return *spec*, which repeats on a card's due dates, with its line on the new ones.

    **The start** is the statement :data:`_PLACES_BACK` places before the first due today
    or later, or the line's own first, with its new due date
    (:meth:`DueDateMove.taken_by`) and the place it had.  The places after it follow in
    order.  Where the stored start already gives that statement its date it stands.

    **An end date follows the last payment it admits**
    (:func:`~app.services._line_dates.end_that_follows`).  **A line over before the
    statement paired is restated too** (step#5216's task#6411), so "Never" later goes on
    with each statement's own payment.  Its end stands, but for one the paired statement's
    new date falls inside: that goes to the day before, so no payment comes back.

    Args:
        spec: The rule as stored.
        move: The change.
        calendar: The owner's pay calendar.
        today: The owner's day.

    Returns:
        The spec to store; *spec* itself where the end would come before the line's first
        payment of all, which has none for a new date to be about.
    """
    nearby: deque = deque(maxlen=_PLACES_BACK + 1)
    for occurrence in without_its_end(spec, calendar, due_dates=move.before):
        nearby.append(occurrence)
        if occurrence.day >= today:
            break
    paired = nearby[0]
    new = replace(
        spec, starts_on=move.taken_by(paired.day), starts_at_place=paired.place_in_line,
    )
    if _dates_from(spec, calendar, move.after, paired.place_in_line, 1) == {
        paired.place_in_line: new.stated_day,
    }:
        new = spec
    end = spec.end_bound.end_date
    if end is None:
        return new
    last = last_admitted(without_its_end(spec, calendar, due_dates=move.before), end)
    # The last place within the end, or the one before the paired where that is later.
    last_place = max(
        paired.place_in_line - 1, 0 if last is None else last.place_in_line,
    )
    end = end_that_follows(
        end, last_place, without_its_end(new, calendar, due_dates=move.after),
    )
    if ends_before_its_first(
        end, starts_on=new.stated_day, starts_at_place=new.starts_at_place,
    ):
        return spec
    return replace(new, end_bound=EndsOnDate(on=end))


def _dates_from(
    spec: RecurrenceSpec, calendar: PayCalendar, due_dates: DueDateSchedule,
    first: int, count: int,
) -> dict[int, date]:
    """Return ``{place: due date}`` for *count* places of *spec*'s line from *first*.

    Args:
        spec: The recurrence, its end not read.
        calendar: The owner's pay calendar.
        due_dates: The card's due dates to walk it on.
        first: The first place, at or after the one *spec* starts at.
        count: How many.

    Returns:
        The dates, fewer than *count* only at the calendar's last day.
    """
    skipped = first - spec.starts_at_place
    return {
        occurrence.place_in_line: occurrence.day for occurrence in islice(
            without_its_end(spec, calendar, due_dates=due_dates), skipped, skipped + count,
        )
    }


class StaysBecause(enum.Enum):
    """Why an unpaid payment keeps the day it had when its statement's due date changed."""

    ITS_OWNER_PUT_IT_THERE = enum.auto()
    ITS_NEW_DATE_HAS_PASSED = enum.auto()
    ITS_NEW_DATE_HAS_NO_PAYCHECK = enum.auto()
    THE_OPENING_BALANCE_COVERS_IT = enum.auto()


@dataclass(frozen=True)
class TypedPayment:
    """A payment its owner had typed an amount on, which moved and kept it.

    Attributes:
        day: The day it is due now.
        amount: The amount typed.
    """

    day: date
    amount: Decimal


@dataclass(frozen=True)
class DeletedPayment:
    """A payment its owner had deleted, whose statement's due date changed.

    Attributes:
        was_due: The day it was due.
        new_day: The day its statement is due now, on which nothing is owed, or ``None``
            where that has passed.
    """

    was_due: date
    new_day: date | None


@dataclass(frozen=True)
class KeptPayment:
    """An unpaid payment that kept its day though its statement's due date changed.

    Attributes:
        day: The day it is due.
        new_day: The day its statement is due now.
        because: Why it did not move there.
    """

    day: date
    new_day: date
    because: StaysBecause


@dataclass(frozen=True)
class FollowedPayment:
    """What a change of a card's terms did to one recurring payment into it.

    Attributes:
        name: The payment's name.
        typed: The payments with a typed amount that moved, in the line's order.
        deleted: The deleted ones, in the same order.
        kept: The unpaid ones that kept their day, in the same order.
        next_due: The next day a payment is due, or ``None`` with none planned.
        retained_ids: The rows the pass left alone for the records kept against them.
    """

    name: str
    typed: tuple[TypedPayment, ...]
    deleted: tuple[DeletedPayment, ...]
    kept: tuple[KeptPayment, ...]
    next_due: date | None
    retained_ids: tuple[int, ...]


@dataclass(frozen=True)
class _RowBefore:
    """One of a payment's rows as the change found it, and its statement's new due date."""

    row: Transfer
    was_due: date
    new_day: date


def follow_the_terms(
    account_id: int, move: DueDateMove, ctx: BalanceContext,
) -> tuple[FollowedPayment, ...]:
    """Bring every payment repeating on a card's due dates onto its corrected ones.

    **An archived payment's line is restated and its rows are not touched**: they are
    hidden, and bringing it back moves them (:mod:`app.routes._recurrence_regenerate`).  An
    owner with no baseline scenario has no pass to run, and their lines are restated the
    same.

    Args:
        account_id: The card.
        move: Its due dates either side of the change, which its terms already hold.
        ctx: The caller's read pass, built after the terms were written.

    Returns:
        One :class:`FollowedPayment` for each active payment with a row whose due date
        changed, or with a row the pass left alone.

    Raises:
        NotFoundError: From ``transfer_service``, writing a row.
        ValidationError: From ``transfer_service``, refusing one.
    """
    return tuple(
        followed for followed in (
            _follow(template, move, ctx)
            for template in due_date_repeats_into(account_id)
        ) if followed is not None
    )


def _follow(
    template: TransferTemplate, move: DueDateMove, ctx: BalanceContext,
) -> FollowedPayment | None:
    """Restate *template*'s line, run its pass, and return what it did.

    Args:
        template: A payment repeating on the card's due dates.
        move: The change.
        ctx: The read pass.

    Returns:
        The :class:`FollowedPayment`, or ``None`` with nothing to say.
    """
    rule, calendar = template.recurrence_rule, ctx.calendar()
    old = recurrence_spec(rule)
    new = restated(old, move, calendar, ctx.as_of)
    if new != old:
        reauthor_rule(rule, new, calendar)
        db.session.flush()
    if ctx.scenario is None or not definition_recurs(template):
        return None
    older = _older_changing(template, move, new, ctx)
    _move_the_older(template, older, new, ctx)
    changed = older + _rows_changing(template, move, (old, new), ctx)
    retained = retained_by_the_unedited_pass(
        template, transfer_recurrence.regenerate_for_template, ctx, ctx.as_of,
    )
    if not changed and not retained:
        return None
    # A row whose new date is past the saved paychecks and that holds nothing of its
    # owner's is written again when they reach it, so the pass deletes it.
    left = [one for one in changed if one.row in db.session]
    return FollowedPayment(
        name=template.name,
        typed=tuple(
            TypedPayment(day=one.row.due_date, amount=one.row.amount)
            for one in left
            if _is_owed(one.row) and owns_its_amount(one.row)
            and one.row.occurs_on == one.new_day and one.row.due_date != one.was_due
        ),
        deleted=tuple(
            DeletedPayment(
                was_due=one.was_due,
                new_day=one.new_day if one.new_day >= ctx.as_of else None,
            )
            for one in left
            if one.row.is_deleted and max(one.was_due, one.new_day) >= ctx.as_of
        ),
        kept=tuple(
            KeptPayment(
                day=one.row.due_date, new_day=one.new_day,
                because=_why_it_stays(one, calendar, ctx.as_of),
            )
            for one in left
            if _is_owed(one.row) and one.row.occurs_on != one.new_day
        ),
        next_due=_next_due(template, ctx),
        retained_ids=tuple(retained),
    )


def _rows_changing(
    template: TransferTemplate, move: DueDateMove,
    specs: tuple[RecurrenceSpec, RecurrenceSpec], ctx: BalanceContext,
) -> list[_RowBefore]:
    """Return *template*'s rows at a place whose due date the change moves, by place.

    Args:
        template: The payment, its line restated and its pass not yet run.
        move: The change.
        specs: Its recurrence either side.
        ctx: The read pass.

    Returns:
        The rows, a place's live one ahead of its deleted ones.  None at a place before
        the line's current dates start, which :func:`_older_changing` answers for.
    """
    old, new = specs
    rows = rows_by_place(template, ctx)
    places = sorted(place for place in rows if place >= new.starts_at_place)
    if not places:
        return []
    count = places[-1] - new.starts_at_place + 1
    before: Mapping[int, date] = _dates_from(
        old, ctx.calendar(), move.before, new.starts_at_place, count,
    )
    after: Mapping[int, date] = _dates_from(
        new, ctx.calendar(), move.after, new.starts_at_place, count,
    )
    return [
        _RowBefore(row=rows[place], was_due=rows[place].due_date, new_day=after[place])
        for place in places if before[place] != after[place]
    ]


def _older_changing(
    template: TransferTemplate, move: DueDateMove, new: RecurrenceSpec,
    ctx: BalanceContext,
) -> list[_RowBefore]:
    """Return the rows from before the line's current dates whose statement's day changes.

    **Its own day says which statement a row is for, where that is one of the due dates
    being replaced** (a Decision on step#5216).  Counting places back from the start would
    not: on Feb 10 "Apr 27" typed for March's payment leaves Feb 27's one place before it and
    two statements.  A payment that kept its day through an earlier change, its new date
    passed, is on no such date, and stays: due the 27th made the 8th leaves February's on
    Feb 27, nearer to Mar 8 than to its own Feb 8.

    Args:
        template: The payment, its line restated.
        move: The change.
        new: Its recurrence with the change made.
        ctx: The read pass.

    Returns:
        The rows still to be paid, and any other on a day still ahead, by place.
    """
    changing = []
    for place_in_line, row in sorted(rows_by_place(template, ctx).items()):
        day = row.occurs_on
        if place_in_line >= new.starts_at_place or day != next(
            iter(move.before.on_or_after(day)), None,
        ):
            continue
        new_day = move.taken_by(day)
        if new_day != day and (
            _is_owed(row) or max(row.due_date, new_day) >= ctx.as_of
        ):
            changing.append(_RowBefore(row=row, was_due=row.due_date, new_day=new_day))
    return changing


def _move_the_older(
    template: TransferTemplate, older: list[_RowBefore], new: RecurrenceSpec,
    ctx: BalanceContext,
) -> None:
    """Move each of *older* to its statement's new date, by the rule the pass moves the rest by.

    The pass dates the places the line's walk names, and no walk names these.  Which of them
    move is :meth:`~app.services._line_dates.LineDates.moves`'s to say all the same: not one
    paid, deleted or put elsewhere by its owner, nor one whose new date has passed or is in no
    saved paycheck.

    Args:
        template: The payment, its line restated.
        older: :func:`_older_changing`'s answer.
        new: Its recurrence with the change made.
        ctx: The read pass.
    """
    calendar, dating = ctx.calendar(), RowDating.of(template)
    line = LineDates(
        resolved=ctx.resolved_for(
            authored_line(template.recurrence_rule), template,
        ),
        calendar=calendar, today=ctx.as_of,
        dates={
            one.row.place_in_line: OccurrencePlacement(
                occurrence=one.new_day, place_in_line=one.row.place_in_line,
                period=place(one.new_day, calendar, new.placement),
            )
            for one in older
        },
    )
    for row, to in rows_re_dated([one.row for one in older], line):
        transfer_service.re_date(
            row, to.occurrence, to.period.period_id,
            dating.of_a_re_dated_row(row, to),
        )


def _is_owed(row: Transfer) -> bool:
    """Whether *row* is a payment still to be made."""
    return not row.is_deleted and not row.status.is_immutable


def _why_it_stays(
    one: _RowBefore, calendar: PayCalendar, today: date,
) -> StaysBecause:
    """Return why the pass left *one*'s unpaid row on the day it had.

    Read after the fact: whether it moves is
    :meth:`~app.services._line_dates.LineDates.moves`'s alone, and these are its reasons.

    Args:
        one: The row, which the pass did not move.
        calendar: The owner's pay calendar.
        today: The owner's day.

    Returns:
        The :class:`StaysBecause`.
    """
    if put_by_hand(one.row, calendar):
        return StaysBecause.ITS_OWNER_PUT_IT_THERE
    if one.new_day < today:
        return StaysBecause.ITS_NEW_DATE_HAS_PASSED
    if calendar.period_containing(one.new_day) is None:
        return StaysBecause.ITS_NEW_DATE_HAS_NO_PAYCHECK
    return StaysBecause.THE_OPENING_BALANCE_COVERS_IT


def _next_due(template: TransferTemplate, ctx: BalanceContext) -> date | None:
    """Return the next day *template* has a payment to make, today or later."""
    return (
        db.session.query(db.func.min(Transfer.due_date)).filter(
            Transfer.transfer_template_id == template.id,
            Transfer.scenario_id == ctx.scenario_id,
            Transfer.is_deleted.is_(False),
            is_projected_clause(Transfer),
            Transfer.due_date >= ctx.as_of,
        ).scalar()
    )


__all__ = [
    "DeletedPayment",
    "DueDateMove",
    "FollowedPayment",
    "KeptPayment",
    "StaysBecause",
    "TypedPayment",
    "follow_the_terms",
    "restated",
]
