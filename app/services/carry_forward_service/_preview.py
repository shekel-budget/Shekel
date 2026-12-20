"""Read-only carry-forward preview: plan vocabulary, DTOs, and builders.

``preview_carry_forward`` mirrors ``carry_forward_unpaid``'s decision
tree without mutating a single row, returning one ``CarryForwardPlan``
per source row so the carry-forward modal can show the user exactly what
would happen before any database writes -- including the bank lines the
batch would leave unexplained again (plan step ``credit_card:CC-5-4a-5``,
leaf 5c-2c-2, rulings **R-CC76** and **R-CC135**), which the modal's Confirm
posts back for the batch's one check.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import List, Optional

from app.models.transaction import Transaction
from app.services import transfer_service
from app.services.cash_ledger import (
    AmountBasis,
    DefinitionDay,
    amounts_by_key,
    stated_prices,
    unspent_budget,
)
from app.services.match_withdrawal import (
    MatchWithdrawal,
    pending_alone_and_together,
)
from app.services.one_off import due_date_for
from app.services.pay_calendar import DerivedPeriod
from app.services.row_valuation import purchases_total
from app.services.transfer_legs import PlanItem, TransferLeg, cell_key, leg_of

from ._context import (
    _build_carry_forward_context,
    _CarriedDate,
    _CarryForwardContext,
    _classify_leftover_target,
    _discrete_dates,
    _empty_rows,
    _TargetKind,
    _TargetResolution,
    _transfer_dates,
)


# ── Plan kinds ───────────────────────────────────────────────────────

# String constants for ``CarryForwardPlan.kind``.  Defined as module
# constants (rather than an Enum) so the route layer can compare
# directly against ``plan.kind`` without an extra import in the
# template's macro context.
PLAN_KIND_ENVELOPE = "envelope"
# An envelope row holding nothing, which moves to the target instead of closing
# (``_context._TargetKind.MOVE``, ruling **plan#4902**).
PLAN_KIND_EMPTY_ENVELOPE = "empty_envelope"
PLAN_KIND_DISCRETE = "discrete"
PLAN_KIND_TRANSFER = "transfer"
# A card's payoff row, which the batch cancels where it is and never moves
# (ruling **plan#4909**, ``transfer_service.payoff_moves``).
PLAN_KIND_PAYOFF = "payoff"

# String constants for ``CarryForwardPlan.block_reason_code``.  The AMBIGUOUS
# guard is a destination period with more than one mutable row for the same
# (template, scenario), a corrupt pre-existing state.  Using a code (not a raw
# string) lets tests assert the failure type without coupling to wording.
BLOCK_AMBIGUOUS_TARGETS = "ambiguous_targets"
# A rule-less definition's row in the target has finalised, or a row of it
# already answers the target's start, so the leftover has no row to roll into
# and none may be placed (ruling **R-BAL44**; ``_context._TargetKind.CLOSED``
# carries the argument).
BLOCK_CLOSED_TARGET = "closed_target"
# A placed row or transfer that moves whole has nowhere to land: the target holds
# a row of its definition, or another row answers the day the move would date it
# (``_context._CarriedDate``).
BLOCK_NOWHERE_TO_LAND = "nowhere_to_land"
# A card's payoff row carried to an earlier paycheck than its own, which no
# payoff row may move to (ruling **plan#4910**).
BLOCK_EARLIER_PAYCHECK = "earlier_paycheck"


# ── Plan dataclasses ─────────────────────────────────────────────────


@dataclass(frozen=True)
class SharedClose:
    """One accepted match that only several envelopes' closes, made together, withdraw.

    Plan step ``credit_card:CC-5-4a-5`` (leaf 5c-2c-2), ruling **R-CC135**
    (developer 2026-10-04, "One check per save"): *"Carry-forward's Confirm
    is one save of every envelope and names each match once."*  A match
    naming the kept payments of two envelopes in the batch is emptied only
    when both close, so neither close frees its line alone
    (``match_withdrawal.RemovalWithdrawals.alone``); every envelope closes in
    the one save, so the match is withdrawn, and the modal names it ONCE, in
    the panel's sentence (``_withdrawal_macros.shared_match``: *"Matched with
    Dining to one bank line: closing both from their purchases withdraws that
    match, so ... is unexplained again on your statement screen."*), under
    the first of its envelopes the modal lists.

    Attributes:
        withdrawal: What withdrawing the match frees -- one act.
        partners: The names of the OTHER envelopes it needs, in the order the
            modal lists them.  A name alone, with no paycheck beside it:
            every envelope in the batch is in the one paycheck the modal is
            titled with.
    """

    withdrawal: MatchWithdrawal
    partners: "tuple[str, ...]"


@dataclass(frozen=True)
class CarryForwardPlan:  # pylint: disable=too-many-instance-attributes
    """One row's planned action under ``carry_forward_unpaid``.

    Attributes:
        item: What the plan moves, held by reference so the modal renders its
            ``name`` without a re-query: the source ROW for an envelope or
            discrete plan, and for a transfer or payoff plan the transfer's
            FROM-side :class:`~app.services.transfer_legs.TransferLeg` -- its label
            ("Transfer to <account>", composed from the endpoints' current
            names) is the plan's, and its ``transfer`` is what moves.  It was
            ``transaction``, holding whichever of the transfer's two SHADOW
            rows an unordered query returned first, until plan step
            balance:X-bi-6-4c-2 (finding **BAL-546**: a transfer plan read
            "Transfer to Savings" or "Transfer from Checking" by chance).
        budget: What the row's amount RESOLVES to, carried for EVERY kind
            because every kind's modal sentence names it.  The template read
            ``plan.transaction.estimated_amount`` until plan step X-au-c2b --
            the COLUMN, which a derived row does not carry, and which the
            preview would then render blank while the execution rolled a real
            figure.  Resolved once per request against ``ctx.basis``.
        kind: One of ``PLAN_KIND_ENVELOPE`` / ``PLAN_KIND_EMPTY_ENVELOPE`` /
            ``PLAN_KIND_DISCRETE`` / ``PLAN_KIND_TRANSFER`` /
            ``PLAN_KIND_PAYOFF``.  Drives the action-label rendering.  The
            envelope, discrete and transfer kinds are the partition the
            mutating service uses: an empty envelope is one of its envelopes,
            of its own kind only where it MOVES (one that closes into the
            target's row, or that the target refuses, is an envelope like any
            other), and a payoff row is one of its transfers, which the
            transfer door cancels where it would move any other.
        blocked: True if ``carry_forward_unpaid`` would refuse this
            row (raising ``ValidationError`` and aborting the batch).  Two
            things a transfer's move can meet are said only at the Confirm:
            ruling R-C's refusal on a loan payment, and the undated index on a
            transfer answering no occurrence, which finding plan#2992 owns.
        block_reason_code: Stable identifier for the block category
            when ``blocked`` is True; ``None`` otherwise.  See the
            ``BLOCK_*`` module constants.
        block_reason: Human-readable explanation of the block, naming
            the source row and target period; ``None`` otherwise.
        entries_sum: Envelope-only.  ``sum(entries)`` of the source row
            -- the actual amount the source will settle at.  ``None``
            for non-envelope plans.
        leftover: Envelope-only.  ``max(0, estimated - entries_sum)``
            -- the amount that would roll forward.  ``None`` for
            non-envelope plans.
        target_estimated_before: Envelope-only.  What the target row is
            worth BEFORE this envelope's carry: its resolved amount, or the
            generated row's own price, plus whatever an envelope of the same
            definition listed above this one rolls into it.  ``None`` when
            blocked.
        target_estimated_after: Envelope-only.  What the target row is worth
            AFTER it: the same figure again for a fully spent envelope, which
            is linked and rolls nothing (ruling **plan#3976**).  ``None``
            when blocked.
        target_will_be_generated: Envelope-only.  True when a new
            destination row will appear -- either the recurrence engine
            generates the canonical (empty, active-template period) or a
            fresh override row is created to carry the leftover (inactive
            template, finalised-only or soft-deleted-only destination).
            ``False`` when the row already exists, or when an envelope of
            the same definition listed above this one creates it.
        withdraws: Envelope-only.  The accepted matches this envelope's
            close withdraws BY ITSELF, and the bank lines that leaves
            unexplained again (plan step ``credit_card:CC-5-4a-5``, leaf
            5c-2c-2, ruling **R-CC76**: *"carry forward's confirmation for
            each envelope it would settle"*): the close takes the payment a
            revert kept off the books (``status_seam._covering._withdraw``),
            and any match left naming no row goes with it.  ``None`` for an
            envelope holding no such payment, and for every other kind.
        shared: Envelope-only.  The matches only this envelope's close and
            others' in the batch withdraw together, named here because this
            is the first of their envelopes the modal lists (ruling
            **R-CC135**, :class:`SharedClose`); empty everywhere else.
        due_after: The date a PLACED row or transfer, or a repeating one on a card, is
            left with (rulings **R-BAL33**, **R-BAL93**, **plan#2976**,
            **plan#2991**), so the modal says which
            rows keep their dates and which take new ones.  ``None`` for every
            other row, whose date the move does not write.
        payoff_says: Payoff-only.  Which payoff rows the batch cancels and which
            row then asks for what the card owes, the transfer door's own words
            (``transfer_service.PayoffMove.says``).  ``None`` for every other
            kind, and for a blocked one, whose ``block_reason`` says why.

    Pylint: ``too-many-instance-attributes`` (15/7) -- this is a cohesive
    value record -- one source row's planned carry-forward action -- read
    flat by its sole consumer, the carry-forward preview modal, which
    iterates ``preview.plans`` and renders one list item per plan.  The
    block metadata and the envelope rollover numbers are not read as
    separable units: the modal interleaves the rollover figures within a
    single rendered sentence and gates list-item styling on ``blocked``
    apart from rendering ``block_reason``, and prints the two withdrawal
    fields under the same item.  Every field is an irreducible column of the
    row; splitting it would fragment one domain concept for no design gain.
    """

    item: PlanItem
    kind: str
    budget: Decimal
    blocked: bool = False
    block_reason_code: Optional[str] = None
    block_reason: Optional[str] = None
    entries_sum: Optional[Decimal] = None
    leftover: Optional[Decimal] = None
    target_estimated_before: Optional[Decimal] = None
    target_estimated_after: Optional[Decimal] = None
    target_will_be_generated: bool = False
    withdraws: Optional[MatchWithdrawal] = None
    shared: "tuple[SharedClose, ...]" = ()
    due_after: Optional[date] = None
    payoff_says: Optional[str] = None

    @property
    def keeps_its_date(self) -> bool:
        """True if the move leaves the row on the date it has."""
        return self.due_after == self.item.due_date


@dataclass(frozen=True)
class CarryForwardPreview:
    """Aggregate view of a carry-forward batch as it would execute.

    Read-only output of ``preview_carry_forward``.  ``plans`` ordering
    is stable and matches the partition order the mutating service
    uses internally (envelope -> discrete -> transfer) so the UI
    presents the most consequential rows first.
    """

    source_period: object  # DerivedPeriod -- forward-declared, no import cycle.
    target_period: object  # DerivedPeriod
    plans: List[CarryForwardPlan]

    @property
    def any_blocked(self) -> bool:
        """True if any plan would refuse the batch.

        The mutating service is atomic on a per-batch basis: a single
        blocked plan rolls back every other plan's
        mutations.  The modal disables Confirm whenever this is True
        so the user fixes the offending row first.
        """
        return any(p.blocked for p in self.plans)

    @property
    def envelope_count(self) -> int:
        """Number of actionable (non-blocked) envelope plans."""
        return sum(
            1 for p in self.plans
            if p.kind == PLAN_KIND_ENVELOPE and not p.blocked
        )

    @property
    def moved_envelope_count(self) -> int:
        """Number of empty envelope rows the batch moves, never blocked."""
        return sum(
            1 for p in self.plans if p.kind == PLAN_KIND_EMPTY_ENVELOPE
        )

    @property
    def discrete_count(self) -> int:
        """Number of actionable (non-blocked) discrete plans."""
        return sum(
            1 for p in self.plans
            if p.kind == PLAN_KIND_DISCRETE and not p.blocked
        )

    @property
    def transfer_count(self) -> int:
        """Number of actionable (non-blocked) transfer plans."""
        return sum(
            1 for p in self.plans
            if p.kind == PLAN_KIND_TRANSFER and not p.blocked
        )

    @property
    def payoff_count(self) -> int:
        """Number of actionable (non-blocked) payoff plans: card payments put off."""
        return sum(
            1 for p in self.plans
            if p.kind == PLAN_KIND_PAYOFF and not p.blocked
        )

    @property
    def blocked_count(self) -> int:
        """Total number of blocked plans."""
        return sum(1 for p in self.plans if p.blocked)

    @property
    def named_line_ids(self) -> "frozenset[int]":
        """Every bank line the modal names, which its Confirm posts back.

        Plan step ``credit_card:CC-5-4a-5`` (leaf 5c-2c-2), rulings
        **R-CC127** and **R-CC135**: the batch is ONE save of every envelope,
        so what the page named is one set -- each envelope's own lines and
        each shared match's -- and the save's press compares it, whole, with
        what the batch frees (``carry_forward_unpaid``).  Empty when no close
        frees a line, which the Confirm posts as a page that named nothing.
        """
        return frozenset().union(
            *(p.withdraws.line_ids for p in self.plans if p.withdraws),
            *(
                shared.withdrawal.line_ids
                for p in self.plans for shared in p.shared
            ),
        )


def preview_carry_forward(
    source_period_id: int,
    target_period_id: int,
    scenario_id: int,
    *,
    balance_ctx,
) -> CarryForwardPreview:
    """Return a read-only preview of a planned carry-forward batch.

    Mirrors ``carry_forward_unpaid``'s decision tree without mutating
    a single row -- the carry-forward modal route renders the result
    so the user confirms before any database writes happen (Phase 5
    of ``docs/carry-forward-aftermath-implementation-plan.md``).

    Returns one ``CarryForwardPlan`` per source row or transfer, partitioned
    and ordered the same way ``carry_forward_unpaid`` would process them
    (envelope rollovers first; then discrete defers; then transfer moves, one per
    transfer in id order).  Each plan carries enough
    structured data (entries_sum, leftover, target_estimated_after,
    block_reason_code) for the modal template to render the action
    label without re-deriving any business logic.

    The preview's ``any_blocked`` flag drives the Confirm button in
    the modal: when True, the carry-forward POST would refuse, so the
    Confirm button is disabled until the user resolves the offending
    rows.

    Args:
        source_period_id: pay_period.id to carry forward FROM.
        target_period_id: pay_period.id to carry forward TO.
            Typically the user's current period; the route resolves
            it the same way the mutating route does.
        scenario_id: scenario filter; mirrors the mutating path so
            preview and execution see the same set of rows.
        balance_ctx: The request's
            :class:`~app.services.balance_at.BalanceContext`, opened once by
            the route (pay-calendar plan step C2-f3c; plan step R7d-c-1 moved
            it from the calendar to the pass that derives one).  It names the
            owner and its calendar answers both period lookups, so a period
            that is not this owner's is simply not found.

    Returns:
        CarryForwardPreview.  Empty plans list when source == target
        or there are no projected rows in the source period.

    Raises:
        NotFoundError: if either period is not in *balance_ctx*'s calendar
            -- it is missing, or it is not this owner's.

    Side effects:
        None.  All database access is read-only and no session
        mutations are made -- the modal route can re-issue the
        preview as many times as the user clicks the button without
        any persisted side effects.
    """
    ctx = _build_carry_forward_context(
        source_period_id, target_period_id, scenario_id, balance_ctx,
    )
    # A transfer is planned as its FROM side's leg (``_build_transfer_plan``),
    # and that leg is the item its figure is priced as.
    transfer_items = [
        leg_of(transfer, transfer.from_account_id)
        for transfer in ctx.transfers
    ]
    # Every figure the modal names for what moves, priced as ONE set through
    # the amount model's set door (plan step plan#4093, ruling plan#4123),
    # which loads what it prices first.  The preview writes nothing, so no
    # read here can move another's figure.
    budgets = amounts_by_key(
        [*ctx.envelope_txns, *ctx.discrete_txns, *transfer_items], ctx.basis,
    )

    # Envelope rollovers first: they settle money, so showing them at the
    # top of the modal puts what matters most in front of the user.
    plans = _envelope_plans(ctx, budgets)

    discrete_dates = _discrete_dates(ctx)
    for txn in ctx.discrete_txns:
        plans.append(
            _build_discrete_plan(
                txn, budgets[txn.id], discrete_dates.get(txn.id),
            ),
        )

    transfer_dates = _transfer_dates(ctx)
    for item in transfer_items:
        put_off = transfer_service.payoff_moves(
            item.transfer, (ctx.target_period,),
        ).get(ctx.target_period.period_id)
        plans.append(
            _build_transfer_plan(
                item, budgets[cell_key(item)],
                transfer_dates.get(item.transfer.id),
            ) if put_off is None
            else _build_payoff_plan(item, budgets[cell_key(item)], put_off)
        )

    return CarryForwardPreview(
        source_period=ctx.source_period,
        target_period=ctx.target_period,
        plans=plans,
    )


def _envelope_plans(
    ctx: _CarryForwardContext,
    budgets: "dict[int | tuple[int, int], Decimal]",
) -> "list[CarryForwardPlan]":
    """Return the batch's envelope plans, in the modal's order.

    Each plan's source half is built first (:func:`_build_envelope_plan`).
    Where a carry lands is then decided ONCE per definition, as the execution
    decides it (``_execute._settle_and_link_envelopes``): every envelope of one
    definition carried out of one paycheck lands in one row of the next.  A
    FULLY SPENT envelope is asked too (ruling **plan#3976**): it is linked like
    any other, so it needs a row to point at and meets the same refusals.
    Every destination is priced in one ask per kind (:func:`_target_bases`),
    and each plan takes its destination half
    (:func:`_resolve_envelope_target_fields`).  Each says what its close
    frees, from ONE read for the batch (leaf 5c-2c-2).

    **Several envelopes of one definition ACCUMULATE, in the modal's order**:
    the first takes the destination from what it stands at, and the next from
    where the first left it, so the last one's "after" is what the row will be
    worth.  Each read the standing figure by itself until plan step
    ``balance:X-ax``, so two leftovers of `$70.00` and `$50.00` into a `$100.00`
    row were promised as `$170.00` and `$150.00` where the row ended at
    `$220.00`; and only the first creates a row that did not exist.

    **An EMPTY row that moves is planned as the move it is** (ruling
    **plan#4902**, ``_TargetKind.MOVE``): it settles at nothing and rolls into
    nothing, so it has no source or destination half.  It IS the destination
    of its definition's other envelopes, which start from its `$0.00`.

    Args:
        ctx: The batch's context (``_build_carry_forward_context``).
        budgets: The batch's figures (:func:`preview_carry_forward`), which
            hold every envelope row's under its id.

    Returns:
        One :class:`CarryForwardPlan` per envelope row, in
        ``ctx.envelope_txns``' order.
    """
    empty = _empty_rows(ctx.envelope_txns, budgets)
    targets: "dict[int, _TargetResolution]" = {}
    for txn in ctx.envelope_txns:
        if txn.template_id not in targets:
            targets[txn.template_id] = _classify_leftover_target(
                txn, ctx, empty.get(txn.template_id),
            )
    bases = _target_bases(ctx.envelope_txns, targets, ctx.basis)
    frees = _what_each_close_frees(ctx.envelope_txns)
    reached: "dict[int, Decimal]" = {}
    finished = []
    for txn in ctx.envelope_txns:
        target = targets[txn.template_id]
        if target.kind is _TargetKind.MOVE and target.row is txn:
            finished.append(CarryForwardPlan(
                item=txn, kind=PLAN_KIND_EMPTY_ENVELOPE,
                budget=budgets[txn.id],
            ))
            continue
        plan = _build_envelope_plan(txn, budgets[txn.id])
        withdraws, shared = frees.get(txn.id, (None, ()))
        fields = _resolve_envelope_target_fields(
            target,
            reached.get(txn.template_id, bases.get(txn.template_id)),
            plan.leftover, ctx.target_period,
        )
        if txn.template_id in reached:
            fields["target_will_be_generated"] = False
        if "target_estimated_after" in fields:
            reached[txn.template_id] = fields["target_estimated_after"]
        finished.append(
            replace(plan, withdraws=withdraws, shared=shared, **fields),
        )
    return finished


def _what_each_close_frees(
    envelope_txns: "list[Transaction]",
) -> "dict[int, tuple[MatchWithdrawal, tuple[SharedClose, ...]]]":
    """Return what each envelope's close withdraws, as plan fields, from ONE read.

    Plan step ``credit_card:CC-5-4a-5`` (leaf 5c-2c-2), rulings **R-CC76**
    and **R-CC135**.  Every envelope the batch carries settles from its
    purchases (``transaction_service.settle_from_entries``), and that
    ``purchases`` record takes off the books whatever payment a revert kept
    (``status_seam._covering._withdraw``, over
    :attr:`~app.models.transaction.Transaction.covering_movements`) -- so
    each close's removal is exactly those movements, read through the act's
    own twin, ``match_withdrawal.pending_alone_and_together``, once for the
    batch: one member query, and none at all when no envelope holds such a
    payment (production held 0 un-dated covering movements under a
    Projected row on 2026-09-30, the census behind ruling **R-CC125**).

    A match one close empties by itself is that envelope's ``withdraws``.
    A match only several closes empty together is ONE :class:`SharedClose`
    under the first of them in *envelope_txns*' order -- the modal's -- since
    every envelope closes in the one save (*"names each match once"*).  A
    match naming a payment no close takes -- a discrete row's, which moves
    whole, or a row outside the batch -- is neither: the batch only takes
    its envelopes' payments out of it, and it stays.

    Args:
        envelope_txns: The batch's envelope rows, in the order the modal
            lists them (``_build_carry_forward_context``).

    Returns:
        ``{transaction id: (withdraws, shared)}`` -- the plan's two fields --
        for each envelope holding a kept payment; an envelope absent here
        frees nothing and keeps the plan's defaults.
    """
    pending = pending_alone_and_together({
        txn.id: txn.covering_movements
        for txn in envelope_txns if txn.covering_movements
    })
    order = [txn.id for txn in envelope_txns]
    names = {txn.id: txn.name for txn in envelope_txns}
    frees = {}
    for txn_id, each in pending.items():
        frees[txn_id] = (each.alone, tuple(
            SharedClose(
                withdrawal=shared.withdrawal,
                partners=tuple(
                    names[key] for key in order
                    if key in shared.keys and key != txn_id
                ),
            )
            for shared in each.shared
            if min(shared.keys, key=order.index) == txn_id
        ))
    return frees


def _build_envelope_plan(
    source_txn: Transaction, budget: Decimal,
) -> CarryForwardPlan:
    """Compute the SOURCE half of the envelope-rollover plan for *source_txn*.

    What the source spent and what it rolls.  The destination half -- where
    that leftover lands and what the row there stands at -- is
    :func:`_resolve_envelope_target_fields`, which
    :func:`_envelope_plans` applies once every destination the batch
    rolls into has been decided and priced together (:func:`_target_bases`).
    One call built both halves until plan step plan#4093, pricing each
    destination alone (ruling plan#4123: a caller prices a set).

    Args:
        source_txn: The envelope source row.
        budget: What its amount RESOLVES to, priced with the batch's other
            figures, rather than read off the column a derived row does not
            carry.  The SAME figure the amount model rolls from once the
            source is linked (``cash_ledger.amounts_by_key``): the execution
            computes no leftover of its own to drift from this one.

    Returns:
        The plan, its destination fields at their defaults.
    """
    # The PURCHASES, never the family (ruling R-BAL68): a reverted manual
    # close's kept movement is not spend, so the whole budget rolls.
    entries_sum = purchases_total(source_txn.purchases)
    # The leftover is the one producer's (``cash_ledger.unspent_budget``), the
    # term the amount model adds to the target once the source is linked: its
    # refund rule and its overspend floor (ruling bank_import:R-IK) are stated
    # there once.
    leftover = unspent_budget(budget, source_txn.purchases)
    return CarryForwardPlan(
        item=source_txn,
        kind=PLAN_KIND_ENVELOPE,
        budget=budget,
        entries_sum=entries_sum,
        leftover=leftover,
    )


def _resolve_envelope_target_fields(
    resolution: _TargetResolution,
    base: Decimal | None,
    leftover: Decimal,
    target_period: DerivedPeriod,
) -> "dict[str, object]":
    """Decide the target-row half of an envelope plan.

    Returns a dict of ``CarryForwardPlan`` fields covering the
    target-row decisions only -- ``blocked``, ``block_reason_code``,
    ``block_reason``, ``target_estimated_before``,
    ``target_estimated_after``, ``target_will_be_generated``.  The source
    half (``item``, ``kind``, ``budget``, ``entries_sum``, ``leftover``) is
    :func:`_build_envelope_plan`'s.  One return per outcome, so a future
    edit cannot forget a field on one branch.

    A thin switch over ``_classify_leftover_target``'s answer -- the same
    read-only decision the mutating path acts on -- so the preview can
    never predict an outcome execution would not take.  The classifier
    queries the database for target rows but never mutates and never
    invokes ``recurrence_engine.generate_for_template`` (which would create
    rows); it uses ``recurrence_engine.rows_to_generate_in_period`` instead
    to predict the engine's create-or-skip decision and the row it would
    create.

      * ``AMBIGUOUS`` -> blocked; more than one mutable destination row
        is a corrupt state the user resolves manually.
      * ``CLOSED`` -> blocked; a rule-less definition's row in the target
        has finalised, or a row of it already answers the target's start.
      * ``TOP_UP`` / ``GENERATE`` / ``CREATE`` / ``MOVE`` -> actionable.
        The destination stands at *base* (the existing row's resolved amount,
        what the row the engine would generate resolves to, or
        ``Decimal("0")`` for a freshly created row and for an empty one that
        moves there) and is worth
        ``base + leftover`` once the source is linked to it: the amount
        model adds the source's unspent budget to the row's own amount
        (``cash_ledger.amounts_by_key``), which is what *leftover* is
        (``cash_ledger.unspent_budget``).  ``target_will_be_generated``
        flags the three cases where a new row appears (engine-generated
        canonical, fresh override row, or a rule-less definition's row
        placed in the target, ruling **R-BAL44**) so the modal can word it
        as a creation rather than a bump.

    A fully spent envelope takes the same switch with a *leftover* of zero
    (ruling **plan#3976**); it asked no decision until plan step
    ``balance:X-ax``, when the mutating path never looked at its target.

    Args:
        resolution: Where the carry lands (``_classify_leftover_target``).
        base: What the destination is worth before this envelope's carry
            (:func:`_envelope_plans`), or ``None`` where the outcome is a
            refusal.
        leftover: What the source rolls; ``Decimal("0")`` when fully spent.
        target_period: The destination paycheck, which a refusal names.
    """
    if resolution.kind is _TargetKind.AMBIGUOUS:
        return {
            "blocked": True,
            "block_reason_code": BLOCK_AMBIGUOUS_TARGETS,
            "block_reason": (
                f"Target period {target_period.label} has more than one "
                f"open row for this template.  Resolve the duplicate "
                f"rows manually before retrying."
            ),
        }
    if resolution.kind is _TargetKind.CLOSED:
        return {
            "blocked": True,
            "block_reason_code": BLOCK_CLOSED_TARGET,
            "block_reason": _closed_reason(resolution, leftover, target_period),
        }

    return {
        "target_estimated_before": base,
        "target_estimated_after": base + leftover,
        "target_will_be_generated": resolution.kind in (
            _TargetKind.GENERATE, _TargetKind.CREATE,
        ),
    }


def _closed_reason(
    resolution: _TargetResolution, leftover: Decimal,
    target_period: DerivedPeriod,
) -> str:
    """Return why a rule-less envelope has no row to carry into, and what to do instead.

    Two states (``_TargetKind.CLOSED``): its row in the target paycheck has
    finalised, or a row of it elsewhere already answers the day a fresh one
    would be placed on.  And two remedies, by what the envelope has left.  One
    holding unspent budget has money to move by hand.  A FULLY SPENT one
    (ruling **plan#3976** put it under this refusal) has none, so telling its
    owner to move "the unspent amount" would name nothing: marking it paid
    settles it at its purchases, which is all the carry had to do.

    Args:
        resolution: The ``CLOSED`` decision, whose ``row`` says which state.
        leftover: What the source holds unspent.
        target_period: The destination paycheck.

    Returns:
        The sentence the modal prints under the blocked envelope.
    """
    spent = leftover == Decimal("0")
    if resolution.row is not None:
        blocked_by = f"This envelope's row in {target_period.label} has already closed"
        remedy = (
            "It is fully spent, so mark it paid yourself instead."
            if spent else
            "Add the unspent amount to a later paycheck's envelope yourself."
        )
    else:
        blocked_by = (
            f"A row of this envelope is already due on "
            f"{due_date_for(None, target_period).isoformat()}, the day "
            f"a new one would be placed on"
        )
        remedy = (
            "Move that row's due date, or mark this envelope paid yourself, "
            "since it is fully spent."
            if spent else
            "Move that row's due date, or add the unspent amount to a later "
            "paycheck's envelope yourself."
        )
    nowhere = (
        "there is no row for it to carry into"
        if spent else "its unspent budget has nowhere to roll"
    )
    return f"{blocked_by}, so {nowhere}.  {remedy}"


def _target_bases(
    sources: "list[Transaction]",
    targets: "dict[int, _TargetResolution]",
    basis: AmountBasis,
) -> "dict[int, Decimal]":
    """Return what each definition's destination row stands at before the batch.

    The "before" of each actionable destination, priced in ONE ask per
    kind (plan step plan#4093, ruling plan#4123: a caller prices a set): the
    preview writes nothing, so no destination's figure can move while
    another's is read.  Keyed by definition since plan step ``balance:X-ax``,
    one destination per definition (:func:`_envelope_plans`), where it was
    keyed by source and priced one row once per source rolling into it.

      * ``TOP_UP`` -- what the existing row's amount RESOLVES to, through the
        amount model's set door (plan step X-au-c2b; it was that row's
        ``estimated_amount`` COLUMN, which a derived row does not carry),
        money an earlier batch carried into it included.
      * ``GENERATE`` -- what the row the engine would generate there resolves
        to (plan step X-bp, plan#2700, an edge case decided under ruling
        R-BAL207).  The mutating path links to the FIRST row
        ``generate_for_template`` creates in the target
        (``_execute._resolve_or_create_target_row``), which keeps its own
        price, and the decision's ``generated`` is what that row
        carries (``recurrence_engine.rows_to_generate_in_period``, the
        engine's own derivation, in creation order) -- so the preview's
        "before" and the row's own amount name the same figure.  It read the
        template's ``default_amount`` until then, the NEWEST stated price: a
        price scheduled after the target paycheck made the preview promise a
        figure the execution never reached.

        **Rule 3, the rule that prices that row.**  A generated row declares
        its definition (``DerivedRowFields.amount_ownership``), and the
        amount model prices such a row by its definition's series on the
        row's own due date unless a salary profile names the definition
        (``cash_ledger.amount_rule``).  A salary-linked definition is the one
        state where the two rules could part, and both refuse there:
        ``stated_prices`` refuses a definition that does not own its amount
        (``AmountUnresolvable``), and rule 2 refuses an EXPENSE row
        (``salary_row_pricing.salary_net_for``), which an envelope's row is
        because every door refuses an envelope to an income definition.
        Asked of the amount model's definition door
        (``cash_ledger.stated_prices``, ruling plan#4162), which loads what it
        reads.
      * ``CREATE`` / ``MOVE`` -- ``Decimal("0")``: a fresh row has no amount
        of its own and is worth what rolls into it, and an empty one that
        moves is worth nothing before the batch by what makes it empty
        (``_context._empty_rows``).

    Args:
        sources: The batch's envelope rows, whose definitions the ``GENERATE``
            arm prices.
        targets: Where each definition's carries land, by definition id.
        basis: The request's amount basis (``ctx.basis``).

    Returns:
        ``{definition id: base}`` for each actionable decision; a refused one
        (``AMBIGUOUS``, ``CLOSED``) is absent.

    Raises:
        AmountUnresolvable: From either door: a destination row whose rule
            cannot answer, or a definition that does not own its amount or
            whose series is empty.
    """
    definitions = {source.template_id: source.template for source in sources}
    top_ups, generated, bases = {}, {}, {}
    for definition_id, target in targets.items():
        if target.kind is _TargetKind.TOP_UP:
            top_ups[definition_id] = target.row
        elif target.kind is _TargetKind.GENERATE:
            generated[definition_id] = DefinitionDay(
                definitions[definition_id], target.generated.due_date,
            )
        elif target.kind in (_TargetKind.CREATE, _TargetKind.MOVE):
            bases[definition_id] = Decimal("0")
    recipients = amounts_by_key(top_ups.values(), basis)
    stated = stated_prices({
        ask: (
            f"The row TransactionTemplate {ask.template.id} would generate, "
            f"due {ask.on_date.isoformat()}"
        )
        for ask in generated.values()
    })
    bases.update(
        {key: recipients[row.id] for key, row in top_ups.items()}
    )
    bases.update({key: stated[ask] for key, ask in generated.items()})
    return bases


def _date_fields(carried: _CarriedDate | None) -> "dict[str, object]":
    """Return the plan fields a carried date states.

    Args:
        carried: The row's carried date, or ``None`` for a row whose date the move
            does not write.

    Returns:
        ``CarryForwardPlan`` fields: its date, and its refusal if it has one.
    """
    if carried is None:
        return {}
    if carried.refusal is None:
        return {"due_after": carried.due}
    return {
        "due_after": carried.due,
        "blocked": True,
        "block_reason_code": BLOCK_NOWHERE_TO_LAND,
        "block_reason": f"Carrying it is refused: {carried.refusal}",
    }


def _build_discrete_plan(
    source_txn: Transaction, budget: Decimal, carried: _CarriedDate | None,
) -> CarryForwardPlan:
    """Plan for a discrete (non-envelope) row: defer whole.

    A row of a recurring definition never blocks: the relaxed partial unique
    index allows the moved row to coexist with any rule-generated sibling in
    the target period, and a payback has no template constraint at all.  A
    placed row is re-placed, and can have nowhere to land
    (:func:`._context._discrete_dates`).

    Args:
        source_txn: The row that would move whole.
        budget: What its amount resolves to, the figure the modal names,
            priced with the batch's other figures
            (:func:`preview_carry_forward`).
        carried: Its carried date, or ``None`` for a row whose date the move leaves.
    """
    return CarryForwardPlan(
        item=source_txn,
        kind=PLAN_KIND_DISCRETE,
        budget=budget,
        **_date_fields(carried),
    )


def _build_transfer_plan(
    item: TransferLeg, budget: Decimal, carried: _CarriedDate | None,
) -> CarryForwardPlan:
    """Plan for a transfer: move whole.

    The mutating path delegates to ``transfer_service.update_transfer``
    which moves the parent and both legs together.  A placed transfer is
    re-placed there and can have nowhere to land
    (:func:`._context._transfer_dates`); the target period's ownership and
    ``is_override`` are both already validated upstream.

    **The subject is the TRANSFER since plan step balance:X-bi-6-4c-2**, and
    two things follow.  Its figure is the parent's amount (the set door
    values a leg as its transfer, ruling **plan#1983**), which is what
    ``resolve_transaction_amount`` answered for either shadow on every
    door-written state: a derived shadow delegated to exactly that
    (``cash_ledger``'s TRANSFER rule, deleted since), and an owner-priced one
    held an OWN copy of the parent's figure that ``transfer_service._amount``
    kept equal (Transfer Invariant 3) -- so the figure did not move (the
    2026-09-25 clone grade replayed 95 transfer plans: every figure equal).
    Its label is its FROM side's
    (:attr:`~app.services.transfer_legs.TransferLeg.name`, "Transfer to
    <account>"), stated here where it was whichever shadow the context's
    unordered query returned first (finding **BAL-546**, a DECLARED display
    change): money leaving is what a carry-forward confirms, as the
    dashboard's bills and the Spending report draw a transfer from the side
    its money leaves (``transfer_legs.expense_legs``).

    Args:
        item: The transfer's FROM-side leg (:func:`preview_carry_forward`
            builds it with ``transfer_legs.leg_of``); its ``transfer`` is
            what would move.
        budget: What the transfer's amount resolves to, the figure the modal
            names, priced with the batch's other figures.
        carried: Its carried date, or ``None`` for a transfer whose date the move leaves.
    """
    return CarryForwardPlan(
        item=item,
        kind=PLAN_KIND_TRANSFER,
        budget=budget,
        **_date_fields(carried),
    )


def _build_payoff_plan(
    item: TransferLeg, budget: Decimal, put_off: transfer_service.PayoffMove,
) -> CarryForwardPlan:
    """Plan for a card's payoff row: cancelled where it is, the target's own row asks.

    Ruling **plan#4909** (developer 2026-12-19), "Always one row": a paycheck
    holds one payoff row, so the one carried is cancelled, and so is each unpaid
    one before the target.  The transfer door makes that decision and acts on it
    (``transfer_service._payoff_move``), and this says it in the door's words.

    Args:
        item: The payoff row's FROM-side leg (:func:`preview_carry_forward`
            builds it with ``transfer_legs.leg_of``); its ``transfer`` is the
            payoff row.
        budget: What the payoff row's amount resolves to, the figure the modal
            names, priced with the batch's other figures.
        put_off: What the door will do with it.
    """
    blocked = {
        "blocked": True,
        "block_reason_code": BLOCK_EARLIER_PAYCHECK,
        "block_reason": put_off.says,
    } if put_off.refused else {"payoff_says": put_off.says}
    return CarryForwardPlan(
        item=item,
        kind=PLAN_KIND_PAYOFF,
        budget=budget,
        **blocked,
    )
