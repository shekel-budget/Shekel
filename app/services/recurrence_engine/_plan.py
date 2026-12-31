"""
Shekel Budget App -- Recurrence Engine: WHICH periods a rule names

The gating and occurrence-matching preamble both write paths share
(:func:`resolve_generation_plan`) and the two value types it answers in.

Nothing here writes.  This leaf answers "where does this definition fire",
which is the question ``_generate`` and ``_maintain`` both have to ask before
they can act, and asking it in one place is what stops the two from drifting
on which periods a rule applies to.  **"On what day" left at plan step
R16-b-2**: the derivation of a generated row's own date from its placed
occurrence, ``compute_due_date``, is
:func:`app.services.recurrence.compute_due_date` now
(ruling **R-R69**), because the balance seam's ESTIMATED loan tier has to date
an occurrence no row answers yet exactly as the row would be dated, and the
seam cannot reach this package without importing the write state machine.
**"Does it recur at all" left at plan step ``pay_calendar:C9``** for the same
reason: :func:`app.services.recurrence.definition_recurs`, which the seam's
cash estimate and ``recurring_transfer_query`` read too (task#4154).

**"Where does this definition fire" is asked of the COMPOSED door since plan
step R7d-c-2** (:func:`app.services.recurring_definition.read_definition`):
what the rule authors AND what its destination allows, so a transfer paying a
loan is generated only while the loan owes.  Until then the seam walked the
rule alone (``recurrence.rule_occurrences``) and a loan payment's stop reached
it only as the payoff some chokepoint had last cached into
``budget.recurrence_rules.end_date`` -- plan ledger row **D35**, the stale
cache that dropped an installment.
"""
import logging
from datetime import date
from typing import NamedTuple

from app import ref_cache
from app.enums import StatusEnum
from app.services.generation_schedule import GenerationSchedule
from app.services.pay_calendar import DerivedPeriod
from app.services.recurrence import (
    Occurrence,
    OccurrencePlacement,
    RuleReading,
    definition_recurs,
    placed,
)
from app.services.recurring_definition import read_definition
from app.services._line_dates import LineDates
from app.services._recurrence_common import check_scenario_ownership

logger = logging.getLogger(__name__)



class PlannedOccurrence(NamedTuple):
    """One occurrence a generate pass WILL write, and the paycheck it lands in.

    The NARROWED twin of
    :class:`~app.services.recurrence.OccurrencePlacement`, and the narrowing is
    now its whole reason to exist.  The walk answers about every occurrence of
    a rule, so its ``period`` is optional -- ``None`` where the saved schedule
    does not reach that far.  This value is what survives
    :func:`resolve_generation_plan`'s three filters (a period exists, it is in
    the pass's write window, it is not before the caller's bound), so its
    ``period`` is never absent and no consumer needs to ask.  A type that says
    so is the only place that fact can be stated once.

    **It carried an ORM row until pay-calendar plan step C2-f3c**, and THAT was
    the difference between the two types before the narrowing became it: a
    ``Transaction`` is written against ``budget.pay_periods.id``, so the id was
    resolved back to a row here rather than in each engine's write loop.  The
    derived period carries the id, the payday and the last covered day -- every
    field the seam ever read off the row -- so the round trip through the ORM
    bought nothing and cost the seam a second read of the schedule.

    **The occurrence is carried rather than re-derived** (plan step R4b-2).
    Until this step generation answered in periods alone, so the two things
    that need the date -- the gap report (plan ledger row **D7**) and the
    repeat refusal's message (**D19**) -- either could not have it or would
    have had to walk the cadence a second time, which is the redundant-producer
    shape this arc removes everywhere else.

    **The occurrence's place in its schedule's line rides beside its date
    since step#5216** (ruling#5682), the walk's own
    (:attr:`~app.services.recurrence.OccurrencePlacement.place_in_line`),
    carried rather than re-derived for the reason the date is.

    Attributes:
        occurrence: The date the rule's cadence names.  For the ``PERIOD``
            unit this is the paycheck's own payday; see
            :mod:`app.services.recurrence._occurrence`.
        place_in_line: Its place in the schedule's line, 1st, 2nd, 3rd...
        period: The :class:`~app.services.pay_calendar.DerivedPeriod` the
            generated record lives in.  Always inside the pass's write window,
            always materialised (so its ``period_id`` is a real
            ``budget.pay_periods.id``), and never ``None``.  The write loops
            read BOTH since plan step R5-a: the period is where the row is
            funded, and ``compute_due_date`` dates the row from *occurrence*
            (or from this period's payday, for a paycheck cadence or one
            funded from a later paycheck) --
            it read this alone until then, which is plan ledger row D18.
    """

    occurrence: date
    place_in_line: int
    period: DerivedPeriod




class GenerationPlan(NamedTuple):
    """Resolved inputs a recurrence generate pass needs after gating.

    Returned by :func:`resolve_generation_plan` once the cross-user
    ownership check and the rule-present gating have passed, so the caller
    can proceed straight to model-specific row creation.  Public (no
    leading underscore) because it is the return contract of the public
    :func:`resolve_generation_plan`, which the transfer engine consumes.

    Attributes:
        placements: One :class:`PlannedOccurrence` per occurrence this pass
            may write, ascending by occurrence date.  **A pay period can
            appear more than once** -- at a pay cadence of 30 days or more a
            monthly bill legitimately falls inside one paycheck several times
            -- and since plan step **R17** re-keyed the unique index onto the
            occurrence, both rows STORE.  It was refused until then (plan
            ledger row D19), because the index held one row per paycheck.
        out_of_reach: The walk's own placements of the occurrences the definition
            still names and this pass could not write a row for
            (:func:`_named_out_of_reach`), so a row answering one is no row the rule
            dropped (**ruling#4960**).  Each carries its place and its date, the
            two keys a row may answer it by (step#5216), beside the paycheck that
            funds it: ``None`` for a date before the owner's first payday, which
            has none.
        line: Every placement the walk gives, through the schedule's horizon:
            those this pass writes, those out of its reach, those past the saved
            paychecks and those the books drop.  A row is asked whether its
            place moves it whichever of them it holds, wherever it sits
            (``MaintainWork.re_dated``).
        dates: The line's :class:`~app.services._line_dates.LineDates`: which rows
            move to their place's new date and which keep their own (step#5216).
            ``None`` for an owner with no pay periods, who has no rows.
        projected_id: The ``Projected`` status id every generated row carries.
        only_place: The one place :meth:`at` narrowed it to, or ``None`` for a pass over all.

    **It carried a fourth field until plan step C2-b2**, ``gaps`` -- the
    occurrence dates the owner's schedule had no pay period for, which the
    write path reported and the read-only predictor ignored.  A pay period's
    end is now DERIVED from the next payday, so the periods tile and a hole
    between two of them is not a state a READER can see; the field, the report
    and the ``PlacementOutcome`` that fed it went with it (plan ledger rows
    **D7** / **P27**, recurrence **R-F10**).  A legacy hole is ABSORBED by the
    preceding paycheck and reported by ``integrity_check`` **BA-07** instead --
    and it is one of THREE shapes where the derivation and the stored columns
    disagree, all of which move money and only one of which BA-07 sees.  The
    other two are the stored cadence against the last stored end (row **P28**)
    and a stored ordinal that is not ``0..n-1`` (row **P26**);
    ``recurrence/_occurrence.py``'s module docstring holds the full statement.
    """

    placements: tuple[PlannedOccurrence, ...]
    out_of_reach: tuple[OccurrencePlacement, ...]
    line: tuple[OccurrencePlacement, ...]
    dates: LineDates | None
    projected_id: int
    only_place: int | None = None

    def at(self, only_place: int | None) -> "GenerationPlan":
        """Return this plan, to write *only_place* alone, or every occurrence for ``None``.

        For the owner's act on one month, a deleted one brought back
        (:func:`~app.services.deleted_month_return.bring_back`): a paycheck can hold another
        occurrence with no row, one before the item was set up, which that act is not about.
        **Nor is any other row of that paycheck** (:meth:`answering`).
        """
        if only_place is None:
            return self
        return self._replace(only_place=only_place, placements=tuple(
            placement for placement in self.placements
            if placement.place_in_line == only_place
        ))

    def answering(self, claimants: list) -> list:
        """Return those of *claimants* that stand for an occurrence this plan writes.

        **A row with no place holds its paycheck against a pass, never against its owner's act on
        one month** (step#5217's Decision): the pass cannot tell whether that row is the
        paycheck's own, and the owner has said this month is to be planned.  $500.00 of groceries
        deleted and brought back is planned beside $40.00 carried into its paycheck, whatever has
        been typed on that row.

        Args:
            claimants: The item's rows holding a place or a paycheck of :attr:`placements`
                (:func:`~app.services._occurrence_claims.rows_claiming`).

        Returns:
            All of them for a pass over every occurrence, else those at :attr:`only_place`.
        """
        if self.only_place is None:
            return claimants
        return [row for row in claimants if row.place_in_line == self.only_place]


def _named_out_of_reach(
    reading: RuleReading, schedule: GenerationSchedule, effective_from: date | None,
) -> tuple[OccurrencePlacement, ...]:
    """Return the occurrences *reading* names whose paycheck this pass never writes into.

    What a maintain pass keeps a row for although it could not write one
    (**ruling#4960**): the bill still falls on that date, and its paycheck ended before
    the pass's bound.  The dates the books drop are asked too, since one of them in an
    ended paycheck is no more this pass's to delete than any other.

    **A date no saved paycheck funds is two cases.**  Where a paycheck before the first
    recorded one does, no pass ever writes it, so it is here with no paycheck: a bill due on
    the first payday, a holiday, and paid the day before it is one.  Past the schedule's end it
    is not here: the next extension of the schedule writes it, and a row kept until then would
    hold its date in the wrong paycheck for good.

    Args:
        reading: The definition's :class:`~app.services.recurrence.RuleReading`.
        schedule: The pass's schedule.
        effective_from: The pass's bound
            (:meth:`~app.services.generation_schedule.GenerationSchedule.writes_into`).

    Returns:
        :attr:`GenerationPlan.out_of_reach`.
    """
    def is_out_of_reach(placement: OccurrencePlacement) -> bool:
        """Whether this pass writes no row for *placement*, nor any later one."""
        if placement.period is not None:
            return not schedule.writes_into(placement.period, effective_from)
        return placed(reading.resolved, schedule.calendar, Occurrence(
            placement.place_in_line, placement.occurrence,
        )).period is None

    return tuple(
        placement for placement in (*reading.placements, *reading.below_the_books)
        if is_out_of_reach(placement)
    )


def resolve_generation_plan(
    template, schedule, scenario_id, effective_from, *, block_message,
):
    """Run the shared gating + occurrence-matching preamble for a generate pass.

    Both this module's ``generate_for_template`` and the transfer
    engine's identical preamble (``app/services/transfer_recurrence.py``)
    perform the same steps before their model-specific row creation: the
    cross-user ownership check, the rule-present gating, and the occurrence
    walk against the owner's schedule.  Centralising them guarantees the two
    engines cannot drift on which periods a rule applies to.  Public (no
    leading underscore) because the transfer engine calls it cross-module --
    the shared preamble is deliberately part of this module's public surface,
    like :func:`~app.services.recurrence.rule_occurrences`.

    **The walk is the composed door's, since plan step R7d-c-2.**  The
    placements come from
    :func:`~app.services.recurring_definition.read_definition` over the pass
    the schedule carries (``schedule.ctx``), so every occurrence is narrowed by
    the rule's authored bound AND by the stop its destination derives -- a
    transfer into a loan stops where the loan's balance folds to zero
    (:func:`~app.services.loan_recurrence_sync.loan_payment_window`).  It read
    ``rule_occurrences`` until then, which applies the rule's own bound alone,
    so a loan payment's stop reached generation only as the payoff some
    chokepoint had last written into the authored bound's column: a CACHE with
    no reconciler, measurably behind on live data (plan ledger row **D35**:
    ``2029-01-22`` stored against ``2029-02-22`` derived, one ``$531.94``
    installment never created).  Two things follow, and both are the door's
    rather than this function's.  For the loan's STANDING payment that column
    is read as the cache it is (ruling **R-R56**), so a stale date there --
    earlier OR later than the payoff -- binds nothing here.  And the loan is
    folded ONCE per pass however many definitions pay into it, because the
    door reads the pass's memoised resolution; a transaction template, which
    pays into no account, costs the door no query at all.  The rule is
    resolved once too: the pass memoises its resolution by the rule's SPEC
    (``BalanceContext.resolved_recurrence_of``, plan step R16-b-2), so the
    fold that sums the definition and the door that narrows it read one
    value (``CLAUDE.md`` rule 14, ONE WALK) -- and a rule re-authored on the
    pass is resolved afresh, which the merge of this step onto R16-b-2
    measured the id-keyed first cut of that memo could not do: a regenerate
    after an edit on one pass walked the pre-edit cadence.

    **What the bound is derived FROM is the loan's forward plan, and that
    plan is invariant under the rows this seam writes** (``balance_at._plan``:
    the PLANNED tier is the loan's projected transfer shadows, the ESTIMATED
    tier every occurrence a definition names that the schedule places and no
    row in any state answers, past or future -- ruling **R-R64** -- dated as
    its row would be, **R-R69**, and priced by the one function the written
    row is priced by, **R-R67**, for EVERY definition into the loan, plan step
    R16-b-2).  So a row this pass writes answers its occurrence at the cash
    and the date the estimate already carried, the payoff read before the
    write is the payoff read after it, and a second pass writes nothing: a
    FIXED POINT by construction.  It was not always one.  This step's first
    build (``de8d1a56``) landed on the tree before R16-b-2, where the
    estimate priced the standing payment alone and no slot behind ``as_of``,
    and its own review measured four shapes on which the tiers parted, one of
    them a REGRESSION: a pass opened in the reset door's hole read the payoff
    one installment late and wrote one row past a ``$1,200`` loan's life
    where the column, synced before the wipe, had bounded HEAD's at three
    (plan ledger row **D46**).  The developer ruled root cause first: R16-b-2
    shipped AHEAD of this step carrying R-R64 (ruling **R-R65**), and the
    step was re-cut on that tree.  Closed there: the past unanswered slot
    (D46), the second definition (**D47**) and the paycheck-dated row.  A
    cent remained, stable rather than a break, until plan step R16-f: on
    ``$3,000`` at 5% over three months the amount model's derive arm billed
    the level ``$1,008.34`` where the contract bills ``$1,008.35`` on the
    last installment, so ``$0.01`` was left owing and the payoff read one
    installment late (plan ledger row **REC-517**); the derive arm bills the
    last installment what closes the loan on its record since
    (ruling#3980).  Each of the three is pinned in
    ``tests/test_services/test_loan_bound_at_generation/``: the reset door
    reads ``2026-04-15`` in its hole and writes three rows; two full
    definitions into one loan close it on ``2026-03-15`` before any row
    exists and generate to that stop (both on the re-cut tree, 2026-09-11);
    and the ``$3,000`` loan reads ``2026-04-15``, writes three rows on the
    first pass and none on the second.

    **It answers in ``(occurrence, period)`` pairs** (plan step R4b-2).  It
    used to answer in periods alone, so the date a row's cadence actually
    named was computed, used to select a paycheck, and then thrown away --
    leaving the repeat refusal of the day able to say only how MANY times a
    definition fell inside one paycheck, and leaving an occurrence in a
    schedule gap indistinguishable from one that was never generated.

    **The rule is resolved against the whole schedule and the answer is then
    NARROWED to the window** (plan step R4b), in that order.  Doing it the
    other way round is what defect D22 was: resolving against the window makes
    the window's own first payday look like the owner's, so a ``Monthly First``
    rule re-fires in a month it already covered.  Narrowing afterwards keeps
    the window a window -- without it an extend would re-walk every historical
    period and the pass would cost O(schedule) writes instead of O(new).

    **The two ``effective_from`` defaults this used to apply are gone**, and
    deleting them was a simplification rather than a behaviour change: it fell
    back to the rule's start period and then to the first candidate period,
    both already inside the anchor of the day (measured then: identical answers
    for all 46 live rules over all 61 production periods, and a byte-identical
    ``tests/oracles/recurrence_baseline.txt``).  ``None`` plainly means "no
    lower window bound".  *This paragraph credited that to
    ``_resolution._effective_start`` taking "the GREATEST of the schedule's
    opening payday, the rule's ``start_date`` and its start period's" until
    plan step ``pay_calendar:C18-a`` found it describing a function plan step
    R7c-b had deleted*: a rule's first occurrence is AUTHORED since then
    (``starts_on``, ruling **R-R16**), nothing takes a maximum with the
    schedule's opening payday, and an occurrence below the owner's first
    payday was skipped only because no paycheck existed to place it in.

    **Where a definition's occurrences START is two facts since plan step
    ``pay_calendar:C18-a``** (rulings **R-PC85**, **R-PC86**): the rule's own
    first occurrence, and the day after the books open on every account it
    moves money in.  The second rides on the resolved value the composed door
    returns (``ResolvedRecurrence.books_opened``, attached by the read pass)
    and the walk drops an occurrence whose row would land on or before it, so
    a paycheck recorded below an account's books is not filled with rows whose
    money is already inside that account's opening equity -- measured on a
    production clone as a Van Payment and a birthday before this step.
    Nothing here reads it: the placements already carry it.  On a card the row
    compared is due no earlier than the day it comes onto it, which for a row
    this pass adds is the save's to say, so the schedule's ``comes_on`` goes
    to the walk as it does to the writers (task#4849).

    Args:
        template: The (Transaction|Transfer)Template to generate from.
        schedule: The owner's
            :class:`~app.services.generation_schedule.GenerationSchedule` --
            their whole pay calendar plus the ids of the periods this pass may
            write into.
        scenario_id: The scenario to generate into.
        effective_from: Optional lower bound on the window; occurrences whose
            placed period ENDS before it are dropped.  ``None`` applies no
            bound.  It is the CALLER's display / regeneration boundary and
            never the rule's own -- conflating the two is how defect D2
            happened.
        block_message: Cross-user-block log message distinguishing the
            calling engine.

    Returns:
        A :class:`GenerationPlan` when generation should proceed, or
        ``None`` when ownership fails or the definition does not recur --
        no rule, or archived
        (:func:`~app.services.recurrence.definition_recurs`); every caller
        returns an empty list in the None case.
    """
    if not check_scenario_ownership(
        logger, template, scenario_id, block_message=block_message,
    ):
        return None

    if not definition_recurs(template):
        # No recurrence rule, or an ARCHIVED definition -- nothing to
        # generate.  ONE predicate says "does not recur" (plan step R2e-3
        # retired the ``Once`` pattern that was a second way, and the guard
        # that read it); see ``recurrence.definition_recurs`` for the
        # archived arm.
        return None

    # Narrow the walk's answer to what this pass may actually write.  Dropping
    # the window intersection would make a schedule extend re-walk every
    # historical period and cost O(schedule) writes instead of O(new).
    #
    # **The bound is applied to the DERIVED end, and so is the row select this
    # call runs beside** (pay-calendar plan step C2-f3c).  It used to be
    # applied to the ORM row's STORED ``end_date``, deliberately, because
    # ``_maintain.regenerate_for_template``'s sweep was SQL over that same
    # column -- and reading the bound off two different definitions of "when
    # does this paycheck end" is how a row gets selected for maintenance but
    # never NAMED by the rule, which since plan step R10-a means RETIRED rather
    # than merely recreated.  ``_recurrence_maintain.rows_this_pass_may_maintain``
    # now selects on a period-id set filtered by the same derived end this line
    # reads, off the same calendar.  Plan step C4-c dropped the column both used to
    # read, and the two halves are one predicate since task#4809
    # (``GenerationSchedule.writes_into``).
    placements = []
    # The composed door over the pass the schedule carries: its calendar is
    # the same memo ``schedule.calendar`` reads, so the schedule the rule is
    # resolved against and the pass its derived stop is folded in are one
    # value (plan step R7d-c-1 put the pass on the schedule for exactly this
    # read).  The reading's ``resolved`` is ``None`` for an owner with no pay
    # periods, where its placements are empty and the loop below writes
    # nothing -- the same answer ``rule_occurrences`` gave for that state.
    reading = read_definition(template, schedule.ctx, schedule.comes_on)
    for placement in reading.placements:
        period = placement.period
        if period is None:
            # The saved schedule does not reach this occurrence.  Ordinary --
            # the next schedule extend places it -- and since plan step C2-b2
            # it is the only way to get a placement with no period.
            continue
        if not schedule.writes_into(period, effective_from):
            continue
        placements.append(PlannedOccurrence(
            occurrence=placement.occurrence,
            place_in_line=placement.place_in_line,
            period=period,
        ))
    return GenerationPlan(
        placements=tuple(placements),
        out_of_reach=_named_out_of_reach(reading, schedule, effective_from),
        line=(*reading.placements, *reading.below_the_books),
        dates=LineDates.of(
            reading, schedule.calendar, schedule.ctx.as_of,
            comes_on=schedule.comes_on,
        ),
        projected_id=ref_cache.status_id(StatusEnum.PROJECTED),
    )
