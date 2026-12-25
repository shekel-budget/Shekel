"""Shared setup and target-row helpers for the carry-forward service.

Both the mutating path (``carry_forward_unpaid`` in ``_execute``) and the
read-only path (``preview_carry_forward`` in ``_preview``) start from the
same validated periods and four-way-partitioned source items -- envelopes whose
money carries over, envelopes whose money goes back to checking, discrete rows
and TRANSFERS -- produced once here so the two paths can
never diverge.  The envelope target-row
lookup and the "finalised target" reasoning also live here so the
preview (which predicts) and the execution (which acts) reason about the
target canonical row from a single source of truth, and so does the date a
carried row is left with (:func:`_discrete_dates`, :func:`_transfer_dates`).
"""

import enum
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy.orm import selectinload

from app import ref_cache
from app.enums import LeftoverAnswerEnum
from app.exceptions import NotFoundError
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import transfer_service
from app.services.card_today import today_on_a_card
from app.services.cash_ledger import AmountBasis, amount_basis
from app.services.generation_schedule import GenerationSchedule
from app.services.loan_ledger import LoanCalendars
from app.services.one_off import (
    PlacedDates,
    RowToMove,
    another_row_answers,
    dates_after_move,
    day_answered,
    holds_a_row_in,
)
from app.services.pay_calendar import DerivedPeriod
from app.services.repeating_row_move import repeating_date_after_move
from app.utils.balance_predicates import is_projected_clause
from app.utils.due_days import day_on_a_card

if TYPE_CHECKING:  # pragma: no cover - typing only
    # For the annotation alone: the classifier reaches the engine through a
    # deferred import (``_classify_leftover_target`` says why).
    from app.services.recurrence_engine import DerivedRowFields


@dataclass(frozen=True)
class _CarryForwardContext:  # pylint: disable=too-many-instance-attributes
    """Internal: validated periods + partitioned source rows.

    Built by ``_build_carry_forward_context``; consumed by both
    ``carry_forward_unpaid`` and ``preview_carry_forward`` so the two
    paths see exactly the same partition (DRY: the partition logic
    lives once).

    Pylint: ``too-many-instance-attributes`` (10/7) -- these ten ARE one
    carry-forward request: the two validated periods, who and which scenario
    they belong to, the four-way partition of what it acts on, the
    pay-period schedule the envelope branch resolves against, and the amount
    basis it prices through.  Splitting them
    would put one request's facts in two objects both paths must then keep in
    step, which is the coupling this value exists to remove.  Mirrors the
    :class:`~app.services.recurrence.ResolvedRecurrence` precedent.
    """

    # Typed since plan step balance:X-bi-7b, where they were ``object`` with
    # the type in a comment: the re-placing arm reads ``start_date`` off both.
    source_period: DerivedPeriod
    target_period: DerivedPeriod
    user_id: int
    scenario_id: int
    # The source period's still-Projected TRANSFERS, in id order (plan step
    # balance:X-bi-6-4c-2).  It was ``shadow_txns``, the transfers' SHADOW
    # rows, which the two paths de-duplicated back to transfers by
    # ``transfer_id`` -- walking the parents is ruling R-BAL86's own words.
    transfers: List[Transfer]
    # The source period's rows, partitioned, each in id order (leaf 5c-2c-2).
    # An envelope is one of the first two by what its own paycheck does with its
    # money left over (``Transaction.leftover_outcome_id``, step#6530).
    envelope_txns: List[Transaction]
    returning_txns: List[Transaction]
    discrete_txns: List[Transaction]
    # The owner's pay-period schedule, its write window narrowed to the ONE
    # target period, resolved once for the whole request (plan step R4b-1).
    # Every envelope row asks the recurrence engine the same question about
    # the same target, and building this per row would repeat the schedule
    # query -- and the forward occurrence walk -- once per row.
    schedule: object  # GenerationSchedule
    # The request's amount basis (plan step X-au-c2b), for the same reason and
    # on the same terms.  The preview prices every row through it: the figures
    # the modal names are what each row's amount RESOLVES to, rather than the
    # column a derived row does not carry.  The execution links rows without
    # pricing one (plan step balance:X-ax), and asks it only whether a row that
    # states ``$0.00`` is worth that (:func:`_empty_rows`).  Pinned to
    # ``user_id`` / ``scenario_id`` above, so it is those two facts in the form
    # the amount model takes them.
    basis: AmountBasis


def _partition(
    rows: "Iterable[Transaction]",
) -> "tuple[List[Transaction], List[Transaction], List[Transaction]]":
    """Sort the source paycheck's rows by what a carry does with each.

    Args:
        rows: Its projected rows, in the order the modal lists them.

    Returns:
        ``(envelopes, returning, discrete)``: those that roll on, those whose
        money goes back to checking, and those that move whole.
    """
    goes_back = ref_cache.leftover_answer_id(LeftoverAnswerEnum.BACK_TO_CHECKING)
    envelopes: List[Transaction] = []
    returning: List[Transaction] = []
    discrete: List[Transaction] = []
    for txn in rows:
        if not txn.tracks_purchases:
            discrete.append(txn)
        elif txn.leftover_outcome_id == goes_back:
            # What this paycheck does with money left over, the owner's choice
            # for it first and else the item's setting (step#6530).  It closes
            # at what was spent and carries nothing, untouched or not.
            returning.append(txn)
        else:
            # Envelope ROLLOVER links the row to its definition's next-period
            # row, which the unspent leftover rolls into: a RECURRING
            # definition's canonical
            # (created via recurrence_engine.generate_for_template) or, where
            # the rule names no row there, a fresh override row; a RULE-LESS
            # definition's placed row there, or one PLACED for it through
            # ``one_off.place_row_of`` (ruling **R-BAL44**, plan step
            # balance:X-bi-7b leaf 7b-3).  Plan step X-bi-7a keyed this on
            # ``recurs`` -- a rule-less envelope moved WHOLE -- because a
            # second row of a rule-less definition contradicted R-BAL20's
            # *one placed occurrence*; R-BAL24 amended that to *its placed
            # rows*, one per paycheck, and a rule-less envelope carried whole
            # into a paycheck already holding its sibling collided on the
            # occurrence index (finding **BAL-496**).  So the rollover is
            # every ENVELOPE OF A DEFINITION's, and every row names one
            # (``Transaction.recurs`` says why).  A LEGACY link-less envelope
            # fell through to the discrete branch and moved WHOLE with its
            # entries until the family's cutover (``X-bi-7d-2``) minted
            # every one a definition.  It reaches the one accessor rather
            # than restating the definition's answer beside it (plan step
            # balance:X-bi-1, ruling R-IZ).
            envelopes.append(txn)
    return envelopes, returning, discrete


def _build_carry_forward_context(source_period_id, target_period_id,
                                 scenario_id, balance_ctx):
    """Validate periods, query projected source rows, four-way partition.

    Pure read-only setup shared by ``carry_forward_unpaid`` (mutating)
    and ``preview_carry_forward`` (read-only).  Raises ``NotFoundError``
    if either period is missing or not the calendar owner's -- both
    callers want the same security response (404 at the route layer).

    The same-period short-circuit (``source == target``) returns an
    empty partition so callers can no-op cleanly without special
    casing in the loops.

    **Both periods are ANSWERED BY THE CALENDAR, and that is what makes the
    ownership check structural** (pay-calendar plan step C2-f3c).  Each was a
    ``db.session.get(PayPeriod, ...)`` followed by a hand-written
    ``row.user_id != user_id`` comparison -- correct, but a comparison a later
    edit could drop, and one this module had to remember to write twice.  A
    calendar is one owner's whole schedule and nothing else, so a period id
    belonging to anybody else is simply not in it: "no such period" and "not
    yours" are the same answer here because they are the same question, which
    is the project's 404-for-both security rule expressed as a lookup rather
    than as a guard.  It also drops two queries from every carry-forward
    render.

    Args:
        source_period_id: pay_period.id to carry forward FROM.
        target_period_id: pay_period.id to carry forward TO.
        scenario_id: scenario filter (mirrors the mutating path).
        balance_ctx: The request's
            :class:`~app.services.balance_at.BalanceContext`, opened once by
            the route.  It carries the owner, so no ``user_id`` rides beside
            it -- two spellings of one fact with nothing reconciling them is
            the shape ruling P54 rejected -- and its calendar answers both
            period lookups.  **It took the calendar itself until plan step
            R7d-c-1**, which moved the derivation onto the pass so the value
            the recurrence prediction resolves against and the value that
            answers these lookups cannot be two different schedules.

            **The SCENARIO still rides beside it, and that is deliberate
            rather than an oversight the owner sentence above covers** -- an
            adversarial review of R7d-c-1 read the two claims together and was
            right to.  *scenario_id* is what this operation carries forward
            WITHIN; the pass pins the owner's BASELINE.  Today every caller
            passes ``balance_ctx.scenario_id`` and the two are the same value,
            so :meth:`~app.services.balance_at.BalanceContext.amounts` would
            answer the *basis* below identically -- but it would answer it for
            the BASELINE whatever this argument said, which is a different
            rule silently substituted.  The same pairing the recurrence
            engines already take (``scenario_id`` beside a
            ``GenerationSchedule``), and collapsing it is a decision about
            what a non-baseline carry-forward MEANS rather than a rename.

    Returns:
        _CarryForwardContext.

    Raises:
        NotFoundError: if either period is missing or not the calendar
            owner's.
    """
    user_id = balance_ctx.user_id
    calendar = balance_ctx.calendar()

    source = calendar.period_by_id(source_period_id)
    if source is None:
        raise NotFoundError(f"Source pay period {source_period_id} not found.")

    target = calendar.period_by_id(target_period_id)
    if target is None:
        raise NotFoundError(f"Target pay period {target_period_id} not found.")

    # ONE schedule for the whole request, its window narrowed to the target
    # period the envelope rollovers write into (plan step R4b-1).  Every
    # envelope row asks the recurrence engine the same question about the same
    # target; building this per row would repeat the forward occurrence walk
    # once per row.  It is built from the pass the route already opened, so
    # the request holds ONE derivation of the owner's schedule rather than
    # the two plan ledger row **P68** measured.
    schedule = GenerationSchedule.for_period_ids(
        balance_ctx, {target.period_id},
    )
    # ONE basis for the whole request, on the same terms as the schedule above:
    # every envelope row is priced against the same owner and scenario, and it
    # resolves nothing until the first row asks.  Built OVER the pass's pricer
    # (plan step salary:C12) under the CARRIED scenario, which is why it is not
    # ``balance_ctx.amounts()`` -- see the docstring on *scenario_id*.
    # Its loan calendars are its own, as its pricer's memo was before plan step
    # recurrence:R25: the pass's are private to it, with no accessor that
    # would hand out a memo keyed by a bare loan id (BalanceContext).
    #
    # **It holds the pass's price of a card's worked-out payment** (task#2859),
    # so the preview names the row's figure as it stands before the press: a
    # payoff row is cancelled at that figure (ruling#4909), and a scheduled
    # one is priced by its new date once moved.  That answer is the
    # pass's scenario's, so the deriver itself refuses a row of any other
    # (``balance_at._card_payment_doors.card_payment_price``): what a card's
    # payment means in a carried non-baseline scenario is the same undecided
    # question the docstring names.
    basis = amount_basis(
        balance_ctx.paychecks(), scenario_id, LoanCalendars(),
        card_payments=balance_ctx.amounts().card_payments,
    )

    if source_period_id == target_period_id:
        return _CarryForwardContext(
            source_period=source,
            target_period=target,
            user_id=user_id,
            scenario_id=scenario_id,
            transfers=[],
            envelope_txns=[],
            returning_txns=[],
            discrete_txns=[],
            schedule=schedule,
            basis=basis,
        )

    # Routed through ``is_projected_clause`` (D6-09 / MED-02) so the
    # source-period projected-only query and the two discrete bulk UPDATEs
    # (rows of a recurring definition, and the rest) share one definition of
    # the rule with every other Projected SQL filter.  A transfer is not a
    # row here: it is loaded below and moves whole, both sides with it.
    projected_txns = (
        db.session.query(Transaction)
        .options(selectinload(Transaction.leftover_choice))
        .filter(
            Transaction.pay_period_id == source_period_id,
            Transaction.scenario_id == scenario_id,
            is_projected_clause(Transaction),
            Transaction.is_deleted.is_(False),
        )
        # ORDERED, as the transfers below are: the modal lists the rows in
        # this order, so an unordered read could move them between the modal
        # and its redraw.  What the batch writes does not depend on it, only
        # which row a refusal names first.
        .order_by(Transaction.id)
        .all()
    )

    envelope_txns, returning_txns, discrete_txns = _partition(projected_txns)

    # The source period's TRANSFERS, walked as transfers (plan step
    # balance:X-bi-6-4c-2; ruling R-BAL86: carry-forward walks
    # ``budget.transfers``).  The same four clauses the rows take, asked of the
    # PARENT -- whose period, scenario, status and soft-delete a shadow only
    # copied (Transfer Invariant 3) -- plus the owner, which the period already
    # implies and a transfer states directly.  ORDERED, which the shadow query
    # this replaced was not: the modal listed the transfers in whatever order
    # it returned their shadows and labelled each by whichever shadow came
    # first (finding **BAL-546**).  The loads are what the two paths read off a
    # transfer besides its price, which the amount model loads for itself
    # (step#4093, ruling#4121): the endpoints the preview's
    # label is composed from, and the definition and paycheck the execution's
    # move reads (``Transfer.recurs`` decides its flag, and a placed transfer's
    # re-placed date is measured from its paycheck's start).
    transfers = (
        db.session.query(Transfer)
        .options(
            selectinload(Transfer.template),
            selectinload(Transfer.pay_period),
            selectinload(Transfer.from_account),
            selectinload(Transfer.to_account),
        )
        .filter(
            Transfer.user_id == user_id,
            Transfer.pay_period_id == source_period_id,
            Transfer.scenario_id == scenario_id,
            is_projected_clause(Transfer),
            Transfer.is_deleted.is_(False),
        )
        .order_by(Transfer.id)
        .all()
    )

    return _CarryForwardContext(
        source_period=source,
        target_period=target,
        user_id=user_id,
        scenario_id=scenario_id,
        transfers=transfers,
        envelope_txns=envelope_txns,
        returning_txns=returning_txns,
        discrete_txns=discrete_txns,
        schedule=schedule,
        basis=basis,
    )


def _a_bill_in_the_target(row: Transaction, ctx: _CarryForwardContext) -> bool:
    """Whether *row*'s item is "Unpaid until paid" in the paycheck carried into.

    The setting is dated (step#6530), so an envelope here can be a bill there.

    Args:
        row: A row of the item.
        ctx: The batch's context.

    Returns:
        ``True`` where the item's rows in the target are bills.
    """
    return not row.template.leftover_setting.is_envelope_on(
        ctx.target_period.start_date,
    )


def _card_today(row: Transaction, ctx: _CarryForwardContext) -> "date | None":
    """Return the owner's day where a card will count *row* from its date, else ``None``.

    Asked of the row as the TARGET paycheck has it: no card counts an envelope
    from its date, and an item can be an envelope there or a bill
    (:func:`_a_bill_in_the_target`).

    Args:
        row: The row carried, or one of the item a row is written for.
        ctx: The batch's context.

    Returns:
        :func:`~app.services.card_today.today_on_a_card`'s answer.
    """
    return today_on_a_card(
        row.account, is_envelope=not _a_bill_in_the_target(row, ctx),
    )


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

    **Two refusals**, each a whole batch's.  The target already holds a row of the
    definition (``one_off.holds_a_row_in``, R-BAL24), found by 7b-3's adversarial
    review.  Or another row takes the day (``one_off.another_row_answers``), and an
    item is due once a day.
    A row keeping its date takes what it took, so only a row the batch re-dates
    is asked, and only a re-dated row's new day counts against the rows after it: a
    cleared cadence's survivors can share a paycheck, and on a card two dated ahead
    would follow it onto one day.

    Args:
        ctx: The batch's context (:func:`_build_carry_forward_context`).

    Returns:
        ``{row id: its carried date}``, for the placed rows of
        ``ctx.discrete_txns`` and its repeating rows on a card (**ruling#2991**:
        ``repeating_row_move``, refused by nothing, since it answers the occurrence
        it answered).  No other row's date is the move's to write: a recurring
        definition's off a card is its rule's.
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
                refusal = _day_is_answered(due, _DATE_ONE_OF_THE_TWO)
            taken.add((row.template_id, due))
        carried[row.id] = _CarriedDate(due, refusal, dates)
    return carried


def _transfer_dates(ctx: _CarryForwardContext) -> "dict[int, _CarriedDate]":
    """Return each placed transfer the batch moves: its date, and what refuses it.

    What ``transfer_service.update_transfer`` will do to each, for the preview to say
    before the press: the door decides the dates itself (ruling **R-BAL96**), so the
    batch's own loop asks nothing here.  It asks the same three producers
    (``transfer_service.transfer_dates_after_move``, ``another_transfer_answers`` and
    ``meets_an_undated_sibling``) and counts a re-dated transfer's new day against the
    ones after it, as the door's flush makes it do.  Two that leave one paycheck
    together with no day are caught by that day, today's or the new paycheck's first.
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
    taken: "set[tuple[int, date]]" = set()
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
            transfer, ctx.target_period, transfer.to_account,
        )
        due = dates.shown_in(ctx.target_period.start_date)
        refusal = None
        re_dated = due != transfer.due_date
        if re_dated and (
            (transfer.transfer_template_id, due) in taken
            or transfer_service.another_transfer_answers(transfer, due)
        ):
            refusal = _day_is_answered(due, _MOVE_ONE_OF_THE_TWO)
        elif transfer_service.meets_an_undated_sibling(
            transfer, dates, ctx.target_period,
        ):
            refusal = (
                "that paycheck already holds another transfer of that item with no "
                f"due date.  {_MOVE_ONE_OF_THE_TWO}"
            )
        if re_dated:
            taken.add((transfer.transfer_template_id, due))
        carried[transfer.id] = _CarriedDate(due, refusal)
    return carried


#: What clears a refused day for a row.  A date that has passed stays through the
#: batch, and leaves the day free if it was the other row's.
_DATE_ONE_OF_THE_TWO = "Date one of the two on a day that has passed, then try again."
#: What clears it for a transfer, whose date into a card always follows
#: (ruling#2976), so no date typed ahead of the batch would stand.  A date typed beside
#: its own move does.
_MOVE_ONE_OF_THE_TWO = (
    "Move one of the two by its own edit, typing a date beside the move, then "
    "try again."
)


def _day_is_answered(day: date, remedy: str) -> str:
    """Return the clause refusing a move onto *day*, which another row answers.

    Args:
        day: The day the move would date the row.
        remedy: What clears it for this kind of row.

    Returns:
        The clause, naming the day and what the owner can do about it.
    """
    return (
        f"another row of that item is already due on {day.isoformat()}, the day "
        f"the move would date it.  {remedy}"
    )


def _target_canonical_rows(source_txn, target_period_id, scenario_id, *,
                           include_deleted):
    """Return the target period's rows for *source_txn*'s template+scenario.

    Single-sources the ``(template_id, pay_period_id, scenario_id)``
    target lookup so the preview and the execution can never query
    different rows.  The preview path passes ``include_deleted=True``
    (it must distinguish "no row at all" from "only soft-deleted rows",
    a known engine-skip condition); the mutating path passes
    ``include_deleted=False`` (it rolls into a live row).

    Args:
        source_txn: The source transaction; its ``template_id`` is read.
        target_period_id: The ``budget.pay_periods.id`` the canonical lives
            in.  An id rather than a period since pay-calendar plan step
            C2-f3c: it is the only thing this ever read off one.
        scenario_id: Scenario filter for the lookup.
        include_deleted: When False, soft-deleted rows are excluded in
            SQL (the mutating path); when True, they are returned so the
            caller can inspect them (the preview path).

    Returns:
        A list of matching Transaction rows.
    """
    query = db.session.query(Transaction).filter(
        Transaction.template_id == source_txn.template_id,
        Transaction.pay_period_id == target_period_id,
        Transaction.scenario_id == scenario_id,
    )
    if not include_deleted:
        query = query.filter(Transaction.is_deleted.is_(False))
    return query.all()


def _is_finalised(target_row):
    """True if *target_row* cannot receive a carry.

    A row is finalised when it has no status or an immutable one (Paid,
    Received, Cancelled).  Its money is already spoken for, so
    nothing rolled into it would be budget still to spend; both the preview
    and the mutating path look past it by this one rule.
    """
    return target_row.status is None or target_row.status.is_immutable


def _leftover_recipient(mutable):
    """Return which of *mutable* receives the leftover, or None to refuse.

    **One paycheck may legitimately hold more than one generated row since plan
    step R17**, so "more than one mutable row" stopped being proof of
    corruption.  A row answers an OCCURRENCE of its template's cadence and the
    unique index is keyed on that
    (``idx_transactions_template_scenario_occurrence``); a cadence that names
    one paycheck twice -- a monthly bill at a pay cadence of 30 days or more, a
    weekly one since plan step R8-b made weekly rules authorable -- now stores
    both rows instead of being refused.  Measured on the developer's own
    templates: at ``cadence_days`` 30 two of them repeat a paycheck, at 31
    eleven of them do across 12 paychecks.

    **The earliest occurrence receives the leftover** (developer ruling,
    2026-08-28): the unspent money is rolling into the paycheck to meet the
    next obligation, and the next obligation is the first occurrence in it.

    **Genuine ambiguity still refuses**, and it is the state the guard was
    written for: two rows answering the SAME occurrence, or a repeating item's
    row that answers none beside any other, are states no cadence produces and
    no pass should guess at.  Refusing there is what the old
    ``len(mutable) > 1`` test meant when the index made every multi-row
    paycheck corrupt.  A one-time row nobody gave a day is told apart by the
    day it is due (:func:`~app.services.one_off.day_answered`).

    Args:
        mutable: The target period's rows that can still receive a carry --
            non-deleted and not finalised, as
            :func:`_classify_leftover_target` selects them.

    Returns:
        The row to carry into, or ``None`` when there is none to choose (an empty
        period) or the choice cannot be made honestly.
    """
    if not mutable:
        return None
    if len(mutable) == 1:
        return mutable[0]
    # **An OVERRIDE row disqualifies the whole tie-break**, and an adversarial
    # review of plan step R17 is why this is stated rather than assumed.  The
    # developer ruled the earliest occurrence among rows a CADENCE names; a row
    # the owner moved into this paycheck through the PATCH door is not one of
    # those -- it carries ``is_override = True`` and its own earlier
    # ``occurs_on``, so an occurrence tie-break would select it over the
    # paycheck's own canonical, and which of the two the owner means the
    # unspent money for is a guess.  (A carry writes nothing on the row it
    # lands in since plan step balance:X-ax, so the figure the owner typed was
    # never at risk after it; until then the caller wrote over it.)  The old
    # ``len(mutable) > 1`` guard
    # refused that, and nothing in the 2026-08-28 ruling asked for it to stop.
    # Only the OWNER's acts and a fresh CREATE row set the flag now: a carry
    # set it on its target until that step, which made a second envelope of
    # one definition read its own batch as ambiguous (finding#4553).
    # Permitting that sibling is the entire reason both indexes are partial on
    # ``is_override = FALSE``, so it is the more reachable producer of a
    # multi-row target, not the rarer one.
    if any(row.is_override for row in mutable):
        return None
    occurrences = [day_answered(row) for row in mutable]
    if any(day is None for day in occurrences):
        return None
    if len(set(occurrences)) != len(occurrences):
        return None
    return min(mutable, key=day_answered)


def _states_and_records_nothing(row: Transaction) -> bool:
    """Whether *row* states `$0.00` as its own amount and records no money.

    The half of :func:`_empty_rows`' question a row answers by itself.  An
    amount of its OWN: a row its definition prices at `$0.00` is worth whatever
    that price becomes, so it is not one.

    Args:
        row: A still-projected envelope row.

    Returns:
        ``True`` when both hold.
    """
    return (
        row.amount_ownership.figure == Decimal("0") and not row.entries
    )


def _line_beside_the_bill(rows: "Iterable[Transaction]") -> "Transaction | None":
    """Return the row of a bill's paycheck where carried money already waits.

    The line an earlier carry made there: it states `$0.00` of its own, holds no
    purchase, and answers no occurrence of the schedule.  A bill typed down to
    `$0.00` answers one, so it is not taken.  A rule-less definition holds one
    row a paycheck, whether or not it was given a day, so its `$0.00` row is the
    one.

    Args:
        rows: The definition's open rows there.

    Returns:
        The row, the oldest where a carry and a move left two, or ``None``.
    """
    return min(
        (
            row for row in rows
            if _states_and_records_nothing(row)
            and (row.occurs_on is None or not row.recurs)
        ),
        key=lambda row: row.id, default=None,
    )


def _empty_rows(
    envelope_txns: "Iterable[Transaction]", worth: "Mapping[int, Decimal]",
) -> "dict[int, Transaction]":
    """Return the row of each definition that is EMPTY, which a carry may move.

    A row is empty when it states `$0.00` of its own, records nothing and is
    worth `$0.00`, so nothing carried into it is left either
    (**ruling#4902**).  It exists only to be pointed at by the spent envelope
    before it (**ruling#3976**), so closing it records nothing, and a
    carry that would otherwise create a row takes this one along instead
    (``_TargetKind.MOVE``).

    Args:
        envelope_txns: The batch's envelope rows, in the context's order.
        worth: What each row's amount RESOLVES to, carried money included, by
            row id; read only for a row :func:`_states_and_records_nothing`
            admits, so it need hold no other.

    Returns:
        ``{definition id: row}``, the FIRST in order where a definition has
        several: one row is enough to carry into, and the rest close.
    """
    empty: "dict[int, Transaction]" = {}
    for row in envelope_txns:
        if _states_and_records_nothing(row) and worth[row.id] == Decimal("0"):
            empty.setdefault(row.template_id, row)
    return empty


class _TargetKind(enum.Enum):
    """Where an envelope rollover's unspent leftover lands in the target.

    Computed once by :func:`_classify_leftover_target` (read-only) and
    consumed by both the preview (to describe) and the execution (to
    act), so the destination decision lives in exactly one place and the
    two paths can never drift.
    """

    TOP_UP = "top_up"        # a mutable row exists -> carry into it
    GENERATE = "generate"    # empty + active template -> engine creates canonical
    CREATE = "create"        # no usable row -> a fresh override row (recurring)
    #                          or a row placed for the definition (rule-less);
    #                          beside the bill, where the item is one there
    MOVE = "move"            # CREATE, but the batch holds an empty row -> it moves
    AMBIGUOUS = "ambiguous"  # >1 mutable row, unresolvable -> refuse
    CLOSED = "closed"        # a rule-less definition's one row here has closed,
    #                          or is a bill, which no money joins


@dataclass(frozen=True)
class _TargetResolution:
    """The destination decision for one envelope leftover rollover.

    Read-only output of :func:`_classify_leftover_target`.  **A decision and
    no figure** (step#4093, ruling#4123): it carried ``base``,
    the destination's amount before the carry, priced here one destination at
    a time, which only the preview read.  The preview prices every destination
    it describes as one set (``_preview._target_bases``), and the execution
    prices none (plan step balance:X-ax).

    Attributes:
        kind: One of the :class:`_TargetKind` outcomes.
        row: The row to carry into for ``TOP_UP``; the empty source row that
            moves, and that the definition's other envelopes carry into, for
            ``MOVE``; for ``CLOSED``, the target's row of the definition where
            that is the arm that fired, finalised or an open bill, and ``None``
            where a row elsewhere answers the day a row there would take
            (*taken_day*; the callers word the refusal by which); ``None``
            otherwise.
        generated: For ``GENERATE``, what the FIRST row the engine would
            create in the target carries
            (``recurrence_engine.rows_to_generate_in_period``, in creation
            order): the row the execution links to, so the preview prices it.
            ``None`` otherwise.
        beside_a_bill: Whether the item is a bill in the target, so the money
            waits there on a line of its own.
        taken_day: For ``CLOSED``, the day a row elsewhere answers.
    """

    kind: _TargetKind
    row: Optional[Transaction] = None
    generated: Optional["DerivedRowFields"] = None
    beside_a_bill: bool = False
    taken_day: Optional[date] = None


def _placed_dates(
    source_txn: Transaction, ctx: _CarryForwardContext,
) -> PlacedDates:
    """Return what a rule-less definition's new row holds in the target.

    No day given, so it is due on the target's first day, or, for a bill on a card,
    today once that paycheck has started.

    Args:
        source_txn: An envelope of the definition.
        ctx: The batch's context.

    Returns:
        Its :class:`~app.services.one_off.PlacedDates`.
    """
    return PlacedDates(None, _card_today(source_txn, ctx))


def _dates_of_the_empty_row(
    empty: Transaction, ctx: _CarryForwardContext,
) -> PlacedDates:
    """Return what a rule-less definition's EMPTY row holds, moved to the target.

    The day its owner gave, or none.  **As a bill on a card it is dated no earlier
    than today**: it is there to hold carried money, and one dated before a balance
    entered since would be read as already in it (``due_days.day_on_a_card``).

    Args:
        empty: The empty row (:func:`_empty_rows`).
        ctx: The batch's context.

    Returns:
        Its :class:`~app.services.one_off.PlacedDates`.
    """
    today = _card_today(empty, ctx)
    given = empty.stated_due_date
    return PlacedDates(None if given is None else day_on_a_card(given, today), today)


def _day_another_row_answers(
    source_txn: Transaction, ctx: _CarryForwardContext,
    empty: "Transaction | None",
) -> "date | None":
    """Return the day a rule-less definition's row in the target would meet another's.

    An item is due once a day (``one_off.day_answered``), and a live row of the
    definition may take that day already from another paycheck: the source itself,
    dated there by its owner, or a sibling.  *empty* is asked as the row it is: one
    that keeps its day, as a row whose owner gave one does
    (:func:`_dates_of_the_empty_row`), takes no new day to collide on.

    Args:
        source_txn: An envelope of the rule-less definition.
        ctx: The batch's context.
        empty: The definition's empty row, which would move, or ``None`` where
            a row would be placed.

    Returns:
        The day the write would collide on, or ``None`` where it would not.
    """
    dates = (
        _placed_dates(source_txn, ctx) if empty is None
        else _dates_of_the_empty_row(empty, ctx)
    )
    day = dates.shown_in(ctx.target_period.start_date)
    if empty is not None and day == empty.due_date:
        return None
    answered = another_row_answers(
        source_txn.template_id, ctx.scenario_id, day,
        except_row_id=None if empty is None else empty.id,
    )
    return day if answered else None


def _classify_leftover_target(
    source_txn: Transaction, ctx: _CarryForwardContext,
    empty: "Transaction | None",
) -> _TargetResolution:
    """Decide where an envelope's carry lands in the destination period.

    Pure read-only classification shared by ``carry_forward_unpaid``
    (which acts on the result) and ``preview_carry_forward`` (which
    describes it), so the destination decision lives in one place and the
    two paths can never diverge.  Both ask it ONCE per definition in a batch:
    it reads the definition, the target paycheck and the definition's empty
    row, never one source's figures, so every envelope of one definition gets
    one answer -- a fully spent one included (**ruling#3976**).

    The rule -- find a *mutable* (still-Projected) destination row to carry
    into; if none exists, create one:

      * ``AMBIGUOUS`` -- more than one mutable row matches ``(template,
        period, scenario)`` and :func:`_leftover_recipient` cannot choose
        between them honestly: they answer the same occurrence, or one of
        them answers none.  The caller refuses rather than guess which open
        row to credit.
      * ``TOP_UP`` -- one mutable row, or several answering DIFFERENT
        occurrences of a cadence that names this paycheck more than once, in
        which case the earliest occurrence receives it
        (:func:`_leftover_recipient`).
      * ``GENERATE`` -- no rows at all and the template is active in the
        destination; the recurrence engine would create the canonical,
        which the caller then links to.
      * ``CREATE`` -- otherwise (inactive template, only finalised rows,
        or only soft-deleted rows); the caller creates a fresh override
        row of no amount of its own -- or, for a RULE-LESS definition, PLACES
        a row of it in the target (ruling **R-BAL44**).
      * ``MOVE`` -- ``CREATE``'s state, where the batch is also carrying an
        EMPTY row of the definition (:func:`_empty_rows`): that row moves to
        the target and is the one carried into, so a spent envelope keeps one
        empty row however many paydays pass (**ruling#4902**).  Where the
        target has a row to take, or the engine would make one, the empty row
        closes into it like any other envelope.
      * ``CLOSED`` -- a RULE-LESS definition whose row in the target has
        FINALISED, or a row of it -- the source itself, dated by its owner
        into the target, or any sibling -- that is already due on the
        target's start (:func:`_day_another_row_answers`; the second arm
        found by 7b-3's adversarial review, which dated the source at the
        target's start and met the index).  Such a definition places ONE row
        per paycheck, due on the paycheck's start (ruling **R-BAL24**), so a
        second row there would leave the item due twice on one day; the
        leftover has nowhere to go and the caller refuses rather than guess.
        A recurring definition in the same state takes ``CREATE`` because
        its fresh row is an override answering no occurrence.  **An envelope's
        leftover takes the first day on a card too**: no card counts from an
        envelope's date (:func:`_card_today`), so **ruling#2976**
        changes neither this day nor the refusals that name it.

    **Where the item is a bill in the target, the money waits beside it on a
    line of its own and is never added to it** (step#6530's Decision, which is
    step#1101's Decision 14): `$47.90` left beside a `$100.00` bill, added, would
    have Paid record `$147.90` where `$100.00` was paid.  So the only row there
    that takes a carry is the line an earlier one made
    (:func:`_line_beside_the_bill`); every other state is ``CREATE`` or ``MOVE``,
    and ``CLOSED`` where a rule-less definition's one row there is the bill.
    The engine is not asked for a row there, since the money would not join it,
    and the line never stops it writing the bill's own
    (``_occurrence_claims.OccurrenceClaims``).

    Uses ``recurrence_engine.rows_to_generate_in_period`` (a read-only
    predictor) rather than ``generate_for_template`` (which would create
    rows), so calling this never has a side effect.  **It prices nothing**
    (step#4093, ruling#4123): the preview prices the
    destinations it describes as one set, and the execution prices none.

    Args:
        source_txn: The envelope source row being carried forward; its
            ``template`` / ``template_id`` drive the lookup.
        ctx: The batch's context.  Its scenario filters the lookup and the
            recurrence-engine prediction, and its schedule is the one the
            prediction resolves against, so the owner's schedule is not
            re-read once per definition.
        empty: The definition's empty row in this batch (:func:`_empty_rows`),
            or ``None``.

    Returns:
        _TargetResolution describing the destination decision.
    """
    # Pylint: ``import-outside-toplevel`` -- deferred import:
    # recurrence_engine and carry_forward_service sit at the same service
    # layer; the deferred form documents the one-way dependency
    # (carry-forward depends on recurrence-engine, never the reverse).
    from app.services import recurrence_engine  # pylint: disable=import-outside-toplevel

    target_id = ctx.target_period.period_id
    all_rows = _target_canonical_rows(
        source_txn, target_id, ctx.scenario_id, include_deleted=True,
    )
    non_deleted = [r for r in all_rows if not r.is_deleted]
    mutable = [r for r in non_deleted if not _is_finalised(r)]
    beside_a_bill = _a_bill_in_the_target(source_txn, ctx)

    if beside_a_bill:
        recipient = _line_beside_the_bill(mutable)
    else:
        recipient = _leftover_recipient(mutable)
        if recipient is None and mutable:
            return _TargetResolution(_TargetKind.AMBIGUOUS)
    if recipient is not None:
        return _TargetResolution(
            _TargetKind.TOP_UP, row=recipient, beside_a_bill=beside_a_bill,
        )
    # ``source_txn.template`` is never ``None`` here: the context routes a row
    # into ``envelope_txns`` only when it names a DEFINITION (recurring or
    # rule-less since ruling R-BAL44; recurring alone from plan step
    # balance:X-bi-7a).  ``rows_to_generate_in_period`` answers nothing for a
    # rule-less definition (its plan resolves to nothing), so such a
    # definition never takes GENERATE.
    generated = (
        () if non_deleted or beside_a_bill
        else recurrence_engine.rows_to_generate_in_period(
            source_txn.template, target_id, ctx.scenario_id,
            schedule=ctx.schedule,
        )
    )
    if generated:
        return _TargetResolution(_TargetKind.GENERATE, generated=generated[0])
    if not source_txn.recurs:
        if non_deleted:
            return _TargetResolution(
                _TargetKind.CLOSED, row=non_deleted[0],
                beside_a_bill=beside_a_bill,
            )
        taken = _day_another_row_answers(source_txn, ctx, empty)
        if taken is not None:
            return _TargetResolution(_TargetKind.CLOSED, taken_day=taken)
    return _TargetResolution(
        _TargetKind.CREATE if empty is None else _TargetKind.MOVE, row=empty,
        beside_a_bill=beside_a_bill,
    )
