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

**A payment sent to this card up to a day, or from one, has another card's dates on the other
days** (step#5218, **ruling#5374**), and those do not move.  Its places are counted over both
(:func:`~app.services.card_statement.due_dates_of_each_card`), so the change is told by the day
too: what each card's due dates become, the same for a card that is not the one changed.

:func:`follow_the_terms` restates every payment into the card, archived ones too, brings the
rows of each active one into line by the pass no edit runs, and says what became of what
their owner had changed (:class:`FollowedPayment`).  It asks nothing (step#5216's record on
task#5692): moving a payment loses nothing typed on it, and leaving it makes no second one.

Services-boundary discipline (``CLAUDE.md`` Architecture): a card and the caller's read pass
in, plain values out; no Flask symbol.  It flushes and never commits.
"""

import enum
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import islice, takewhile

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_recurrence
from app.services._line_dates import keeps_its_cards_day, put_by_hand
from app.services._moved_line import DatedLine, with_its_end
from app.services.amount_ownership import owns_its_amount
from app.services.balance_at import BalanceContext
from app.services.card_statement import (
    DueDateSchedule,
    close_of_statement_paid_on,
    due_dates_of_each_card,
)
from app.services.card_terms import due_dates_of_account
from app.services.definition_accounts import MoneyAccounts, accounts_of
from app.services.deleted_occurrences import places_deleted
from app.services.line_places import rows_by_place
from app.services.pay_calendar import PayCalendar
from app.services.period_population import retained_by_the_unedited_pass
from app.services.recurrence import (
    AuthoredLine,
    Occurrence,
    RecurrenceSpec,
    authored_line,
    definition_recurs,
    ends_before_its_first,
    follows_card_due_dates,
    restate_line,
)
from app.services.recurring_transfer_query import (
    account_paid_into,
    due_date_repeats_into,
)
from app.utils.balance_predicates import is_projected_clause
from app.utils.by_day import ByDay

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

_ONE_DAY = timedelta(days=1)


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


def _before(moves: ByDay[DueDateMove | None]) -> ByDay[DueDateSchedule | None]:
    """Return the due dates of the card a payment is on, by the day, as they were."""
    return moves.map(lambda move: None if move is None else move.before)


def _after(moves: ByDay[DueDateMove | None]) -> ByDay[DueDateSchedule | None]:
    """Return the due dates of the card a payment is on, by the day, as they are to be."""
    return moves.map(lambda move: None if move is None else move.after)


@dataclass(frozen=True)
class _StillToPay:
    """Which payments of a line are still to be made.

    Attributes:
        today: The owner's day.
        settled: The places nothing is still to be paid at: paid, cancelled or deleted.
    """

    today: date
    settled: frozenset[int]

    def has(self, one: Occurrence) -> bool:
        """Return whether *one* is still to be paid and not overdue."""
        return one.day >= self.today and one.place_in_line not in self.settled


def restated(
    line: AuthoredLine, moves: ByDay[DueDateMove | None], calendar: PayCalendar,
    today: date, settled: frozenset[int] = frozenset(),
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
        moves: What becomes of the due dates of the card it pays, by the day; ``None`` for
            the days it pays none.
        calendar: The owner's pay calendar.
        today: The owner's day.
        settled: The places nothing is still to be paid at: paid, cancelled or deleted.

    Returns:
        The line to store; *line* itself where nothing changes, and where the end would come
        before its first payment of all, which has none for a new date to be about.
    """
    to_pay = _StillToPay(today, settled)
    new = with_its_end(
        DatedLine(line, calendar, due_dates=_before(moves)),
        DatedLine(
            AuthoredLine(
                newest=_on_the_new_dates(line.newest, None, moves, calendar, to_pay),
                earlier=tuple(
                    replace(terms, spec=_on_the_new_dates(
                        terms.spec, terms.through_place, moves, calendar, to_pay,
                    ))
                    for terms in line.earlier
                ),
            ),
            calendar, due_dates=_after(moves),
        ),
    )
    if new == line or ends_before_its_first(
        new.newest.end_bound.end_date, starts_on=new.newest.stated_day,
        starts_at_place=new.newest.starts_at_place,
    ):
        return line
    return new


def _on_the_new_dates(
    spec: RecurrenceSpec, through_place: int | None, moves: ByDay[DueDateMove | None],
    calendar: PayCalendar, to_pay: _StillToPay,
) -> RecurrenceSpec:
    """Return one set of a line's terms starting where the new terms keep its statements.

    **A statement near today is paired and the rest follow from it**: the one
    :data:`_PLACES_BACK` places before the first still to come, or before the set's last,
    takes its new due date (:meth:`DueDateMove.taken_by`) at the place it had, and the set
    starts as many due dates before that as it has places before it.  A change from a date on
    can skip a statement or bring two to one day, so a place counted from a start years back
    would be another statement's.  Where the stored start already gives the paired statement
    its new date it stands.  Where the payment changes card near today, the first still to
    come is paired instead (:func:`_paired`).

    Args:
        spec: The set, as stored.
        through_place: The last place it governs, or ``None`` for the newest.
        moves: See :func:`restated`.
        calendar: The owner's pay calendar.
        to_pay: Which of its payments are still to be made.

    Returns:
        The set to store, at the same first place; *spec* itself where it repeats another
        way, whose dates no card's terms give, and where it names no date at all.
    """
    if not follows_card_due_dates(spec.unit):
        return spec
    nearby: deque = deque(maxlen=_PLACES_BACK + 1)
    for occurrence in DatedLine(
        AuthoredLine(spec), calendar, due_dates=_before(moves),
    ).without_its_end():
        nearby.append(occurrence)
        if to_pay.has(occurrence) or occurrence.place_in_line == through_place:
            break
    paired = _paired(nearby, moves, to_pay.today) if nearby else None
    if paired is None:
        return spec
    stands = DatedLine(AuthoredLine(spec), calendar, due_dates=_after(moves)).first_from(
        paired.place_in_line, paired.place_in_line,
    )
    if stands == paired:
        return spec
    return replace(spec, starts_on=_due_dates_before(
        _after(moves), paired.day, paired.place_in_line - spec.starts_at_place,
    ))


def _paired(
    nearby: Sequence[Occurrence], moves: ByDay[DueDateMove | None], today: date,
) -> Occurrence | None:
    """Return the statement the rest of its set follow from, on its new due date.

    The earliest of *nearby* where all of them, and their new dates, are days the payment
    goes to one card.  **Where it changes card among them the last takes the first due date
    from today, past one for each statement before it that is due by then** (a Decision on
    step#5218), since a corrected date can pass the day of the change either way:

    * $200.00 to the Visa on the 10th until Mar 13, and to the Amex on the 27th since.  With
      the Visa's due day corrected to the 20th, Mar 10's statement is due Mar 20, when the
      payment is the Amex's: it is due on the Amex's Mar 27.
    * The Visa on the 3rd and the Amex on the 10th.  With the Amex's corrected to the 17th on
      Mar 12, Mar 17 is a due date after the change that Mar 10 was not: the next payment, on
      Apr 10, is due Mar 17.  Corrected on Apr 1 it is due Apr 17, and with that one made
      already on Mar 12 it pays Mar 17's, so the next is due Apr 17.

    Args:
        nearby: The set's occurrences near today, in order, at least one.
        moves: See :func:`restated`.
        today: The owner's day.

    Returns:
        The occurrence, on its new day, one gone by too where its own statement's is.
        ``None`` where no due date is left.
    """
    last = nearby[-1]
    new_days = [moves.on(one.day).taken_by(one.day) for one in nearby]
    keeps_its_card = [
        moves.since(day) == moves.since(one.day)
        for one, day in zip(nearby, new_days, strict=True)
    ]
    if all(keeps_its_card) and moves.since(nearby[0].day) == moves.since(last.day):
        return nearby[0]._replace(day=new_days[0])
    if keeps_its_card[-1] and new_days[-1] < today:
        return last._replace(day=new_days[-1])
    before_it = {
        day for day, keeps in zip(new_days[:-1], keeps_its_card, strict=False)
        if keeps and day >= today
    }
    day = next(
        islice(due_dates_of_each_card(_after(moves), today), len(before_it), None), None,
    )
    return None if day is None else last._replace(day=day)


def _due_dates_before(
    due_dates: ByDay[DueDateSchedule | None], day: date, count: int,
) -> date:
    """Return the due date *count* before *day*; *day* itself for a count of none.

    Args:
        due_dates: The due dates of the card a payment is on, by the day.
        day: One of them.
        count: How many to go back.

    Returns:
        The due date.  A card's first terms are read for every day before them, so there is
        always another to go back to, but for a payment that was on no card before this one:
        the first day it is on this one then, whose dates it has from there.
    """
    reach = _A_MONTH * (count + 1)
    while True:
        begins = day - reach
        earlier = list(takewhile(
            lambda due: due <= day, due_dates_of_each_card(due_dates, begins),
        ))
        if len(earlier) > count:
            return earlier[-1 - count]
        until_day, schedule = next(
            (ended for ended in due_dates.ended if begins <= ended[0]), (None, None),
        )
        if until_day is not None and schedule is None:
            return until_day + _ONE_DAY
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
            _follow(template, _moves_of(template, account_id, move), ctx)
            for template in due_date_repeats_into(account_id)
        ) if followed is not None
    )


def _moves_of(
    template: TransferTemplate, account_id: int, move: DueDateMove,
) -> ByDay[DueDateMove | None]:
    """Return what becomes of the due dates of the card *template* pays, by the day.

    Args:
        template: A payment that repeats on due dates.
        account_id: The card whose terms changed.
        move: Its change.

    Returns:
        *move* for the days it pays that card, no change for those it pays another, and
        ``None`` for those it pays no card.
    """
    def of(accounts: MoneyAccounts) -> DueDateMove | None:
        """Return the change of the one card *accounts* pay."""
        if accounts.to_account_id == account_id:
            return move
        others = due_dates_of_account(account_paid_into(accounts))
        return None if others is None else DueDateMove(others, others)

    return accounts_of(template).map(of)


def _follow(
    template: TransferTemplate, moves: ByDay[DueDateMove | None], ctx: BalanceContext,
) -> FollowedPayment | None:
    """Restate *template*'s line, run its pass, and return what it did.

    Args:
        template: A payment repeating on the card's due dates.
        moves: See :func:`restated`.
        ctx: The read pass.

    Returns:
        The :class:`FollowedPayment`, or ``None`` with nothing to say.
    """
    rule, calendar = template.recurrence_rule, ctx.calendar()
    old = authored_line(rule)
    rows = {} if ctx.scenario is None else rows_by_place(template, ctx)
    new = restated(old, moves, calendar, ctx.as_of, places_deleted(template).union(
        place for place, row in rows.items() if not _is_owed(row)
    ))
    if new != old:
        restate_line(rule, new, calendar)
        db.session.flush()
    if ctx.scenario is None or not definition_recurs(template):
        return None
    days = _days_changing(template, moves, (old, new), ctx)
    changed = _rows_changing(template, days, ctx)
    deleted = _deleted_changing(template, days, ctx.as_of)
    retained = retained_by_the_unedited_pass(
        template, transfer_recurrence.regenerate_for_template, ctx, ctx.as_of,
    )
    if not changed and not deleted and not retained:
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
        deleted=deleted,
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


def _days_changing(
    template: TransferTemplate, moves: ByDay[DueDateMove | None],
    lines: tuple[AuthoredLine, AuthoredLine], ctx: BalanceContext,
) -> dict[int, tuple[date | None, date]]:
    """Return the places of *template*'s whose due date the change moves, with both dates.

    Args:
        template: The payment, its line restated.
        moves: See :func:`restated`.
        lines: Its line either side.
        ctx: The read pass.

    Returns:
        ``{place: (the date it had, the one it has)}``, as far as a row or a month its owner
        deleted reaches; the first is ``None`` where the old line had no such place.  None at a
        place no terms name, which no change of the card's dates moves.
    """
    last = max((*rows_by_place(template, ctx), *places_deleted(template)), default=None)
    if last is None:
        return {}
    before, after = (
        DatedLine(line, ctx.calendar(), due_dates=due_dates).days_through(last)
        for line, due_dates in zip(lines, (_before(moves), _after(moves)), strict=True)
    )
    return {
        place: (before.get(place), day) for place, day in after.items()
        if before.get(place) != day
    }


def _rows_changing(
    template: TransferTemplate, days: dict[int, tuple[date | None, date]],
    ctx: BalanceContext,
) -> list[_RowBefore]:
    """Return *template*'s rows at a place whose due date the change moves, by place.

    Args:
        template: The payment, its line restated and its pass not yet run.
        days: The places it moves (:func:`_days_changing`).
        ctx: The read pass.

    Returns:
        The rows still to be paid, and any other on a day still ahead; none its owner keeps
        on another card, whose day it has
        (:func:`~app.services._line_dates.keeps_its_cards_day`).
    """
    return [
        _RowBefore(row=row, was_due=row.due_date, new_day=days[place][1])
        for place, row in sorted(rows_by_place(template, ctx).items())
        if place in days and (
            not keeps_its_cards_day(
                row, accounts_of(template), RecurrenceUnitEnum.DUE_DATE, days[place][1],
            ) if _is_owed(row) else max(row.due_date, days[place][1]) >= ctx.as_of
        )
    ]


def _deleted_changing(
    template: TransferTemplate, days: dict[int, tuple[date | None, date]], today: date,
) -> tuple[DeletedPayment, ...]:
    """Return the payments its owner deleted whose statement's due date the change moves.

    Args:
        template: The payment.
        days: The places it moves (:func:`_days_changing`).
        today: The owner's day.

    Returns:
        Each with a day of today or later on either side, in the line's order.
    """
    return tuple(
        DeletedPayment(was_due=was_due, new_day=new_day if new_day >= today else None)
        for place, (was_due, new_day) in sorted(days.items())
        if place in places_deleted(template) and was_due is not None
        and max(was_due, new_day) >= today
    )


def _is_owed(row: Transfer) -> bool:
    """Whether *row* is a payment still to be made, one its payment's archive hid among them."""
    return not row.status.is_immutable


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
