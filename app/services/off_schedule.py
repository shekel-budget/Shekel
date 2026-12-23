"""
Shekel Budget App -- The unpaid ones a save leaves due though the schedule has none that day

A change of how often a definition repeats, or an end set sooner, takes some of its unpaid
rows off its schedule (step#5216, its task#6204).  The maintain pass removes one nobody
touched.  It keeps one its owner changed by hand, one holding their records (a note, a
purchase, money carried in) and one left over from an ended paycheck (**ruling#4960**), and
each then stays due beside the new schedule's dates.

Two readers ask about them before a save is made:

* **the edit doors**, for the ones changed by hand the schedule still names
  (:func:`by_hand_on_schedule`).  The save asks about those of them it takes off, so one
  kept off the schedule by an earlier save is not asked about again;
* **the edit page's list** (:mod:`app.services.coming_dates`), for every one that stays
  (:func:`staying_off_schedule`), so it is seen due before the save.

Whether a schedule names a row is
:func:`~app.services._line_dates.schedule_names`, which the pass asks too.

Services-boundary discipline (``CLAUDE.md`` Architecture): a definition and the caller's
read pass in, plain values out; no Flask symbol, no write.
"""

from datetime import date
from typing import NamedTuple

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import recurrence_engine, transfer_recurrence
from app.services._line_dates import schedule_names
from app.services._template_rows import row_selector_for
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from app.services.line_places import DefinitionLine
from app.services.recurrence import ResolvedRecurrence, stored_cadence
from app.services.recurring_definition import resolved_definition


class StayingRow(NamedTuple):
    """An unpaid row a save leaves due on a day its schedule has none.

    Attributes:
        day: The day it is due.
        pay_period_id: The paycheck it sits in.
        is_asked_about: Whether the save asks if it is to be kept: its owner changed it by
            hand, it is on the schedule until this save, and nothing else keeps it.
    """

    day: date
    pay_period_id: int
    is_asked_about: bool


class _OnceSaved(NamedTuple):
    """What a row answers by once a save is made: its place, if it keeps one, and its date."""

    place_in_line: int | None
    occurs_on: date


def _unpaid_rows(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> list[Transaction | Transfer]:
    """Return *template*'s live unpaid rows that have a date, in date order.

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
            rows.model.is_deleted.is_(False),
            rows.model.occurs_on.isnot(None),
        ).order_by(rows.model.occurs_on, rows.model.id)
        if not row.status.is_immutable
    ]


def by_hand_on_schedule(
    template: TransactionTemplate | TransferTemplate, ctx: BalanceContext,
) -> frozenset[int]:
    """Return which unpaid rows changed by hand *template*'s schedule names as it stands.

    Args:
        template: The definition, owner-checked by the caller, before any write.
        ctx: The caller's read pass.

    Returns:
        Their ids.  None for a definition that does not repeat, and for one whose stored
        repeat the application cannot read: its dates cannot be worked out until its owner
        chooses another.
    """
    rule = template.recurrence_rule
    if rule is None or stored_cadence(rule) is None:
        return frozenset()
    by_hand = [row for row in _unpaid_rows(template, ctx) if row.is_override]
    if not by_hand:
        return frozenset()
    resolved = resolved_definition(template, ctx)
    if resolved is None:
        return frozenset()
    return frozenset(
        row.id for row in by_hand if schedule_names(resolved, ctx.calendar(), row)
    )


def staying_off_schedule(
    line: DefinitionLine, saved: ResolvedRecurrence, *, starts_a_new_rhythm: bool,
) -> tuple[StayingRow, ...]:
    """Return the unpaid rows that stay due on a day *saved* does not name.

    Args:
        line: The definition's line as it stands, before the save.
        saved: What its schedule means once saved, its end the one that stops it.
        starts_a_new_rhythm: Whether the save changes how often it repeats, so the rows
            from *saved*'s first place on leave the line and answer their dates
            (:func:`~app.services.new_rhythm.end_the_old_line`).

    Returns:
        The :class:`StayingRow` values in date order, one an earlier save left off the
        schedule among them.
    """
    template, ctx = line.template, line.ctx

    def as_saved(row: Transaction | Transfer) -> _OnceSaved:
        """Return what *row* answers by once the save is made."""
        leaves = (
            starts_a_new_rhythm and row.place_in_line is not None
            and row.place_in_line >= saved.starts_at_place
        )
        return _OnceSaved(None if leaves else row.place_in_line, row.occurs_on)

    off = [
        row for row in _unpaid_rows(template, ctx)
        if not schedule_names(saved, ctx.calendar(), as_saved(row))
    ]
    if not off:
        return ()
    engine = (
        transfer_recurrence if isinstance(template, TransferTemplate)
        else recurrence_engine
    )
    with_records = engine.rows_holding_owner_records(off)
    schedule = GenerationSchedule.for_pass(ctx)
    left_over = {row.id for row in off if schedule.is_left_over(row, line.today)}
    named_now = by_hand_on_schedule(template, ctx)
    return tuple(
        StayingRow(
            row.occurs_on, row.pay_period_id,
            is_asked_about=row.id in named_now - with_records - left_over,
        )
        for row in off
        if row.is_override or row.id in with_records | left_over
    )


__all__ = ["StayingRow", "by_hand_on_schedule", "staying_off_schedule"]
