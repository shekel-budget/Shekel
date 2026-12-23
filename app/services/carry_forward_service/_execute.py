"""Mutating carry-forward execution.

``carry_forward_unpaid`` applies the three-way partition's semantics --
settle-and-roll for a definition's envelope rows (recurring or rule-less,
ruling **R-BAL44**), move-whole for discrete rows, and
``transfer_service.update_transfer`` for transfers -- as one atomic batch.
The caller owns the surrounding commit; a ``ValidationError`` from the
envelope branch must roll the whole batch back.
"""

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.transaction import Transaction
from app.services import transfer_service
from app.services.amount_ownership import state_own_amount
from app.services.cash_ledger import amounts_by_key
from app.services.match_press import NOTHING_SHOWN, Press, Shown
from app.services.one_off import (
    RowToMove,
    due_date_after_move,
    due_date_for,
    place_row_of,
    state_due_date,
)
from app.services.recurrence import compute_due_date
from app.services.template_amount_service import current_series
from app.utils.balance_predicates import is_projected_clause
from app.utils.log_events import BUSINESS, EVT_CARRY_FORWARD, log_event

from ._context import (
    _build_carry_forward_context,
    _CarryForwardContext,
    _classify_leftover_target,
    _discrete_dates,
    _empty_rows,
    _states_and_records_nothing,
    _TargetKind,
)

logger = logging.getLogger(__name__)


def carry_forward_unpaid(source_period_id, target_period_id, scenario_id,
                         *, balance_ctx, shown: Shown = NOTHING_SHOWN):
    """Carry forward all projected items from source to target period.

    Steps:
      1. Verify both periods are in the owner's pay calendar.
      2. Find every non-deleted, projected transaction and transfer in the
         source period that belongs to the specified scenario.
      3. Partition into transfer / envelope / discrete buckets.
      4. Apply each bucket's semantic (settle-and-roll for envelope,
         move-whole for discrete, ``transfer_service`` for transfers, which
         cancels a card's payoff row where it is and moves any other).
      5. Return the count of carried items (an envelope's settle, or an
         empty one's move, counts as 1; discrete move counts as 1; each
         transfer counts as 1).

    The caller (typically the carry-forward route) is responsible for
    committing the surrounding transaction.  This service does not
    commit.  It does flush at the end so the route can immediately
    issue follow-up queries.

    Args:
        source_period_id: The pay_period.id to carry forward FROM.
        target_period_id: The pay_period.id to carry forward TO.
            Typically the user's current period.
        scenario_id: The scenario to carry forward within.  Prevents
            cross-scenario data corruption when multiple scenarios
            exist for the same user.
        balance_ctx: The request's
            :class:`~app.services.balance_at.BalanceContext`, opened once by
            the route and threaded down (pay-calendar plan step C2-f3c; plan
            step R7d-c-1 moved it from the calendar to the pass that derives
            one).  It names the owner, so no ``user_id`` rides beside it, and
            a period id that is not in its calendar is not this owner's --
            which is how both periods are ownership-checked.
        shown: The bank lines the confirmation NAMED before the press, as
            its Confirm posts them back
            (:attr:`~._preview.CarryForwardPreview.named_line_ids`, plan step
            ``credit_card:CC-5-4a-5``, leaf 5c-2c-2; rulings **R-CC76**,
            **R-CC127**, **R-CC135**).  The batch is ONE save, so its one
            press compares everything it frees with this, whole, and refuses
            with ``PageOutOfDate`` where they differ -- a match made or
            undone in another tab since the modal was drawn.  The default is
            a page that named nothing (*"A button with no warning sends
            nothing"*), so a caller that says nothing withdraws no match.

    Returns:
        int -- the number of carried items (1 per source row processed).

    Raises:
        NotFoundError: If either period is not in *balance_ctx*'s calendar --
            it does not exist, or it is not this owner's.
        ValidationError: On six conditions, any of which fails the WHOLE
            batch -- the caller must rollback the session before issuing any
            follow-up writes.  (a) The envelope branch's ``AMBIGUOUS`` guard: a
            destination period with more than one mutable row for the same
            (template, scenario), a corrupt pre-existing state.  All other
            former block conditions (inactive template, finalised or
            soft-deleted destination) now create a fresh override row instead.
            (c) The envelope branch's ``CLOSED`` guard and (d) the discrete
            branch's twin of it (ruling **R-BAL44**, leaf 7b-3): a rule-less
            definition's row carried into a paycheck that already holds a
            row of it, or whose carry would be placed on a day a row of it
            answers.  Both envelope guards apply to a fully spent envelope too
            (**ruling#3976**).  (e) A placed row or transfer whose move
            would date it on a day another row of its definition answers
            (:func:`._context._discrete_dates`, and for a transfer
            ``update_transfer``'s own refusal).  (f) A card's payoff row
            carried to an EARLIER paycheck than its own
            (**ruling#4910**, ``update_transfer``'s refusal too).
            (b) Since plan step C9b, a carried TRANSFER that is a loan payment
            whose destination period would place its installment at or before
            the loan's origination (``transfer_service.update_transfer``
            enforces ruling R-C on the period move).  The refusal itself is
            correct -- the moved payment would be erased by the fold -- but it
            costs the rest of the batch, which is recorded as a finding rather
            than fixed here: making it skip-and-report is a behaviour change to
            carry-forward's batch semantics, not to the guard.
        PageOutOfDate: When what the batch frees differs from what *shown*
            named (the batch's one press).  A ``ValidationError`` too, so the
            caller's rollback above covers it.
    """
    # ONE press for the whole batch (plan step ``credit_card:CC-5-4a-5``,
    # ruling R-CC135, "One check per save"): every envelope's settle and
    # every transfer's move is one call of it, and the withdrawals it makes
    # are logged at its close, so a batch its press refuses logs none.
    # PROMISED (leaf 5c-2c-2): the modal names exactly what the batch frees,
    # with no kind of press to choose between, so a batch that reaches NO
    # match step is compared too -- an envelope another tab closed since the
    # modal was drawn refuses the page that named its line.  (A line another
    # tab merely unmatched is refused without it: the envelope's kept payment
    # still reaches the match step, which engages the press.)
    with Press(shown, promised=True) as press:
        count, carried = _carry_forward(
            source_period_id, target_period_id, scenario_id, balance_ctx,
            press,
        )
    # The batch's own event AFTER the press has closed, so a batch its close
    # refuses does not report a carry it never made (the leaf's review, M1).
    # It still precedes the route's commit, as every business event of a save
    # does (ledger row balance:BAL-599).
    if carried is not None:
        log_event(logger, logging.INFO, EVT_CARRY_FORWARD, BUSINESS,
                  "Carried forward unpaid items",
                  user_id=carried.user_id,
                  count=count, from_period_id=source_period_id,
                  to_period_id=target_period_id,
                  envelope_count=len(carried.envelope_txns),
                  discrete_count=len(carried.discrete_txns),
                  transfer_count=len(carried.transfers))
    return count


def _carry_forward(source_period_id, target_period_id, scenario_id,
                   balance_ctx, press):
    """Run :func:`carry_forward_unpaid` inside its press, which it threads.

    Returns:
        ``(count, ctx)`` -- the carried count and the batch's context, whose
        partition the caller's event reports; ``(0, None)`` when the source
        holds nothing to carry, which reports nothing.
    """
    ctx = _build_carry_forward_context(
        source_period_id, target_period_id, scenario_id, balance_ctx,
    )
    user_id = ctx.user_id

    if (not ctx.transfers
            and not ctx.envelope_txns
            and not ctx.discrete_txns):
        # Includes the same-period short-circuit and the
        # genuinely-nothing-to-carry case.  No flush needed.
        return 0, None

    count = 0

    # The discrete and envelope branches both run inside a no_autoflush
    # block so a partially-mutated row (is_override flipped, pay_period
    # not yet flipped, etc.) cannot trigger an autoflush mid-iteration
    # via a downstream lazy-load query.  An autoflush at the wrong
    # moment violates the partial unique generation index (plan step R17
    # split it in two: idx_transactions_template_scenario_occurrence for a
    # row that answers an occurrence, ..._undated for one that does not;
    # step#5216 keyed an occurrence with a place in its line by that place,
    # ..._place), even though the FINAL state is index-safe.  See the original 33cd21e fix and
    # docs/carry-forward-aftermath-implementation-plan.md Phase 4.
    with db.session.no_autoflush:
        # ── Discrete branch ────────────────────────────────────────
        # Conditional bulk UPDATE rather than per-row ORM mutation.
        # The Projected predicate in the WHERE clause closes the F-049
        # race: between the SELECT in ``_build_carry_forward_context``
        # and the flush, a concurrent ``mark_done`` (or ``mark_credit``
        # / ``cancel``) request can transition a row out of Projected,
        # and a per-row ``setattr(...)`` followed by a flush would
        # carry a settled row into the target period -- erasing the
        # user's prior status decision.  The bulk UPDATE atomically
        # re-checks the status as a SQL precondition, so race-loser
        # rows are silently left in place (still Paid, still in the
        # source period, untouched by this batch) and the count
        # reflects only the rows that actually moved.  Audit reference:
        # F-049 / commit C-22 of the 2026-04-15 security remediation
        # plan.  Routed through the centralized ``is_projected_clause``
        # (D6-09 / MED-02) so this re-check shares one definition with
        # the source-period SELECT above.
        #
        # THREE passes, because the rows differ in what the move writes.  A
        # row of a RECURRING definition must flip ``is_override = TRUE`` as
        # part of the same SQL UPDATE: the flag is what keeps the maintain
        # and generate passes off a row the owner placed elsewhere, and
        # flipping it with the period leaves no transient state for the
        # undated generation index (which excludes override rows) to collide
        # on with the rule's own row in the target.  A row NO RULE generated
        # -- ad-hoc, or a rule-less definition's -- takes no flag: no pass
        # will ever write over it, and a flag there would hide it from
        # ``recurrence_engine.propagate_to_unruled_definition`` (the twin's
        # defect **BAL-493** on this table) and from a rule added later
        # (R-BAL25).  **The split is ``recurs`` since plan step
        # balance:X-bi-7a**, not the link (ruling R-BAL20).
        #
        # The ``Transaction.version_id: + 1`` assignment honors the
        # optimistic-lock contract from C-17 / F-009: every UPDATE
        # bumps the counter so any concurrent ORM-level flush against
        # the same row fails its ``WHERE version_id = ?`` and surfaces
        # as ``StaleDataError`` rather than silently overwriting our
        # batch.  ``synchronize_session="fetch"`` issues a SELECT
        # before the UPDATE to identify affected rows and expires
        # those instances in the session so any later access reads
        # fresh values from the database -- preserving the
        # ``no_autoflush`` invariant that the in-memory state never
        # diverges from the database while the loop runs.
        if ctx.discrete_txns:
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
                            **({} if due is None else {Transaction.due_date: due}),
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
                            Transaction.due_date: due,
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

        # Envelope branch.  Each source settles at what it spent and is
        # linked to the target paycheck's row of its definition, whose amount
        # counts whatever the source did not spend; an empty row moves there
        # instead where no row would take the link.  The route catches its
        # refusals (AMBIGUOUS, CLOSED) and rolls back the session for batch
        # atomicity.
        count += _settle_and_link_envelopes(ctx, press)

    # Move transfers via the service, one call per TRANSFER: the context
    # walks ``budget.transfers`` since plan step ``balance:X-bi-6-4c-2``, where
    # this loop walked both SHADOWS of each and de-duplicated by
    # ``transfer_id``.  Each transfer counts as 1 carried-forward item.
    #
    # **The flag is a RECURRING definition's transfer's alone** (plan step
    # ``balance:X-ci-1``, ruling **R-BAL93**; this arm was finding
    # **BAL-493**'s third writer, flipping ``is_override`` on every transfer
    # it moved): it is what keeps the maintain and generate passes off a row
    # the owner placed elsewhere, exactly as the discrete branch's first
    # pass above flips it for a recurring definition's row.  A ONE-TIME
    # transfer -- a rule-less definition's -- is never overridden against a
    # cadence it does not have, and a flag there only hid it from
    # ``transfer_recurrence.propagate_to_unruled_template`` for good; its
    # move RE-PLACES its due date and carries ``occurs_on`` with it INSIDE
    # ``update_transfer`` (**R-BAL96**), so this door states the period and
    # nothing else, as the ``re_placed`` pass states the same rule in
    # SQL for a transaction.  An ad-hoc transfer takes no flag either: no
    # pass will ever write over it.
    #
    # **A card's payoff row takes neither the period nor the flag**: the door
    # cancels it where it is (**ruling#4909**), with each unpaid one
    # before the target, and the target's own asks for what the card owes.
    for transfer in ctx.transfers:
        # The service moves the transfer to the target period, and both of
        # its legs read the transfer's period (``transfer_legs``), so no
        # second row holds a period that could disagree with it.  It moved
        # the two twin rows with it until plan step ``balance:X-bi-6-4d-2``
        # deleted them.
        moved = {"pay_period_id": target_period_id}
        if transfer.recurs:
            moved["is_override"] = True
        # The batch's press, so the batch stays ONE save; a period move
        # reaches no settle and no match step today (``_update.
        # _apply_remaining_fields`` writes the period on the transfer alone).
        transfer_service.update_transfer(
            transfer.id, user_id, press=press, **moved,
        )
        count += 1

    db.session.flush()

    return count, ctx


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
    who unticks *Track individual purchases* on a bank-born envelope
    (the definition's flag, R-BAL36) leaves its rows plain, one per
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


def _settle_and_link_envelopes(ctx, press) -> int:
    """Settle every envelope of the batch and link each to the row it rolls into.

    The envelope branch of Option F (see
    ``docs/carry-forward-aftermath-design.md``), as plan step ``balance:X-ax``
    rebuilt it (**ruling#3973**).  For each source row:

      1. Find the one row of its definition in the target paycheck that takes
         what it did not spend (:func:`_resolve_or_create_target_row`):
         the open row there, the one the recurrence engine generates, or a
         fresh one at ``$0.00`` of its own.
      2. Close the source at what its purchases came to, the close naming that
         row (``transaction_service.settle_from_entries``), which the status
         seam writes as the source's link beside its settle day.

    **An EMPTY row is not closed where the target holds no row to take its
    link: it moves there** (**ruling#4902**, :func:`_move_empty_row`).
    A spent envelope is linked to a row so that a purchase removed later rolls
    forward (below), and where the paycheck holds none that row is created at
    `$0.00`.  Closing it on the next carry made another, so one spent yearly
    envelope left a `$0.00` row in every paycheck it passed.  The row that
    moved is the one its definition's other envelopes link to.

    **No figure is written here, and the target's own figure is never
    touched.**  What rolled is the source's unspent budget,
    ``max(amount - what it recorded, 0)``, and the amount model adds it to the
    target's own amount each time the target is priced
    (``cash_ledger.amounts_by_key``), so a purchase added, removed or re-costed
    on the source afterwards moves the target with nothing to keep in step.
    Until that step this branch priced both rows, stated ``target + leftover``
    as the target's OWN figure and flipped its ``is_override``; nothing
    recorded where the money came from, so the two halves of one budget stopped
    summing to it the first time the source changed (finding **N-249**).  The
    flag went with the figure: it was there to keep regeneration off the
    folded amount, and a target that still takes its definition's price has
    nothing to protect.

    **A FULLY SPENT envelope is linked too** (**ruling#3976**), so a
    purchase removed from it later rolls forward.  So it needs a row to point
    at: one is created where the target holds none, and the ``AMBIGUOUS`` and
    ``CLOSED`` refusals apply to it, where until that step it settled without
    looking at the target.

    **The target is decided ONCE per definition**, because every envelope of
    one definition carried out of one paycheck lands in one row of the next.
    Asked per source, the second ask met a paycheck the first had already
    changed: the flag the first carry set made two legitimate rows read as
    ambiguous and refused a batch the preview had allowed
    (**finding#4553**), and a fresh row not yet flushed was invisible to it, so a
    second was created beside it.

    Mutations land on the rows in place; the caller owns the session and its
    ``no_autoflush`` block.  Three flushes can happen inside it, each
    index-safe: ``recurrence_engine.generate_for_template``'s, when it creates
    a canonical; ``one_off.place_row_of``'s, when a rule-less definition's row
    is placed (ruling **R-BAL44**), written only after ``CLOSED`` has refused
    the states it could collide with; and, since plan step
    ``credit_card:CC-5-4a-3``, the close's own when it takes a kept payment an
    accepted match still names off the books
    (``movement_removal.remove_movements``, ruling **R-CC54**).  A source's
    settle day and its link are written together, ahead of that last one, and
    the mapped relationship puts a new target's INSERT before the link to it.

    Args:
        ctx: The batch's context (:func:`_build_carry_forward_context`).  Its
            ``envelope_txns`` are Projected, non-deleted, envelope-tracked rows
            of a DEFINITION, which are ``settle_from_entries``' preconditions.
        press: The batch's one :class:`~app.services.match_press.Press`
            (:func:`carry_forward_unpaid`).

    Returns:
        The number of envelopes carried, one that moved included.

    Raises:
        AmountUnresolvable: From pricing a row that may be empty, as the
            preview the batch was confirmed from raises it.
        ValidationError: On the ``AMBIGUOUS`` guard -- a paycheck holding more
            than one open row of the definition that no rule can choose between
            -- and on ``CLOSED`` (a rule-less definition whose target already
            answers the occurrence, ruling **R-BAL44**).  Each names the source
            row.
    """
    # Pylint: ``import-outside-toplevel`` -- transaction_service is reached
    # only from inside this function, so the local import keeps the module's
    # top-level dependency graph free of the service-to-service cycle.
    from app.services import transaction_service  # pylint: disable=import-outside-toplevel

    # Only a row that states nothing and records nothing is priced: what is
    # left to ask of it is whether money carried into it is still there.
    empty = _empty_rows(ctx.envelope_txns, amounts_by_key(
        [row for row in ctx.envelope_txns if _states_and_records_nothing(row)],
        ctx.basis,
    ))
    targets: "dict[int, Transaction]" = {}
    for source in ctx.envelope_txns:
        if source.template_id not in targets:
            targets[source.template_id] = _resolve_or_create_target_row(
                source, ctx, empty.get(source.template_id),
            )
        if targets[source.template_id] is source:
            continue  # It moved: the row is open, and nothing closed.
        # Its ``purchases`` record takes a kept payment off the books, and any
        # match left naming no row with it: the confirmation named those lines
        # first (``_preview._what_each_close_frees``, ruling **R-CC76**), and
        # the batch's press compares (:func:`carry_forward_unpaid`).
        transaction_service.settle_from_entries(
            source, press=press, rolled_into=targets[source.template_id],
        )
    return len(ctx.envelope_txns)


def _move_empty_row(row: Transaction, ctx) -> None:
    """Move *row*, an empty envelope row, to the target paycheck.

    **ruling#4902**.  It is written as the row this carry would otherwise
    create there is (:func:`_resolve_or_create_target_row`), keeping what it
    already is: its id, so every envelope linked into it still is, and its
    `$0.00`.

      * A RULE-LESS definition's row is re-placed, as every period move
        re-places one (ruling **R-BAL33**): the target's start, in both date
        columns, unless its owner stated a day.
      * A recurring definition's row that answers NO occurrence, which is the
        one a carry created, is dated as a created one is
        (:func:`_leftover_due_date`).
      * A recurring definition's row that ANSWERS one, its owner having typed
        `$0.00` on it, keeps its date and its occurrence, as the move-whole
        branch keeps them: the occurrence stays answered wherever the row
        sits, so no pass writes it again.

    The override flag, which that branch writes to keep the maintain pass off
    a moved row, is on this one already: every door that states an envelope
    row's own amount writes the flag beside it.

    Written through the ORM, so the row's version guards the race the discrete
    branch's SQL precondition does: another tab's Mark Paid in between makes
    the flush refuse the whole batch.

    Args:
        row: The empty row (``_context._empty_rows``), mutated in place.
        ctx: The batch's context.
    """
    if not row.recurs:
        # No card counts from an envelope's date, so the row takes ruling
        # R-BAL33's clause (``one_off.RowToMove.card_today``).
        due = due_date_after_move(
            RowToMove(
                stated=row.due_date, held=row.due_date,
                source_start=ctx.source_period.start_date,
            ),
            ctx.target_period,
        )
        if due != row.due_date:
            state_due_date(row, due)
    elif row.occurs_on is None:
        row.due_date = _leftover_due_date(
            row.template, ctx.target_period,
            _occurrences_in_target(row.template, ctx),
        )
    row.pay_period_id = ctx.target_period.period_id


def _occurrences_in_target(template, ctx) -> "tuple[date, ...]":
    """Return the occurrences *template*'s rule names in the target paycheck.

    Read off the pass's memoised walk, the one the classifier's prediction
    reads when it asks, so a row a carry creates or moves is dated from what
    the rule says about THIS paycheck (ruling R-R97) rather than from a guess
    about it.

    Args:
        template: The envelope's definition.
        ctx: The batch's context.

    Returns:
        The dates, ascending; empty where the rule names none.
    """
    # Pylint: ``import-outside-toplevel`` -- the one-way dependency
    # ``_resolve_or_create_target_row``'s deferred import documents.
    from app.services import recurrence_engine  # pylint: disable=import-outside-toplevel

    return recurrence_engine.occurrences_in_period(
        template, ctx.target_period.period_id, ctx.scenario_id,
        schedule=ctx.schedule,
    )


def _resolve_or_create_target_row(
    source_txn: Transaction, ctx, empty: "Transaction | None",
) -> Transaction:
    """Return the destination row *source_txn*'s unspent budget rolls into.

    Thin switch over ``_classify_leftover_target`` (the single source of
    truth shared with the preview):

      * ``TOP_UP`` -- a mutable row already exists; return it, unwritten.
      * ``GENERATE`` -- the destination is empty and the template is
        active there; ask the recurrence engine to create the canonical
        and return it.  A race that leaves nothing falls through to
        ``CREATE`` rather than failing the batch.
      * ``CREATE`` -- no usable row and the engine will not generate one
        (inactive template, or a destination whose only row is finalised
        or soft-deleted); create a fresh override row -- or, for a
        rule-less definition, place a row of it (ruling **R-BAL44**) -- at
        ``$0.00`` of its own, so its amount is exactly what rolls into it.
      * ``MOVE`` -- ``CREATE``'s state, where the batch carries an empty row
        of the definition: move it there and return it
        (:func:`_move_empty_row`).
      * ``CLOSED`` -- a rule-less definition whose row in the target has
        finalised; refused, since a second row there would answer the same
        occurrence.
      * ``AMBIGUOUS`` -- more than one mutable row for the same
        ``(template, period, scenario)`` that ``_leftover_recipient``
        cannot choose between: they answer the same occurrence, or one
        answers none.  Since plan step R17 a paycheck may legitimately hold
        several rows of one template (a cadence that names it more than
        once), and those are TOP_UP on the earliest occurrence rather than
        a refusal.  The route catches the ``ValidationError`` and rolls the
        whole batch back.

    Args:
        source_txn: The envelope source row being carried forward, the first
            of its definition's in the batch: what is decided here is true of
            them all.
        ctx: The batch's context.  Its ``scenario_id`` is the scenario the
            carry stays within, and its ``schedule`` is the owner's whole
            pay-period schedule with its write window narrowed to the target
            paycheck.
        empty: The definition's empty row in this batch
            (``_context._empty_rows``), or ``None``.

    Returns:
        The Transaction row to link the source to: *source_txn* itself where it
        is the empty row that moved, which links to nothing.  A created one may
        not be flushed yet, so it may hold no id.

    Raises:
        ValidationError: On the ``AMBIGUOUS`` corrupt-state guard, and on
            ``CLOSED``.
    """
    # Pylint: ``import-outside-toplevel`` -- the deferred form documents the
    # one-way dependency, as ``_context._classify_leftover_target``'s does:
    # carry-forward depends on recurrence-engine, never the reverse.
    from app.services import recurrence_engine  # pylint: disable=import-outside-toplevel

    target_period = ctx.target_period
    resolution = _classify_leftover_target(source_txn, ctx, empty)

    if resolution.kind is _TargetKind.AMBIGUOUS:
        raise ValidationError(
            f"Carry forward refused for source transaction "
            f"{source_txn.id} ('{source_txn.name}'): target period "
            f"{target_period.period_id} has more than one open row for "
            f"template {source_txn.template_id}.  Resolve the duplicate "
            f"rows manually before retrying."
        )
    if resolution.kind is _TargetKind.CLOSED:
        # A rule-less definition's one row in the target has closed, or a
        # row of it elsewhere -- the source itself, dated by its owner into
        # the target -- already answers the target's start; a placed row
        # would answer the same occurrence (ruling **R-BAL44**'s one
        # refusal; ``_TargetKind.CLOSED`` carries the argument, and its
        # ``row`` says which arm).
        if resolution.row is not None:
            raise ValidationError(
                f"Carry forward refused for source transaction "
                f"{source_txn.id} ('{source_txn.name}'): its envelope in the "
                f"next paycheck has already closed, so any unspent "
                f"{source_txn.name} budget has nowhere to roll.  Add an "
                f"unspent amount to a later paycheck's envelope yourself, or "
                f"mark this envelope paid if it is fully spent."
            )
        raise ValidationError(
            f"Carry forward refused for source transaction "
            f"{source_txn.id} ('{source_txn.name}'): a row of "
            f"{source_txn.name} is already due on "
            f"{due_date_for(None, target_period).isoformat()}, the day any "
            f"unspent budget would be placed on, so it has nowhere to roll.  "
            f"Move that row's due date, add an unspent amount to a later "
            f"paycheck's envelope yourself, or mark this envelope paid if it "
            f"is fully spent."
        )

    if resolution.kind is _TargetKind.MOVE:
        _move_empty_row(resolution.row, ctx)
    if resolution.kind in (_TargetKind.TOP_UP, _TargetKind.MOVE):
        return resolution.row

    if resolution.kind is _TargetKind.GENERATE:
        # The window is this ONE period; the schedule the rule is read
        # against is the owner's whole one (plan step R4b-1).  Handing the
        # single period over as both -- which this did until R4b-1 -- made a
        # ``Monthly First`` rule see one month holding one payday and answer
        # "fires here" for any period at all, so the row this branch created
        # was a duplicate the correct engine never names.
        created = recurrence_engine.generate_for_template(
            source_txn.template, ctx.schedule, ctx.scenario_id,
        )
        generated = next(
            (t for t in created
             if t.pay_period_id == target_period.period_id),
            None,
        )
        if generated is not None:
            return generated

    # CREATE (or a GENERATE race that produced nothing).  A RULE-LESS
    # definition's row is PLACED, through the one producer of such a row
    # (ruling **R-BAL44**): dated at the target paycheck's start and
    # answering that day.  **Its own amount is ``Decimal("0")``, exactly as
    # the override row's is**, so it is worth the carried money alone
    # (**R-BAL43**: one occurrence among many): no rule budgets this
    # definition in the target, so the row exists only to hold what rolled
    # -- the CREATE arm's "before" the preview already promises.  Left
    # priced by the definition, it was worth its standing price PLUS what
    # rolled, `$170.00` where the preview said `$70.00`
    # (measured by this leaf's own test before this line existed).  The
    # override flag goes with the figure, the pair every row holding one of
    # its own carries (``_create_target_override_row`` below, and the edit
    # door).  It flushes, and that is index-safe here because CLOSED above refused
    # both states a placed row could collide with: a live row of the
    # definition in the target, and a row of it -- the source dated there
    # by its owner, or any sibling -- answering the target's start.  A
    # RECURRING definition's row is the fresh override row it always was.
    if not source_txn.recurs:
        placed = place_row_of(
            source_txn.template, target_period,
            scenario_id=ctx.scenario_id,
        )
        state_own_amount(placed, Decimal("0"))
        placed.is_override = True
        return placed
    return _create_target_override_row(
        source_txn, target_period, ctx.scenario_id,
        _occurrences_in_target(source_txn.template, ctx),
    )


def _leftover_due_date(template, target_period, occurrences) -> date:
    """Return the day a leftover row of *template* is due in *target_period*.

    **Ruling R-R97** (developer, 2026-09-23, refining **balance:R-BAL6**; plan
    step recurrence:R5-a): where the definition's rule fires inside the target
    paycheck, the row is dated as the definition's own row answering that
    occurrence is -- ``compute_due_date`` over it, so the occurrence itself
    for a calendar cadence funded by the paycheck containing it and the payday
    otherwise -- taking the
    EARLIEST where it fires there twice, the one
    ``_context._leftover_recipient`` chooses; where it fires nowhere in it, the
    paycheck's payday.  The first arm is
    R-BAL6's rule, "the date the definition's own rule gives for that
    paycheck", kept wherever its premise holds: the leftover is dated exactly
    as the definition's own row there is, so a hand-back prices it on the
    same day that row prices.  The second is the date ruling **R-BAL22**
    gives any row answering no occurrence and ruling **R-R95** gives a
    paycheck cadence or one funded from a later paycheck, stated through
    R-BAL22's producer
    (:func:`~app.services.one_off.due_date_for`).  A definition that no longer
    recurs (archived: ``recurrence.definition_recurs``) names no
    occurrence anywhere, so a row of one reaching here -- a settled row
    reverted after the archive -- takes the payday too.

    **What the second arm replaced was a counterfactual.**
    ``compute_due_date`` was a pure function of ``(rule, period)`` until
    R5-a and answered for a paycheck the rule never names -- the yearly
    Father's Day envelope rolling into an off-anniversary paycheck, the case
    ``_create_target_override_row`` exists for -- with the rule's day of the
    month in the month the paycheck opens in.  That could land BEFORE the
    paycheck opened, so the row read overdue on the dashboard the moment it
    was created.  R5-a dates a row from its OCCURRENCE (ruling **R-R94**),
    and here there is none; R-R97 is the developer's answer for that case,
    over "always the payday" (R-BAL6's rejected option, which would re-date
    the first arm too), keeping the guess, and the rule's next occurrence (a
    September leftover dated next June).

    The first arm goes through
    :func:`~app.services.recurrence.compute_due_date`, the one
    producer of "what date does a row of this definition in this period carry"
    -- shared with the transaction engine (``_amounts._derive_row_fields``)
    and the transfer engine (``transfer_recurrence``), the two that outlive
    this step.  *Two more callers were claimed here and never were*:
    ``routes/transfers/_instances`` stopped calling it at plan step R2e-3, and
    migration ``48e2c7ee593d`` froze a COPY of it rather than importing it.
    The one-time ``occurs_on`` backfill script was a third caller as this was
    written and is deliberately not listed: it is retired (2026-09-06) by the
    step that merges immediately BEFORE this one, precisely BECAUSE this change
    breaks the provenance filter it read a leftover row's missing date as.

    **Why the row is dated at all**, where it carried ``None`` until this step:
    a row that names a recurring definition can be handed BACK to it -- that is
    what ``recurrence_engine.resolve_conflicts``'s "use the template's amount"
    does -- and a row priced by its definition resolves the series on its OWN
    due date (amount rule 3).  An undated one was therefore unpriceable the
    moment the owner pressed that button, and ``AmountUnresolvable`` has no
    handler on the grid, dashboard or companion path.  Reproduced against the
    pre-fix producer, which is what
    ``TestACarriedForwardLeftoverRowIsDated`` grades.

    **The defect was live and UNREALISED**, measured 2026-09-06 rather than
    assumed: zero rows carried ``template_id`` with a NULL ``due_date`` on the
    dev database or on the 1034-row production clone, so nothing in the data
    needed repairing and this step owes no backfill.

    *The reason the old ``None`` gave does not carry over.*  It was that
    copying the SOURCE row's date -- a past period's -- would render the new
    row overdue.  True, and this is not that: both arms answer a day INSIDE
    the TARGET paycheck -- an occurrence the rule seats there, or its
    payday.

    **WHAT MOVED, traced rather than assumed.**  No figure changes and no
    period total moves, because every consumer that places a row on a DAY goes
    through ``DerivedPeriod.attribution_day``, which falls back to the period's
    start for an undated item and clamps a dated one into the period -- so the
    two cases meet at the same day whenever the computed date lands outside.
    Four surfaces do read the date and now behave differently for these rows,
    and each is the leftover behaving like the canonical it stands in for:
    ``reconcile_service._rows`` offers it from its due day rather than from the
    period's start; ``balance_at._cash_fold`` steps the intra-period daily ramp
    on that day; ``dashboard_service._pulse`` gives it a day on the street axis
    instead of the "anytime this period" shelf; and
    ``grid_view_service.due_captions_by_key`` renders a caption where it
    rendered none.

    **It reads the definition's rule with no ``None`` arm since plan step
    balance:X-bi-7a.**  An arm dated a CLEARED cadence's leftover row from the
    paycheck's start, because such a definition's rows used to take the
    rollover; the context routes a row here only when its definition
    ``recurs`` now (ruling **R-BAL20**), so a rule-less definition's row moves
    whole and never reaches this function.  The arm was unreachable, and an
    unreachable arm with a reason attached is a sentence the code contradicts.

    Args:
        template: The envelope's
            :class:`~app.models.transaction_template.TransactionTemplate`.
            Never ``None`` and never rule-less -- ``_build_carry_forward_context``
            routes a row into ``envelope_txns`` only when it ``recurs`` and
            ``tracks_purchases``.
        target_period: The destination
            :class:`~app.services.pay_calendar.DerivedPeriod`.
        occurrences: The occurrences the rule names in *target_period*,
            ascending (``recurrence_engine.occurrences_in_period``); empty
            where it names none.

    Returns:
        The ``date`` the leftover row is due on.

    Raises:
        RecurrenceResolutionError: From ``compute_due_date`` -- or earlier,
            from ``occurrences_in_period``'s read of the rule -- when the rule
            names a unit or a placement this application does not model.  It
            propagates rather than being absorbed, which is the refusal every
            other reader of that rule already makes.
    """
    if not occurrences:
        return due_date_for(None, target_period)
    return compute_due_date(
        template.recurrence_rule, occurrences[0], target_period,
    )


def _create_target_override_row(
    source_txn, target_period, scenario_id, occurrences,
):
    """Create a fresh override row in *target_period* for the leftover.

    Used for a RECURRING definition when no mutable destination row exists
    to top up and the recurrence engine will not generate one -- e.g. a
    yearly Father's Day envelope rolling into an off-anniversary period, or
    a destination whose only row is finalised or soft-deleted (a RULE-LESS
    definition's leftover row is placed by ``one_off.place_row_of`` instead,
    ruling **R-BAL44**).  The row's own amount is
    ``Decimal("0")``: the source's link is what puts the carried money on it,
    as it does on every target, so the row is worth exactly what rolled in.

    The row copies its identity (account, template, name, category, type)
    from *source_txn* and is flagged ``is_override = True`` so (a) it is
    excluded from both partial unique generation indexes and never
    collides with a canonical or soft-deleted sibling, and (b) the recurrence engine
    skips it on later passes (``_occurrence_claims.OccurrenceClaims`` -- a row
    answering no OCCURRENCE claims its whole paycheck).  ``template_id`` is
    copied verbatim, and ``due_date`` is :func:`_leftover_due_date` -- the
    occurrence the definition's rule seats in *target_period*, else that
    paycheck's payday -- which is what makes
    the copied link safe to hand back to (see that function).  It was ``None``
    until the developer's ruling of 2026-09-06 (**R-BAL6**), and is ruling
    **R-R97**'s since plan step recurrence:R5-a.

    **``occurs_on`` and ``due_date`` are different facts and only the second
    moved.**  The occurrence is which firing of the cadence a row answers, and
    this constructor still leaves it unset; the due date is the day the money
    is owed, and amount rule 3 resolves the definition's price series on it.
    Both partial unique generation indexes are keyed on ``occurs_on``, and the
    undated one excludes ``is_override`` rows besides, so no UNIQUE index
    reads ``due_date`` and dating the row can collide with nothing.  The
    column's NOT NULL is why an undated leftover cannot be written, not a
    collision.  It is not true that the column is in
    no index at all -- these rows now enter ``idx_transactions_due_date``,
    which is non-unique and exists to serve range reads.

    No flush: the caller runs inside ``carry_forward_unpaid``'s
    ``no_autoflush`` block and an ``is_override`` row is index-safe in
    every intermediate state.

    Args:
        source_txn: The envelope source row whose identity is copied.
        target_period: The destination
            :class:`~app.services.pay_calendar.DerivedPeriod`.
        scenario_id: Scenario the new row belongs to.
        occurrences: The occurrences the rule names in *target_period*,
            ascending -- what :func:`_leftover_due_date` dates the row from.

    Returns:
        The newly added (unflushed) Transaction.
    """
    row = Transaction(
        # A carried-forward row is the SOURCE row's, moved (plan step
        # ``pay_calendar:C13-a``): the owner travels with the identity this
        # constructor copies, exactly as the account and template do.
        user_id=source_txn.user_id,
        account_id=source_txn.account_id,
        template_id=source_txn.template_id,
        # The CURRENT schedule dates this row, so it is the current series' too, and
        # not the source's, which an older schedule may have written.
        series_number=current_series(source_txn.template),
        pay_period_id=target_period.period_id,
        scenario_id=scenario_id,
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
        name=source_txn.name,
        category_id=source_txn.category_id,
        transaction_type_id=source_txn.transaction_type_id,
        amount_ownership=AmountOwnership.own(Decimal("0")),
        due_date=_leftover_due_date(
            source_txn.template, target_period, occurrences,
        ),
        is_override=True,
        is_deleted=False,
    )
    db.session.add(row)
    return row
