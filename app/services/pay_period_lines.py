"""
Shekel Budget App -- What a change of paydays does to the bills that repeat

A recurring definition's line is its occurrences in order, and each is known by its
place in it (step#5216, **ruling#5682**): changing when a bill falls due creates none
and drops none.  A rule stores where its line's current dates start as a day and a place
(``starts_on``, ``starts_at_place``).  For one that repeats by paycheck that day is a
payday, or a day of its paycheck its owner typed (**ruling#6630**), so a change of the
owner's paydays has to say which paycheck the place is in afterwards, and where each bill in
a paycheck about to be deleted goes.

**Worked out whole before anything is written** (:func:`planned`), from the calendar as
it stands and the calendar the change leaves, so the page can say what a rebuild would
really lose (**ruling#6242**) and a refusal writes nothing.
:mod:`app.services.pay_period_write` carries it out beside the paydays, in one operation.

Three answers, each stated once here:

* **The payday that takes another's place** (:meth:`PaydayMove.taken_by`).  One the change
  leaves as it is, recorded or before the record (:attr:`PaydayMove.standing`), is itself.
  A rebuilt one is the payday in the same position after the last kept one, wherever every
  step to it is as long as before: Feb 13 rebuilt three days later is Feb 16, and June 19
  paid before the holiday is June 18.  With none kept the positions are counted from a
  paycheck both schedules have (:attr:`PaydayMove.same_paycheck`).  Where the rhythm changed
  no position matches, and it is the first new payday on or after the old one.
* **Where a line starts** (:func:`restated`).  "At most one a month" counts the paydays of
  the month on the owner's calendar, so a change of how many come before a payday would
  number a limited line afresh: it goes on from the first bill the change counts as before
  (:func:`_counted_as_before`).
* **Where a kept bill goes** (:func:`_kept_bill`).

Services-boundary discipline (``CLAUDE.md`` Architecture): plain values and rows in, a plan
out; no Flask symbol.  :meth:`LinesPlan.settle_bills` and :meth:`LinesPlan.restate_rules`
are the writes, and they never commit.
"""

from calendar import monthrange
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import date
from functools import cached_property
from itertools import islice, takewhile

from sqlalchemy import or_
from sqlalchemy.orm import selectinload

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.models.recurrence_rule import RecurrenceRule
from app.models.salary_profile import SalaryProfile
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transfer_service
from app.services._line_dates import (
    end_that_follows,
    last_admitted,
    put_by_hand,
    without_its_end,
)
from app.services.card_row_dates import RowDating
from app.services.pay_calendar import (
    DerivedPeriod,
    PayCalendar,
    era_index_at,
    payday_covering,
    paydays_from,
    paydays_in_month_through,
    span_starting_on_or_after,
)
from app.services.pay_rhythm import FixedDays
from app.services.paycheck_leftover_service import choose_again
from app.services.recurrence import (
    DueOn,
    EndsOnDate,
    Occurrence,
    OccurrencePlacement,
    RecurrenceSpec,
    ends_before_its_first,
    occurrences,
    period_of_occurrence,
    reauthor_rule,
    recurrence_spec,
    resolve,
    stored_cadence,
)
from app.utils.dates import CALENDAR_DATE_MIN
from app.utils.leftover import EnvelopePaychecks, leftover_setting_of


@dataclass(frozen=True)
class PaydayMove:
    """An owner's calendar either side of one change of their paydays.

    Attributes:
        before: The calendar as it stands, or ``None`` where there is none to read: no
            payday yet, or a schedule the application cannot derive, which a reset repairs.
        after: The calendar the change leaves.  A payday not saved yet carries a
            placeholder id, so the calendar answers for it as it will once it is.
        kept: The paydays saved before and after, by the same row.
    """

    before: PayCalendar | None
    after: PayCalendar
    kept: frozenset[date]

    @cached_property
    def standing(self) -> frozenset[date]:
        """The paydays the change leaves as they are, on both sides of the record.

        :attr:`kept`, and each one before the first of them that both calendars know with
        the same paydays from it on.  An owner who has said when their paychecks began has
        paydays before the first recorded one, and an item may start on one (step#1084).
        **It is the same paycheck only where every one after it is the same too**: earlier
        paychecks added on another rhythm can land on an old payday with more of them
        between it and the record, and a place counted from it would be another paycheck's.

        With none kept they are asked before the later of the two first recorded paydays,
        from which :attr:`same_paycheck` counts.
        """
        if self.before is None:
            return self.kept
        until = min(self.kept) if self.kept else max(
            self.before.opening_bound(), self.after.opening_bound(),
        )
        was, now = (
            list(takewhile(lambda day: day < until, paydays_from(calendar, CALENDAR_DATE_MIN)))
            for calendar in (self.before, self.after)
        )
        alike = takewhile(lambda pair: pair[0] == pair[1], zip(reversed(was), reversed(now)))
        return self.kept | {day for day, _same in alike}

    @property
    def last_kept(self) -> date | None:
        """The last payday the change keeps, or ``None`` when it keeps none."""
        return max(self.kept, default=None)

    @property
    def same_paycheck(self) -> tuple[date, date] | None:
        """A payday, and the one its paycheck has afterwards: where positions are counted from.

        The last kept one is itself.  **With none kept it is the paycheck holding the later of
        the two first paydays**, on either side: with the first payday corrected from Jan 2 to
        Dec 30, Jan 2's paycheck is Dec 30's, and corrected to Jan 5 it is Jan 5's.  Counted
        from each first payday instead, a schedule taken two paychecks further back on the
        same paydays would move a bill that starts Jan 2 to Dec 5.

        Returns:
            ``(before, after)``, or ``None`` with nothing kept and no :attr:`before` to read.
        """
        if self.last_kept is not None:
            return self.last_kept, self.last_kept
        if self.before is None:
            return None
        shared = max(self.before.opening_bound(), self.after.opening_bound())
        return payday_covering(self.before, shared), payday_covering(self.after, shared)

    def taken_by(self, payday: date) -> date | None:
        """Return the payday that takes *payday*'s place (the module docstring's rule).

        Args:
            payday: A payday of :attr:`before`, saved or projected.

        Returns:
            Its day afterwards, or ``None`` for a calendar left with no payday.
        """
        if payday in self.standing:
            return payday
        same_position = self._in_its_position(payday)
        if same_position is not None:
            return same_position
        opening = span_starting_on_or_after(self.after, payday)
        return None if opening is None else opening.start_date

    def paycheck_taking(self, payday: date) -> DerivedPeriod | None:
        """Return the paycheck that has afterwards what an owner put in *payday*'s by hand.

        **Where the rhythm changed it is the one that holds the old payday**, not the next to
        open: rent put in Apr 10's paycheck, with pay made monthly on the 1st, is paid by Apr
        1's.  In May 1's it would be paid beside May's.

        Args:
            payday: A payday of :attr:`before`.

        Returns:
            The paycheck, saved or projected; the first one for a payday before them all.
        """
        now = self.taken_by(payday) if self.keeps_its_rhythm(payday) else payday
        return self.after.span_containing(max(now, self.after.opening_bound()))

    def keeps_its_rhythm(self, payday: date) -> bool:
        """Whether the paydays from :attr:`same_paycheck` to *payday* only moved.

        Args:
            payday: A payday of :attr:`before`.

        Returns:
            ``True`` for a :attr:`standing` one, and for one whose position after that
            paycheck means the same paycheck as before.
        """
        return payday in self.standing or self._in_its_position(payday) is not None

    def _in_its_position(self, payday: date) -> date | None:
        """Return the payday in *payday*'s position, or ``None`` where positions do not match.

        Args:
            payday: A payday of :attr:`before`.

        Returns:
            The payday as many steps after :attr:`same_paycheck`'s, where each step is of the
            same length as it was.  ``None`` for one before it.
        """
        same = self.same_paycheck
        if same is None or payday < same[0]:
            return None
        was, now = same
        if payday == was:
            return now
        old = []
        for day in _paydays_after(self.before, was):
            if day > payday:
                break
            old.append(day)
        new = list(islice(_paydays_after(self.after, now), len(old)))
        if [_step_to(self.before, day) for day in old] != [
            _step_to(self.after, day) for day in new
        ]:
            return None
        return new[-1]


@dataclass(frozen=True)
class KeptBill:
    """One bill the change keeps, and where it is afterwards.

    Attributes:
        row: The bill or transfer.
        payday: The payday of the paycheck it is in.
        due: The date it falls due on under its schedule, or ``None`` where the change
            moves its paycheck alone: one paid, cancelled or deleted, and one its owner
            put there by hand.
        chosen: What its owner chose for money left over in the paycheck it leaves
            (``Transaction.leftover_choice``), a ``ref.leftover_answers`` id, or ``None``
            for one left as usual.
    """

    row: Transaction | Transfer
    payday: date
    due: date | None
    chosen: int | None = None


@dataclass(frozen=True)
class LinesPlan:
    """What one change of paydays does to the owner's recurring definitions.

    Attributes:
        rules: Each rule repeating by paycheck whose start or end moves, with its spec
            afterwards.
        bills: Every bill the change keeps out of a paycheck it deletes or rebuilds.
        after: The calendar the change leaves (:attr:`PaydayMove.after`), or ``None`` for
            a plan that moves nothing.
    """

    rules: tuple[tuple[RecurrenceRule, RecurrenceSpec], ...] = ()
    bills: tuple[KeptBill, ...] = ()
    after: PayCalendar | None = None

    @property
    def kept_ids(self) -> dict[type, frozenset[int]]:
        """The ids of :attr:`bills`, by their model."""
        return {
            model: frozenset(
                bill.row.id for bill in self.bills if isinstance(bill.row, model)
            )
            for model in (Transaction, Transfer)
        }

    def _saved(self, ids: Mapping[date, int]) -> PayCalendar:
        """Return :attr:`after` with each payday's saved id.

        Args:
            ids: ``{payday: budget.pay_periods.id}``, every payday of :attr:`after` there.
        """
        return PayCalendar.from_paydays(
            paydays=[(ids[payday], payday) for _placeholder, payday in self.after.paydays],
            eras=self.after.eras, user_id=self.after.user_id,
            history_opens_on=self.after.history_opens_on,
        )

    def settle_bills(self, ids: Mapping[date, int]) -> None:
        """Put each kept bill in its paycheck, on its date, with what was chosen for it.

        Args:
            ids: ``{payday: budget.pay_periods.id}``, the new paydays saved.
        """
        if not self.bills:
            return
        paychecks = {period.start_date: period for period in self._saved(ids).saved()}
        dating: dict[object, RowDating] = {}
        for bill in self.bills:
            row, period = bill.row, paychecks[bill.payday]
            if bill.due is None:
                _follow_the_paycheck(row, period.period_id)
            else:
                if row.template not in dating:
                    dating[row.template] = RowDating.of(row.template)
                dates = dating[row.template].of_a_re_dated_row(
                    row, OccurrencePlacement(bill.due, row.place_in_line, period),
                )
                if isinstance(row, Transfer):
                    transfer_service.re_date(row, bill.due, period.period_id, dates)
                else:
                    dates.put_on(row, bill.due, period.period_id)
            if bill.chosen is not None:
                choose_again(row, bill.chosen)
        db.session.flush()

    def restate_rules(self, ids: Mapping[date, int]) -> None:
        """Store where each line starts and ends on the new paydays.

        Args:
            ids: ``{payday: budget.pay_periods.id}``, the new paydays saved.
        """
        if not self.rules:
            return
        calendar = self._saved(ids)
        for rule, spec in self.rules:
            reauthor_rule(rule, spec, calendar)
        db.session.flush()


def planned(
    user_id: int, move: PaydayMove, rebuilt: Collection[int] = (),
) -> LinesPlan:
    """Return what *move* does to every recurring definition of *user_id*.

    Every definition that repeats by paycheck is asked, whatever it is and archived ones
    included: a bill or income, a transfer, a line of a paycheck.

    Args:
        user_id: The owner.
        move: The change, as the calendar either side of it.
        rebuilt: The paychecks a rebuild deletes and records again, whose bills are kept.
            Empty for a change that keeps no bill of the paychecks it deletes.

    Returns:
        The :class:`LinesPlan`.
    """
    if not move.after.periods:
        return LinesPlan()
    rules = []
    for rule in _rules_by_paycheck(user_id):
        spec = recurrence_spec(rule)
        new = restated(
            spec, move,
            leftover_setting_of(rule.transaction_template).envelope_paychecks(),
            has_bills=rule.paycheck_line is None,
        )
        rules.append((rule, spec, new))
    return LinesPlan(
        rules=tuple((rule, new) for rule, spec, new in rules if new != spec),
        bills=_kept_bills(
            move, rebuilt, {rule: (spec, new) for rule, spec, new in rules},
        ),
        after=move.after,
    )


def restated(
    spec: RecurrenceSpec, move: PaydayMove,
    envelopes: EnvelopePaychecks = EnvelopePaychecks(), *, has_bills: bool = True,
) -> RecurrenceSpec:
    """Return *spec*, which repeats by paycheck, with its start and end on the new paydays.

    **The start** is :func:`_first_left`'s, with the place it has: the start itself in every
    change but a removal of the first paychecks, where the line goes on from the first one
    left, and one that counts a limited line's first month afresh.  With
    no payday kept it is the start itself, and one before every new payday is the owner's
    date and stands: the line opens on the first of them either way.  The day it is due is
    :func:`_day_after`'s, of the day its owner typed for the first where the start stands:
    an envelope is due on its payday, and the typed day is still the rule's.

    **An end date follows the last bill it admits**, where the paydays only moved: to that
    bill's new payday when that is later, and to the day before the next one's when that
    now falls inside it, so the same bills are the ones it admits.  Where the rhythm
    changed it is the owner's date and stands, never before the first bill still to come.

    **A line of a paycheck's that starts before the record keeps the start its owner gave**
    where the paychecks still to come are the same from it (:func:`_may_start_there_still`),
    so an owner who takes back the day their paychecks began and says it again has it taken
    from the same ones as before.

    **A line its end has stopped before any of these paydays is restated too** (step#5216's
    task#6411), so "Never" later goes on from the payday that took its next one's place.
    Its end stands, but for one its next date would now fall inside: that goes to the day
    before, so the change brings no bill in.

    Args:
        spec: The rule as stored.
        move: The change.
        envelopes: The paychecks its definition is an envelope in.
        has_bills: Whether its dates have bills, as every definition's do but a line of a
            paycheck's.

    Returns:
        The spec to store; *spec* itself where the end would come before the line's first
        bill of all, which has no bill for a new payday to be about.
    """
    first = _first_left(spec, move, envelopes, has_bills=has_bills)
    if first is None:
        return spec
    new = replace(spec, starts_on=DueOn(first.day), starts_at_place=first.place_in_line)
    if spec.end_bound.end_date is not None:
        end = _end_date(spec, new, move, envelopes)
        if ends_before_its_first(
            end, starts_on=new.stated_day, starts_at_place=new.starts_at_place,
        ):
            return spec
        new = replace(new, end_bound=EndsOnDate(on=end))
    if not has_bills and _may_start_there_still(spec, new, move):
        return replace(
            new, starts_on=spec.starts_on, starts_at_place=spec.starts_at_place,
        )
    return new


def _may_start_there_still(
    spec: RecurrenceSpec, new: RecurrenceSpec, move: PaydayMove,
) -> bool:
    """Whether a paycheck's line may keep the start its owner gave, from before the record.

    It has no saved bill for a place to name, so the start may stay where every paycheck
    still to come is the same from it.  Every OTHER paycheck from Jan 2, with no payday
    known before Mar 13, would be taken Mar 13 where it was to be Mar 27; and a line that
    ends after so many times would begin its count again.  Each goes on with its place.

    Args:
        spec: The rule as stored.
        new: The same, gone on from its first date still a payday.
        move: The change.

    Returns:
        ``True`` where it may.  ``False`` for one that starts on a recorded payday: that
        moves and goes with its paycheck.
    """
    if (
        move.before is None
        or spec.stated_day >= move.before.opening_bound()
        or spec.end_bound.max_occurrences is not None
    ):
        return False
    # Without its monthly limit, which counts a month's paydays and not the line's own.
    goes_on, stays = (
        without_its_end(replace(line, max_per_month=None), move.after)
        for line in (new, spec)
    )
    first = next(goes_on, None)
    return first is not None and first.day == next(
        (one.day for one in stays if one.day >= first.day), None,
    )


def _first_left(
    spec: RecurrenceSpec, move: PaydayMove, envelopes: EnvelopePaychecks, *,
    has_bills: bool,
) -> Occurrence | None:
    """Return where *spec*'s line goes on from after the change, on its new day.

    **A paycheck line whose first paycheck stands starts there still.**  It has no bills to
    double or lose, and which paychecks it is taken from is counted again from its start
    whenever it is read: moved on, a deduction would not come back once its owner corrected
    the day their paychecks started.

    Args:
        spec: The rule as stored.
        move: The change.
        envelopes: The paychecks its definition is an envelope in.
        has_bills: Whether its dates have bills.

    Returns:
        With a payday kept, the first occurrence whose paycheck stands
        (:attr:`PaydayMove.standing`), and which the line's monthly limit counts
        as before where it has bills (:func:`_counted_as_before`), or that comes after the last
        kept one; with none kept, :func:`_first_with_none_kept`'s.  Its day is the one the
        rule stores where it is the start, which an envelope is not due on.  ``None`` where
        the application's calendar ends first.
    """
    if move.last_kept is None:
        return _first_with_none_kept(spec, move, envelopes)
    start = resolve(spec, move.before).newest.starts_on
    starts_in = payday_covering(move.before, start)
    if starts_in in move.standing and not has_bills:
        return Occurrence(place_in_line=spec.starts_at_place, day=start)
    for occurrence in without_its_end(spec, move.before, envelopes=envelopes):
        payday = payday_covering(move.before, occurrence.day)
        if occurrence.day > move.last_kept or (
            payday in move.standing
            and (not has_bills or _counted_as_before(payday, move, spec.max_per_month))
        ):
            day = start if payday == starts_in else occurrence.day
            return occurrence._replace(day=_day_after(day, move, spec.max_per_month))
    return None


def _first_with_none_kept(
    spec: RecurrenceSpec, move: PaydayMove, envelopes: EnvelopePaychecks,
) -> Occurrence | None:
    """Return where *spec*'s line starts once every paycheck is replaced.

    The start itself, on the payday that takes its own one's place.  **One from before the
    record goes on from its first date in it**, unless its payday stands: the paydays before
    the record are the new rhythm's too, so counted from there the first recorded paycheck
    would have another place, and each bill saved in it is known by the one it has.  It was
    owed before the record, so it is in each paycheck recorded earlier now
    (:func:`_from_the_record`).

    Args:
        spec: The rule as stored.
        move: The change, which keeps no payday.
        envelopes: The paychecks its definition is an envelope in.

    Returns:
        The occurrence, on its new day: the owner's own where the line opens on the first
        recorded payday from it.  ``None`` where the application's calendar ends first.
    """
    first = Occurrence(place_in_line=spec.starts_at_place, day=spec.stated_day)
    if move.before is not None:
        first = first._replace(day=resolve(spec, move.before).newest.starts_on)
        payday, opened = payday_covering(move.before, first.day), move.before.opening_bound()
        if payday < opened and payday not in move.standing:
            first = next(
                (one for one in without_its_end(spec, move.before, envelopes=envelopes)
                 if one.day >= opened), None,
            )
            return None if first is None else _from_the_record(spec, move, first._replace(
                day=_day_after(first.day, move, spec.max_per_month),
            ))
    opens = move.after.opening_bound()
    if first.day < opens and (
        move.before is None or next(paydays_from(move.after, first.day)) == opens
    ):
        return first
    return first._replace(day=_day_after(first.day, move, spec.max_per_month))


def _from_the_record(
    spec: RecurrenceSpec, move: PaydayMove, first: Occurrence,
) -> Occurrence:
    """Return *first*, or the date before it that opens the line in the new record.

    Paid every two weeks from Feb 10 and now every week from Feb 2: Feb 10's bill is Feb
    9's, at the place it had, and Feb 2's paycheck has the bill of the place before.

    Args:
        spec: The rule as stored, which starts before the old record.
        move: The change, which keeps no payday.
        first: Its first date in the old record, on its new day.

    Returns:
        The earliest recorded payday from which the line comes to *first* with a place left
        for every date between.
    """
    opens = move.after.opening_bound()
    for day in takewhile(lambda day: day < first.day, paydays_from(move.after, opens)):
        line = without_its_end(
            replace(spec, starts_on=DueOn(day), starts_at_place=1), move.after,
        )
        there = next((one for one in line if one.day >= first.day), None)
        if there is not None and there.day == first.day:
            place = first.place_in_line - there.place_in_line + 1
            if place >= 1:
                return Occurrence(place_in_line=place, day=day)
    return first


def _counted_as_before(payday: date, move: PaydayMove, limit: int | None) -> bool:
    """Whether a monthly limit lets the same bills come from *payday* on in its month.

    **Only the month the schedule opens in is ever counted afresh**: by a paycheck added or
    taken below the first one, and by the day the owner says their paychecks started.  With
    at most one a month, Jan 16 is January's first payday until Jan 2's paycheck is added,
    and its second from then.  A bill it had stays, dated by its own row, and the line goes
    on from Feb 13 with the place that has: its place given to Feb 13 would leave
    February's never owed.

    Args:
        payday: A payday the change leaves as it is.
        move: The change.
        limit: The most bills the line has in a month, or ``None`` for no limit.

    Returns:
        ``True`` where every payday of the month that stands, from *payday* on, is let through,
        or not, as it was.
    """
    if limit is None:
        return True
    closes = payday.replace(day=monthrange(payday.year, payday.month)[1])
    was, now = (
        [
            day for day in paydays_in_month_through(calendar, closes)[:limit]
            if day >= payday and day in move.standing
        ]
        for calendar in (move.before, move.after)
    )
    return was == now


def _day_after(day: date, move: PaydayMove, limit: int | None) -> date:
    """Return the day a bill due *day* by its paycheck schedule is due after *move*.

    **A payday goes to the one that takes its place.**  Any other day is one its owner typed,
    and stands while the paycheck that takes its own one's place covers it: $200.00 due
    Feb 10, in Feb 6's paycheck, is still due Feb 10 with that payday moved to Feb 3, and is
    due Feb 13 with it moved there.

    Args:
        day: The day the bill is due.
        move: The change.
        limit: The most bills its line has in a month, or ``None`` for no limit.

    Returns:
        The day.  With no old calendar to say which paycheck *day* stood in, it goes to the
        first new payday on or after it, as a payday does.
    """
    if move.before is None:
        return move.taken_by(day)
    payday = payday_covering(move.before, day)
    taken_by = _within_the_limit(move.taken_by(payday), payday, move, limit)
    covers = payday_covering(move.after, day) == taken_by
    return day if day != payday and covers else taken_by


def _within_the_limit(
    taken_by: date, payday: date, move: PaydayMove, limit: int | None,
) -> date:
    """Return the payday a limited line starts on, where *taken_by* has *payday*'s place.

    **The one its month's bill comes from instead**, where the limit lets none come from
    *taken_by*: a bill at most once a month from Feb 13, with Jan 30 rebuilt as Feb 2 and Feb
    13 as Feb 16, starts Feb 2.  Started on the next payday the limit lets through, Mar 2,
    February's would never be owed.  The next one is right where the payday moved back into
    the month before, whose bills are not its own: Jan 1's, paid Dec 31 for the holiday.

    Args:
        taken_by: The payday in *payday*'s place afterwards.
        payday: The old payday.
        move: The change, with a calendar before it.
        limit: The most bills the line has in a month, or ``None`` for no limit.

    Returns:
        The payday.  *taken_by* itself for one that stands, whose bill was counted already.
    """
    if limit is None or taken_by in move.standing or _lets_through(move.after, taken_by, limit):
        return taken_by
    instead = paydays_in_month_through(move.after, taken_by)[limit - 1]
    if (
        (instead.year, instead.month) == (payday.year, payday.month)
        and instead >= move.after.opening_bound()
        and _lets_through(move.before, payday, limit)
    ):
        return instead
    return next(
        (day for day in _paydays_after(move.after, taken_by)
         if _lets_through(move.after, day, limit)),
        taken_by,
    )


def _lets_through(calendar: PayCalendar, payday: date, limit: int) -> bool:
    """Whether *payday* is among the first *limit* paydays of its month on *calendar*."""
    return len(paydays_in_month_through(calendar, payday)) <= limit


def _paydays_after(calendar: PayCalendar, day: date) -> Iterator[date]:
    """Yield *calendar*'s paydays after *day*, saved and then projected."""
    return (payday for payday in paydays_from(calendar, day) if payday > day)


def _step_to(calendar: PayCalendar, payday: date) -> object:
    """Return how long the step to *payday* is, as two calendars' steps are compared.

    Args:
        calendar: The calendar *payday* is of.
        payday: One of its paydays.

    Returns:
        The number of days for a fixed count of them; for a rhythm counted by the month,
        its kind, since moving the day of the month leaves one paycheck (or two) a month.
    """
    cadence = calendar.eras[era_index_at(calendar.eras, payday)].rhythm.cadence
    return cadence if isinstance(cadence, FixedDays) else type(cadence)


def _end_date(
    spec: RecurrenceSpec, new: RecurrenceSpec, move: PaydayMove,
    envelopes: EnvelopePaychecks,
) -> date:
    """Return the end date *new* stores (:func:`restated`).

    Args:
        spec: The rule as stored, with an end date.
        new: The same with its new start.
        move: The change.
        envelopes: The paychecks its definition is an envelope in.

    Returns:
        The date.  With no old calendar to read which bill it admits last, it stands.
    """
    end = spec.end_bound.end_date
    if move.before is None:
        return end
    last = last_admitted(
        without_its_end(spec, move.before, envelopes=envelopes), end,
    )
    after = without_its_end(new, move.after, envelopes=envelopes)
    if last is None or last.place_in_line < new.starts_at_place:
        # None of the line's dates from its new start on was within the end, and none is now.
        return end_that_follows(end, new.starts_at_place - 1, after)
    if not move.keeps_its_rhythm(payday_covering(move.before, last.day)):
        return max(end, new.stated_day)
    return end_that_follows(end, last.place_in_line, after)


def _rules_by_paycheck(user_id: int) -> list[RecurrenceRule]:
    """Return every rule of *user_id*'s that repeats by paycheck, by id.

    Args:
        user_id: The owner, reached through whichever definition owns the rule.

    Returns:
        The rules, one whose stored cadence the application cannot read left out: it has
        no dates until its owner chooses another.
    """
    by_paycheck = ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)
    return [
        rule for rule in db.session.query(RecurrenceRule)
        .outerjoin(RecurrenceRule.transaction_template)
        .outerjoin(RecurrenceRule.transfer_template)
        .outerjoin(RecurrenceRule.paycheck_line)
        .outerjoin(SalaryProfile, PaycheckLine.salary_profile_id == SalaryProfile.id)
        .filter(or_(
            TransactionTemplate.user_id == user_id,
            TransferTemplate.user_id == user_id,
            SalaryProfile.user_id == user_id,
        ))
        .order_by(RecurrenceRule.id)
        if rule.newest.unit_id == by_paycheck and stored_cadence(rule) is not None
    ]


@dataclass(frozen=True)
class _MovedDates:
    """The dates a rule gives its places either side of a change, through what is saved.

    Attributes:
        before: Each place's old date.
        after: Its new one.
        calendar: The calendar as it stood.
    """

    before: Mapping[int, date]
    after: Mapping[int, date]
    calendar: PayCalendar

    def of(self, row: Transaction | Transfer) -> date | None:
        """Return the date *row* falls due on afterwards.

        Args:
            row: A bill of the rule's, with a place.

        Returns:
            Its place's new date where it stood on its place's old one (:meth:`_is_there`),
            or ``None`` where that is past the saved paychecks.  Its own date otherwise: one
            at a place before the current dates start, or on a day it kept, is on no date the
            change moved.
        """
        day = self.before.get(row.place_in_line)
        if day is None or not self._is_there(row, day):
            return row.occurs_on
        return self.after.get(row.place_in_line)

    def _is_there(self, row: Transaction | Transfer, day: date) -> bool:
        """Whether *row* stands where its place's old date, *day*, puts it.

        **One no longer owed is asked by its paycheck.**  A rebuild moves the paycheck of a
        deleted, cancelled or paid bill and leaves its date, so a second one finds Mar 13's in
        Mar 16's paycheck, its place's own.
        """
        if _is_owed(row):
            return day == row.occurs_on
        return self.calendar.period_containing(day).period_id == row.pay_period_id


def _kept_bills(
    move: PaydayMove, rebuilt: Collection[int],
    specs: Mapping[RecurrenceRule, tuple[RecurrenceSpec, RecurrenceSpec]],
) -> tuple[KeptBill, ...]:
    """Return where every bill of the *rebuilt* paychecks goes, those with nowhere left out.

    A bill in the last kept paycheck is asked too.  A schedule with an old gap in it, one no
    door writes now (rulings **R-PC67**, **R-PC76**), has a paycheck running over paydays the
    plan names, and a rebuild that records them takes those days, and their bills, from it.

    Args:
        move: The change.
        rebuilt: The paychecks a rebuild deletes and records again.
        specs: Each rule repeating by paycheck, with its spec either side.

    Returns:
        The :class:`KeptBill` values.
    """
    if not rebuilt:
        return ()
    last_kept = None if move.last_kept is None else (
        move.before.period_containing(move.last_kept)
    )
    asked = set(rebuilt) | ({last_kept.period_id} if last_kept is not None else set())
    dates: dict[RecurrenceRule, _MovedDates] = {}
    bills = []
    for row in _bills_in(asked):
        bill = _kept_bill(row, move, specs, dates)
        if bill is None:
            continue
        if row.pay_period_id in rebuilt or (
            bill.due is not None and bill.payday != last_kept.start_date
        ):
            bills.append(bill)
    return tuple(bills)


def _bills_in(period_ids: Collection[int]) -> list[Transaction | Transfer]:
    """Return the rows of *period_ids* a rebuild keeps, whatever their state.

    Args:
        period_ids: The paychecks.

    Returns:
        Every row holding a place in its schedule's line, deleted ones included, each
        transaction with what was chosen for its paycheck's money left over.
    """
    return [
        row for model, reads in (
            (Transaction, (selectinload(Transaction.leftover_choice),)), (Transfer, ()),
        )
        for row in db.session.query(model).options(*reads).filter(
            model.pay_period_id.in_(period_ids),
            model.place_in_line.isnot(None),
        ).order_by(model.id)
    ]


def _kept_bill(
    row: Transaction | Transfer, move: PaydayMove,
    specs: Mapping[RecurrenceRule, tuple[RecurrenceSpec, RecurrenceSpec]],
    dates: dict[RecurrenceRule, _MovedDates],
) -> KeptBill | None:
    """Return where *row* goes, or ``None`` where no saved paycheck is left for it.

    Args:
        row: A row :func:`_bills_in` returned.
        move: The change.
        specs: Each rule repeating by paycheck, with its spec either side.
        dates: The caller's memo of what each of those rules' places fall on.

    Returns:
        With its paycheck where its owner put it there; else in the paycheck its
        schedule funds its date from.
    """
    if put_by_hand(row, move.before):
        paycheck = move.before.period_by_id(row.pay_period_id)
        return _in_a_saved_paycheck(
            row, move.paycheck_taking(paycheck.start_date), None,
        )
    rule = row.template.recurrence_rule
    due = row.occurs_on
    if rule in specs:
        if rule not in dates:
            old, new = specs[rule]
            envelopes = leftover_setting_of(row.template).envelope_paychecks()
            dates[rule] = _MovedDates(
                before=_dates_through_the_horizon(old, move.before, envelopes),
                after=_dates_through_the_horizon(new, move.after, envelopes),
                calendar=move.before,
            )
        due = dates[rule].of(row)
    if due is None:
        return None
    return _in_a_saved_paycheck(
        row,
        period_of_occurrence(rule, due, move.after, place_in_line=row.place_in_line),
        due if _is_owed(row) else None,
    )


def _is_owed(row: Transaction | Transfer) -> bool:
    """Whether *row* is still to be paid: neither deleted nor paid nor cancelled."""
    return not row.is_deleted and not row.status.is_immutable


def _in_a_saved_paycheck(
    row: Transaction | Transfer, paycheck: DerivedPeriod | None, due: date | None,
) -> KeptBill | None:
    """Return *row* in *paycheck*, or ``None`` for one the schedule only projects."""
    if paycheck is None or paycheck.is_projected:
        return None
    choice = row.leftover_choice if isinstance(row, Transaction) else None
    return KeptBill(
        row=row, payday=paycheck.start_date, due=due,
        chosen=None if choice is None else choice.leftover_answer_id,
    )


def _dates_through_the_horizon(
    spec: RecurrenceSpec, calendar: PayCalendar, envelopes: EnvelopePaychecks,
) -> dict[int, date]:
    """Return ``{place: day}`` for *spec*'s places in *calendar*'s saved paychecks."""
    return {
        occurrence.place_in_line: occurrence.day for occurrence in occurrences(
            resolve(spec, calendar).as_envelopes_in(envelopes, calendar),
            calendar, through=calendar.horizon(),
        )
    }


def _follow_the_paycheck(row: Transaction | Transfer, pay_period_id: int) -> None:
    """Put *row* in the paycheck that took its own one's place, and change nothing else."""
    if isinstance(row, Transfer):
        transfer_service.follow_its_paycheck(row, pay_period_id)
    else:
        row.pay_period_id = pay_period_id


__all__ = ["KeptBill", "LinesPlan", "PaydayMove", "planned", "restated"]
