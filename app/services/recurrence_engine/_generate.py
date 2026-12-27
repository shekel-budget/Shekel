"""
Shekel Budget App -- Recurrence Engine: filling periods that hold no row

:func:`generate_for_template`, the entry point that CREATES, and
:func:`rows_to_generate_in_period`, its one read-only mirror for callers that
need to predict it without mutating -- what each row it would create in one
period carries, which carry-forward's classifier routes on and its preview
prices (plan step X-bp) -- with :func:`occurrences_in_period`, the occurrences
the mirror reads, for a caller that has to date a row the engine will not write
(carry-forward's override row, ruling **R-R97**).

**It changes no row that is where its schedule has it** -- an existing one, in
any state, leaves its occurrence answered -- which is the difference between
this leaf and ``_maintain``: generating fills gaps, maintaining brings existing
rows back into line.  A gap can have a row waiting for it, kept on an older day
until its paycheck was added, and that row moves there
(:func:`~._pass.fill_the_line`).  Both take their derived columns from the same
:class:`~app.services.recurrence_engine._amounts.DerivedRowFields`, so a new
one is written on a created row and kept current on a maintained one from the
same edit.
"""
import logging

from app.extensions import db
from app.models.transaction import Transaction
from app.services._occurrence_claims import occurrences_to_write
from app.services._template_rows import row_selector_for
from app.services.card_row_dates import RowDating, re_date_a_bill
from app.services.recurrence import price_series_at
from app.services.recurrence_engine._pass import fill_the_line
from app.services.recurrence_engine._amounts import _derive_row_fields
from app.services.recurrence_engine._plan import resolve_generation_plan
from app.utils.log_events import (
    BUSINESS,
    EVT_RECURRENCE_GENERATED,
    log_event,
)

logger = logging.getLogger(__name__)



def generate_for_template(
    template, schedule, scenario_id, effective_from=None, *, only_place=None,
):
    """Generate transactions for a template across a pay-period window.

    This is the main entry point.  It:
      1. Determines which occurrences the rule names and which pay period each
         lands in, resolved against the OWNER's whole schedule and narrowed to
         the pass's window.
      2. Skips periods that already have an overridden, deleted, or immutable entry.
      3. Moves a row waiting for one of those paychecks into it, and creates new
         auto-generated transactions for the rest.

    Args:
        template:       A TransactionTemplate with a loaded recurrence_rule.
        schedule:       The owner's
                        :class:`~app.services.generation_schedule.GenerationSchedule`.
        scenario_id:    The scenario to generate into.
        effective_from: Optional date -- only generate for periods ending on or
                        after this date.  ``None`` applies no lower bound.
        only_place:     The one place in the line to write
                        (:meth:`~._plan.GenerationPlan.at`); ``None`` for all.

    Returns:
        List of newly created Transaction objects.
    """
    # Resolve the shared gating + occurrence-matching preamble: cross-user
    # defense, rule-present gating, and the occurrence walk narrowed to the
    # window.  A None result means generate nothing (ownership failed, or no
    # rule).  See resolve_generation_plan.
    plan = resolve_generation_plan(
        template, schedule, scenario_id, effective_from,
        block_message="Blocked cross-user recurrence generation",
    )
    if plan is None:
        return []
    plan = plan.at(only_place)

    # WHICH occurrences still need a row is the shared decision
    # (``recurrence_engine._pass.fill_the_line``); what a row IS
    # is this engine's, and that split is the whole of it since plan step
    # balance:X-au-d.
    dating = RowDating.of(template, comes_on=schedule.comes_on)

    def _new_row(placement):
        """Build and stage one generated transaction for *placement*.

        Every derived column comes from the ONE statement of them
        (:class:`~._amounts.DerivedRowFields`); those below say what this
        row IS rather than what the template says.  ``occurs_on`` and
        ``place_in_line`` are deliberately not among the derived: they are
        WHICH occurrence this row answers, its date and its place in the line
        (step#5216, its unique key), so a maintain pass may not rewrite them.

        Args:
            placement: The :class:`~._plan.PlannedOccurrence` to answer: the
                paycheck the row is funded in, the date it answers and its
                place in the schedule's line.

        Returns:
            The staged :class:`~app.models.transaction.Transaction`.
        """
        txn = Transaction(
            **_derive_row_fields(
                template, dating.of_an_added_row(placement),
            ).columns(),
            # The OWNER sits here beside the other four rather than inside
            # ``DerivedRowFields`` (plan step ``pay_calendar:C13-a``), for the
            # reason stated above about ``occurs_on``: it is what the row IS,
            # not something its definition re-derives per pass.  A maintain
            # pass ``setattr``s every derived field onto an existing row, and a
            # row does not change hands because its template was edited.
            user_id=template.user_id,
            template_id=template.id,
            pay_period_id=placement.period.period_id,
            occurs_on=placement.occurrence,
            place_in_line=placement.place_in_line,
            series_number=price_series_at(
                template.recurrence_rule, placement.place_in_line,
            ),
            scenario_id=scenario_id,
            status_id=plan.projected_id,
            is_override=False,
            is_deleted=False,
        )
        db.session.add(txn)
        return txn

    created = fill_the_line(
        row_selector_for(template, scenario_id), plan, dating, _new_row, re_date_a_bill,
    )

    db.session.flush()
    log_event(logger, logging.INFO, EVT_RECURRENCE_GENERATED, BUSINESS,
              "Transactions generated from template",
              user_id=template.user_id,
              template_id=template.id,
              scenario_id=scenario_id,
              count=len(created))
    return created




def rows_to_generate_in_period(template, period_id, scenario_id, *, schedule):
    """Return what each row ``generate_for_template`` would create in ONE period carries.

    **The engine's one read-only mirror**, for a caller that must predict
    generation without mutating.  Carry-forward's classifier routes a
    leftover on it (``carry_forward_service._context._classify_leftover_target``:
    a target paycheck the engine would fill takes ``GENERATE``), and its
    preview names what the row the leftover rolls into is worth on its own, its
    definition's price on the row's OWN due date (amount rule 3), which
    only the row's derivation states (plan step X-bp, task#2700).  So the
    answer is the engine's own :class:`~._amounts.DerivedRowFields`, built by
    the producer the write path builds them with, for the occurrences the
    write path would write, in the order it writes them.  It was widened
    from ``can_generate_in_period``, whether the engine would create any
    row, which task#2735 deleted once nothing in the app asked it.

    The decision applies the same gates as ``generate_for_template``, and
    ``()`` is any of them skipping:

      1. Cross-user defense: scenario must belong to the template's
         user.
      2. Template must have a recurrence rule.
      3. The period must be one the rule fires in.
      4. At least one occurrence the rule names in that period must be
         UNANSWERED -- by any row, in any state, in whatever paycheck that
         row now sits in.  An overridden row answering the occurrence
         blocks it exactly as any other does, and one its owner deleted is
         no occurrence the rule names here at all (step 3).

    **The write path's decisions, called rather than restated.**  Steps 1-3
    are ``resolve_generation_plan``, narrowed to this period's placements
    (:func:`_plan_in_period`).  Step 4 is :func:`occurrences_to_write`, the
    decision ``fill_the_line`` makes, over those
    placements alone -- so the prediction cannot drift from what generation
    does, and the read stays bounded on the carry-forward hot path.  What
    each row carries is :func:`~._amounts._derive_row_fields`, the one
    statement ``_new_row`` splats.

    **Step 4 asks about the OCCURRENCE since plan step R17**, where it asked
    whether the period held any row at all.  The two differ in both
    directions, which is the whole of ledger row **D57**: a row the owner
    MOVED out of this period still answers its occurrence and must still
    block, and a paycheck a rule names TWICE has a second occurrence to
    answer even once the first is taken.

    **Steps 1-3 were a hand-written MIRROR of the engine until plan step
    R4b, and it disagreed.**  The mirror passed ``[period]`` as both the
    schedule and the window, so the rule was resolved against a ONE-period
    schedule: the anchor was measured from that period's own start rather
    than the owner's schedule opening, a rule's chosen start period could
    not be found at all, and ``Monthly First`` -- whose anchor asks which
    month a payday falls in -- saw one month with one payday and answered
    "yes" for every period.  Measured on a clone of production, 2026-08-08:
    for the live ``Phone Allowance`` rule the mirror said the engine would
    generate in **32 of 61 periods** where the real answer is each month's
    FIRST paycheck only.  Because the carry-forward executor acts on this
    prediction and then calls generation with the same one-period window,
    the two agreed with each other and produced a spurious row.  Sharing
    the call removes the second opinion rather than correcting it.

    **The schedule is threaded in rather than built here**, and that is a
    cost decision the carry-forward path forces.  The mirror runs ONCE PER
    ENVELOPE DEFINITION being rolled forward (``_classify_leftover_target``), and
    building a schedule per call would derive the owner's pay calendar --
    two queries -- plus one full forward occurrence walk, per row.  That is
    the redundant-producer shape ``period_population`` documents avoiding
    three modules away.  The caller resolves one schedule for the request
    and passes it down.

    **It takes an ID rather than a pay period** (pay-calendar plan step
    C2-f3c).  It read exactly one thing off the row it used to take --
    ``.id`` -- so taking the row made its one caller hold an ORM object for
    an integer, and made "which type of period is this" a question at a
    call site that does not care.

    Args:
        template: The TransactionTemplate.  Must have its ``recurrence_rule``
            relationship loaded (the same assumption
            ``generate_for_template`` makes).
        period_id: The ``budget.pay_periods.id`` asked about.  Its
            membership in the engine's answer is the question, so it does
            NOT have to be the whole of *schedule*'s write window -- a
            caller threading a whole-schedule value and asking about one
            period is as valid as the carry-forward context's narrowed one.
            It must be IN that window, because the engine's answer is
            narrowed to it.
        scenario_id: The scenario the rows would belong to.
        schedule: The owner's
            :class:`~app.services.generation_schedule.GenerationSchedule`.

    Returns:
        One :class:`~._amounts.DerivedRowFields` per row the engine would
        create there, in creation order (ascending by occurrence), or ``()``
        when it would create none.
    """
    plan = _plan_in_period(template, period_id, scenario_id, schedule)
    if plan is None or not plan.placements:
        return ()
    dating = RowDating.of(template, comes_on=schedule.comes_on)
    return tuple(
        _derive_row_fields(template, dating.of_an_added_row(placement))
        for placement in occurrences_to_write(
            row_selector_for(template, scenario_id), plan.placements,
        )
    )




def occurrences_in_period(template, period_id, scenario_id, *, schedule):
    """Return the occurrences the engine names in ONE period, ascending.

    What :func:`rows_to_generate_in_period` reads before it asks which
    occurrences still need a row -- the same plan, narrowed to the same
    period by the same filter -- so a caller dating a row in that paycheck
    and the prediction that routed it there cannot disagree about which
    occurrences the rule names.  Its caller is carry-forward's override row (ruling
    **R-R97**, plan step recurrence:R5-a): a leftover rolled into a paycheck
    where the rule fires is dated on that occurrence, the earliest if it
    fires twice, and one rolled where it fires nowhere is dated on the
    payday.  The rule's walk is the pass's memo, so asking this beside the
    prediction reads it rather than walking it again.

    Args:
        template: The TransactionTemplate, its ``recurrence_rule``
            relationship loaded (as :func:`rows_to_generate_in_period`
            assumes).
        period_id: The ``budget.pay_periods.id`` asked about; it must be in
            *schedule*'s window, because the engine's answer is narrowed to it.
        scenario_id: The scenario the row belongs to.
        schedule: The owner's
            :class:`~app.services.generation_schedule.GenerationSchedule`.

    Returns:
        The :class:`~._plan.PlannedOccurrence` values, ascending by date, or ``()``
        when the rule names none there or the definition does not recur.
    """
    plan = _plan_in_period(template, period_id, scenario_id, schedule)
    if plan is None:
        return ()
    return tuple(plan.placements)


def _plan_in_period(template, period_id, scenario_id, schedule):
    """Return the generation plan narrowed to *period_id*'s placements, or ``None``.

    The one narrowing :func:`rows_to_generate_in_period` and
    :func:`occurrences_in_period` share.  The whole plan rather than its
    placements alone since plan step X-bp, because a row's derivation reads
    the plan's rule beside each placement.

    Args:
        template: The TransactionTemplate.
        period_id: The ``budget.pay_periods.id`` asked about.
        scenario_id: The scenario asked about.
        schedule: The owner's
            :class:`~app.services.generation_schedule.GenerationSchedule`.

    Returns:
        The :class:`~._plan.GenerationPlan` whose placements are the ones
        seated in that period, ascending by occurrence (possibly none), or
        ``None`` when the plan resolves to nothing.
    """
    plan = resolve_generation_plan(
        template, schedule, scenario_id, None,
        block_message="Blocked cross-user recurrence generation prediction",
    )
    if plan is None:
        return None
    # Membership rather than emptiness: *schedule*'s window may be wider than
    # the one period asked about (the carry-forward context narrows it to the
    # target, but a caller threading a whole-schedule value is equally valid),
    # so the answer is "does the engine name THIS period".
    return plan._replace(placements=tuple(
        placement for placement in plan.placements
        if placement.period.period_id == period_id
    ))
