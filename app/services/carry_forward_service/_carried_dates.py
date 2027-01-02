"""What date a carried row is left with, and what refuses to carry it.

The batch and its preview both ask here (:func:`_discrete_dates` for the rows that move
whole, :func:`_transfer_dates` for the transfers), so what the modal says a row will be due
on is what the Confirm writes.  Each reads the batch's context
(:class:`._context._CarryForwardContext`) and writes nothing.
"""

from dataclasses import dataclass
from datetime import date
from typing import Optional

from app.services import transfer_service
from app.services.one_off import (
    PlacedDates,
    RowToMove,
    another_row_answers,
    dates_after_move,
    holds_a_row_in,
)
from app.services.repeating_row_move import repeating_date_after_move

from ._context import _card_today, _CarryForwardContext


@dataclass(frozen=True)
class _CarriedDate:
    """The date a carried row is left with, and what refuses the batch.

    Attributes:
        due: The day it is due after the batch, given or not.
        refusal: The clause naming why the batch cannot carry it, for the modal
            and for the Confirm's refusal alike; ``None`` when it can.
        dates: What the batch writes on a PLACED row; ``None`` for a repeating one,
            whose date is *due*, and for a transfer, whose door writes its own.
    """

    due: date
    refusal: Optional[str] = None
    dates: Optional[PlacedDates] = None


def _discrete_dates(ctx: _CarryForwardContext) -> "dict[int, _CarriedDate]":
    """Return each placed row the batch moves whole: its date, and what refuses it.

    **The one decision the batch and its preview read**, as
    :func:`_classify_leftover_target` is for an envelope.  The dates are
    ``one_off.dates_after_move``'s: off a card the day somebody gave, or none, and on one
    **ruling#2976**, so one batch can hold rows due on the target's first day, rows
    keeping their dates and rows taking today.  No row here is an envelope where it is: the
    context sends those to the rollover.  Its item can be one from the target paycheck on
    (step#6530), and there no card counts it from its date.

    **Two refusals of a one-time item's row**, each a whole batch's.  The target already
    holds a row of the definition (``one_off.holds_a_row_in``, R-BAL24), found by 7b-3's
    adversarial review.  Or another row takes the day (``one_off.another_row_answers``),
    and an item is due once a day.  The line money left over waits on moves beside its
    repeating item's own row there, as it waited beside one here.
    A row keeping its date takes what it took, so only a row the batch re-dates
    is asked, and only a re-dated row's new day counts against the rows after it: on a
    card two dated ahead would follow it onto one day.

    Args:
        ctx: The batch's context (:func:`_build_carry_forward_context`).

    Returns:
        ``{row id: its carried date}``, for the rows of
        ``ctx.discrete_txns`` no schedule wrote and its schedules' on a card (**ruling#2991**:
        ``repeating_row_move``, refused by nothing, since it answers the occurrence
        it answered).  No other row's date is the move's to write: a
        schedule's off a card is its rule's.
    """
    taken: "set[tuple[int, date]]" = set()
    carried = {}
    for row in ctx.discrete_txns:
        if row.recurs:
            re_dated = repeating_date_after_move(row, None, ctx.target_period)
            if re_dated is not None:
                carried[row.id] = _CarriedDate(re_dated)
            continue
        dates = dates_after_move(RowToMove(
            typed=None,
            given=row.stated_due_date,
            shown=row.due_date,
            on_card_from=row.on_card_from,
            card_today=_card_today(row, ctx),
        ), ctx.target_period.start_date)
        due = dates.shown_in(ctx.target_period.start_date)
        if row.template.recurs:
            carried[row.id] = _CarriedDate(due, dates=dates)
            continue
        refusal = None
        if holds_a_row_in(
            row.template_id, row.scenario_id, ctx.target_period.period_id,
            except_row_id=row.id,
        ):
            refusal = (
                "the next paycheck already holds a row of that item, and an item "
                "holds one row per paycheck."
            )
        elif due != row.due_date:
            if (row.template_id, due) in taken or another_row_answers(
                row.template_id, row.scenario_id, due, except_row_id=row.id,
            ):
                refusal = _day_is_answered(due)
            taken.add((row.template_id, due))
        carried[row.id] = _CarriedDate(due, refusal, dates)
    return carried


def _transfer_dates(ctx: _CarryForwardContext) -> "dict[int, _CarriedDate]":
    """Return each placed transfer the batch moves: its date, and what refuses it.

    What ``transfer_service.update_transfer`` will do to each, for the preview to say
    before the press: the door decides the dates itself (ruling **R-BAL96**), so the
    batch's own loop asks nothing here.  It asks the same producers
    (``transfer_service.transfer_dates_after_move`` and ``meets_an_undated_sibling``).

    **Two of one definition may be left on one day** (ruling#5996), and one alone may be
    left with no day in a paycheck, so a second is refused: beside one there already, or
    beside one this batch moves there first, which the door's flush makes it meet.
    This says nothing of what else a transfer's move can meet at
    the Confirm, which :attr:`~._preview.CarryForwardPlan.blocked` names.

    Args:
        ctx: The batch's context (:func:`_build_carry_forward_context`).

    Returns:
        ``{transfer id: its carried date}``, for the placed transfers of
        ``ctx.transfers`` and its standing transfers into a card
        (**ruling#2991**), refused by nothing here.  A card's payoff row is in
        neither: the door cancels it where it is, at its own date
        (``_preview._build_payoff_plan``).
    """
    moved_with_no_day: "set[int]" = set()
    carried = {}
    for transfer in ctx.transfers:
        if transfer.recurs:
            re_dated = repeating_date_after_move(
                transfer, None, ctx.target_period,
            )
            if re_dated is not None:
                carried[transfer.id] = _CarriedDate(re_dated)
            continue
        if not transfer.is_placed:
            continue
        dates = transfer_service.transfer_dates_after_move(
            transfer, ctx.target_period, transfer.to_account, updates={},
        )
        refusal = None
        if transfer_service.answers_none_once_moved(transfer, dates, ctx.target_period):
            if (
                transfer.transfer_template_id in moved_with_no_day
                or transfer_service.meets_an_undated_sibling(
                    transfer, dates, ctx.target_period,
                )
            ):
                refusal = _ANOTHER_HAS_NO_DATE_THERE
            moved_with_no_day.add(transfer.transfer_template_id)
        carried[transfer.id] = _CarriedDate(
            dates.shown_in(ctx.target_period.start_date), refusal,
        )
    return carried


#: Why a transfer is not carried, and what clears it.  Its date into a card always
#: follows (ruling#2976), so no date typed ahead of the batch would stand.  A date typed
#: beside its own move does.
_ANOTHER_HAS_NO_DATE_THERE = (
    "that paycheck already holds another transfer of that item with no due date.  "
    "Move one of the two by its own edit, typing a date beside the move, then try "
    "again."
)


def _day_is_answered(day: date) -> str:
    """Return the clause refusing a row's move onto *day*, which another row answers.

    Args:
        day: The day the move would date the row.

    Returns:
        The clause, naming the day and what clears it: a date that has passed stays
        through the batch, and leaves the day free if it was the other row's.
    """
    return (
        f"another row of that item is already due on {day.isoformat()}, the day "
        "the move would date it.  Date one of the two on a day that has passed, "
        "then try again."
    )
