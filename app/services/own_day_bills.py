"""
Shekel Budget App -- The unpaid bill still due on a day its schedule no longer gives

A schedule names its dates by walking from where its current ones begin, through its end.  An
unpaid bill can be due on none of them (step#5216):

* **one from before the current dates** (**ruling#5685**): $100.00 due Feb 25 and Mar 25, the next
  typed as due Apr 20, still owes both;
* **one whose place's new date had already passed** (**ruling#5204**): "next due Feb 10", typed on
  Feb 16, leaves Feb 25's due;
* **one past the schedule's end** that its owner chose to keep when the save asked.

Each is dated by its row alone, so "when is this next due" and "does it still commit anything",
answered from the walk, missed it: the Recurring page said Apr 20, and once that bill was ended Feb
28 its $100.00 left the monthly totals and the savings floor with Feb 25's unpaid (task#6584).
:func:`due_on_their_own_day` finds them, by the one thing they share: **the schedule gives their
place no date from today on**.

**Two are left out.**  A bill of an older way of repeating: the amount and the monthly figure
beside these answers are the current one's, and the edit page's "Next due" leaves it out too
(:meth:`~app.services.line_places.DefinitionLine.first_unpaid`).  And one its owner moved by hand
from a date the schedule does give, which these answers read by that date.

Services-boundary discipline (``CLAUDE.md`` Architecture): definitions, their readings and the read
pass in, plain values out; no Flask symbol, no write.
"""

from collections.abc import Mapping
from dataclasses import dataclass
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
                _off_the_dates_to_come(rows, template, asked[template].to_come)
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
        to_come: Those dated today or later, one after another with none missing.
    """

    gone_by: frozenset[int]
    to_come: range


def _places_dated(reading: RuleReading, today: date) -> _PlacesDated:
    """Return the places *reading* gives a date, its books' dropped ones too."""
    places = {
        placement.place_in_line: placement.occurrence
        for placement in (*reading.placements, *reading.below_the_books)
    }
    to_come = [place for place, day in places.items() if day >= today]
    return _PlacesDated(
        gone_by=frozenset(places) - frozenset(to_come),
        to_come=range(min(to_come), max(to_come) + 1) if to_come else range(0),
    )


def _off_the_dates_to_come(rows, template, to_come: range):
    """Return the clause for *template*'s rows at a place of its current repeat not *to_come*.

    Args:
        rows: Which table its rows are in
            (:func:`~app.services._template_rows.row_selector_for`).
        template: The definition.
        to_come: The places its schedule gives a date from today on.

    Returns:
        The clause, which few definitions have any row for.
    """
    place = rows.model.place_in_line
    of_its_own = and_(
        rows.template_fk_col == template.id,
        place >= where_its_repeat_began(template.recurrence_rule),
    )
    if not to_come:
        return of_its_own
    return and_(of_its_own, or_(place < to_come.start, place >= to_come.stop))


def _was_moved_off(
    row: Transaction | Transfer, gone_by: frozenset[int], ctx: BalanceContext,
) -> bool:
    """Whether *row*'s owner moved it by hand from a date its schedule gives, now gone by."""
    return row.place_in_line in gone_by and put_by_hand(row, ctx.calendar())


__all__ = ["OwnDayBill", "due_on_their_own_day"]
