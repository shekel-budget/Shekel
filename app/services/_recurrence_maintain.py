"""
Shekel Budget App -- What a regenerate pass DECIDES about the rows already there

The half of the two recurrence engines' shared logic that a regeneration alone
asks, split from :mod:`app.services._recurrence_common` (task#4809,
ruling#3544): a transaction pass and a transfer pass classify their existing rows
by these functions, so the two cannot drift.

  - the regenerate pass's whole DECISION -- which rows are the rule's to
    rewrite (:func:`owner_hold_on` / :func:`is_maintainable`), what one pass
    must do to each (:func:`classify_maintain_work` into
    :class:`MaintainWork`) and what it then did (:class:`MaintainOutcome`),
  - the row fetch (:func:`rows_this_pass_may_maintain`),
  - the period-set query under it (:func:`_rows_in_periods`).

It reads rows and writes none: each engine's own applier is the only thing that
writes (``recurrence_engine._maintain``, ``transfer_recurrence``), and the pass that
performs both is ``recurrence_engine._pass``.  What a template's rows CLAIM, which the
create half asks, is :mod:`app.services._occurrence_claims`', with the generate path
that shares it (step#4524 moved it there from ``_recurrence_common``).

**``partition_regeneration_rows`` is gone** (plan step R10-b).  It classified a
row for the DELETE-and-recreate regenerate machine -- conflict, immutable, or
"safe to delete and regenerate" -- and that third class was a premise both
engines have now dropped.  Plan step R10-a replaced it on the transaction side
(``transaction_entries`` CASCADED then, so deleting a projected envelope destroyed
the owner's purchases); R10-b replaces it on the transfer side, where a delete took
the row's ``notes``, its id and any settlement record it had retained through a
revert.  What stands in its place is :func:`classify_maintain_work`, which both
engines share -- so the shared helper is the decision that MAINTAINS rather than
the one that partitioned them for destruction.

**``regeneration_bound`` is gone** (pay-calendar plan step C2-f3c).  It existed
because the regenerate sweep was an SQL bound on ``pay_periods.end_date``, so
"no lower bound" had to be turned into a concrete date before it could be
compared against a column -- and the date it had to become was the WRITE
WINDOW's opening, or the sweep reached rows the pass would not rewrite.  The
sweep now selects on a period-ID SET taken from the pass's own window, so
``None`` needs no translation and the domain cannot exceed the window in the
first place.  The asymmetry that helper closed by arithmetic is closed by the
shape.
"""

from collections.abc import Collection
from datetime import date
from typing import NamedTuple

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services._line_dates import schedule_names
from app.services._occurrence_claims import OccurrenceClaims, rows_claiming


# What the owner can own about a generated row, and therefore the three ways a
# row stops being the rule's to rewrite: its PERMANENCE (an immutable status),
# its AMOUNT (``is_override``) and its EXISTENCE (``is_deleted``).  Named
# because :func:`classify_maintain_work` must tell them apart -- each routes to
# a different conflict list -- while :func:`is_maintainable` only asks whether
# there is one.
#
# Both engines' rows carry all three facts under the same names (a status with
# ``is_immutable``, ``is_override``, ``is_deleted``), which is why this reads
# neither model and lives here rather than in either engine (plan step R10-b).
BLOCK_IMMUTABLE = "immutable"
BLOCK_OVERRIDE = "override"
BLOCK_DELETED = "deleted"


def owner_hold_on(row) -> "str | None":
    """Return which owner-held fact stops *row* being the rule's to rewrite.

    **The one statement of the three FOR THE MAINTAIN PASS, so its two readers
    cannot drift.**  The classifier needs to tell them apart (each is a
    different conflict list) and the repeat refusal only needs to know whether
    there is one, so a bare boolean could not serve both, and two copies of the
    chain is what an adversarial review of plan step R10-a actually found here.
    The order is load-bearing: an immutable row is never touched whatever else
    is true of it, which is what keeps a settled row out of every list.

    **It IS the only place the three conditions appear, since plan step R17.**
    ``should_skip_period`` spelled all three out again a hundred lines up, and
    its own docstring explained why the duplication was deliberate: every
    branch returned the same answer, so the enumeration was commentary on a
    predicate that degenerated to ``bool(existing_rows)``.  That predicate is
    gone.  :class:`OccurrenceClaims` replaced it and asks nothing about a row's
    STATE at all -- every row claims what it answers, whatever status it is in
    -- so the three conditions now have exactly one statement, which is this
    one.

    Args:
        row: The Transaction or Transfer to classify.

    Returns:
        :data:`BLOCK_IMMUTABLE`, :data:`BLOCK_OVERRIDE` or
        :data:`BLOCK_DELETED`, or ``None`` when the row is the rule's own --
        auto-generated, live and still mutable.
    """
    if row.status and row.status.is_immutable:
        return BLOCK_IMMUTABLE
    if row.is_override:
        return BLOCK_OVERRIDE
    if row.is_deleted:
        return BLOCK_DELETED
    return None


def is_maintainable(row) -> bool:
    """Return True when *row* is the RULE's own row, free to be maintained.

    The boolean face of :func:`owner_hold_on`, for the callers that do not care
    WHICH hold applies.

    Args:
        row: The Transaction or Transfer to classify.

    Returns:
        True when the row is auto-generated, live and still mutable.
    """
    return owner_hold_on(row) is None


class PlacedRow(NamedTuple):
    """A row a pass will CREATE: which paycheck funds it, what it answers.

    The ID-LEVEL twin of
    :class:`~app.services.recurrence_engine._plan.PlannedOccurrence`, for the
    write arms that hold a ``pay_periods.id`` rather than a whole derived
    period.  Both engines' create paths take one, so "which paycheck, which
    occurrence" is one value rather than two arguments that can be paired
    wrongly.

    ``create_in`` held bare ``pay_periods.id`` values until plan step **R17**,
    which is the whole of ledger row **D57**: a generated row now records WHICH
    OCCURRENCE of its template's cadence it answers (``occurs_on``), and the
    create arm cannot state that from a period id alone -- at a pay cadence of
    30 days or more one paycheck can host a definition more than once, so the
    period is not a name for the occurrence and never was.

    **It is one record rather than a second map beside ``derived``.**
    Threading the occurrence as another dict keyed the same way as the
    applier's derived fields would be two structures that have to agree, which
    is the shape this module exists to remove.  Carrying it on the decision
    itself means the classifier states it once and the applier reads it, and
    neither engine can pair a period with another period's occurrence.

    **The place in the line rides beside the date since step#5216**
    (ruling#5682): the new row answers its PLACE, which its unique key holds
    and the pass's derived fields are keyed by
    (``recurrence_engine._pass.DerivedRows.added``), and falls due on the date.

    Attributes:
        period_id: The ``budget.pay_periods.id`` the new row lands in.
        occurs_on: The date this template's cadence names for it -- the value
            :class:`~app.services.recurrence_engine._plan.PlannedOccurrence`
            carries and both write loops discarded before R17.
        place_in_line: Its place in the schedule's line, the
            :class:`~app.services.recurrence_engine._plan.PlannedOccurrence`'s.
    """

    period_id: int
    occurs_on: date
    place_in_line: int


class NamedOccurrences(NamedTuple):
    """What a maintain pass creates rows for, and which existing rows it keeps.

    **Two answers, because the pass reads the rule from a date on**
    (finding#3036, **ruling#4960**).  *The rule does not name this date in a
    paycheck from today on* is not *the rule dropped this date*, and the pass read
    them as one until task#4809: an unpaid bill left over from a paycheck that
    had ended was hard-deleted by the next save of its definition, and checking read
    its amount too high.

    Attributes:
        placements: The occurrences the rule names now in the paychecks this pass
            writes into -- ``recurrence_engine.PlannedOccurrence`` values,
            duck-typed on ``.place_in_line``, ``.occurrence`` and
            ``.period.period_id``.  The only ones a row is CREATED for.
        kept: ``{row id: the paycheck the rule funds its occurrence in}`` for every
            row the pass keeps, the occurrence asked by the key the row holds (its
            place, else its date), and ``None`` for one the rule names no occurrence
            for, which is left over and keeps its own date
            (``recurrence_engine._pass`` says which rows are
            here and why).  One mapping, read by the decision (a dated row not in it is
            retired) and by the dates derived for each row, so no row is kept without
            its date being settled.
        line: Every occurrence the rule's walk names, whatever this pass can reach
            (``recurrence_engine.GenerationPlan.line``), duck-typed as *placements*
            is but with a ``period`` that may be ``None`` or unsaved: what a row with
            no place is taken into (:attr:`MaintainWork.taken_into_line`).  Empty
            for a definition that repeats no more.
        dates: The line's :class:`~app.services._line_dates.LineDates`, asked which
            rows move to the date their place now has
            (:attr:`MaintainWork.re_dated`); ``None`` for a definition that repeats
            no more, whose rows move nowhere.
        before_the_edit: The ids of the rows in a paycheck that ends before the day the
            save takes effect
            (:meth:`~app.services.generation_schedule.GenerationSchedule.is_before_the_edit`):
            one the schedule still names is left as it is.  Empty for a pass that is no
            owner's save.
    """

    placements: tuple
    kept: dict
    line: tuple
    dates: object
    before_the_edit: frozenset


class ReDatedRow(NamedTuple):
    """An unpaid row whose place in its schedule's line has a new date (ruling#5682).

    Attributes:
        row: The Transaction or Transfer, before any write.
        placement: The ``recurrence.OccurrencePlacement`` it moves to: the date it
            answers from now on and the saved paycheck that funds it there.
    """

    row: object
    placement: object


class MaintainWork(NamedTuple):
    """What a maintain pass will DO, decided before anything is written.

    :func:`classify_maintain_work` fills this by reading rows only, and each
    engine's own applier is the only thing that writes -- so what a
    regeneration decides can be asserted without a database write, and a change
    to the decision cannot hide inside a change to the write.

    Attributes:
        update: Rule-generated rows the pass keeps -- those the definition still
            names and those left over from an ended paycheck
            (:class:`NamedOccurrences`) -- to be brought into line with what it
            derives for their period.
        create_in: One :class:`PlacedRow` per row to write -- one per
            occurrence the rule names that NOTHING already answers, each with
            the occurrence it answers.  An occurrence answered by any row --
            immutable, overridden or soft-deleted, in whatever paycheck that
            row now sits in -- is absent (:class:`OccurrenceClaims`).  **Two
            entries may share a ``period_id``** since plan step R17: a cadence
            that names one paycheck twice writes both rows, which the re-keyed
            index stores and the paycheck-keyed one refused.
        retire: Rows the rule no longer names, first funded by a paycheck this
            pass could write into, that carry nothing of the owner's, to be
            deleted.
        taken_into_line: ``(row, place_in_line)`` for every row with no place
            in a schedule's line that answers, by its date, an occurrence the
            rule names whose place no row holds (task#5768), one row a place:
            the place is written onto it, whatever its state and wherever it
            sits, so it answers the occurrence by the key a re-dating carries
            (:func:`_taken_into_line`).  A row here may also be in *update* or a
            conflict list; the place is the one thing written on a paid one.
        re_dated: One :class:`ReDatedRow` per unpaid row whose place now has another
            date, today or later (:meth:`~app.services._line_dates.LineDates.moves`,
            **ruling#5204**): its date, its paycheck and its due dates are written,
            wherever it sits.  A row here may also be in *update* or a conflict list:
            a row its owner priced by hand moves and keeps its price, and is still
            asked about when the price it would follow changed.
        overridden_ids: Conflicts -- the owner set this row's amount by hand.
        deleted_ids: Conflicts -- the owner removed this row.
        retained_ids: Conflicts -- the row carries the owner's own records, and
            applying the definition change would have destroyed or
            re-attributed them (finding **N-292**).  A live row changed by hand is
            here too when it is in *off_schedule_ids*: its records keep it whatever
            its owner answers, so it is reported.
        off_schedule_ids: Those of *overridden_ids* and *deleted_ids* the schedule has
            no occurrence for any more
            (:func:`~app.services._line_dates.schedule_names`, task#6204).  Handed back
            to its definition, one with no records would be retired.
    """

    update: list
    create_in: "list[PlacedRow]"
    retire: list
    taken_into_line: "list[tuple[object, int]]"
    re_dated: "list[ReDatedRow]"
    overridden_ids: "list[int]"
    deleted_ids: "list[int]"
    retained_ids: "list[int]"
    off_schedule_ids: "list[int]"


class UnruledWork(NamedTuple):
    """What a RULE-LESS definition's edit will do to its rows, decided first.

    :func:`classify_unruled_work` fills this by reading only, and each
    engine's twin writes -- the shape :class:`MaintainWork` gives the
    regular pass, for the one definition kind that does not regenerate.

    Attributes:
        update: The rows the definition speaks to: every row handed in except
            those retained.
        retained_ids: Conflicts -- the definition moved the account the row's
            records are attributed to (finding **N-292**), so the row is left
            exactly as found and the owner is told.
    """

    update: list
    retained_ids: "list[int]"


def classify_unruled_work(rows, *, with_records, reattributed) -> UnruledWork:
    """Decide what a rule-less definition's edit does to each row, WITHOUT writing.

    **The maintain pass's ONE retention rule, for the shape that has no
    occurrences to name or drop**: a rule-less definition places its rows by
    hand and no regeneration considers them, so the only refusal left is
    :func:`classify_maintain_work`'s account arm -- a row whose account the
    definition moved and which holds the owner's records is retained; every
    other row takes the definition whole.  Both engines' twins
    (``transfer_recurrence.propagate_to_unruled_template``,
    ``recurrence_engine.propagate_to_unruled_definition``) spelled this inline
    beside their own write until plan step ``balance:X-bi-7a``; it lives here
    so the two cannot part, for the reason the regular pass's decision does.
    The TRANSFER twin is its one caller since ``credit_card:CC-5-2`` (ruling
    **R-CC36**: a transaction row's account move re-files nothing).

    Args:
        rows: The definition's live, rule-owned rows, as the route selected
            them (Projected, not overridden, not soft-deleted).
        with_records: The ids among *rows* carrying the owner's own records.
        reattributed: The ids among *rows* an account move would re-file.

    Returns:
        The :class:`UnruledWork`, rows in the order given.
    """
    retained = [row.id for row in rows if row.id in reattributed and row.id in with_records]
    held = set(retained)
    return UnruledWork(
        update=[row for row in rows if row.id not in held],
        retained_ids=retained,
    )


class MaintainOutcome(NamedTuple):
    """What one maintain pass actually did, for the audit event and the raise.

    Attributes:
        created: Rows created this pass -- the value each engine's
            ``regenerate_for_template`` returns, which keeps the meaning every
            caller already reads it with.
        updated: Rows brought into line in place.  Before plan steps R10-a and
            R10-b these were deleted and recreated, so they appeared in
            *created*.
        removed: Rows the rule no longer names that carried nothing.
        overridden_ids: See :class:`MaintainWork`.
        deleted_ids: See :class:`MaintainWork`.
        retained_ids: See :class:`MaintainWork`.
    """

    created: list
    updated: list
    removed: list
    overridden_ids: "list[int]"
    deleted_ids: "list[int]"
    retained_ids: "list[int]"

    @classmethod
    def after(cls, work: "MaintainWork", created: list, updated: list):
        """Return the outcome of applying *work*, given what the write did.

        **Four of the six fields are the DECISION read back**, and only
        *created* and *updated* are news: a row the pass retired is
        ``work.retire``, and the three conflict lists were settled before
        anything was written.  Stating that mapping once is what stops the two
        engines each spelling it out -- pylint's ``duplicate-code`` measured
        exactly this ten-line tail the moment the transfer engine grew its
        maintain pass (plan step R10-b), and a one-sided disable would have
        preserved a copy rather than removed one.

        Args:
            work: The classified :class:`MaintainWork` this pass applied.
            created: The rows the write added.
            updated: The rows it brought into line.

        Returns:
            The :class:`MaintainOutcome` for the audit event and the raise.
        """
        return cls(
            created=created,
            updated=updated,
            removed=work.retire,
            overridden_ids=work.overridden_ids,
            deleted_ids=work.deleted_ids,
            retained_ids=work.retained_ids,
        )


def classify_maintain_work(
    selector, existing, named, *, with_records, reattributed,
) -> MaintainWork:
    """Decide what a maintain pass must do to each row, WITHOUT writing.

    The whole decision of ruling **R-R19**: a row the rule still names is
    maintained, a row it no longer names is retired, and either becomes a
    conflict the moment the owner's own records are in the way.  A row left over
    from a paycheck that has ended is maintained whatever the rule names now, and
    when nothing repeats any more (**ruling#4960**, :class:`NamedOccurrences`).
    It READS --
    its own claimants among them -- and writes nothing, so what a regeneration
    decides can still be asserted without a database write.

    **A row is retained rather than changed in exactly two shapes**, and both
    are finding **N-292**: the rule no longer fires for this row's occurrence,
    or the definition has moved the ACCOUNTS the row's records are attributed
    to.  Neither is safe to apply silently, so the pass leaves the row exactly
    as it found it and asks.  The second shape is the engine's to claim.

    **"Still names it" is asked of the row's OCCURRENCE since plan step R17**,
    where it was asked of the row's pay PERIOD, and of the key the row holds
    since step#5216 (``_occurrence_claims.answer_key``: its place in its
    schedule's line, else its date), which *named* has already settled.  That
    is the same re-keying
    ledger row **D57** forced on the generate path, made here for the same
    reason: the period a row sits in is where its money lands, not what the row
    answers, and the owner can move it.  The developer ruled the consequence on
    2026-08-28 -- a row whose occurrence the rule has dropped is NOT named, so
    it retires when it carries nothing and is held back as a conflict when it
    carries the owner's records.  **Dropped means dropped from a paycheck this
    pass could write into** (**ruling#4960**, 2026-12-20): a bill first funded by
    a paycheck that had ended was read as dropped too, though the pass had only not
    looked there.  A row is never silently re-pointed at whatever
    occurrence is left over in its paycheck: that is a deduction only if every
    row answers some occurrence, and a NULL ``occurs_on`` denies it.  Ruling
    **recurrence:R-R49** is that lesson's home and carries what it cost, an
    adversarial review having cut the same inference from the one-time
    ``occurs_on`` backfill -- where it paired a ``$12.34`` envelope
    roll-forward with a car payment nine paychecks away.  That backfill script
    was RETIRED 2026-09-06, so the ruling is the citation that still resolves.

    **A NULL ``occurs_on`` row answers no occurrence, so it is never named --
    and this pass therefore RETAINS it as a conflict** (finding **REC-516**,
    developer ruling 2026-09-08).  A record-free one used to RETIRE, which is
    a HARD DELETE at ``_maintain`` and at ``transfer_recurrence``, on the
    reading that a row no rule claims is a row the rule dropped; one that
    carried the owner's records was already retained.  Those are different
    facts: *answers no occurrence* is a property of the ROW, *the rule stopped
    naming this occurrence* is a property of the RULE, and only the second
    licenses a deletion.

    **Retaining rather than skipping silently is the developer's ruling, and
    the figure is why.**  The definition has moved past such a row and cannot
    be applied to it: measured on a template repriced ``$100.00 -> $250.00``
    and renamed, the undated row keeps ``$100.00`` and its old name for good
    while its dated sibling moves, and no reader ever learns.  So the owner is
    told, through the word this pass already had for it.

    **The delete was silent and no count could see it**, which is why it stood.
    Reproduced 2026-09-08 on a planted row: the pass deleted it and the create
    arm immediately answered the freed occurrence, so the engine reported
    ``deleted_count: 1, created_count: 1`` with every conflict count at zero
    and the table the same size before and after.

    *How many rows this reaches is a property of the DATABASE, not of this
    code, and the two the developer runs disagree.*  Measured 2026-09-08:
    PRODUCTION holds six undated transactions, all immutable, and 54 undated
    transfers of which three are immutable and 51 soft-deleted -- so none was
    reachable, though restoring any of those 51 would have armed one.  The DEV
    database was cloned from a pre-R17 production and holds 622 undated
    transactions and 175 undated transfers, **598 of them mutable, carrying no
    owner records, and reachable by this branch before it became a skip**.
    A count measured on one database is not a property of the predicate; what
    is safe to rely on is the branch's own rule, not the population it happens
    to find.

    **A retained undated row also SUPPRESSES the occurrence its paycheck
    holds**, and that is the cost of the claim above rather than a second
    defect: the row holds its whole pay period, so an occurrence the rule
    NAMES there is blocked and no row is written for it -- measured at one
    unanswered occurrence on a single moved row.  Retiring the row used to
    free the paycheck and let the create arm answer it.  This pass now agrees
    with the GENERATE path, which has held a paycheck this way since **R17**,
    so the two stopped disagreeing about what an undated row claims.

    **This branch is scaffolding and says so.**  The root cause is that a
    template-linked, non-override row can exist without recording the
    occurrence it answers -- ``carry_forward_service`` already avoids it by
    flagging its rows ``is_override``, and the one-time transfer's producer
    (``one_time_transfer.place_one_time_transfer``) has recorded its own due
    date as the occurrence since plan step ``balance:X-ci-1`` (ruling
    **R-BAL94**), though the one-time transfers born undated before it still
    stand.  When every such row records an occurrence this branch stops being
    reachable and is deleted rather than kept quiet.

    **The claims that decide CREATE come from *claimants*, NOT from *existing*,
    and that distinction is ledger row D57 on this path.**  *existing* is a
    PERIOD set -- the pass's write window, bounded by its ``effective_from`` --
    and the row that answers an occurrence need not be in it: the owner may
    have moved that row to a paycheck the window does not reach.  An
    adversarial review of this leaf measured the consequence at the service
    seam, through the salary door (``salary_regeneration`` regenerates with
    ``effective_from=date.today()``): a row moved back one paycheck left
    ``existing`` while its occurrence stayed named, and the create arm answered
    that occurrence a SECOND time -- silently where the moved row is still an
    override, and as an unhandled ``IntegrityError`` once the conflict chooser
    has cleared that flag.  :func:`rows_claiming` is period-unscoped for
    exactly this reason, and the generate path has consumed it from the start.

    **The retired rows are removed from the claimants first, and since finding
    REC-516 that subtraction can remove nothing.**  It was load-bearing while
    an undated row could retire: such a row holds its whole paycheck
    (:class:`OccurrenceClaims`), so classifying after the claims read let one
    row both block a write and be deleted in the same pass, leaving a period
    the rule names with no row at all.  Now that an undated row is retained,
    the two sets are DISJOINT by construction -- every row in ``work.retire``
    is dated and holds a key no placement names, while :func:`rows_claiming`
    returns only rows that are undated or hold a key a placement names, both
    read off the same ``placements`` through the same key
    (``_occurrence_claims.answer_key``).  **It is kept as
    a FORWARD GUARD, not because its old reason still holds**: it costs one set
    build and it is what stops a future arm that routes an undated row back to
    ``retire`` from silently re-creating the pairing.

    **The claims are read over the rule's whole line, not the occurrences this
    pass writes alone** (task#5768), because the same rows answer a second
    question: which rows with no place a schedule takes into its line
    (:attr:`MaintainWork.taken_into_line`).  A schedule added to a one-off, or
    a cleared schedule added again, meets rows answering its dates by date,
    paid ones in paychecks long ended among them, and the place it writes on
    each is what a later re-dating carries.  The create arm still asks only
    *named.placements*: an occurrence's keys are its own, so a row read for
    another of the line's occurrences blocks none of them.

    **Shared by both engines since plan step R10-b, over two ID SETS rather
    than a model.**  Every question this asks about a row is one both a
    Transaction and a Transfer answer identically, and the two that are NOT
    (what "records" means, and what "the definition moved the accounts" means,
    since a transfer has two of them) arrive already resolved as sets of ids.

    Args:
        selector: This pass's :class:`TemplateRowSelector` -- what
            :func:`rows_claiming` is asked about.  Taken rather than handed the
            claimants themselves, because "the rows that already answer these
            occurrences" and "the rows this pass may maintain" are two
            DIFFERENT reads that a caller could pair wrongly, and two values
            that have to agree is the shape this module exists to remove.
        existing: Every row of this template in the pass's WRITE WINDOW at
            or after its bound.  The window half is the load-bearing one:
            it is what keeps this domain a superset of the plan's, and so
            what makes the RETIRE branch reachable.  It decides CLASSIFICATION
            -- update, retire, retain, and retain-as-undated -- and
            deliberately not creation.  One its owner changed by hand or deleted
            is held back, and said to be off the schedule where it is
            (:func:`_hold_back`).
        named: The pass's :class:`NamedOccurrences`.  A template whose recurrence
            was CLEARED names no placement and keeps the rows left over alone, so
            every other dated row is an orphan.  Its placements were a
            ``{period_id: occurs_on}`` map for one step, between plan step R17's
            two leaves; a map keyed by period cannot state two occurrences in
            one paycheck, which is exactly what the re-keyed index now stores.
        with_records: Ids of rows carrying the owner's own records, resolved by
            the engine from its own table -- purchases, a note, a settlement
            record or a statement link.
        reattributed: Ids of rows an ACCOUNT move would re-file (**R-CC36**).

    Returns:
        The :class:`MaintainWork` this pass should apply.
    """
    work = MaintainWork(
        update=[], create_in=[], retire=[], taken_into_line=[], re_dated=[],
        overridden_ids=[], deleted_ids=[], retained_ids=[], off_schedule_ids=[],
    )
    for row in existing:
        hold = owner_hold_on(row)
        if hold == BLOCK_IMMUTABLE:
            continue
        if hold is not None:
            _hold_back(work, row, hold, named, with_records)
            continue
        # An UNDATED row is RETAINED, never retired (finding **REC-516**,
        # developer ruling 2026-09-08).  It answers no occurrence, so it is
        # not the rule's row to rewrite; but "answers no occurrence" is not
        # "the rule dropped this occurrence", and only the second is a reason
        # to delete.  It still claims its PAY PERIOD through
        # :class:`OccurrenceClaims`, so leaving it here cannot let the create
        # arm answer that paycheck twice.
        #
        # It is RETAINED rather than skipped silently because the definition
        # has moved past it and cannot be applied to it: a template repriced
        # $100.00 -> $250.00 leaves this row at $100.00 for good, and it
        # suppresses the correctly-priced row its paycheck would otherwise
        # receive.  ``retained_ids`` is this pass's existing word for exactly
        # that -- *the definition moved and I refused to apply it* -- and the
        # pre-REC-516 code already raised it for the undated rows that carried
        # the owner's records, so this restores that prompt rather than
        # inventing one.  It reports without blocking: ``_pass`` writes the
        # creates and updates, then raises.
        #
        # One before the save takes effect is not reported: what the save says of a
        # row is not said of it yet, so nothing was refused.
        if row.occurs_on is None:
            if row.id not in named.before_the_edit:
                work.retained_ids.append(row.id)
            continue
        if row.id not in named.kept:
            if row.id in with_records:
                work.retained_ids.append(row.id)
            else:
                work.retire.append(row)
            continue
        if row.id in named.before_the_edit:
            continue
        if row.id in reattributed and row.id in with_records:
            work.retained_ids.append(row.id)
            continue
        work.update.append(row)

    retiring = {row.id for row in work.retire}
    claimants = [
        row for row in rows_claiming(selector, named.line)
        if row.id not in retiring
    ]
    claims = OccurrenceClaims.over(claimants)
    work.create_in.extend(
        PlacedRow(
            placement.period.period_id, placement.occurrence,
            placement.place_in_line,
        )
        for placement in named.placements
        if not claims.blocks(placement)
    )
    work.taken_into_line.extend(_taken_into_line(claimants, named.line))
    work.re_dated.extend(_re_dated(claimants, named.dates))
    return work


def _hold_back(
    work: MaintainWork, row: Transaction | Transfer, hold: str,
    named: NamedOccurrences, with_records: Collection[int],
) -> None:
    """File *row*, one its owner changed by hand or deleted, under what the owner is told of it.

    Args:
        work: The pass's :class:`MaintainWork`, appended to.
        row: The row.
        hold: :func:`owner_hold_on`'s answer, :data:`BLOCK_OVERRIDE` or
            :data:`BLOCK_DELETED`.
        named: The pass's :class:`NamedOccurrences`.  One of a definition that repeats no
            more has no schedule for a row to be off.  A row it keeps as left over from an
            ended paycheck stays whatever the schedule names (**ruling#4960**), and one
            answering no date was never on it.
        with_records: See :func:`classify_maintain_work`.
    """
    held = work.overridden_ids if hold == BLOCK_OVERRIDE else work.deleted_ids
    held.append(row.id)
    if (
        named.dates is None or row.occurs_on is None or row.id in named.kept
        or schedule_names(named.dates.resolved, named.dates.calendar, row)
    ):
        return
    work.off_schedule_ids.append(row.id)
    if row.id in with_records and not row.is_deleted:
        work.retained_ids.append(row.id)


def _re_dated(claimants, dates) -> "list[ReDatedRow]":
    """Return each of *claimants* its line moves to a new date, with where it goes.

    **Asked of the claimants, which no paycheck bounds, and not of the pass's own
    window** (step#5216): that window opens at the form's "Amount effective from" day,
    which can be later than a row that moves, and a row left unpaid in an ended
    paycheck moves too.  Every row holding one of the line's places is a claimant.

    Args:
        claimants: The rows the claims read returned for the rule's whole line, less
            those the pass retires.
        dates: :attr:`NamedOccurrences.dates`.

    Returns:
        The :class:`ReDatedRow` values, in the order the rows were read.
    """
    if dates is None:
        return []
    moves = ((row, dates.moves(row)) for row in claimants)
    return [
        ReDatedRow(row, placement) for row, placement in moves
        if placement is not None
    ]


def _taken_into_line(claimants, line) -> "list[tuple[object, int]]":
    """Return each row with no place that *line* takes in, with the place it takes.

    **A schedule that names a date a row with no place answers takes that row
    into its line** (task#5768, decided on step#5216 in "What a row with no
    place answers, and a cleared schedule's rows"): rulings **R-BAL25** and
    **R-BAL94** say a one-off's row, and a cleared schedule's survivor, answer
    their date, so a schedule added later that names the date adopts the row.
    The claims read already honours that by the date
    (:class:`~app.services._occurrence_claims.AnswersBy`); writing the place
    makes it durable, so when task#5689's re-dating moves the line's dates the
    row goes with its place rather than leaving its occurrence owed again.
    Every state is taken in -- paid, re-priced, deleted -- because every state
    claims (:meth:`~app.services._occurrence_claims.OccurrenceClaims.over`).

    **One row takes a place, though two can answer its date** (task#5915,
    ruling#5996): a cleared transfer schedule can leave two real payments on
    one day, and a place is one live row's
    (``idx_transfers_template_scenario_place``).  A live row takes it ahead of a
    deleted one, one still to be paid ahead of one paid, credited or cancelled,
    and then the oldest.  The one still to be paid goes first because it is the
    one a later re-dating moves and the edit page's "Next due" box shows.  The
    other keeps its date and no place: it answers that date still, so nothing
    is written beside the two, and a deleted one brought back later meets no
    row at its place.

    **A place some row already holds is not taken**, in any state, because
    that row answers it.  The migration placed every row on a date its
    schedule named, and a clear takes every place away, so the rows a schedule
    meets with no place are a one-off's and a cleared schedule's, none of them
    beside a placed one.  The exception is a row on a date its schedule did
    not name when the migration ran (four on the 2026-12-22 dump, all dated
    before their rule's start after its day moved): an edit that moves the
    start or the day can make the rule name such a date while another row
    holds its place, and taking it in would give two live rows one place,
    which ``idx_transactions_template_scenario_place`` (and its transfer twin)
    refuses.  It keeps answering its date, as it did.

    Args:
        claimants: The rows the claims read returned for *line*, less those
            the pass retires: every row holding one of the line's places, every
            row with no place on one of its dates, and every undated row in one
            of its paychecks, in any state.
        line: :attr:`NamedOccurrences.line`.  The walk gives each date one place.

    Returns:
        ``(row, place)`` pairs, no place twice.
    """
    held = {row.place_in_line for row in claimants if row.place_in_line is not None}
    place_on = {placement.occurrence: placement.place_in_line for placement in line}
    taking = {}
    for row in sorted(claimants, key=_takes_a_place_first):
        if row.place_in_line is not None or row.occurs_on not in place_on:
            continue
        place = place_on[row.occurs_on]
        if place not in held:
            taking.setdefault(place, row)
    return [(row, place) for place, row in taking.items()]


def _takes_a_place_first(row) -> "tuple[bool, bool, int]":
    """Return the order rows on one date are offered its place in, the first taking it.

    Args:
        row: A Transaction or Transfer a pass reads, saved.

    Returns:
        Whether it is deleted, whether its status is final (Paid, Received, Credit or
        Cancelled), and its id, so the oldest live row still to be paid sorts first.
    """
    return (
        row.is_deleted,
        row.status is not None and row.status.is_immutable,
        row.id,
    )


def rows_this_pass_may_maintain(selector, schedule, effective_from) -> list:
    """Fetch the template-linked rows a regenerate pass is allowed to act on.

    Shared by both recurrence engines' ``regenerate_for_template`` to collect
    the rows eligible for the maintain / retire decision.  The only per-engine
    differences are the model class and the template foreign-key column, so
    both are parameters.

    **It selects on a period-ID SET, and the set is the pass's own write
    window** (pay-calendar plan step C2-f3c).  It was
    ``query_rows_from_effective_date``: a ``JOIN budget.pay_periods ON ... WHERE
    pay_periods.end_date >= :effective_from``.

    **This is a CUTOVER, not the repair of a divergence, and an adversarial
    review of C2-f3c is why that is said plainly.**  A first draft of this
    paragraph claimed the old select read the STORED end while
    ``resolve_generation_plan`` filtered the DERIVED one, and it was false:
    that function resolved the ORM row out of the write window BEFORE applying
    the bound, deliberately and with a comment saying so, precisely so both
    halves read the same stored column.  They agreed.  What C2-f3c does is move
    them BOTH onto the derived end, ahead of plan step **C4-c** dropping the
    column they agreed on -- and the reason that was safe is a separate
    invariant, not a bug being fixed: ``pay_period_write`` was the only writer
    of ``end_date`` in ``app/`` and rewrote every stored end from the derivation
    on every pass.  Measured 2026-08-19 on production: 62 periods, zero rows
    where the two differ.  C4-c then removed the column, so there is one end
    and this paragraph records why the swap moved no figure rather than a
    choice anything still has.

    **The domain is the WINDOW, and it must be a SUPERSET of the plan's named
    set** or ``_maintain``'s RETIRE branch could never fire: a row is retired
    precisely because the rule NO LONGER names its period, so the rows offered
    here have to include the periods the plan does not.  They do, by
    construction -- the plan is this same window intersected with the periods
    the rule names, under the same bound.  A superset rather than a strict one:
    where the rule names every period of the window the two sets are EQUAL,
    which is the ordinary case for an every-paycheck template and the case in
    which nothing is retired.  Both live callers pass a whole-schedule window,
    so the set is every one of the owner's periods.

    **Bounding by the window is also what let ``regeneration_bound`` go.** That
    helper turned "no lower bound" into the window's opening date, because a
    sweep bounded only by the SCHEDULE's opening would retire rows from the
    owner's first payday forward while regenerating inside the window alone.
    A window-shaped domain cannot do that whatever the bound is, so ``None``
    once again plainly means "no lower bound".

    Args:
        selector: This pass's :class:`TemplateRowSelector`.
        schedule: The pass's
            :class:`~app.services.generation_schedule.GenerationSchedule` --
            the owner's calendar plus the periods this pass may write into.
        effective_from: Only rows whose pay period ends on or after this date
            are returned, so the current period is included when the date falls
            mid-period.  ``None`` applies no lower bound.

    Returns:
        A list of matching model instances, including soft-deleted and
        immutable rows -- the caller classifies them.
    """
    return _rows_in_periods(selector, [
        period.period_id
        for period in schedule.calendar.saved()
        if schedule.writes_into(period, effective_from)
    ])


def _rows_in_periods(selector, period_ids) -> list:
    """Return this template's rows, in this scenario, in *period_ids*.

    **THE statement of the query both fetches run.**
    :func:`rows_this_pass_may_maintain` is its only caller since plan step
    **R17** deleted the generate path's period-scoped fetch -- that path now
    selects on the CLAIM (:func:`rows_claiming`), because the row answering an
    occurrence need not sit in the period the plan names for it.  Kept as its
    own function because the maintain domain is genuinely a period SET (the
    pass's write window) and stating that query once is what this module is.

    Args:
        selector: This pass's :class:`TemplateRowSelector`.
        period_ids: The ``budget.pay_periods.id`` values to look in.  Empty
            short-circuits without a query -- ``IN ()`` is not valid SQL and a
            pass with no periods has nothing to find.

    Returns:
        Every matching row, in no particular order.
    """
    ids = list(period_ids)
    if not ids:
        return []
    return (
        db.session.query(selector.model)
        .filter(
            selector.template_fk_col == selector.template.id,
            selector.model.scenario_id == selector.scenario_id,
            selector.model.pay_period_id.in_(ids),
        )
        .all()
    )
