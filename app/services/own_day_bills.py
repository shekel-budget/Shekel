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
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services._line_dates import put_by_hand
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import RuleReading, where_its_repeat_began
from app.utils.balance_predicates import is_projected_clause


def without_the_ones_done(
    readings: Mapping[TransactionTemplate | TransferTemplate, RuleReading],
    ctx: BalanceContext,
) -> dict[TransactionTemplate | TransferTemplate, RuleReading]:
    """Return *readings* without the older dates to come whose bill is paid or deleted.

    **From before the schedule's current dates alone** (step#5218): one of those is due only
    while its bill is unpaid, as before the walk named them.  A current one paid ahead is still
    given as next, which is step#6604's question.  No query is made for a definition whose dates
    have never moved, which is nearly every one, and one for each kind that has any.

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
    for kind in (TransactionTemplate, TransferTemplate):
        of_kind = {
            template.id: template for template in older if isinstance(template, kind)
        }
        if not of_kind:
            continue
        rows = row_selector_for(next(iter(of_kind.values())), ctx.scenario_id)
        done, owed = defaultdict(set), defaultdict(set)
        for template_id, place, is_owed in db.session.query(
            rows.template_fk_col, rows.model.place_in_line,
            and_(rows.model.is_deleted.is_(False), is_projected_clause(rows.model)),
        ).filter(
            rows.model.scenario_id == ctx.scenario_id,
            or_(*(
                and_(
                    rows.template_fk_col == template.id,
                    rows.model.place_in_line.in_(older[template]),
                )
                for template in of_kind.values()
            )),
        ):
            (owed if is_owed else done)[template_id].add(place)
        for template_id, places in done.items():
            template = of_kind[template_id]
            kept[template] = _without(kept[template], places - owed[template_id])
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


@dataclass(frozen=True)
class OwnDayBill:
    """An unpaid bill due today or later on a day its schedule does not give it.

    Attributes:
        due: The day it is due.
        paycheck: The paycheck it is in.
    """

    due: date
    paycheck: DerivedPeriod


def due_on_their_own_day(
    readings: Mapping[TransactionTemplate | TransferTemplate, RuleReading],
    ctx: BalanceContext,
) -> dict[TransactionTemplate | TransferTemplate, OwnDayBill]:
    """Return the first unpaid bill of each definition that is due on its own day alone.

    One query for each kind of definition, however many are asked about.

    Args:
        readings: Each definition with what it reads as on *ctx*
            (:func:`~app.services.recurring_definition.read_definition`), owner-checked by the
            caller.
        ctx: The read pass: its scenario's rows are read, from its ``as_of`` on.

    Returns:
        The earliest such bill, for each definition that has one.  None for a definition not
        saved yet, which has no rows, and for an owner with no baseline scenario or no
        paychecks.
    """
    if ctx.scenario is None:
        return {}
    asked = {
        template: _places_dated(reading, ctx.as_of)
        for template, reading in readings.items()
        if reading.resolved is not None and template.id is not None
    }
    found = {}
    for kind in (TransactionTemplate, TransferTemplate):
        of_kind = {
            template.id: template for template in asked if isinstance(template, kind)
        }
        if not of_kind:
            continue
        rows = row_selector_for(next(iter(of_kind.values())), ctx.scenario_id)
        for template_id, row in db.session.query(
            rows.template_fk_col, rows.model,
        ).filter(
            rows.model.scenario_id == ctx.scenario_id,
            rows.model.is_deleted.is_(False),
            is_projected_clause(rows.model),
            rows.model.due_date >= ctx.as_of,
            or_(*(
                _off_the_dates_to_come(rows, template, asked[template])
                for template in of_kind.values()
            )),
        ).order_by(rows.model.due_date, rows.model.id):
            template = of_kind[template_id]
            if template in found or _was_moved_off(row, asked[template].gone_by, ctx):
                continue
            found[template] = OwnDayBill(
                due=row.due_date,
                paycheck=ctx.calendar().period_by_id(row.pay_period_id),
            )
    return found


@dataclass(frozen=True)
class _PlacesDated:
    """The places a schedule gives a date, either side of today.

    Attributes:
        gone_by: Those whose date has passed.
        to_come: From the first dated today or later through the last.
        missing: The places among :attr:`to_come` with no such date.  Few lines have one: its
            owner gave the place up, or its older terms' last date fell before its newest's
            first.
    """

    gone_by: frozenset[int]
    to_come: range
    missing: frozenset[int]


def _places_dated(reading: RuleReading, today: date) -> _PlacesDated:
    """Return the places *reading* gives a date, its books' dropped ones too."""
    places = {
        placement.place_in_line: placement.occurrence
        for placement in (*reading.placements, *reading.below_the_books)
    }
    ahead = frozenset(place for place, day in places.items() if day >= today)
    to_come = range(min(ahead), max(ahead) + 1) if ahead else range(0)
    return _PlacesDated(
        gone_by=frozenset(places) - ahead, to_come=to_come,
        missing=frozenset(to_come) - ahead,
    )


def _off_the_dates_to_come(rows, template, dated: _PlacesDated):
    """Return the clause for *template*'s rows at a place of its current repeat not to come.

    Args:
        rows: Which table its rows are in
            (:func:`~app.services._template_rows.row_selector_for`).
        template: The definition.
        dated: The places its schedule gives a date.

    Returns:
        The clause, which few definitions have any row for.
    """
    place = rows.model.place_in_line
    of_its_own = and_(
        rows.template_fk_col == template.id,
        place >= where_its_repeat_began(template.recurrence_rule),
    )
    if not dated.to_come:
        return of_its_own
    return and_(of_its_own, or_(
        place < dated.to_come.start, place >= dated.to_come.stop,
        *([place.in_(dated.missing)] if dated.missing else []),
    ))


def _was_moved_off(
    row: Transaction | Transfer, gone_by: frozenset[int], ctx: BalanceContext,
) -> bool:
    """Whether *row*'s owner moved it by hand from a date its schedule gives, now gone by."""
    return row.place_in_line in gone_by and put_by_hand(row, ctx.calendar())


__all__ = ["OwnDayBill", "due_on_their_own_day", "without_the_ones_done"]
