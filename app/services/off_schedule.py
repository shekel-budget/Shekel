"""
Shekel Budget App -- The unpaid ones a save takes off the schedule: which stay due, which go

A change of how often a definition repeats, or an end set sooner, takes some of its unpaid
rows off its schedule (step#5216, its task#6204), and a schedule given to a definition that
had none can have nothing for some (task#6441).  The maintain pass removes one nobody
touched.  It keeps one its owner changed by hand, one holding their records (a note, a
purchase, money carried in) and one left over from an ended paycheck (**ruling#4960**), and
each then stays due beside the new schedule's dates.

Two readers ask about them before a save is made:

* **the edit doors**, for the ones changed by hand the schedule already has nothing for
  (:func:`by_hand_off_schedule`).  The save asks about every other one it has nothing for,
  so one kept off the schedule by an earlier save is not asked about again;
* **the edit page's list** (:mod:`app.services.coming_dates`), for every one that stays
  (:func:`taken_off_schedule`), so it is seen due before the save.

**One the pass removes can be gone for good** (step#5216's task#6411).  A bill from before the
schedule's current dates is dated by its own row alone, so an end before it takes its date with
it and "Never" does not bring it back.  $100.00 due Feb 25 and Mar 25, then Apr 20 on, ended Feb
28: the list names Mar 25's before the save.  One the schedule still dates is not named, since
taking the end away plans it again.

**The same rows wait for a paycheck** (task#6408, :func:`places_never_removed`).  One the pass
never removes, given a date past the saved paychecks, stays on the day it has until that paycheck
is added.  One nobody touched is removed, and planned again on its new date then.

Whether a schedule names a row is
:func:`~app.services._line_dates.schedule_names`, which the pass asks too.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition and the caller's
read pass in, plain values out; no Flask symbol, no write.
"""

from collections.abc import Collection
from datetime import date
from decimal import Decimal
from operator import attrgetter
from typing import NamedTuple

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services._line_dates import day_due, schedule_names
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import amounts_by_key
from app.services.generation_schedule import GenerationSchedule
from app.services.line_places import DefinitionLine, rows_by_place
from app.services.line_start import BeginningLine, owner_records_among
from app.services.recurrence import ResolvedRecurrence, stored_cadence
from app.services.recurring_definition import resolved_definition
from app.services.transfer_legs import cell_key, item_of


class StayingRow(NamedTuple):
    """An unpaid row a save leaves due on a day its schedule has none.

    Attributes:
        day: The day it is due.
        pay_period_id: The paycheck it sits in.
        is_asked_about: Whether the save asks if it is to be kept: its owner changed it by
            hand, no earlier save left it off the schedule, and nothing else keeps it.  A
            save of an archived definition asks nothing.
        place_in_line: Its place in the line as it stands, before the save, or ``None``.
        row_id: The row's.
        is_left_over: Whether it is from a paycheck that has ended (**ruling#4960**), so the
            save still writes the definition's accounts and dates onto it.
    """

    day: date
    pay_period_id: int
    is_asked_about: bool
    place_in_line: int | None
    row_id: int
    is_left_over: bool


class GoneRow(NamedTuple):
    """An unpaid row the end a save states removes, which taking that end away does not bring back.

    Attributes:
        day: The day it is due.
        amount: What it comes to.
    """

    day: date
    amount: Decimal


class OffSchedule(NamedTuple):
    """The unpaid rows a save takes off the schedule, as its owner is told of them.

    Attributes:
        staying: Those that stay due, in date order, one an earlier save left off among them.
        gone_for_good: Those the save's end removes for good, in date order.
    """

    staying: tuple[StayingRow, ...] = ()
    gone_for_good: tuple[GoneRow, ...] = ()


class _OnceSaved(NamedTuple):
    """A row's place once a save is made, if it has one then, and its date."""

    place_in_line: int | None
    occurs_on: date


def unpaid_rows(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> list[Transaction | Transfer]:
    """Return *template*'s unpaid rows that have a date, in date order.

    **An archived definition's are the ones its archive hid too**, by the flag that deletes
    one: unarchiving brings them back.

    Args:
        template: The definition, owner-checked by the caller.
        ctx: The caller's read pass, whose scenario's rows are read.

    Returns:
        The rows; none for an owner with no baseline scenario.
    """
    if ctx.scenario is None:
        return []
    rows = row_selector_for(template, ctx.scenario_id)
    return [
        row for row in db.session.query(rows.model).filter(
            rows.template_fk_col == template.id,
            rows.model.scenario_id == ctx.scenario_id,
            rows.model.occurs_on.isnot(None),
        ).order_by(rows.model.occurs_on, rows.model.id)
        if not row.status.is_immutable
        and not (row.is_deleted and template.is_active)
    ]


def by_hand_off_schedule(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> frozenset[int]:
    """Return which unpaid rows changed by hand *template*'s schedule already has nothing for.

    An earlier save asked about each of them, or named it in a notice, so the next save asks
    about none of them again.

    **With no schedule there is none to be off** (task#6441), so a schedule added asks about
    every row changed by hand it has nothing for.  One kept before the schedule was stopped is
    asked about once more: "Keep" is beside what a schedule has due, and that one is gone.

    Args:
        template: The definition, owner-checked by the caller, before any write.
        ctx: The caller's read pass.

    Returns:
        Their ids.  Of one whose stored repeat the application cannot read, those with no
        place: its dates cannot be worked out until its owner chooses another.
    """
    rule = template.recurrence_rule
    if rule is None:
        return frozenset()
    by_hand = [row for row in unpaid_rows(template, ctx) if row.is_override]
    if not by_hand:
        return frozenset()
    resolved = (
        None if stored_cadence(rule) is None else resolved_definition(template, ctx)
    )
    if resolved is None:
        return frozenset(row.id for row in by_hand if row.place_in_line is None)
    # Each is asked whether the stored end reaches it, as the save that typed that end
    # asked: one kept past it then is one that save has an answer for.
    return frozenset(
        row.id for row in by_hand
        if not schedule_names(resolved, ctx.calendar(), row, changes_the_end=True)
    )


def _kept_unasked(
    line: DefinitionLine, rows: Collection[Transaction | Transfer],
) -> set[int]:
    """Return the ids of those of *rows* a save keeps without asking, nobody having changed them.

    Args:
        line: The definition's line as it stands, before the save.
        rows: Its unpaid rows.

    Returns:
        One holding its owner's records, and one left over from an ended paycheck
        (**ruling#4960**).
    """
    schedule = GenerationSchedule.for_pass(line.ctx)
    return owner_records_among(line.template, rows) | {
        row.id for row in rows if schedule.is_left_over(row, line.today)
    }


def places_never_removed(line: DefinitionLine, places: Collection[int]) -> frozenset[int]:
    """Return which of *places* hold an unpaid row no save removes for having no paycheck.

    Args:
        line: The definition's line as it stands, before the save.
        places: Places a live, unpaid row holds.

    Returns:
        Those whose row its owner changed by hand, or is :func:`_kept_unasked`.
    """
    return places_kept_unasked(line, places) | frozenset(
        place for place, row in _rows_at(line, places).items() if row.is_override
    )


def places_kept_unasked(line: DefinitionLine, places: Collection[int]) -> frozenset[int]:
    """Return which of *places* hold an unpaid row every save keeps, asking nothing.

    So a new repeat's first date never takes the place of one (task#6414): $300.00 due Jan 20,
    its paycheck over, is still due whatever is typed on Feb 7.

    Args:
        line: The definition's line as it stands, before the save.
        places: Places a live, unpaid row holds.

    Returns:
        Those whose row is :func:`_kept_unasked`.
    """
    rows = _rows_at(line, places)
    kept = _kept_unasked(line, rows.values())
    return frozenset(place for place, row in rows.items() if row.id in kept)


def _rows_at(
    line: DefinitionLine, places: Collection[int],
) -> dict[int, Transaction | Transfer]:
    """Return the rows that hold *places* in *line*, by place; no query where none is asked."""
    if not places:
        return {}
    return {
        place: row for place, row in rows_by_place(line.template, line.ctx).items()
        if place in places
    }


def taken_off_schedule(
    line: DefinitionLine, saved: ResolvedRecurrence, begins: BeginningLine | None, *,
    changes_the_end: bool,
) -> OffSchedule:
    """Return the unpaid rows *saved* does not name: those that stay due, and those gone for good.

    Args:
        line: The definition's line as it stands, before the save.
        saved: What its schedule means once saved, its end the one that stops it.
        begins: The line the save begins, where it changes how often the definition
            repeats, which says the place each row has then; ``None`` where it does not.
        changes_the_end: Whether the save changes when the definition ends
            (:func:`~app.services._line_dates.stays_from_before`).

    Returns:
        The :class:`OffSchedule`.  A row the pass removes and the schedule still dates is in
        neither half.  **An end is asked of the date each answers, and each is named by the
        day it is due** (:func:`~app.services._line_dates.day_due`), as the save's question
        names it: March's card bill its owner dated Apr 10 is still March's.
    """
    template, ctx = line.template, line.ctx

    def as_saved(row: Transaction | Transfer) -> _OnceSaved:
        """Return *row* as the schedule is asked about it once the save is made."""
        return _OnceSaved(
            row.place_in_line if begins is None else begins.place_of(row), row.occurs_on,
        )

    off = [
        row for row in unpaid_rows(template, ctx)
        if not schedule_names(
            saved, ctx.calendar(), as_saved(row), changes_the_end=changes_the_end,
        )
    ]
    if not off:
        return OffSchedule()
    kept, schedule = _kept_unasked(line, off), GenerationSchedule.for_pass(ctx)
    not_asked = by_hand_off_schedule(template, ctx) | kept
    stays = {row.id for row in off if row.is_override or row.id in kept}
    return OffSchedule(
        staying=tuple(sorted((
            StayingRow(
                day_due(row), row.pay_period_id,
                is_asked_about=template.is_active and row.id not in not_asked,
                place_in_line=row.place_in_line, row_id=row.id,
                is_left_over=schedule.is_left_over(row, line.today),
            )
            for row in off if row.id in stays
        ), key=attrgetter("day"))),
        gone_for_good=_priced([
            row for row in off
            if row.id not in stays and _is_from_before(as_saved(row), saved)
        ], ctx),
    )


def _is_from_before(row: _OnceSaved, saved: ResolvedRecurrence) -> bool:
    """Whether *row* is from before *saved*'s current dates, so its row alone dates it.

    Args:
        row: The row, as it is once saved, one *saved* does not name: the end its owner
            changed stops it (:func:`~app.services._line_dates.stays_from_before`).
        saved: The schedule.

    Returns:
        ``True`` for one with a place there.
    """
    return row.place_in_line is not None and row.place_in_line < saved.starts_at_place


def _priced(
    rows: list[Transaction | Transfer], ctx: BalanceContext,
) -> tuple[GoneRow, ...]:
    """Return each of *rows* with what it comes to, in the order given."""
    if not rows:
        return ()
    items = [item_of(row) for row in rows]
    amounts = amounts_by_key(items, ctx.amounts())
    return tuple(
        GoneRow(day_due(row), amounts[cell_key(item)])
        for row, item in zip(rows, items, strict=True)
    )


__all__ = [
    "GoneRow",
    "OffSchedule",
    "StayingRow",
    "by_hand_off_schedule",
    "places_never_removed",
    "taken_off_schedule",
    "unpaid_rows",
]
