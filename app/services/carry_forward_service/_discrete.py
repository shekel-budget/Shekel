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
from app.utils.balance_predicates import is_projected_clause

from ._carried_dates import _discrete_dates
from ._context import _CarryForwardContext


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

    THREE passes, because the rows differ in what the move writes.  A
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

    # One UPDATE per pair of dates: a batch's rows on a card may keep the day
    # they were bought or take today (ruling#2976).
    for dates, row_ids in moved.re_placed.items():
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
                    Transaction.stated_due_date: dates.stated,
                    Transaction.occurs_on: dates.stated,
                    Transaction.on_card_from: dates.on_card_from,
                    Transaction.version_id: Transaction.version_id + 1,
                },
                synchronize_session="fetch",
            )
        )

    if moved.unruled_ids:
        count += (
            db.session.query(Transaction)
            .filter(
                Transaction.id.in_(moved.unruled_ids),
                is_projected_clause(Transaction),
                Transaction.is_deleted.is_(False),
            )
            .update(
                {
                    Transaction.pay_period_id: target_period_id,
                    Transaction.version_id: Transaction.version_id + 1,
                },
                synchronize_session="fetch",
            )
        )
    for row in ctx.discrete_txns:
        db.session.expire(row)
    return count


@dataclass(frozen=True)
class _DiscretePartition:
    """The discrete branch's three passes, and the dates the re-placed take.

    Attributes:
        recurring: Rows of a RECURRING definition -- moved with ``is_override``
            flipped -- by the date a move gives them on a card
            (**ruling#2991**), and under ``None`` where their date stays.
        re_placed: PLACED rows whose dates the move writes, by what it writes
            (``one_off.state_dates`` is the same act on one row).
        unruled_ids: Every other row -- moved, and nothing else written.  One nobody
            gave a day is due on its new paycheck's first day by that alone.
    """

    recurring: "dict[date | None, list[int]]"
    re_placed: "dict[PlacedDates, list[int]]"
    unruled_ids: "list[int]"


def _partition_discrete(ctx: _CarryForwardContext) -> _DiscretePartition:
    """Sort the discrete rows into the three UPDATEs the move writes.

    **A PLACED row -- a rule-less definition's -- keeps the day somebody gave it,
    and one nobody gave a day follows its paycheck** (step#6536):
    :func:`._carried_dates._discrete_dates` is what it is left with.  Off a card that
    writes the paycheck alone.  **On a card it may write the dates too**
    (**ruling#2976**), and here the rows whose dates change are collected by what
    they take and written in one UPDATE each.  A passed bill nobody dated is one: its
    day is when it was bought, and moved with the paycheck alone it would be due on
    the new one's first day and count twice.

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
        The three passes.

    Raises:
        ValidationError: A placed row the batch cannot carry
            (:func:`._carried_dates._discrete_dates`).
    """
    carried = _discrete_dates(ctx)
    recurring: "dict[date | None, list[int]]" = {}
    re_placed: "dict[PlacedDates, list[int]]" = {}
    for t in ctx.discrete_txns:
        move = carried.get(t.id)
        if t.recurs:
            due = None if move is None or move.due == t.due_date else move.due
            recurring.setdefault(due, []).append(t.id)
            continue
        if move is None:
            continue
        if move.refusal is not None:
            raise ValidationError(
                f"Carry forward refused for source transaction "
                f"{t.id} ('{t.name}'): {move.refusal}"
            )
        if move.dates != PlacedDates(t.stated_due_date, t.on_card_from):
            re_placed.setdefault(move.dates, []).append(t.id)
    re_dated = {row_id for ids in re_placed.values() for row_id in ids}
    return _DiscretePartition(
        recurring=recurring,
        re_placed=re_placed,
        unruled_ids=[
            t.id for t in ctx.discrete_txns
            if not t.recurs and t.id not in re_dated
        ],
    )
