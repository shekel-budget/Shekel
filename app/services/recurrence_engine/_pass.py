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
the ownership checks in the first, the classification and the row fetch in the
second.

Boundary discipline (``CLAUDE.md`` Architecture / B6-01): ORM rows and plain
data in, plain data out; no Flask import.  It FLUSHES (both engines' writers
do), and it does not commit.
"""

import logging
from typing import NamedTuple

from app.exceptions import RecurrenceConflict
from app.extensions import db
from app.services._line_dates import stays_from_before
from app.services._occurrence_claims import (
    AnswersBy,
    answer_key,
    occurrence_keys,
    rows_claiming,
    unanswered,
)
from app.services._recurrence_common import check_scenario_ownership
from app.services._recurrence_maintain import (
    BLOCK_DELETED,
    MaintainOutcome,
    NamedOccurrences,
    classify_maintain_work,
    owner_hold_on,
    rows_re_dated,
    rows_this_pass_may_maintain,
)
from app.services._template_rows import row_selector_for
from app.services.amount_ownership import owns_its_amount
from app.services.card_row_dates import RowDating
from app.services.recurrence_engine._plan import resolve_generation_plan
from app.services.recurring_definition import resolved_definition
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
    (task#3939): each engine passed its own ``_selector``, and the balance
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

    **Kept rows by their id, added ones by the place in the line they answer**
    (task#4810; the place since step#5216).  One ``{occurs_on: fields}`` map served
    both while a row's fields were its occurrence's alone.  On a card they are not:
    a row already there keeps the day it came onto it and one arriving takes today
    (:class:`~app.services.card_row_dates.RowDating`), so a row kept and a row added
    are two questions, and the pass states one answer per row for its writer and its
    preview alike.  An added row is keyed by its PLACE because the place is what it
    is written to answer (``MaintainWork.create_in``'s
    :class:`~app.services._recurrence_maintain.PlacedRow`); its date is the place's
    date in the walk, one per place, so the two keys name the same rows.

    **Neither is keyed by the pay period**, and that is the reason worth having once.
    ``classify_maintain_work`` keeps a row whose occurrence the rule names, and the
    row may sit in a period the rule does NOT name (the owner moved it, then cleared
    the override through the conflict chooser): keyed by period that lookup raised
    ``KeyError`` -- a 500 -- or, where the landing period happened to be named,
    re-derived the row from the WRONG paycheck.  It also collapsed a repeated
    paycheck, so at a pay cadence of 30 days or more two installments took one date.

    Attributes:
        kept: ``{row id: <the engine's derived fields>}`` for ``MaintainWork.update``.
        added: ``{place_in_line: <the engine's derived fields>}`` for
            ``MaintainWork.create_in``.
        re_dated: ``{row id: its RowDates}`` for ``MaintainWork.re_dated``, a row its
            line moves (step#5216).  A map of its own because such a row may be one the
            pass writes no other field of: a price typed by hand holds it back.
    """

    kept: dict
    added: dict
    re_dated: dict


class RowAsLeft(NamedTuple):
    """A row as a save's regeneration leaves it: its due date, paycheck and accounts.

    What the books questions read of a rewritten row
    (:func:`~app.services.definition_unarchive.own_day_held`), under the names the row
    itself carries, so each reads a row and its rewrite alike.

    Attributes:
        due_date: The day it is due once the pass has run.
        pay_period_id: The paycheck it is in then: another one where its line moved it.
        account_id: A transaction's account, else ``None``.
        from_account_id: A transfer's source, else ``None``.
        to_account_id: A transfer's destination, else ``None``.
    """

    due_date: object
    pay_period_id: int
    account_id: "int | None"
    from_account_id: "int | None"
    to_account_id: "int | None"

    @classmethod
    def of(cls, on, dates, pay_period_id: int) -> "RowAsLeft":
        """Return one row as the pass leaves it.

        Args:
            on: What carries its accounts: the derived fields the pass writes onto it,
                or the row itself where the pass moves it and writes nothing else.
            dates: What carries its due date: the same fields, or a moved row's
                :class:`~app.services.card_row_dates.RowDates`.
            pay_period_id: The paycheck the pass leaves it in.

        Returns:
            The :class:`RowAsLeft`.
        """
        return cls(
            due_date=dates.due_date,
            pay_period_id=pay_period_id,
            account_id=getattr(on, "account_id", None),
            from_account_id=getattr(on, "from_account_id", None),
            to_account_id=getattr(on, "to_account_id", None),
        )


def _ended_while_archived(
    template, existing, schedule, effective_from,
) -> frozenset[int]:
    """Return which hidden rows of an archived *template* the end this save states stops for good.

    **Asked by the save, because the unarchive cannot** (step#5216's task#6607).  A bill from
    before the schedule's current dates is stopped by its owner changing when it ends and by
    nothing else (:func:`~app.services._line_dates.stays_from_before`), and by the unarchive
    nothing says whether the end stored was typed or moved with the paydays.  Every other row
    waits for it: the schedule dates those, so the pass it runs settles them.

    Args:
        template: The definition, its edit applied.
        existing: The rows the pass may touch, hidden ones among them.
        schedule: The pass's
            :class:`~app.services.generation_schedule.GenerationSchedule`.
        effective_from: The pass's bound.

    Returns:
        Their ids; none for an active definition or a save that leaves the end alone.  One
        its owner changed by hand is not among them, and nor is one left over from an ended
        paycheck (**ruling#4960**): both stay on an active definition too.
    """
    comes_on = schedule.comes_on
    if template.is_active or comes_on is None or not comes_on.changes_the_end:
        return frozenset()
    resolved = resolved_definition(template, schedule.ctx, comes_on)
    if resolved is None:
        return frozenset()
    return frozenset(
        row.id for row in existing
        if owner_hold_on(row) == BLOCK_DELETED
        and row.place_in_line is not None
        and row.place_in_line < resolved.starts_at_place
        and not stays_from_before(
            resolved, row.place_in_line, row.occurs_on, changes_the_end=True,
        )
        and not schedule.is_left_over(row, effective_from)
    )


def _named_by(template, plan, existing, schedule, effective_from) -> NamedOccurrences:
    """Return what this pass creates rows for and which existing rows it keeps.

    **A row is asked by its place in its schedule's line** (step#5216,
    :func:`~app.services._occurrence_claims.answer_key`), the key the claims the
    create arm reads ask too, so a row this keeps is never written beside.  A
    dated row with no place is off the schedule, whatever dates the rule names
    (:mod:`app.services.line_start`), and only the last of these reasons keeps
    one.  A dated row is kept for one of six reasons, asked in this order:

    * **its line leaves it on its own day**
      (:meth:`~app.services._line_dates.LineDates.leaves_on_its_own_day`): the line's
      dates changed and this occurrence keeps the one it had (**ruling#5204**);
    * **its line moves it** (:meth:`~app.services._line_dates.LineDates.moves`), to a
      date the definition's books may hold, which the rule then names in no paycheck;
    * **it sits in a paycheck the pass cannot fill**
      (:meth:`~app.services.generation_schedule.GenerationSchedule.sits_out_of_reach`),
      read because the save's account, category and type reach back to it (task#6722): it
      stays on its own date;
    * **the rule names its occurrence in a paycheck this pass writes into**: the
      row is the one the pass would write;
    * **the rule names it out of the pass's reach**
      (:attr:`~._plan.GenerationPlan.out_of_reach`): the bill still falls due,
      and no pass from here on would write its row again.  One before the first
      payday has no paycheck of its own, so it is dated from the one it sits in;
    * **the row is left over** from a paycheck that has ended
      (:meth:`~app.services.generation_schedule.GenerationSchedule.is_left_over`),
      whatever the rule names now (**ruling#4960**).

    Args:
        template: The updated definition.
        plan: The pass's :class:`~._plan.GenerationPlan`, or ``None`` for a definition
            that repeats no more, its recurrence CLEARED or itself archived.  Such a
            one names nothing, and a row left over from its repeat stays all the same.
        existing: The rows the pass may touch.
        schedule: The pass's
            :class:`~app.services.generation_schedule.GenerationSchedule`.
        effective_from: The pass's bound.

    Returns:
        The :class:`~app.services._recurrence_maintain.NamedOccurrences`.
    """
    placements = () if plan is None else plan.placements
    dates = None if plan is None else plan.dates
    # The paycheck each named occurrence is funded in, under the key a row
    # answers it by, its place, which no two occurrences share.
    funded_in = {} if plan is None else {
        key: placement.period
        for placement in (*plan.out_of_reach, *placements)
        for key in occurrence_keys(placement)
        if key[0] is not AnswersBy.PAYCHECK
    }
    kept = {}
    for row in existing:
        if row.occurs_on is None:
            continue
        key = answer_key(row)
        moving = None if dates is None else dates.moves(row)
        if dates is not None and dates.leaves_on_its_own_day(row):
            kept[row.id] = None
        elif moving is not None:
            kept[row.id] = moving.period
        elif schedule.sits_out_of_reach(row, effective_from):
            kept[row.id] = None
        elif key in funded_in:
            own = funded_in[key]
            kept[row.id] = (
                schedule.calendar.period_by_id(row.pay_period_id)
                if own is None else own
            )
        elif schedule.is_left_over(row, effective_from):
            kept[row.id] = None
    return NamedOccurrences(
        placements=placements, kept=kept, line=() if plan is None else plan.line,
        dates=dates,
        before_the_edit=frozenset(
            row.id for row in existing if schedule.is_before_the_edit(row)
        ),
        ended_while_archived=_ended_while_archived(
            template, existing, schedule, effective_from,
        ),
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
            ``comes_on`` dates what a save adds to a card and whose ``is_an_edit``
            says whether a kept row's own amount goes back to its definition's price.
        named: The pass's :class:`~app.services._recurrence_maintain.NamedOccurrences`,
            whose paychecks date the rows.
        work: The classified :class:`~app.services._recurrence_maintain.MaintainWork`.

    Returns:
        The :class:`DerivedRows`.
    """
    funded_in = {
        placement.place_in_line: placement.period for placement in named.placements
    }
    dating = RowDating.of(template, comes_on=schedule.comes_on)
    # A row its line moves is dated where it goes, whether or not the pass writes
    # its other fields too.
    re_dated = {
        move.row.id: dating.of_a_kept_row(
            move.row, move.placement.period, move.placement.occurrence,
        )
        for move in work.re_dated
    }
    kept = {
        row.id: _priced_for(row, schedule, acts.derive_for(
            template,
            re_dated[row.id] if row.id in re_dated
            else dating.of_a_kept_row(row, named.kept[row.id]),
        ))
        for row in work.update
    }
    return DerivedRows(
        re_dated=re_dated,
        kept=kept,
        added={
            create.place_in_line: acts.derive_for(
                template,
                dating.of_an_added_row(
                    create.occurs_on, funded_in[create.place_in_line],
                ),
            )
            for create in work.create_in
        },
    )


def _priced_for(row, schedule, fields):
    """Return *fields* with *row*'s own amount kept, where the pass states no price.

    A row the pass keeps that holds an amount of its own was written by its salary
    profile's deactivation: one an owner typed is changed by hand, so it is held back
    before this (``GenerationSchedule.is_an_edit`` says which passes state a price).

    Args:
        row: A row in ``MaintainWork.update``, before any write.
        schedule: The pass's
            :class:`~app.services.generation_schedule.GenerationSchedule`.
        fields: The engine's derived fields for *row*.

    Returns:
        *fields*, their ``amount_ownership`` the row's own where it stays.
    """
    if schedule.is_an_edit or not owns_its_amount(row):
        return fields
    return fields._replace(amount_ownership=row.amount_ownership)


def fill_the_line(selector, plan, dating: RowDating, build, re_date) -> list:
    """Give each occurrence of *plan* its row: the one waiting for it, or a new one.

    **The generate path's whole write loop, shared by both engines** for the
    reason this module's docstring states.

    **A row can be waiting for a paycheck** (step#5216's task#6408).  A re-dating gave
    its place a date no saved paycheck held, and the pass kept it where it was: it has a
    price or records of its own, or is left over from an ended paycheck.  $123.45 due
    Jun 10, its bill moved to the 28th with paychecks saved to Jun 11, is Jun 28's once
    that paycheck is added.  The row claims the date, so without this nothing answered
    it until its owner next saved the bill.  Which rows move is the maintain pass's own
    answer (:func:`~app.services._recurrence_maintain.rows_re_dated`).

    Args:
        selector: This pass's
            :class:`~app.services._recurrence_common.TemplateRowSelector`.
        plan: The pass's :class:`~._plan.GenerationPlan`.  Never ``None``: both
            callers return early on a plan that resolved to nothing, and
            "generate into no plan" is not a state this can answer.
        dating: How the pass dates its rows.
        build: The engine's own row builder, called with each
            :class:`~._plan.PlannedOccurrence` to write -- its paycheck, its
            date and its place in the line, all three of which the row states
            -- and returning the row it created.  Both engines add to the
            session inside it, so what comes back is what this returns.
        re_date: The engine's own writer of a row its line moves, called as
            :func:`~app.services.transfer_service.re_date` is.

    Returns:
        The rows *build* created, in occurrence order.
    """
    claimants = rows_claiming(selector, plan.placements)
    for row, new in rows_re_dated(claimants, plan.dates):
        re_date(
            row, new.occurrence, new.period.period_id,
            dating.of_a_kept_row(row, new.period, new.occurrence),
        )
    return [build(placement) for placement in unanswered(plan.placements, claimants)]


class RegenerationPreview(NamedTuple):
    """What a regeneration WOULD do to a definition's existing rows, decided and not written.

    :func:`preview_regeneration`'s answer, read twice at an edit door.  The
    conflict chooser's Apply reads the rows the pass would hold back, to take
    the owner's answers for those alone BEFORE the pass runs
    (``routes._recurrence_conflict_chooser``, finding#2849), and so does
    the Apply of a card's payment door
    (``routes.card._payments_follow``, which refuses no stranded row).  Then the
    refusal to strand a planned row below the books reads the rest (plan step
    ``pay_calendar:C18-a``, ``planned_rows_books.definition_edit_refusal``):
    it grades the state an edit would LEAVE (ruling **R-PC91**), and a row
    this pass brings into line is left where the pass puts it, not where it is
    stored.  Read off the SAME decision function the pass writes from
    (:func:`_decide`), so asked over the state the pass will run on -- the
    edit doors build its read pass after their last write before regenerating
    a definition with a rule, as the regeneration does -- the rows a refusal
    treats as rewritten or deleted are the ones the pass rewrites and deletes.

    Attributes:
        rewrites: ``{row id: RowAsLeft}`` for every row the pass updates in place
            or moves to its place's new date (:attr:`DerivedRows.kept`,
            :attr:`DerivedRows.re_dated`), read off the values its writer assigns.
        retires: The ids of the rows it deletes: those whose occurrence the
            rule no longer names, funded by a paycheck it could write into,
            and which carry nothing of the owner's.
        held: The rows it holds back for their owner, as the pass would raise them.
    """

    rewrites: dict
    retires: frozenset
    held: RecurrenceConflict


class _Decision(NamedTuple):
    """Everything one regeneration decides before it writes a row.

    Attributes:
        plan: The pass's :class:`~._plan.GenerationPlan`, or ``None`` for a
            definition that repeats no more.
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
    # The two reads take the same window, and the second's answer is a SUPERSET of
    # the first's -- it is the window, where the plan is the window intersected
    # with the occurrences the rule names.  That is what makes the RETIRE branch
    # reachable at all.  Equal, not strictly wider, when the rule names every
    # period of the window, which is the ordinary case.  A save dated in the past
    # reads rows from before the plan's bound too, and ``_named_by`` keeps them.
    existing = rows_this_pass_may_maintain(
        row_selector_for(template, scenario_id), schedule,
        schedule.rows_read_from(effective_from),
    )
    named = _named_by(template, plan, existing, schedule, effective_from)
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
    which it would delete, and which it would hold back for their owner.  Its
    callers are the edit doors, before the save regenerates
    (:class:`RegenerationPreview`); each engine exposes it beside its own
    ``regenerate_for_template``.  Costs one decision more per read -- the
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
        return RegenerationPreview(
            rewrites={}, retires=frozenset(), held=RecurrenceConflict(),
        )
    return RegenerationPreview(
        rewrites=_as_left(decision),
        retires=frozenset(row.id for row in decision.work.retire),
        held=_held_back(decision.work),
    )


def _held_back(work) -> RecurrenceConflict:
    """Return the rows *work* holds back for their owner, as the exception a pass raises.

    Args:
        work: The pass's :class:`~app.services._recurrence_maintain.MaintainWork`.

    Returns:
        The :class:`~app.exceptions.RecurrenceConflict`, empty when it holds none back.
    """
    return RecurrenceConflict(
        overridden=work.overridden_ids, deleted=work.deleted_ids,
        retained=work.retained_ids, off_schedule=work.off_schedule_ids,
    )


def _as_left(decision: _Decision) -> "dict[int, RowAsLeft]":
    """Return every row *decision* rewrites or moves, as the pass would leave it.

    Args:
        decision: The pass's :class:`_Decision`.

    Returns:
        :attr:`RegenerationPreview.rewrites`.
    """
    work, derived = decision.work, decision.derived
    moved_into = {
        move.row.id: move.placement.period.period_id for move in work.re_dated
    }
    held = {
        move.row.id: RowAsLeft.of(
            move.row, derived.re_dated[move.row.id], moved_into[move.row.id],
        )
        for move in work.re_dated
    }
    return held | {
        row.id: RowAsLeft.of(
            derived.kept[row.id], derived.kept[row.id],
            moved_into.get(row.id, row.pay_period_id),
        )
        for row in work.update
    }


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

    **A row whose place in its line has a new date moves to it first**
    (``MaintainWork.re_dated``, **ruling#5682** and **ruling#5204**): its date, its
    paycheck and its due dates, wherever it sits.  Then four outcomes, one per
    occurrence the pass considers:

      1. the rule names the occurrence and an auto-generated row answers it, or
         the row is left over from a paycheck that has ended
         (``GenerationSchedule.is_left_over``, **ruling#4960**) --
         the row is UPDATED in place from the definition's derived fields, a
         left-over one keeping its own date where the rule names it no more;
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
    ``None`` meaning exactly one thing -- a definition that repeats no more, which
    names no occurrence and so keeps the left-over rows alone.

    Args:
        acts: The engine's own acts (:class:`MaintainActs`).
        template: The updated definition -- a ``TransactionTemplate`` or a
            ``TransferTemplate``.
        schedule: The owner's
            :class:`~app.services.generation_schedule.GenerationSchedule` --
            their whole pay-period schedule plus the window this pass may write
            into.
        scenario_id: The scenario being maintained.
        effective_from: Rows are added to and removed from pay periods that end on or
            after this date alone; one in an earlier period takes the save's account,
            category and type where they reach it
            (``GenerationSchedule.rows_read_from``).  ``None`` applies no lower bound.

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
        raise _held_back(decision.work)

    return outcome.created
