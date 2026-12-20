"""
Shekel Budget App -- Recurrence Engine: ONE regeneration pass, for both engines.

:func:`regenerate_definition` -- what "bring this definition's rows into line
with its current definition" MEANS -- and the record each engine states to say
which four acts are its own (:class:`MaintainActs`).  Its decision is read
without the write by :func:`preview_regeneration`, for an edit door grading
the state a save would leave (plan step ``pay_calendar:C18-a``).

**This module exists because plan step balance:X-au-d deleted the last
difference between the two engines' regenerate paths.**  The transaction engine
threaded a salary profile and a calendar through its own copy so that
generation could price a paycheck; a salary row is DECLARED now and generation
prices nothing, after which the two bodies were the same code twice --
``pylint``'s ``duplicate-code`` reported both the maintain body and the
generate loop the moment the thread came out.  ``CLAUDE.md`` rule 14 is a rule
about VALUES, and this is the same rule one tier up: one behaviour, one home.

**IT DELETED A FENCE.**  ``transfer_recurrence.regenerate_for_template``
carried a documented ``# pylint: disable=duplicate-code`` over its audit-log
and conflict-raise tail, whose rationale recorded that extracting a shared log
helper had been TRIED and REVERTED (one parameter per ``log_event`` field
trips ``too-many-arguments``, and the call site re-duplicates the kwargs).
That attempt failed because it tried to share the LOGGING; what actually
differs between the two engines is three strings and a logger, which
:class:`PassReporting` carries as one value.  With the whole pass shared there
is no duplication left to disable, so the disable is gone rather than widened.

**Why it lives in this package rather than in ``_recurrence_common``.**  The
shared pass resolves the generation plan (:func:`._plan.resolve_generation_plan`),
which lives here; a module under ``_recurrence_common`` reaching for it would
close an import cycle, and reaching for it through a private module of another
package is what ``shekel-private-module-import`` forbids.  The transfer engine
already imports ``resolve_generation_plan`` from this
package and its own docstring calls itself "a deliberate parallel" of it, so
the direction is established rather than new.  ``_recurrence_common`` and
``_recurrence_maintain`` keep what is genuinely model-agnostic and free of a plan:
the claims and the ownership checks in the first, the classification and the row
fetch in the second.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): ORM rows and plain
data in, plain data out; no Flask import.  It FLUSHES (both engines' writers
do), and it does not commit.
"""

import logging
from typing import NamedTuple

from app.exceptions import RecurrenceConflict
from app.extensions import db
from app.services._recurrence_common import (
    check_scenario_ownership,
    occurrences_to_write,
)
from app.services._recurrence_maintain import (
    MaintainOutcome,
    NamedOccurrences,
    classify_maintain_work,
    rows_this_pass_may_maintain,
)
from app.services._template_rows import row_selector_for
from app.services.card_row_dates import RowDating
from app.services.recurrence import period_of_occurrence
from app.services.recurrence_engine._plan import resolve_generation_plan
from app.utils.log_events import BUSINESS, log_event


class PassReporting(NamedTuple):
    """How ONE engine's regeneration announces itself.

    The three strings and the logger that are all a regeneration's audit trail
    still differs by, held as one value so :class:`MaintainActs` stays inside
    the seven-attribute ceiling and so "which engine is speaking" is one fact
    rather than four parameters threaded side by side.

    Attributes:
        logger: The ENGINE's own logger.  It is per-engine rather than this
            module's deliberately: the structured-log controls capture by
            logger NAME (``tests/test_services/test_service_log_events/_helpers.py``),
            so a shared logger would file both engines' events under a module
            no reader associates with either.
        block_message: What a cross-user attempt is logged as
            (:func:`~app.services._recurrence_common.check_scenario_ownership`).
        event: The ``EVT_*`` constant this engine's regeneration emits.
        event_message: The human sentence beside it.
    """

    logger: object
    block_message: str
    event: str
    event_message: str


class MaintainActs(NamedTuple):
    """The four acts of a regeneration that belong to ONE engine.

    **The seam that made the regenerate path one function instead of two**
    (plan step **balance:X-au-d**).  Everything a regeneration DECIDES was
    shared already -- which rows the rule still names, which the owner has a
    hold on, how the derivation is keyed, what the outcome reports -- and the
    last thing keeping the two bodies apart was the salary thread this module's
    docstring names.

    Each engine states these ONCE, at module level, and
    :func:`regenerate_definition` performs them.  They are the places the two
    engines genuinely differ -- a transaction has one account and a transfer
    has two, a transaction is written alone and a transfer with its shadow
    pair -- so a FIFTH act appearing here is the signal that something
    model-shaped has been pushed into the shared body.  WHICH table a
    definition's rows live in was a fifth until plan step ``pay_calendar:C9``
    (task plan#3939): each engine passed its own ``_selector``, and the balance
    seam's definition walk needed the same pairing for both kinds, so it is one
    table now (:func:`~app.services._template_rows.row_selector_for`) that the
    pass reads for itself.

    Attributes:
        reporting: This engine's :class:`PassReporting` -- WHO is performing
            the pass.  First because it names the engine, so a reader meets the
            identity before the four acts it carries out.
        derive_for: ``(template, dates) -> <derived fields>`` -- the ONE
            statement of what a generated row takes from its definition, given
            the row's :class:`~app.services.card_row_dates.RowDates`.
        owner_records: ``(existing) -> set[int]`` -- the rows carrying the
            owner's own records, which is a question about this engine's tables.
        reattributed: ``(existing, template) -> set[int]`` -- the rows whose
            records the definition's ACCOUNT move would re-file.  A pair of
            endpoints for a transfer, whose move carries the shadows' movements
            with it; the EMPTY set for a transaction since plan step
            ``credit_card:CC-5-2`` (ruling **R-CC36**), whose purchases stay on
            their own accounts when the row moves.
        write: ``(work, derived, template, scenario_id, projected_id) ->
            (created, updated)`` -- the only writer in the maintain path;
            *derived* is the pass's :class:`DerivedRows`.
    """

    reporting: PassReporting
    derive_for: object
    owner_records: object
    reattributed: object
    write: object


class DerivedRows(NamedTuple):
    """What a definition derives for every row one maintain pass writes.

    **Kept rows by their id, added ones by the occurrence they answer** (task
    plan#4810).  One ``{occurs_on: fields}`` map served both while a row's fields
    were its occurrence's alone.  On a card they are not: a row already there keeps
    the day it came onto it and one arriving takes today
    (:class:`~app.services.card_row_dates.RowDating`), so a row kept and a row added
    are two questions, and the pass states one answer per row for its writer and its
    preview alike.

    **Neither is keyed by the pay period**, and that is the reason worth having once.
    ``classify_maintain_work`` keeps a row whose ``occurs_on`` the rule names, and the
    row may sit in a period the rule does NOT name (the owner moved it, then cleared
    the override through the conflict chooser): keyed by period that lookup raised
    ``KeyError`` -- a 500 -- or, where the landing period happened to be named,
    re-derived the row from the WRONG paycheck.  It also collapsed a repeated
    paycheck, so at a pay cadence of 30 days or more two installments took one date.

    Attributes:
        kept: ``{row id: <the engine's derived fields>}`` for ``MaintainWork.update``.
        added: ``{occurs_on: <the engine's derived fields>}`` for
            ``MaintainWork.create_in``.
    """

    kept: dict
    added: dict


def _ended_paycheck_of(rule, row, schedule, effective_from):
    """Return the paycheck *row* is left over from, or ``None`` where the pass may delete it.

    **Ruling plan#4960**: "editing a bill only removes unpaid ones from paychecks it can
    still fill, never one left over from a paycheck that has ended."  The question is
    where the RULE funds the date the row answers, never where the row sits: a bill moved
    to a later paycheck, or funded from one by the rule before this edit, sits in a
    paycheck the pass reaches while its own is over.  Measured before it: a $100.00 bill
    due Feb 5 and funded by Feb 13's paycheck, its "Funded from" changed on Feb 14 to the
    paycheck covering the date, was hard-deleted, and checking read $1,000.00 for $900.00.

    **A date the saved schedule does not hold is two cases.**  One past its end the pass
    may delete: the schedule's next extension writes it again.  One before the first
    payday no pass ever writes, so its row is kept, dated from the paycheck it sits in.

    Args:
        rule: The definition's recurrence rule, the edit applied.
        row: A row of the definition that answers an occurrence no placement names.
        schedule: The pass's
            :class:`~app.services.generation_schedule.GenerationSchedule`.
        effective_from: The pass's bound.

    Returns:
        The :class:`~app.services.pay_calendar.DerivedPeriod`, or ``None``.
    """
    calendar = schedule.calendar
    own = period_of_occurrence(rule, row.occurs_on, calendar)
    if own is not None:
        return None if schedule.writes_into(own, effective_from) else own
    if row.occurs_on < calendar.opening_bound():
        return calendar.period_by_id(row.pay_period_id)
    return None


def _named_by(plan, existing, schedule, effective_from) -> NamedOccurrences:
    """Return the occurrences this pass keeps rows for.

    Args:
        plan: The pass's :class:`~._plan.GenerationPlan`, or ``None`` for a CLEARED
            recurrence: no rule funds anything, so nothing is named or left over and
            every row is an orphan.
        existing: The rows the pass may touch.
        schedule: See :func:`_ended_paycheck_of`.
        effective_from: The pass's bound.

    Returns:
        The :class:`~app.services._recurrence_maintain.NamedOccurrences`.
    """
    if plan is None:
        return NamedOccurrences(placements=(), leftovers={})
    placed = {placement.occurrence for placement in plan.placements}
    ended = {
        row.occurs_on: _ended_paycheck_of(plan.rule, row, schedule, effective_from)
        for row in existing
        if row.occurs_on is not None and row.occurs_on not in placed
    }
    return NamedOccurrences(
        placements=plan.placements,
        leftovers={
            occurrence: own for occurrence, own in ended.items() if own is not None
        },
    )


def _derived_rows(
    acts: MaintainActs, template, schedule, named, work,
) -> DerivedRows:
    """Return what *template* derives for each row *work* keeps or adds.

    Args:
        acts: The engine's own acts; ``derive_for`` states the fields.
        template: The updated definition.
        schedule: The pass's
            :class:`~app.services.generation_schedule.GenerationSchedule`, whose
            ``comes_on`` dates what a save adds to a card.
        named: The pass's :class:`~app.services._recurrence_maintain.NamedOccurrences`,
            whose paychecks date the rows.
        work: The classified :class:`~app.services._recurrence_maintain.MaintainWork`.

    Returns:
        The :class:`DerivedRows`.
    """
    funded_in = named.funded_in()
    if not funded_in:
        return DerivedRows(kept={}, added={})
    dating = RowDating.of(template, comes_on=schedule.comes_on)
    return DerivedRows(
        kept={
            row.id: acts.derive_for(
                template, dating.of_a_kept_row(row, funded_in[row.occurs_on]),
            )
            for row in work.update
        },
        added={
            create.occurs_on: acts.derive_for(
                template,
                dating.of_an_added_row(create.occurs_on, funded_in[create.occurs_on]),
            )
            for create in work.create_in
        },
    )


def create_for_unclaimed_occurrences(selector, plan, build) -> list:
    """Create one row per occurrence of *plan* that nothing already answers.

    **The generate path's whole write loop, shared by both engines** for the
    reason this module's docstring states.
    :func:`~app.services._recurrence_common.occurrences_to_write` already owned
    the DECISION -- which occurrences still need a row -- and each engine
    wrapped it in an identical loop that differed only in the row it built.

    Args:
        selector: This pass's
            :class:`~app.services._recurrence_common.TemplateRowSelector`.
        plan: The pass's :class:`~._plan.GenerationPlan`.  Never ``None``: both
            callers return early on a plan that resolved to nothing, and
            "generate into no plan" is not a state this can answer.
        build: The engine's own row builder, called as
            ``build(period, occurrence)`` and returning the row it created.
            Both engines add to the session inside it, so what comes back is
            what this returns.

    Returns:
        The rows *build* created, in occurrence order.
    """
    return [
        build(placement.period, placement.occurrence)
        for placement in occurrences_to_write(selector, plan.placements)
    ]


class RegenerationPreview(NamedTuple):
    """What a regeneration WOULD do to a definition's existing rows, decided and not written.

    :func:`preview_regeneration`'s answer, read by the edit doors' refusal to
    strand a planned row below the books (plan step ``pay_calendar:C18-a``,
    ``planned_rows_books.definition_edit_refusal``): that refusal grades the
    state an edit would LEAVE (ruling **R-PC91**), and a row this pass brings
    into line is left where the pass puts it, not where it is stored.  Read
    off the SAME decision function the pass writes from (:func:`_decide`), so
    asked over the state the pass will run on -- the edit doors build its
    read pass after their last write before regenerating a definition with a
    rule, as the regeneration does -- the rows a
    refusal treats as rewritten or deleted are the ones the pass rewrites
    and deletes.

    Attributes:
        rewrites: ``{row id: <the engine's derived fields>}`` for every row
            the pass updates in place -- the mapping its writer assigns them
            from (:attr:`DerivedRows.kept`).  A field the class does not carry (the
            row's paycheck, its occurrence) the pass leaves as it is.
        retires: The ids of the rows it deletes: those whose occurrence the
            rule no longer names, in a paycheck it could write into, and which
            carry nothing of the owner's.
    """

    rewrites: dict
    retires: frozenset


class _Decision(NamedTuple):
    """Everything one regeneration decides before it writes a row.

    Attributes:
        plan: The pass's :class:`~._plan.GenerationPlan`, or ``None`` for a
            cleared recurrence.
        work: The :class:`~app.services._recurrence_maintain.MaintainWork`.
        derived: What the definition derives for each row *work* writes
            (:class:`DerivedRows`).
    """

    plan: object
    work: object
    derived: DerivedRows


def _decide(acts: MaintainActs, template, schedule, scenario_id, effective_from):
    """Return what one regeneration decides, WITHOUT writing -- or ``None`` if refused.

    **The one read both the pass and its preview take**
    (:func:`regenerate_definition`, :func:`preview_regeneration`), so what a
    refusal is told the pass would do and what the pass does are one
    decision.  Three reads, in order: whose scenario it is, what the rule
    names, which rows sit in the window; then which of those rows are left over
    from an ended paycheck (:func:`_named_by`), each existing row is
    classified against both, and what the definition derives for every
    row the pass writes is stated.  Private because it is the pass's first
    act rather than a door -- a caller that wrote from it without the
    conflict raise in :func:`regenerate_definition` would report success
    over rows it had refused to touch.

    Args:
        acts: The engine's own acts (:class:`MaintainActs`).
        template: The updated definition.
        schedule: The owner's
            :class:`~app.services.generation_schedule.GenerationSchedule`.
        scenario_id: The scenario being maintained.
        effective_from: See :func:`regenerate_definition`.

    Returns:
        The :class:`_Decision`, or ``None`` when *scenario_id* is not the
        definition's owner's (the block is logged), which maintains nothing.
    """
    if not check_scenario_ownership(
        acts.reporting.logger, template, scenario_id,
        block_message=acts.reporting.block_message,
    ):
        return None

    plan = resolve_generation_plan(
        template, schedule, scenario_id, effective_from,
        block_message=acts.reporting.block_message,
    )
    # The two reads take the SAME bound and the same window, and the second's
    # answer is a SUPERSET of the first's -- it is the window, where the plan is
    # the window intersected with the occurrences the rule names.  That is what
    # makes the RETIRE branch reachable at all.  Equal, not strictly wider, when
    # the rule names every period of the window, which is the ordinary case.
    existing = rows_this_pass_may_maintain(
        row_selector_for(template, scenario_id), schedule, effective_from,
    )
    named = _named_by(plan, existing, schedule, effective_from)
    work = classify_maintain_work(
        row_selector_for(template, scenario_id), existing, named,
        with_records=acts.owner_records(existing),
        reattributed=acts.reattributed(existing, template),
    )
    return _Decision(plan, work, _derived_rows(acts, template, schedule, named, work))


def preview_regeneration(
    acts: MaintainActs, template, schedule, scenario_id, effective_from=None,
) -> RegenerationPreview:
    """Return what :func:`regenerate_definition` would do to the existing rows, writing nothing.

    The pass's own decision (:func:`_decide`), read and not applied: which
    rows it would bring into line, with the fields it would write onto each,
    and which it would delete.  Its caller is an edit door grading the state
    the save would leave before the save regenerates (plan step
    ``pay_calendar:C18-a``); each engine exposes it beside its own
    ``regenerate_for_template``.  Costs one decision more per edit -- the
    pass decides again when it runs, off the session the edit leaves.

    Args:
        acts: The engine's own acts (:class:`MaintainActs`).
        template: The edited definition, its fields and rule applied.
        schedule: The owner's
            :class:`~app.services.generation_schedule.GenerationSchedule`.
        scenario_id: The scenario the save would regenerate.
        effective_from: See :func:`regenerate_definition`.

    Returns:
        The :class:`RegenerationPreview`; empty when the scenario is not the
        owner's, since the pass would then maintain nothing.
    """
    decision = _decide(acts, template, schedule, scenario_id, effective_from)
    if decision is None:
        return RegenerationPreview(rewrites={}, retires=frozenset())
    return RegenerationPreview(
        rewrites=decision.derived.kept,
        retires=frozenset(row.id for row in decision.work.retire),
    )


def regenerate_definition(
    acts: MaintainActs, template, schedule, scenario_id, effective_from=None,
):
    """Bring a definition's future rows into line with its current definition.

    **ONE body for both engines** (plan step **balance:X-au-d**); see
    :class:`MaintainActs` for what each of them still supplies and why that
    list is exactly six long.  Ruling **R-R19** and plan step R10-a are what it
    performs: the rows the rule still names are MAINTAINED rather than
    destroyed and rebuilt, which is what stops a rename taking an envelope's
    purchases with it (finding **N-292**).

    Four outcomes, one per occurrence the pass considers:

      1. the rule names the occurrence and an auto-generated row answers it, or
         the row is left over from a paycheck that has ended
         (:func:`_ended_paycheck_of`, ruling **plan#4960**) --
         the row is UPDATED in place from the definition's derived fields;
      2. the rule names it and nothing answers it -- a row is created;
      3. the rule NO LONGER names it -- the row is removed if it is empty, and
         RETAINED as a conflict if the owner has records against it;
      4. the row answers NO occurrence at all (``occurs_on`` is NULL) -- it is
         left exactly as found and RETAINED as a conflict (finding
         **REC-516**).

    Overridden and soft-deleted rows are conflicts wherever they sit; immutable
    rows are never touched
    (:func:`~app.services._recurrence_maintain.classify_maintain_work`).

    **The ownership check and the plan resolution both pass a block message,
    and the duplication is deliberate**: the first answers "is this your
    scenario" and the second "does this rule still fire", and a ``None`` plan
    would otherwise mean either.  Asking ownership first leaves the plan's
    ``None`` meaning exactly one thing -- a CLEARED recurrence, which names no
    occurrence and so considers every existing row for retirement.

    Args:
        acts: The engine's own acts (:class:`MaintainActs`).
        template: The updated definition -- a ``TransactionTemplate`` or a
            ``TransferTemplate``.
        schedule: The owner's
            :class:`~app.services.generation_schedule.GenerationSchedule` --
            their whole pay-period schedule plus the window this pass may write
            into.
        scenario_id: The scenario being maintained.
        effective_from: Only rows whose pay period ends on or after this date
            are considered.  ``None`` applies no lower bound.

    Returns:
        The rows this pass CREATED.  Rows it updated are not in it, so the
        value keeps the meaning every caller already reads it with.

    Raises:
        RecurrenceConflict: When rows exist that this pass must not change
            unasked.  The caller should catch it, present the options, and call
            its engine's ``resolve_conflicts``.
    """
    decision = _decide(acts, template, schedule, scenario_id, effective_from)
    if decision is None:
        return []

    created, updated = acts.write(
        decision.work, decision.derived, template, scenario_id,
        decision.plan.projected_id if decision.plan is not None else None,
    )
    outcome = MaintainOutcome.after(decision.work, created, updated)
    db.session.flush()

    # ONE event per pass.  It gained ``updated_count`` and
    # ``retained_conflict_count`` at plan step R10-a while
    # ``EVT_*_GENERATED`` left -- this used to delegate its create half to the
    # engine's ``generate_for_template``, and the maintain pass creates rows
    # itself now.  ``deleted_count`` counts only rows the rule STOPPED naming;
    # under the pre-R10-a shape it counted every non-overridden row in the
    # window and its twin ``created_count`` counted the same rows again, so a
    # reader comparing forensics across that step must not treat the two as the
    # same number.
    log_event(
        acts.reporting.logger, logging.INFO, acts.reporting.event, BUSINESS,
        acts.reporting.event_message,
        user_id=template.user_id,
        template_id=template.id,
        scenario_id=scenario_id,
        updated_count=len(outcome.updated),
        deleted_count=len(outcome.removed),
        created_count=len(outcome.created),
        overridden_conflict_count=len(outcome.overridden_ids),
        deleted_conflict_count=len(outcome.deleted_ids),
        retained_conflict_count=len(outcome.retained_ids),
    )

    if outcome.overridden_ids or outcome.deleted_ids or outcome.retained_ids:
        raise RecurrenceConflict(
            overridden=outcome.overridden_ids,
            deleted=outcome.deleted_ids,
            retained=outcome.retained_ids,
        )

    return outcome.created
