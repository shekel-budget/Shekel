"""
Shekel Budget App -- The unpaid bill still due on a day its schedule no longer gives

A schedule names its dates by walking its line, each place by the terms it was planned under
(step#5218), through its end.  An unpaid bill can be due on none of them (step#5216):

* **one whose place's new date had already passed** (**ruling#5204**): a card payment due Feb 27,
  whose due day was corrected to the 2nd on Feb 10, is still due Feb 27;
* **one past the schedule's end** that its owner chose to keep when the save asked;
* **one at a place no terms name**: paid ahead of an ended line that was started again later, and
  then marked unpaid.

Each is dated by its row alone, so "when is this next due" and "does it still commit anything",
answered from the walk, missed it: a bill ended Feb 20 whose owner kept Feb 25's left the monthly
totals and the savings floor with its $100.00 unpaid (task#6584).
:func:`due_on_their_own_day` finds them, by the one thing they share: **the schedule gives their
place no date from today on**.

**A bill already paid or deleted is not next**, where it is from before the schedule's current
dates (:func:`without_the_ones_done`): the walk names those too, and with Feb 25's paid early and
the current dates from Apr 20 on, Mar 25's is next.

**Two are left out.**  A bill of an older way of repeating: the amount and the monthly figure
beside these answers are the current one's, and the edit page's "Next due" leaves it out too
(:meth:`~app.services.line_places.DefinitionLine.first_unpaid`).  And one its owner moved by hand
from a date the schedule does give, which these answers read by that date.

Services-boundary discipline (``CLAUDE.md`` Architecture): definitions, their readings and the read
pass in, plain values out; no Flask symbol, no write.
"""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy import and_, or_

from app.extensions import db
from app.models.transaction_template import TransactionTemplate
from app.models.transfer_template import TransferTemplate
from app.services._line_dates import put_by_hand
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext, unpaid
from app.services.recurrence import RuleReading, where_its_repeat_began
from app.services.unpaid_item import UnpaidItem, table_of
from app.utils.balance_predicates import is_projected_clause


def without_the_ones_done(
    readings: Mapping[TransactionTemplate | TransferTemplate, RuleReading],
    ctx: BalanceContext,
) -> dict[TransactionTemplate | TransferTemplate, RuleReading]:
    """Return *readings* without the older dates to come whose bill is paid or deleted.

    **From before the schedule's current dates alone** (step#5218): one of those is due only
    while its bill is unpaid, as before the walk named them.  A current one paid ahead is still
    given as next, which is step#6604's question.  Nothing is asked for a definition whose dates
    have never moved, which is nearly every one.  Of one whose have, what is unpaid is the pass's
    list's to say, and what is paid or deleted its rows', one query for each kind that has any.

    Args:
        readings: Each definition with what it reads as on *ctx*, owner-checked by the caller.
        ctx: The read pass: its scenario's rows are read, for the dates from its ``as_of`` on.

    Returns:
        Every one of *readings*, the same value where nothing leaves it.
    """
    kept = dict(readings)
    if ctx.scenario is None:
        return kept
    older = {
        template: places for template, reading in readings.items()
        if template.id is not None
        and (places := _older_to_come(reading, ctx.as_of))
    }
    if not older:
        return kept
    owed = frozenset(item.key[:3] for item in unpaid(ctx).items)
    for kind in (TransactionTemplate, TransferTemplate):
        of_kind = {
            template.id: template for template in older if isinstance(template, kind)
        }
        if not of_kind:
            continue
        rows = row_selector_for(next(iter(of_kind.values())), ctx.scenario_id)
        done = defaultdict(set)
        for template_id, place in db.session.query(
            rows.template_fk_col, rows.model.place_in_line,
        ).filter(
            rows.model.scenario_id == ctx.scenario_id,
            or_(rows.model.is_deleted.is_(True), ~is_projected_clause(rows.model)),
            or_(*(
                and_(
                    rows.template_fk_col == template.id,
                    rows.model.place_in_line.in_(older[template]),
                )
                for template in of_kind.values()
            )),
        ):
            if (rows.model.__tablename__, template_id, place) not in owed:
                done[template_id].add(place)
        for template_id, places in done.items():
            template = of_kind[template_id]
            kept[template] = _without(kept[template], places)
    return kept


def _older_to_come(reading: RuleReading, today: date) -> frozenset[int]:
    """Return the places from before *reading*'s newest terms dated *today* or later."""
    if reading.resolved is None:
        return frozenset()
    newest_from = reading.resolved.newest.from_place
    return frozenset(
        placement.place_in_line for placement in reading.placements
        if placement.place_in_line < newest_from and placement.occurrence >= today
    )


def _without(reading: RuleReading, places: set[int]) -> RuleReading:
    """Return *reading* with none of *places* among the dates it names."""
    return replace(reading, placements=tuple(
        placement for placement in reading.placements
        if placement.place_in_line not in places
    ))


def due_on_their_own_day(
    readings: Mapping[TransactionTemplate | TransferTemplate, RuleReading],
    ctx: BalanceContext,
) -> dict[TransactionTemplate | TransferTemplate, date]:
    """Return the day of each definition's first unpaid bill due on its own day alone.

    Args:
        readings: Each definition with what it reads as on *ctx*
            (:func:`~app.services.recurring_definition.read_definition`), owner-checked by the
            caller.
        ctx: The read pass: its list of what is unpaid is read, from its ``as_of`` on.

    Returns:
        The day the earliest such bill is due, for each definition that has one: today or
        later, and one its schedule does not give it.  None for a definition not
        saved yet, which has no rows, and for an owner with no baseline scenario or no
        paychecks.
    """
    if ctx.scenario is None:
        return {}
    asked = {
        (table_of(template), template.id): (template, _places_dated(template, reading, ctx.as_of))
        for template, reading in readings.items()
        if reading.resolved is not None and template.id is not None
    }
    if not asked:
        return {}
    found = {}
    for item in unpaid(ctx).items:
        template, dated = asked.get(item.key[:2], (None, None))
        if template is None or item.days.due_date < ctx.as_of:
            continue
        if _is_off_the_dates_to_come(item, dated) and not _was_moved_off(item, dated, ctx):
            found[template] = min(item.days.due_date, found.get(template, date.max))
    return found


@dataclass(frozen=True)
class _PlacesDated:
    """The places a schedule gives a date, either side of today.

    Attributes:
        repeat_began: The first place of its current way of repeating.
        gone_by: Those whose date has passed.
        to_come: Those dated today or later.
    """

    repeat_began: int
    gone_by: frozenset[int]
    to_come: frozenset[int]


def _places_dated(
    template: TransactionTemplate | TransferTemplate, reading: RuleReading, today: date,
) -> _PlacesDated:
    """Return the places *reading* gives a date, its books' dropped ones too."""
    places = {
        placement.place_in_line: placement.occurrence
        for placement in (*reading.placements, *reading.below_the_books)
    }
    ahead = frozenset(place for place, day in places.items() if day >= today)
    return _PlacesDated(
        repeat_began=where_its_repeat_began(template.recurrence_rule),
        gone_by=frozenset(places) - ahead, to_come=ahead,
    )


def _is_off_the_dates_to_come(item: UnpaidItem, dated: _PlacesDated) -> bool:
    """Whether *item* is at a place of its definition's current repeat with no date to come."""
    place = item.place_in_line
    return (
        place is not None and place >= dated.repeat_began and place not in dated.to_come
    )


def _was_moved_off(item: UnpaidItem, dated: _PlacesDated, ctx: BalanceContext) -> bool:
    """Whether *item*'s owner moved it by hand from a date its schedule gives, now gone by."""
    return (
        item.place_in_line in dated.gone_by and item.record is not None
        and put_by_hand(item.record, ctx.calendar())
    )


__all__ = ["due_on_their_own_day", "without_the_ones_done"]
