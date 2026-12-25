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
from app.utils.balance_predicates import is_projected_clause

from ._context import _CarryForwardContext, _discrete_dates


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
    batch.  ``synchronize_session="fetch"`` issues a SELECT
    before the UPDATE to identify affected rows and expires
    those instances in the session so any later access reads
    fresh values from the database -- preserving the
    ``no_autoflush`` invariant that the in-memory state never
    diverges from the database while the loop runs.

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

    # One UPDATE per day: a batch's rows off a card take the target's
    # start, and its rows on a card may take today (ruling#2976).
    for due, row_ids in moved.re_placed.items():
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
                    Transaction.stated_due_date: due,
                    Transaction.occurs_on: due,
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
    return count


@dataclass(frozen=True)
class _DiscretePartition:
    """The discrete branch's three passes, and the days the re-placed take.

    Attributes:
        recurring: Rows of a RECURRING definition -- moved with ``is_override``
            flipped -- by the date a move gives them on a card
            (**ruling#2991**), and under ``None`` where their date stays.
        re_placed: PLACED rows whose due date the move changes, by the day they
            take -- moved with ``due_date`` and ``occurs_on`` re-placed on it.
        unruled_ids: Every other row -- moved, and nothing else written.
    """

    recurring: "dict[date | None, list[int]]"
    re_placed: "dict[date, list[int]]"
    unruled_ids: "list[int]"


def _partition_discrete(ctx: _CarryForwardContext) -> _DiscretePartition:
    """Sort the discrete rows into the three UPDATEs the move writes.

    **A PLACED row -- a rule-less definition's -- is RE-PLACED by the
    move** (rulings **R-BAL33**, **ruling#2976**; plan step
    balance:X-bi-7b): :func:`._context._discrete_dates` is what it is
    left with, and here the rows whose date moved are collected by the
    day and written in one UPDATE each, ``occurs_on`` beside
    ``due_date`` because a placed row answers its own due date
    (R-BAL25).  Found by 7b-1's adversarial review: a one-off is dated
    at birth since that leaf, and this arm moved the period alone, so a
    one-off rolled to the next paycheck read OVERDUE on the dashboard
    pulse and late in ``payment_timeliness`` where the undated row it
    replaced sat on the "anytime this period" shelf.  Off a card the
    balance is identical under either date (a one-off's series is flat,
    R-BAL21).

    A NON-ENVELOPE placed row reaches this branch since ruling
    **R-BAL44** (an envelope of a definition takes the rollover), and
    its definition holds ONE row in almost every case -- the grid's
    one-off, ``mint_uncategorized``'s row -- but not every: an owner
    who sets a bank-born envelope to "Unpaid until paid"
    (the definition's setting, R-BAL36) leaves its rows plain, one per
    paycheck (finding **BAL-496**'s last case), so a re-placing can be
    REFUSED.  A row always carries a due date (``Transaction.due_date``
    is NOT NULL), so the rule above always has one to read; the 6
    pre-R17 rows the ``occurs_on``
    backfill left NULL (production 2026-09-13) are undated in THAT
    column alone, all immutable, so none reaches this branch, and
    ``recurrence:R19-b`` (``occurs_on`` NOT NULL) deletes the shape.

    Args:
        ctx: The batch's context (:func:`_build_carry_forward_context`).

    Returns:
        The three passes.

    Raises:
        ValidationError: A placed row the batch cannot carry
            (:func:`._context._discrete_dates`).
    """
    carried = _discrete_dates(ctx)
    recurring: "dict[date | None, list[int]]" = {}
    re_placed: "dict[date, list[int]]" = {}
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
        if move.due != t.due_date:
            re_placed.setdefault(move.due, []).append(t.id)
    re_dated = {row_id for ids in re_placed.values() for row_id in ids}
    return _DiscretePartition(
        recurring=recurring,
        re_placed=re_placed,
        unruled_ids=[
            t.id for t in ctx.discrete_txns
            if not t.recurs and t.id not in re_dated
        ],
    )
