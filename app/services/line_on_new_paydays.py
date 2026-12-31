"""
Shekel Budget App -- Where each set of a line's terms starts once the paydays change

A rule stores each set of terms its line has had with the first place it governs and that
place's day (step#5218).  For terms that repeat by paycheck that day is a payday, or a day of
its paycheck its owner typed (**ruling#6630**), so a change of the owner's paydays has to say,
**of every such set and not of the newest alone**, which paycheck the place is in afterwards
(:func:`restated`).  Which payday takes another's place is
:class:`~app.services.payday_move.PaydayMove`'s.

**With its first paychecks removed a set starts at the first place it has left**, and one
with none left goes.  "At most one a month" counts the paydays of the month on the owner's
calendar, so a change of how many come before a payday would number a limited line afresh: it
goes on from the first bill the change counts as before (:func:`_counted_as_before`).

**A line's dates read an item's answer for money left over too**, an envelope being due on its
payday: the old calendar is always read with the answers as they stand, and the new one with
the answers as they will be (:class:`EnvelopesMoved`, step#6852).

A module of its own since step#5218, whose work would have taken
:mod:`app.services.pay_period_lines` past 1,000 lines: that one says what a change does to
every definition of an owner's and to the bills it keeps, and writes it.  Services-boundary
discipline (``CLAUDE.md`` Architecture): plain values in and out; no query, no write, no Flask
symbol.
"""

from calendar import monthrange
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date
from itertools import takewhile

from app.enums import RecurrenceUnitEnum
from app.services._moved_line import DatedLine, with_its_end
from app.services.pay_calendar import (
    PayCalendar,
    payday_covering,
    paydays_from,
    paydays_in_month_through,
)
from app.services.payday_move import PaydayMove, paydays_after
from app.services.recurrence import (
    FIRST_PLACE_IN_LINE,
    AuthoredLine,
    DueOn,
    EarlierTerms,
    Occurrence,
    RecurrenceSpec,
    ends_before_its_first,
    resolve,
)
from app.utils.leftover import EnvelopePaychecks


@dataclass(frozen=True)
class EnvelopesMoved:
    """The paychecks an item is an envelope in, either side of a change of paydays.

    Attributes:
        before: As stored, for the old calendar.
        after: Once each change of its answer is on its paycheck's new payday, for the new one.
    """

    before: EnvelopePaychecks = EnvelopePaychecks()
    after: EnvelopePaychecks = EnvelopePaychecks()


def restated(
    line: AuthoredLine, move: PaydayMove,
    envelopes: EnvelopesMoved = EnvelopesMoved(), *, has_bills: bool = True,
) -> AuthoredLine:
    """Return *line* with each set of its terms that repeats by paycheck on the new paydays.

    **Where the newest starts** is :func:`_first_left`'s, with the place it has: the start
    itself in every change but a removal of the first paychecks, where the line goes on from
    the first one left, and one that counts a limited line's first month afresh.  With
    no payday kept it is the start itself, and one before every new payday is the owner's
    date and stands: the line opens on the first of them either way.  The day it is due is
    :func:`_day_after`'s, of the day its owner typed for the first where the start stands:
    an envelope is due on its payday, and the typed day is still the rule's.

    **An older set starts by the same rule and goes with its paychecks**
    (:func:`_older_terms_left`).

    **The end admits the bills it did** (:func:`~app.services._moved_line.with_its_end`).
    Where the rhythm changed it is the owner's date and stands, never before the first bill
    still to come; and with no old calendar to read which bill it admits last, it stands.

    **A line of a paycheck's that starts before the record keeps the start its owner gave**
    where the paychecks still to come are the same from it (:func:`_may_start_there_still`),
    so an owner who takes back the day their paychecks began and says it again has it taken
    from the same ones as before.

    **A line its end has stopped before any of these paydays is restated too** (step#5216's
    task#6411), so "Never" later goes on from the payday that took its next one's place.

    Args:
        line: The line as stored.
        move: The change.
        envelopes: The paychecks its definition is an envelope in, either side of it.
        has_bills: Whether its dates have bills, as every definition's do but a line of a
            paycheck's.

    Returns:
        The line to store; *line* itself where the end would come before its first
        bill of all, which has no bill for a new payday to be about.
    """
    newest = line.newest
    if newest.unit is RecurrenceUnitEnum.PERIOD:
        above = line.earlier[-1].through_place if line.earlier else 0
        first = _first_left(
            newest, move, envelopes.before, has_bills=has_bills, above=above,
        )
        if first is None:
            return line
        newest = _starting(newest, first)
    new = AuthoredLine(newest=newest, earlier=tuple(
        left for left in (
            _older_terms_left(terms, move, envelopes.before) for terms in line.earlier
        ) if left is not None
    ))
    new = _with_its_end(line, new, move, envelopes)
    newest, end = new.newest, new.newest.end_bound.end_date
    if ends_before_its_first(
        end, starts_on=newest.stated_day, starts_at_place=newest.starts_at_place,
    ):
        return line
    if not has_bills and _may_start_there_still(line.newest, newest, move):
        return replace(new, newest=_starting(newest, Occurrence(
            place_in_line=line.newest.starts_at_place, day=line.newest.stated_day,
        )))
    return new


def _with_its_end(
    line: AuthoredLine, new: AuthoredLine, move: PaydayMove, envelopes: EnvelopesMoved,
) -> AuthoredLine:
    """Return *new* with the end that admits the bills *line*'s did.

    :func:`~app.services._moved_line.with_its_end` over the two calendars.  A place that
    repeats by paycheck is the same bill afterwards where its paycheck only moved
    (:meth:`PaydayMove.keeps_its_rhythm`), and no place is where the line begins again on the
    first new payday (:func:`_begins_again`).

    Args:
        line: The line as stored.
        new: The same with its terms on the new paydays.
        move: The change.
        envelopes: The paychecks its definition is an envelope in, either side of it.

    Returns:
        *new*, ending there.  With no old calendar to say which bill the end admits last it
        stands, and may stop any that repeats by paycheck from the start on.
    """
    if move.before is None:
        if new.newest.unit is not RecurrenceUnitEnum.PERIOD:
            return new
        return replace(new, newest=replace(new.newest, end_from_place=min(
            new.newest.end_from_place, new.newest.starts_at_place,
        )))
    begins_again = _begins_again(line.newest, new.newest, move)
    return with_its_end(
        DatedLine(line, move.before, envelopes=envelopes.before),
        DatedLine(new, move.after, envelopes=envelopes.after),
        keeps_its_place=lambda terms, one: (
            terms.unit is not RecurrenceUnitEnum.PERIOD or (
                not begins_again
                and move.keeps_its_rhythm(payday_covering(move.before, one.day))
            )
        ),
    )


def _begins_again(spec: RecurrenceSpec, new: RecurrenceSpec, move: PaydayMove) -> bool:
    """Whether a line's newest terms count their places afresh from the first new payday.

    Its start stands, before every new payday (:func:`_first_with_none_kept`), and the first
    of them is another paycheck's.  From Jan 2 with the paydays reset to start on Feb 2, the
    first bill was Jan 2's and is Feb 2's now, which was the third's.  **With the first payday
    corrected to Jan 5 it is the same paycheck** (:attr:`PaydayMove.same_paycheck`), so a bill
    that ends with its first is still due once.

    Args:
        spec: The terms as stored.
        new: The same on the new paydays.
        move: The change, with a calendar before it.

    Returns:
        ``False`` for terms that repeat another way, whose places no payday counts.
    """
    if (
        spec.unit is not RecurrenceUnitEnum.PERIOD or move.last_kept is not None
        or new.stated_day >= move.after.opening_bound()
    ):
        return False
    starts_on = resolve(spec, move.before).newest.starts_on
    return not move.keeps_its_rhythm(payday_covering(move.before, starts_on))


def _starting(spec: RecurrenceSpec, first: Occurrence) -> RecurrenceSpec:
    """Return *spec*, which repeats by paycheck, with *first* its first occurrence."""
    return replace(
        spec, starts_on=DueOn(first.day), starts_at_place=first.place_in_line,
    )


def _older_terms_left(
    terms: EarlierTerms, move: PaydayMove, envelopes: EnvelopePaychecks,
) -> EarlierTerms | None:
    """Return an older set of a line's terms on the new paydays, or ``None`` for none left.

    **It starts at the first of its places with a paycheck afterwards**: one that stands and
    that its monthly limit counts as before, or one at or after the paycheck positions are
    counted from (:attr:`PaydayMove.same_paycheck`), on the payday that takes its own one's
    place.  Every place before it is gone with its paycheck, or is dated by its own row.  So
    $50.00 every paycheck from Jan 2, made $200.00 a month from its fifth, starts at its
    third once two paychecks are removed, and goes with all four.

    Args:
        terms: The set.
        move: The change.
        envelopes: The paychecks its definition is an envelope in.

    Returns:
        The set, through the same last place; as given where it repeats another way, whose
        dates no payday gives.  ``None`` too with no old calendar to say which paycheck any
        of its places was in: a reset then keeps no bill for them to date.
    """
    if terms.spec.unit is not RecurrenceUnitEnum.PERIOD:
        return terms
    if move.before is None:
        return None
    first = _first_from(
        terms.spec, move, envelopes, has_bills=True, through=terms.through_place,
    )
    return None if first is None else replace(terms, spec=_starting(terms.spec, first))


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
        _dates_of(replace(terms, max_per_month=None), move.after)
        for terms in (new, spec)
    )
    first = next(goes_on, None)
    return first is not None and first.day == next(
        (one.day for one in stays if one.day >= first.day), None,
    )


def _dates_of(
    spec: RecurrenceSpec, calendar: PayCalendar,
    envelopes: EnvelopePaychecks = EnvelopePaychecks(),
) -> Iterator[Occurrence]:
    """Yield *spec*'s own occurrences on *calendar*, neither its line's end nor others' asked."""
    return DatedLine(
        AuthoredLine(spec), calendar, envelopes=envelopes,
    ).without_its_end()


def _first_left(
    spec: RecurrenceSpec, move: PaydayMove, envelopes: EnvelopePaychecks, *,
    has_bills: bool, above: int,
) -> Occurrence | None:
    """Return where a line's newest terms, *spec*, go on from after the change, on their new day.

    **A paycheck line whose first paycheck stands starts there still.**  It has no bills to
    double or lose, and which paychecks it is taken from is counted again from its start
    whenever it is read: moved on, a deduction would not come back once its owner corrected
    the day their paychecks started.

    Args:
        spec: The rule as stored.
        move: The change.
        envelopes: The paychecks its definition is an envelope in.
        has_bills: Whether its dates have bills.
        above: The last place older terms govern, which these may not start at; 0 for none.

    Returns:
        With a payday kept, :func:`_first_from`'s; with none kept,
        :func:`_first_with_none_kept`'s.  ``None`` where the application's calendar ends
        first.
    """
    if move.last_kept is None:
        return _first_with_none_kept(spec, move, envelopes, above=above)
    start = resolve(spec, move.before).newest.starts_on
    if not has_bills and payday_covering(move.before, start) in move.standing:
        return Occurrence(place_in_line=spec.starts_at_place, day=start)
    return _first_from(spec, move, envelopes, has_bills=has_bills)


def _first_from(
    spec: RecurrenceSpec, move: PaydayMove, envelopes: EnvelopePaychecks, *,
    has_bills: bool, through: int | None = None,
) -> Occurrence | None:
    """Return the first of *spec*'s occurrences that has a paycheck afterwards, on its new day.

    Args:
        spec: One set of a line's terms, as stored.
        move: The change, with a calendar before it.
        envelopes: The paychecks its definition is an envelope in.
        has_bills: Whether its dates have bills.
        through: The last place the terms govern, or ``None`` for the newest.

    Returns:
        The first whose paycheck stands (:attr:`PaydayMove.standing`), and which its monthly
        limit counts as before where it has bills (:func:`_counted_as_before`), or whose
        paycheck is on another day now (:attr:`PaydayMove.kept`), or that is in or after the
        paycheck positions are counted from (:attr:`PaydayMove.same_paycheck`), the last kept
        one where there is one.  Its day is the one the rule stores where it is the start,
        which an envelope is not due on.  ``None`` with none through *through*, or before the
        application's calendar ends.
    """
    start = resolve(spec, move.before).newest.starts_on
    starts_in, since = payday_covering(move.before, start), move.same_paycheck[0]
    for occurrence in _dates_of(spec, move.before, envelopes):
        if through is not None and occurrence.place_in_line > through:
            break
        payday = payday_covering(move.before, occurrence.day)
        if occurrence.day > since or (
            not has_bills or _counted_as_before(payday, move, spec.max_per_month)
            if payday in move.standing else payday == since or payday in move.kept
        ):
            day = start if payday == starts_in else occurrence.day
            return occurrence._replace(day=_day_after(day, move, spec.max_per_month))
    return None


def _first_with_none_kept(
    spec: RecurrenceSpec, move: PaydayMove, envelopes: EnvelopePaychecks, *, above: int,
) -> Occurrence | None:
    """Return where a line's newest terms, *spec*, start once every paycheck is replaced.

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
        above: See :func:`_first_left`.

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
                (one for one in _dates_of(spec, move.before, envelopes)
                 if one.day >= opened), None,
            )
            return None if first is None else _from_the_record(spec, move, first._replace(
                day=_day_after(first.day, move, spec.max_per_month),
            ), above=above)
    opens = move.after.opening_bound()
    if first.day < opens and (
        move.before is None or next(paydays_from(move.after, first.day)) == opens
    ):
        return first
    return first._replace(day=_day_after(first.day, move, spec.max_per_month))


def _from_the_record(
    spec: RecurrenceSpec, move: PaydayMove, first: Occurrence, *, above: int,
) -> Occurrence:
    """Return *first*, or the date before it that opens the line in the new record.

    Paid every two weeks from Feb 10 and now every week from Feb 2: Feb 10's bill is Feb
    9's, at the place it had, and Feb 2's paycheck has the bill of the place before.

    Args:
        spec: The rule as stored, which starts before the old record.
        move: The change, which keeps no payday.
        first: Its first date in the old record, on its new day.
        above: See :func:`_first_left`.

    Returns:
        The earliest recorded payday from which the line comes to *first* with a place left
        for every date between.
    """
    opens = move.after.opening_bound()
    for day in takewhile(lambda day: day < first.day, paydays_from(move.after, opens)):
        dates = _dates_of(
            _starting(spec, Occurrence(FIRST_PLACE_IN_LINE, day)), move.after,
        )
        there = next((one for one in dates if one.day >= first.day), None)
        if there is not None and there.day == first.day:
            place = first.place_in_line - there.place_in_line + FIRST_PLACE_IN_LINE
            if place > above:
                return Occurrence(place_in_line=place, day=day)
    return first


def _counted_as_before(payday: date, move: PaydayMove, limit: int | None) -> bool:
    """Whether a monthly limit lets the same bills come from *payday* on in its month.

    **A month is counted afresh where a payday comes into it or leaves it before the first
    bill**: the month the schedule opens in, by a paycheck added or taken below the first one
    and by the day the owner says their paychecks started, and one that a single payday is
    moved into or out of (step#7747).  With at most one a month, Jan 16 is January's first
    payday until Jan 2's paycheck is added, and its second from then.  A bill it had stays,
    dated by its own row, and the line goes on from Feb 13 with the place that has: its place
    given to Feb 13 would leave February's never owed.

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
        (day for day in paydays_after(move.after, taken_by)
         if _lets_through(move.after, day, limit)),
        taken_by,
    )


def _lets_through(calendar: PayCalendar, payday: date, limit: int) -> bool:
    """Whether *payday* is among the first *limit* paydays of its month on *calendar*."""
    return len(paydays_in_month_through(calendar, payday)) <= limit


__all__ = ["EnvelopesMoved", "restated"]
