"""Carry Forward's DISCRETE branch: the rows that move whole.

A bill, and anything else that takes no purchases in its paycheck, moves to the
target paycheck as it is.  :func:`_partition_discrete` sorts the rows by what the
move writes on each, and :func:`_move_discrete_rows` writes them in bulk, inside
the batch :func:`._execute._carry_forward` runs.  It was the first half of that
module until step#6530, which cut it out whole.
"""

from dataclasses import dataclass
from datetime import date

from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services.one_off import PlacedDates
from app.services.one_time_answer import columns_of
from app.utils.balance_predicates import is_projected_clause

from ._carried_dates import _discrete_dates
from ._context import _CarryForwardContext, _terms_once_carried


def _move_discrete_rows(ctx: _CarryForwardContext) -> int:
    """Move the batch's discrete rows to the target paycheck, in bulk.

    **A conditional bulk UPDATE** rather than per-row ORM mutation.
    The Projected predicate in the WHERE clause closes the F-049
    race: between the SELECT in ``_build_carry_forward_context``
    and the flush, a concurrent ``mark_done`` (or ``mark_credit``
    / ``cancel``) request can transition a row out of Projected,
    and a per-row ``setattr(...)`` followed by a flush would
    carry a settled row into the target period -- erasing the
    user's prior status decision.  The bulk UPDATE atomically
    re-checks the status as a SQL precondition, so race-loser
    rows are silently left in place (still Paid, still in the
    source period, untouched by this batch) and the count
    reflects only the rows that actually moved.  Audit reference:
    F-049 / commit C-22 of the 2026-04-15 security remediation
    plan.  Routed through the centralized ``is_projected_clause``
    (D6-09 / MED-02) so this re-check shares one definition with
    the source-period SELECT above.

    TWO passes, because the rows differ in what the move writes.  A
    row of a RECURRING definition must flip ``is_override = TRUE`` as
    part of the same SQL UPDATE: the flag is what keeps the maintain
    and generate passes off a row the owner placed elsewhere, and
    flipping it with the period leaves no transient state for the
    undated generation index (which excludes override rows) to collide
    on with the rule's own row in the target.  A row NO RULE generated
    -- ad-hoc, or a rule-less definition's -- takes no flag: no pass
    will ever write over it, and a flag there would hide it from
    ``recurrence_engine.propagate_to_unruled_definition`` (the twin's
    defect **BAL-493** on this table) and from a rule added later
    (R-BAL25).  **The split is ``recurs`` since plan step
    balance:X-bi-7a**, not the link (ruling R-BAL20).

    The ``Transaction.version_id: + 1`` assignment honors the
    optimistic-lock contract from C-17 / F-009: every UPDATE
    bumps the counter so any concurrent ORM-level flush against
    the same row fails its ``WHERE version_id = ?`` and surfaces
    as ``StaleDataError`` rather than silently overwriting our
    batch.  ``synchronize_session="fetch"`` sets the columns an
    UPDATE wrote on the rows the session holds, and nothing worked
    out from them: a moved row would go on giving its old
    paycheck's first day (``row.payday``), and be due then where
    nobody gave it a day.  So the batch's rows are expired once
    they have moved, and what is read of one afterwards is read
    from the database.

    Args:
        ctx: The batch's context (:func:`._context._build_carry_forward_context`).

    Returns:
        The number of rows that moved.

    Raises:
        ValidationError: A placed row the batch cannot carry
            (:func:`_partition_discrete`).
    """
    if not ctx.discrete_txns:
        return 0
    target_period_id = ctx.target_period.period_id
    count = 0
    moved = _partition_discrete(ctx)

    # One UPDATE per day: a repeating row on a card may take a new date,
    # and never a new occurrence (ruling#2991); the key ``None``
    # holds every row whose date stays.
    for due, row_ids in moved.recurring.items():
        count += (
            db.session.query(Transaction)
            .filter(
                Transaction.id.in_(row_ids),
                is_projected_clause(Transaction),
                Transaction.is_deleted.is_(False),
            )
            .update(
                {
                    Transaction.pay_period_id: target_period_id,
                    Transaction.is_override: True,
                    Transaction.version_id: Transaction.version_id + 1,
                    **({} if due is None else {Transaction.stated_due_date: due}),
                },
                synchronize_session="fetch",
            )
        )

    # One UPDATE for each set of values the move writes on a one-time row
    # (:func:`_what_a_placed_row_takes`), most often the paycheck alone.
    for values, row_ids in moved.placed.items():
        count += (
            db.session.query(Transaction)
            .filter(
                Transaction.id.in_(row_ids),
                is_projected_clause(Transaction),
                Transaction.is_deleted.is_(False),
            )
            .update(
                {
                    Transaction.pay_period_id: target_period_id,
                    Transaction.version_id: Transaction.version_id + 1,
                    **{getattr(Transaction, column): value for column, value in values},
                },
                synchronize_session="fetch",
            )
        )
    for row in ctx.discrete_txns:
        db.session.expire(row)
    return count


@dataclass(frozen=True)
class _DiscretePartition:
    """The discrete branch's two passes, by what the move writes besides the paycheck.

    Attributes:
        recurring: Rows of a RECURRING definition -- moved with ``is_override``
            flipped -- by the date a move gives them on a card
            (**ruling#2991**), and under ``None`` where their date stays.
        placed: One-time rows, a rule-less definition's, by the other columns the move
            writes on them and their values (:func:`_what_a_placed_row_takes`).
    """

    recurring: "dict[date | None, list[int]]"
    placed: "dict[_ColumnValues, list[int]]"


#: A one-time row's columns and what the move writes in each, in one fixed order, so the
#: rows that take the same values are written together.
_ColumnValues = tuple[tuple[str, int | date | None], ...]


def _what_a_placed_row_takes(
    row: Transaction, dates: PlacedDates, ctx: _CarryForwardContext,
) -> _ColumnValues:
    """Return what the move writes on one-time *row* besides its paycheck.

    **Its dates where they change** (step#6536, **ruling#2976**): off a card a row keeps
    the day somebody gave it, and one given none follows its paycheck, so nothing is
    written.  On a card a passed bill nobody dated keeps the day it was bought: moved with
    the paycheck alone it would be due on the new one's first day and count twice.  A day
    the row already states is not written again, since it re-keys nothing
    (``one_off.state_dates``, the same act on one row).

    **What it says of Unplanned money** (step#6129): an expense that takes from its
    paycheck's goes on taking from that one once it has ended
    (:func:`._context._terms_once_carried`).

    Args:
        row: The row, before the move.
        dates: What :func:`._carried_dates._discrete_dates` leaves it with.
        ctx: The batch's context.

    Returns:
        The columns and their values.
    """
    written = columns_of(_terms_once_carried(row, ctx))
    if dates != PlacedDates(row.stated_due_date, row.on_card_from):
        written |= {
            "stated_due_date": dates.stated,
            "occurs_on": dates.stated,
            "on_card_from": dates.on_card_from,
        }
    return tuple(written.items())


def _partition_discrete(ctx: _CarryForwardContext) -> _DiscretePartition:
    """Sort the discrete rows into the UPDATEs the move writes.

    A NON-ENVELOPE placed row reaches this branch since ruling
    **R-BAL44** (an envelope of a definition takes the rollover), and
    its definition holds ONE row in almost every case -- the grid's
    one-off, ``mint_uncategorized``'s row -- but not every: an owner
    who sets a bank-born envelope to "Unpaid until paid"
    (the definition's setting, R-BAL36) leaves its rows plain, one per
    paycheck (finding **BAL-496**'s last case), so a move can be REFUSED.

    Args:
        ctx: The batch's context (:func:`_build_carry_forward_context`).

    Returns:
        The two passes.

    Raises:
        ValidationError: A placed row the batch cannot carry
            (:func:`._carried_dates._discrete_dates`).
    """
    carried = _discrete_dates(ctx)
    recurring: "dict[date | None, list[int]]" = {}
    placed: "dict[_ColumnValues, list[int]]" = {}
    for t in ctx.discrete_txns:
        move = carried.get(t.id)
        if t.recurs:
            due = None if move is None or move.due == t.due_date else move.due
            recurring.setdefault(due, []).append(t.id)
            continue
        if move.refusal is not None:
            raise ValidationError(
                f"Carry forward refused for source transaction "
                f"{t.id} ('{t.name}'): {move.refusal}"
            )
        placed.setdefault(_what_a_placed_row_takes(t, move.dates, ctx), []).append(t.id)
    return _DiscretePartition(recurring=recurring, placed=placed)
