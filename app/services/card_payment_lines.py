"""
Shekel Budget App -- What a change of a card's terms does to the payments on its due dates

A payment that repeats on each statement's due date is known by its place in its line
(step#5216, **ruling#5682**), and its dates are worked out from the card's terms, so
correcting the closing or the due day changes them with nothing written on the payment.  "If
I change the closing date for the statement I'm not creating a new statement": every payment
keeps its statement, a paid one is not owed again and a deleted one stays deleted.

**What has to be written is where each set of the line's terms starts.**  A rule stores each
set with the first place it governs and that place's date (step#5218), and under new terms
the first due date from that day on can be another statement's: due the 15th, from Dec 4, the
first is Dec 15; due the 1st it is Jan 1, though Dec 15's statement is now due Dec 1.
:func:`restated` pairs a statement either side of the change and stores the date that leaves
it at the place it already had.  Every set that repeats on the due dates is asked, so a
payment left from before the line's current dates moves with its own statement too.

:func:`follow_the_terms` restates every payment into the card, archived ones too, brings the
rows of each active one into line by the pass no edit runs, and says what became of what
their owner had changed (:class:`FollowedPayment`).  It asks nothing (step#5216's record on
task#5692): moving a payment loses nothing typed on it, and leaving it makes no second one.

Services-boundary discipline (``CLAUDE.md`` Architecture): a card and the caller's read pass
in, plain values out; no Flask symbol.  It flushes and never commits.
"""

import enum
from collections import deque
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import takewhile

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_recurrence
from app.services._line_dates import put_by_hand
from app.services._moved_line import DatedLine, with_its_end
from app.services.amount_ownership import owns_its_amount
from app.services.balance_at import BalanceContext
from app.services.card_statement import DueDateSchedule, close_of_statement_paid_on
from app.services.line_places import rows_by_place
from app.services.pay_calendar import PayCalendar
from app.services.period_population import retained_by_the_unedited_pass
from app.services.recurrence import (
    AuthoredLine,
    RecurrenceSpec,
    authored_line,
    definition_recurs,
    ends_before_its_first,
    follows_card_due_dates,
    restate_line,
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

#: The longest from one statement's due date to the next under one version of a card's terms:
#: how far back to look for each due date before another.
_A_MONTH = timedelta(days=31)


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
    line: AuthoredLine, move: DueDateMove, calendar: PayCalendar, today: date,
) -> AuthoredLine:
    """Return *line* with each set of its terms on a card's due dates on the new ones.

    **No set of terms is added and none goes** (a Decision on step#5218): the schedule is
    what it was, and each place of it is still for the statement it was for
    (:func:`_on_the_new_dates`).

    **The end admits the payments it did** (:func:`~app.services._moved_line.with_its_end`).
    **A line over before the statement paired is restated too** (step#5216's task#6411), so
    "Never" later goes on with each statement's own payment.

    Args:
        line: The line as stored.
        move: The change.
        calendar: The owner's pay calendar.
        today: The owner's day.

    Returns:
        The line to store; *line* itself where nothing changes, and where the end would come
        before its first payment of all, which has none for a new date to be about.
    """
    new = with_its_end(
        DatedLine(line, calendar, due_dates=move.before),
        DatedLine(
            AuthoredLine(
                newest=_on_the_new_dates(line.newest, None, move, calendar, today),
                earlier=tuple(
                    replace(terms, spec=_on_the_new_dates(
                        terms.spec, terms.through_place, move, calendar, today,
                    ))
                    for terms in line.earlier
                ),
            ),
            calendar, due_dates=move.after,
        ),
    )
    if new == line or ends_before_its_first(
        new.newest.end_bound.end_date, starts_on=new.newest.stated_day,
        starts_at_place=new.newest.starts_at_place,
    ):
        return line
    return new


def _on_the_new_dates(
    spec: RecurrenceSpec, through_place: int | None, move: DueDateMove,
    calendar: PayCalendar, today: date,
) -> RecurrenceSpec:
    """Return one set of a line's terms starting where the new terms keep its statements.

    **A statement near today is paired and the rest follow from it**: the one
    :data:`_PLACES_BACK` places before the first due today or later, or before the set's
    last, takes its new due date (:meth:`DueDateMove.taken_by`) at the place it had, and the
    set starts as many due dates before that as it has places before it.  A change from a
    date on can skip a statement or bring two to one day, so a place counted from a start
    years back would be another statement's.  Where the stored start already gives the paired
    statement its new date it stands.

    Args:
        spec: The set, as stored.
        through_place: The last place it governs, or ``None`` for the newest.
        move: The change.
        calendar: The owner's pay calendar.
        today: The owner's day.

    Returns:
        The set to store, at the same first place; *spec* itself where it repeats another
        way, whose dates no card's terms give.
    """
    if not follows_card_due_dates(spec.unit):
        return spec
    nearby: deque = deque(maxlen=_PLACES_BACK + 1)
    for occurrence in DatedLine(
        AuthoredLine(spec), calendar, due_dates=move.before,
    ).without_its_end():
        nearby.append(occurrence)
        if occurrence.day >= today or occurrence.place_in_line == through_place:
            break
    paired = nearby[0]
    its_new_day = move.taken_by(paired.day)
    stands = DatedLine(AuthoredLine(spec), calendar, due_dates=move.after).first_from(
        paired.place_in_line, paired.place_in_line,
    )
    if stands is not None and stands.day == its_new_day:
        return spec
    return replace(spec, starts_on=_due_dates_before(
        move.after, its_new_day, paired.place_in_line - spec.starts_at_place,
    ))


def _due_dates_before(due_dates: DueDateSchedule, day: date, count: int) -> date:
    """Return the due date *count* before *day*, itself one; *day* for a count of none.

    Args:
        due_dates: A card's due dates.
        day: One of them.
        count: How many to go back.

    Returns:
        The due date.  A card's first terms are read for every day before them, so there is
        always another to go back to.
    """
    reach = _A_MONTH * count
    while True:
        earlier = list(takewhile(
            lambda due: due <= day, due_dates.on_or_after(day - reach),
        ))
        if len(earlier) > count:
            return earlier[-1 - count]
        reach *= 2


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
        changed, still to be paid or on a day still ahead, or with a row the pass left alone.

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
    old = authored_line(rule)
    new = restated(old, move, calendar, ctx.as_of)
    if new != old:
        restate_line(rule, new, calendar)
        db.session.flush()
    if ctx.scenario is None or not definition_recurs(template):
        return None
    changed = _rows_changing(template, move, (old, new), ctx)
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
    lines: tuple[AuthoredLine, AuthoredLine], ctx: BalanceContext,
) -> list[_RowBefore]:
    """Return *template*'s rows at a place whose due date the change moves, by place.

    Args:
        template: The payment, its line restated and its pass not yet run.
        move: The change.
        lines: Its line either side.
        ctx: The read pass.

    Returns:
        The rows still to be paid, and any other on a day still ahead, a place's live one
        ahead of its deleted ones.  None at a place no terms name, which no change of the
        card's dates moves.
    """
    rows = rows_by_place(template, ctx)
    if not rows:
        return []
    before, after = (
        DatedLine(line, ctx.calendar(), due_dates=due_dates).days_through(max(rows))
        for line, due_dates in zip(lines, (move.before, move.after), strict=True)
    )
    return [
        _RowBefore(row=row, was_due=row.due_date, new_day=after[place])
        for place, row in sorted(rows.items())
        if place in after and before.get(place) != after[place] and (
            _is_owed(row) or max(row.due_date, after[place]) >= ctx.as_of
        )
    ]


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
