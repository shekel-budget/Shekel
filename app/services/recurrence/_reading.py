"""
Shekel Budget App -- Reading a stored recurrence rule (plan step R4b-2)

The door a written recurrence is READ through, symmetric with
:mod:`app.services.recurrence._authoring`, which is the door one is written
through.  One composition and its projections, over the authored state
:func:`~app.services.recurrence._stored.recurrence_spec` reads off the row:

* :func:`read_rule` -- **THE composition**: resolve the row against the
  owner's schedule, then walk and place its occurrences, keeping BOTH halves
  and the horizon the walk reached (plan step R7d-f-2).
* :func:`resolved_recurrence` -- the first half alone, for a caller that wants
  what the rule MEANS and not where its rows land.
* :func:`rule_occurrences` -- the second half alone, the shape three surfaces
  and the frozen baseline have always taken.
* :func:`placed_occurrences` -- the filter three surfaces take of that answer,
  and :func:`placed_periods`, its projection onto the period.

**One caller needs both halves, and that is why :func:`read_rule` exists**
(plan step R7a).  The Recurring surface resolves every rule to date its "Next"
column and now also to describe its cadence; composing the two steps at the
call site would put the resolve-then-place sequence in two places, so the
composition lives here once and the page takes the value whole.  Nothing is
computed and discarded: a caller that wants only the meaning
(:func:`resolved_recurrence`) never walks an occurrence.

Four surfaces asked :func:`rule_occurrences` the same question when it was
built, and they must not be able to disagree:

* ``recurrence_engine.resolve_generation_plan``, the generation seam both
  engines share, which turns the answer into rows -- since plan step R7d-c-2
  through ``recurring_definition.read_definition``, which is this
  composition with the destination's derived stop applied;
* ``recurring_view``, whose next-date column must name the date the grid cell
  it points at will carry -- through the same door since plan step R7d-d;
* ``routes._recurrence_preview``, the form's live "next five occurrences"
  fragment, which must show what saving would produce -- through the composed
  door since plan step R7d-f-2 (``recurring_definition.resolved_submission``),
  the same walk narrowed by the destination;
* ``tests.oracles.recurrence_baseline``, the frozen behaviour snapshot every
  step of the redesign is measured against.

The door is this module's composition plus one narrowing, so the two readers
that took it still answer from ONE walk; what they no longer share with the
two below is the un-narrowed value.

**This replaced ``recurrence_engine.match_periods``** (plan step R4b-2).  That
adapter answered in PERIODS and applied a caller's lower window bound itself,
so two facts were computed and thrown away: the occurrence DATE, which the
repeat refusal needed to name (plan ledger row D19), and WHY an occurrence had
no pay period (row D7).  Both are in the answer now.  The lower bound went back
to the callers that have one, because it is a display / regeneration boundary
rather than a property of the recurrence, and conflating those two is what
defect D2 was.

It lives here rather than in ``recurrence_engine`` because it writes nothing:
that module carries the session, the models and the row-creation state machine,
and three of the four callers above want none of it.  It lives here rather than
in ``_occurrence`` because it takes an ORM row, and ``_occurrence`` is pure by
contract.

Flask-isolated and read-only: it touches no session and issues no query -- the
owner's schedule arrives as a
:class:`~app.services.pay_calendar.PayCalendar` the caller already holds.
"""
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date

from app.models.recurrence_rule import RecurrenceRule
from app.services.pay_calendar import DerivedPeriod, PayCalendar
from app.services.recurrence._bounds import BoundReading, end_bound_from_columns
from app.services.recurrence._frequency import RecurrenceResolutionError
from app.services.recurrence._placement import (
    OccurrencePlacement,
    occurrence_placements,
)
from app.services.recurrence._resolution import (
    ResolvedRecurrence,
    resolve_line,
)
from app.services.recurrence._spec import FIRST_PLACE_IN_LINE, AuthoredLine
from app.services.recurrence._stored import authored_line, where_its_repeat_began


@dataclass(frozen=True)
class RuleReading:
    """One stored rule, read against its owner's schedule.

    Both halves of :func:`read_rule`'s answer, held together so a caller that
    needs each of them asks once -- and, since plan step R7d-f-2, how far the
    walk that produced them reached.

    Attributes:
        resolved: What the rule MEANS on the two axes, or ``None`` when the
            owner has no pay periods -- see :func:`resolved_recurrence` for why
            that one refusal is answered rather than raised.
        placements: Every ``(occurrence, pay period)`` pair the rule names
            through the schedule's horizon whose row lands where the app keeps
            books (plan step ``pay_calendar:C18-a``); empty when *resolved* is
            ``None``, because a schedule with no periods can host nothing.
        below_the_books: The pairs the rule names that its books drop
            (:attr:`~app.services.recurrence.BooksWalk.below_the_books`) --
            never rows, read by :meth:`bound_reading` alone, because an
            occurrence inside the opening still HAPPENED and a count bound
            spends it (ruling **R-PC94**).  Empty by default: a reading with
            no books floor drops nothing.
        deleted: The pairs its owner deleted
            (:attr:`~app.services.recurrence.BooksWalk.deleted`, step#5217) -- never
            rows, and read by :meth:`bound_reading` alone too, which counts their
            places and owes nothing for them.
        horizon: The last day the schedule the walk ran against reaches
            (:meth:`~app.services.pay_calendar.PayCalendar.horizon`), or
            ``None`` when it holds no pay periods.  **The fact that tells a
            finished definition from an unextended schedule**, carried ON the
            value the walk produced rather than beside it (plan step R7d-f-2,
            plan ledger row **N-514**): :func:`has_ended` took the calendar as
            a third argument until then, so a caller could pair a reading
            with another owner's or another day's calendar and be answered a
            confident "ended" about a live commitment.  Its one caller
            handed the pass's own calendar, so the pairing was kept by a
            contract --
            rule 14's tell -- and now there is nothing to keep: the walk's
            window end IS this value (``occurrence_placements`` walks through
            the calendar's horizon), and the value travels with the placements
            it bounded.
    """

    resolved: ResolvedRecurrence | None
    placements: tuple[OccurrencePlacement, ...]
    horizon: date | None
    below_the_books: tuple[OccurrencePlacement, ...] = ()
    deleted: tuple[OccurrencePlacement, ...] = ()

    def __post_init__(self) -> None:
        """Refuse a value whose halves disagree.

        A rule that could not be resolved named no occurrence, so placements
        without a meaning is a value that contradicts itself; and a walk that
        placed anything ran against a schedule that reaches somewhere, so
        placements with no horizon is one too
        (``_placement._walk`` answers ``()`` before it walks when the
        horizon is ``None``).  Both counts are over EVERY placement the
        reading carries, those the books drop and those deleted included.  Checks rather
        than docstring guarantees, for the reason
        :class:`~app.services.recurrence.OccurrencePlacement` records in its
        own: this project has been burned by an invariant the generated
        ``__init__`` did not enforce.

        Raises:
            RecurrenceResolutionError: When there are placements but no
                resolved meaning, or placements but no horizon.
        """
        named = len(self.placements) + len(self.below_the_books) + len(self.deleted)
        if self.resolved is None and named:
            raise RecurrenceResolutionError(
                f"a rule reading carries {named} placement(s) "
                f"with no resolved meaning.  A recurrence that could not be "
                f"resolved names no occurrence, so the pair disagrees with "
                f"itself and a caller filtering on one field would read the "
                f"other."
            )
        if self.horizon is None and named:
            raise RecurrenceResolutionError(
                f"a rule reading carries {named} placement(s) "
                f"with no horizon.  A walk places nothing on a schedule that "
                f"reaches nowhere, so the placements were walked against some "
                f"other schedule than the one this value claims."
            )

    def from_place(self, first: int) -> "RuleReading":
        """Return this reading with the places from *first* on alone.

        What asks about the way a definition repeats NOW hands in where that began
        (:func:`~app.services.recurrence.where_its_repeat_began`): the walk names the bills
        of an older way of repeating too (step#5218), and the amount and the monthly figure
        shown beside such an answer are the current one's.

        Args:
            first: The first place kept.

        Returns:
            The reading.
        """
        return replace(
            self,
            placements=tuple(
                one for one in self.placements if one.place_in_line >= first
            ),
            below_the_books=tuple(
                one for one in self.below_the_books if one.place_in_line >= first
            ),
            deleted=tuple(one for one in self.deleted if one.place_in_line >= first),
        )

    def bound_reading(self) -> BoundReading:
        """Return what a closing bound needs to know about this reading.

        The projection every :meth:`~app.services.recurrence.EndBound
        .has_closed` and :meth:`~app.services.recurrence.DerivedStop
        .has_closed` takes: the occurrence dates the walk emitted, and how far
        the schedule reached.  Stated once here rather than at each caller,
        so the two facts a :class:`~app.services.recurrence.BoundReading`
        pairs are read off ONE value and cannot be paired from two.

        **Every occurrence the rule names, the ones its books drop included**
        (ruling **R-PC94**): the books decide which occurrences become rows,
        never when the rule ends, so an "after N times" rule whose first
        occurrence falls inside the opening still finishes on its Nth.  With
        the last place it reached (step#5216), so that Nth is a place
        in the line rather than the Nth date this walk names.

        **One its owner deleted is a place it reached and a date it does not owe**
        (step#5217): $50.00 "after 12 times" with the 12th deleted has ended once the
        11th is behind it.

        Returns:
            The :class:`~app.services.recurrence.BoundReading` -- empty
            occurrences, a ``None`` horizon and no place reached for a
            reading of an owner with no pay periods, which every bounded shape
            reads as "still owes" (see
            :class:`~app.services.recurrence.BoundReading`).
        """
        named = (*self.placements, *self.below_the_books)
        newest_begin = (
            FIRST_PLACE_IN_LINE if self.resolved is None
            else self.resolved.newest.from_place
        )
        return BoundReading(
            occurrences=tuple(sorted(placement.occurrence for placement in named)),
            horizon=self.horizon,
            last_place=max((
                newest_begin - 1,
                *(placement.place_in_line for placement in (*named, *self.deleted)),
            )),
        )


def resolved_line(
    line: AuthoredLine, calendar: PayCalendar,
) -> ResolvedRecurrence | None:
    """Return what *line* MEANS against its owner's schedule, or ``None`` for none.

    **This is where the empty-schedule refusal is answered rather than
    raised**, and only this one.
    :func:`~app.services.recurrence.resolve_line` refuses an owner with no pay
    periods -- rightly, since registration bootstraps one and an owner with
    none is a broken invariant -- but the Recurring surface renders every
    definition a user has, and taking a whole page to a 500 for a state no
    rule of THIS rule's is wrong about would be the fence rather than the fix.
    The other four refusals ``resolve`` makes are about the rule ITSELF and
    must not be swallowed with it, which is why this is a guard on one
    condition rather than a short-circuit before the call.  Finding F-10's
    ruling is what closes the question of whether an empty schedule should
    exist at all.

    **Split out of :func:`resolved_recurrence` at plan step R16-b-2** so the
    read pass's resolution memo
    (:meth:`~app.services.balance_at.BalanceContext.resolved_recurrence_of`)
    can key an entry by the line it reads ONCE and then resolve that same
    value, instead of reading the rule's columns a second time inside the
    resolver: a memo of a pure function is keyed by the function's inputs, and
    this function IS that pure function, with the one answered refusal above
    it.

    Args:
        line: What the rule AUTHORS, as :func:`~._stored.authored_line` reads it, or one
            repeat alone.
        calendar: The OWNER's WHOLE pay-period schedule, which each set of terms' first
            occurrence is measured against.

    Returns:
        The :class:`~app.services.recurrence.ResolvedRecurrence`, or ``None``
        when the owner's schedule holds no pay periods.

    Raises:
        RecurrenceResolutionError: When the line cannot be resolved against
            *calendar* -- an unmodelled pattern, a non-positive interval, a
            day / month outside its column's domain, or one paired with
            another user's schedule.
    """
    if not calendar.periods:
        return None
    return resolve_line(line, calendar)


def resolved_recurrence(
    rule: RecurrenceRule, calendar: PayCalendar,
) -> ResolvedRecurrence | None:
    """Return what *rule* MEANS against its owner's schedule.

    The first of :func:`read_rule`'s two steps, exposed on its own for the
    callers that want the cadence and not its rows -- the Recurring surface's
    archived drawer describes every archived definition and places none.

    Composes the two readers in the module docstring's order: the rule's
    authored line (:func:`~._stored.authored_line`), resolved against the owner's schedule
    by :func:`resolved_line`, which is where the empty-schedule refusal is
    answered rather than raised.

    Args:
        rule: The stored (or transient) recurrence rule.
        calendar: The OWNER's WHOLE pay-period schedule, which the rule's first
            occurrence is measured against.

    Returns:
        The :class:`~app.services.recurrence.ResolvedRecurrence`, or ``None``
        when the owner's schedule holds no pay periods.

    Raises:
        RecurrenceResolutionError: When the rule cannot be resolved against
            *calendar* -- an unmodelled pattern, a non-positive interval, a
            day / month outside its column's domain, or a rule paired with
            another user's schedule -- or when its stored cadence names a unit
            or placement this application does not model
            (:func:`~._stored.authored_line`).  **The unreadable cadence is refused
            BEFORE the empty schedule is answered**, since R16-b-2 split the
            spec read out: it used to be answered ``None`` for an owner with
            no pay periods and refused only once they had some.  A refusal
            about the RULE does not depend on the schedule, so the order is
            the one ``TestItSwallowsNothingElse`` argues for, and it is now
            the same order the read pass's memo takes.
    """
    return resolved_line(authored_line(rule), calendar)


def read_rule(
    rule: RecurrenceRule, calendar: PayCalendar,
) -> RuleReading:
    """Read *rule* against its owner's schedule, keeping both halves.

    **The composition, held in one place** (plan step R7a): resolve, then walk
    the cadence forward and place each occurrence.  A caller that needs the
    meaning AND the placements -- the Recurring surface, which describes each
    definition's cadence and dates its next occurrence -- takes this rather
    than performing the two steps itself, so the sequence exists once.

    Args:
        rule: The stored (or transient) recurrence rule.
        calendar: The OWNER's WHOLE pay-period schedule.

    Returns:
        The :class:`RuleReading`.

    Raises:
        RecurrenceResolutionError: See :func:`resolved_recurrence`.
        RecurrenceGenerationError: See :func:`rule_occurrences`.
    """
    resolved = resolved_recurrence(rule, calendar)
    return RuleReading(
        resolved=resolved,
        placements=(
            () if resolved is None
            else occurrence_placements(resolved, calendar)
        ),
        horizon=calendar.horizon(),
    )


def rule_occurrences(
    rule: RecurrenceRule, calendar: PayCalendar,
) -> tuple[OccurrencePlacement, ...]:
    """Return every occurrence *rule* names, each with the pay period it lands in.

    The placement half of :func:`read_rule`, and the shape the frozen baseline
    has taken since plan step R4b-2 -- and the generation seam too, until plan
    step R7d-c-2 moved it onto the composed door, whose placements are this
    function's narrowed by the destination.  No production reader calls it
    since then (census 2026-09-11, re-read 2026-09-13): the form preview took
    the composed door too at plan step R7d-f-2
    (``recurring_definition.resolved_submission``) and walks the NARROWED
    value through ``occurrence_placements`` and ``placed_periods``; the oracle
    and the generation tests are what read this.

    **The rule's own window is applied, and a caller cannot bypass it.**
    ``start_date`` binds through the anchor
    :func:`~app.services.recurrence.resolve` derives and ``end_date`` through
    the occurrence engine's stopping bound (ruling R-R6), so a loan payment's
    ``start_date`` still guarantees no installment is generated before the loan
    originates (plan step C9a).

    **It applies the rule's own window and nothing else, which since plan step
    R7d-d is a narrower claim than it reads.**  A definition can also be
    stopped by its DESTINATION -- a transfer into a loan stops when the debt
    does -- and that stop is resolved against a read pass, which this function
    does not take.  ``recurring_definition.read_definition`` is the door that
    composes both; a caller asking THIS one about a loan payment gets the
    rule's answer alone, which is why generation stopped asking it at plan
    step R7d-c-2.  Before plan step R4a both bounds filtered
    candidate PERIODS instead -- ``end_date`` against a period's START -- which
    generated rows dated outside the window the user set (defect D5).

    **A period can appear TWICE, and that is the honest answer.**  At a pay
    cadence of 30 days or more a monthly bill legitimately occurs several times
    inside one paycheck; the reverse matcher walked PAYCHECKS and so silently
    emitted one row for three months of rent (defect D3).
    ``budget.transactions`` HOLDS the separate rows since plan step **R17**:
    its unique key is the occurrence, not the paycheck (its place in its line
    since step#5216, its date for a row with no place), so a paycheck a cadence
    names twice stores both rows and the WRITE path no longer refuses.  This function
    reports what the cadence NAMES; it does not decide what is storable, which
    is why it rendered the repeats even while they were refused.

    **An occurrence with no pay period is REPORTED, and since plan step C2-b2
    that means ONE thing**: the saved schedule does not reach it, which is every
    schedule's ordinary tail rather than a signal.  The other reading -- a
    schedule HOLE, plan ledger row D7 -- went unconstructible when the calendar
    began deriving each period's end from the next payday, and the
    ``PlacementOutcome`` that told the two apart went with it.

    Args:
        rule: The stored (or transient) recurrence rule.
        calendar: The OWNER's WHOLE pay-period schedule, which the rule's first
            occurrence is measured against.  A subset resolves the rule against
            a pay history the owner does not have -- plan ledger rows D22, D25
            and D2, all measured live on production, all closed at plan step
            R4b-1 by making the schedule a value
            (:class:`~app.services.generation_schedule.GenerationSchedule`).

    Returns:
        One :class:`~app.services.recurrence.OccurrencePlacement` per
        occurrence through the schedule's horizon, ascending by occurrence
        date.  The resolver's own value type rather than ORM rows: this is a
        pure question about a schedule, and the one caller that must WRITE a
        row already holds the owner's rows to map ``period_id`` back onto.

    Raises:
        RecurrenceResolutionError: When the rule cannot be resolved against
            *calendar* -- an unmodelled pattern, a non-positive interval, a
            day / month outside its column's domain, or a rule paired with
            another user's schedule.  The reverse matcher answered ``[]`` for
            the first of those and ``ValueError`` for the third; both now name
            the offending value.  **An EMPTY schedule is the one refusal this
            answers as an empty tuple** -- see :func:`resolved_recurrence`,
            which holds that guard.
        RecurrenceGenerationError: When the resolved value names something the
            occurrence engine cannot walk -- a business-day shift (plan step R8
            is its first author) or a placement with no rule.  Unreachable from
            any value ``resolve`` can produce today, and stated so a later step
            that makes it reachable finds the contract written down.
    """
    return read_rule(rule, calendar).placements


def has_ended(
    rule: RecurrenceRule, reading: RuleReading, *, on: date,
) -> bool:
    """Return whether everything that stops a definition had done so before *on*.

    "Is this still a FUTURE obligation" -- the question
    ``obligations_aggregator`` asks per recurring template to decide whether
    its monthly equivalent belongs in ``/obligations`` and the ``/savings``
    emergency-fund baseline.

    **It answers the COMPOSED closing, since plan step R7d-e**: the bound the
    owner authored AND the stop the definition's destination derives, held in
    one :class:`~app.services.recurrence.Closing` on the resolved value the
    caller hands in.  It read the rule's own two bound columns until then, so
    for a loan payment it read the chokepoints' CACHE of the payoff (ruling
    **R-R56**) and a retired loan's payment stayed in both totals until some
    chokepoint happened to rewrite that column.  Now the reading comes through
    the composed door
    (:func:`app.services.recurring_definition.read_definition`), and the
    Recurring surface's monthly column, its stop line and its next date are
    three readings of ONE narrowing.

    **It replaced a direct ``rule.end_date < as_of`` read, which had no answer
    for a count bound at all** (plan step R7b-3).  That read was correct while
    a date was the only bound anything wrote; the moment the "Ends" control
    could author "after N occurrences", a spent count would have gone on
    inflating both figures forever -- while the SAME row's "Next" column, which
    walks occurrences, showed blank.  One row disagreeing with itself about
    whether a commitment is over.

    **It answers the definition's stops, never the schedule's reach.**  A rule
    whose remaining occurrences fall past the materialised horizon has not
    ended; the schedule simply has not been extended to them, and answering
    "ended" there would silently drop a live commitment out of two money
    totals.  Each shape states its own test for telling those apart, from the
    horizon the reading carries WITH its occurrences.  **It took the calendar
    as a third argument for that horizon until plan step R7d-f-2** (plan
    ledger row **N-514**): the placements had been walked against whatever
    calendar the door was handed while this read ``calendar.horizon()`` off a
    parameter of its own, so a caller pairing a reading with another owner's
    or another day's calendar got a confidently wrong answer about whether a
    payment leaves the Recurring totals and the ``/savings`` floor.  Its one
    production caller (``obligations_aggregator.monthly_or_none``) handed the
    pass's memoised calendar, which is rule 14's tell -- a correspondence
    kept by contract.  The horizon now rides on
    :class:`RuleReading` (the value the walk produced knows how far it
    reached), so the pairing is unrepresentable rather than maintained.

    **Every bounded shape answers from whether the definition still owes an
    occurrence** (developer ruling 2026-08-13, plan ledger row **D33**, and
    ruling **R-R57** for the derived stop).  The date shape used to answer the
    narrower "has the bound date passed", so a yearly bill bounded at year end
    went on counting for eleven months after its last payment while the same
    schedule written as a count did not.

    **The reading is TAKEN, not made here.**  Until R7d-e this function
    resolved and walked the rule itself, lazily, whenever a bounded shape had
    to look past its cheap arm -- a second resolution of such a rule on the
    Recurring surface, which already reads each definition once through the
    door (measured on dev ``950f661a``: a loan payment with a synced column
    resolved twice per render, once with the column NULL).  The caller's
    placements ARE the walk the shapes need (every occurrence through the
    schedule's horizon, emitted under the composed closing -- the half its
    books keep beside the half they drop, ruling **R-PC94**), so the
    :class:`~app.services.recurrence.BoundReading` is built from them and a
    definition read once is walked once (``CLAUDE.md`` rule 14, ONE WALK).
    *Read once* was the caller's part until plan step R7d-f-2: the Recurring
    surface reads each definition once per build, while a ``/savings`` render
    reads a transfer from checking into a goal account in BOTH its committed
    floor and that goal's contribution, once per set -- two reads that
    predate R7d-e and that each cost a resolve and a walk where an unbounded
    rule used to cost neither (plan ledger row **N-513**).  The resolve
    became the pass's memo at R16-b-2 and the walk at R7d-f-2
    (``BalanceContext.placements_of``), so the second read is memo hits and
    "read once" is structural rather than a discipline of the caller's.

    **An owner with no pay periods is answered from the AUTHORED bound alone,
    exactly as before this step.**  The door resolves nothing for such an
    owner (``reading.resolved`` is ``None``), so there is no composed closing
    to ask and no derived stop to fold -- a loan's payoff is a fold over a
    schedule that does not exist.  What R-R45 still decides there is the
    bound the owner wrote: a date bound that has PASSED owes nothing whatever
    the schedule, and the other shapes read an empty walk as "still owes".
    That is the answer the lazy walk gave before this step, kept rather than
    collapsed to "still owes" for every shape, which would have counted an
    expired template.  The state is a broken invariant (registration
    bootstraps a period; finding **F-10** owns the writer that could empty a
    schedule), reachable in a test and refused by the Recurring surface's own
    describer; this producer feeds two money totals and takes the honest
    answer rather than a refusal because its callers sum over every
    definition and one refusal would blank both figures.

    **It is asked of the way the definition repeats now** (step#5218): a bill of an
    older one still to come is owed at the older amount, and the monthly equivalent
    this decides about is the current one's.

    Args:
        rule: The stored recurrence rule, read for where its current repeat began,
            and, when *reading* resolved nothing, for the authored bound its two
            columns hold.  The same producer the composed value's authored half came from
            (:func:`~app.services.recurrence.end_bound_from_columns`), reached
            directly because there is no resolved value to carry it.
        reading: The definition read through the composed door.  Its
            ``resolved`` carries the closing; its ``placements`` and
            ``below_the_books`` are every occurrence the definition names
            through the schedule's horizon, the books' dropped half included
            (ruling **R-PC94**), and its ``horizon`` is that horizon -- the
            fact that tells a
            finished definition from an unextended schedule, read off the
            reading through :meth:`RuleReading.bound_reading`.
        on: The day being asked about, normally today.

    Returns:
        ``True`` when nothing the definition names falls on or after *on*
        because a stop -- authored or derived -- ended it.
    """
    resolved = reading.resolved
    if resolved is None:
        return end_bound_from_columns(
            rule.end_date, rule.max_occurrences,
        ).has_closed(on=on, reading=reading.bound_reading)
    return resolved.closing.has_closed(
        on=on, reading=reading.from_place(where_its_repeat_began(rule)).bound_reading,
    )


def placed_occurrences(
    placements: Iterable[OccurrencePlacement],
    *,
    ending_on_or_after: date | None = None,
) -> list[OccurrencePlacement]:
    """Keep the *placements* a caller can show or write, occurrence and all.

    The filter every display surface takes of :func:`rule_occurrences` -- the
    Recurring surface's next-date column, the form's occurrence preview, and
    the frozen baseline oracle -- held once so they cannot come to filter
    differently.  **It keeps the whole placement since plan step
    recurrence:R5-a**, because a row is dated from its OCCURRENCE now
    (:func:`~app.services.recurrence.compute_due_date`, ruling **R-R94**) and
    a surface that states the date a row carries has to hold the occurrence
    to ask it; :func:`placed_periods` is the same filter projected onto the
    period alone, for a surface that asks nothing else.

    The generation seam does NOT use it: that path needs the write window
    too, so it walks the placements itself.

    Args:
        placements: The answer from :func:`rule_occurrences`.
        ending_on_or_after: Drop placements whose period ENDS before this
            date.  ``None`` (the default) applies no bound.  It is the
            CALLER's display or regeneration boundary and never the rule's
            own -- the rule's opening bound is its anchor, and conflating the
            two is what defect D2 was.  **The end it compares is the DERIVED
            one** (plan step C2-b2), so on a schedule whose stored column
            disagrees this can keep or drop a period the stored value would
            not -- see ``recurrence/_occurrence.py``'s module docstring for
            the three shapes.  Every caller of this filter is a DISPLAY
            surface; the generation seam applies its own bound to the ORM row
            it resolves, for exactly that reason (``recurrence_engine``'s
            ``resolve_generation_plan``), because that bound also has to
            agree with an SQL sweep over the stored column.

    Returns:
        The placed placements, ascending by occurrence date, every one with
        a period.
    """
    return [
        placement
        for placement in placements
        if placement.period is not None
        and (
            ending_on_or_after is None
            or placement.period.end_date >= ending_on_or_after
        )
    ]


def placed_periods(
    placements: Iterable[OccurrencePlacement],
    *,
    ending_on_or_after: date | None = None,
) -> list[DerivedPeriod]:
    """Project *placements* onto the pay periods a caller can show or write.

    :func:`placed_occurrences`' filter, keeping the period alone -- what the
    form's occurrence preview reads.  It is exactly what the retired
    ``match_periods`` adapter returned, which is also why the baseline blob
    did not move when the adapter went.

    Args:
        placements: The answer from :func:`rule_occurrences`.
        ending_on_or_after: See :func:`placed_occurrences`.

    Returns:
        The placed periods, ascending by occurrence date, one entry per
        occurrence and therefore possibly repeating.
    """
    return [
        placement.period
        for placement in placed_occurrences(
            placements, ending_on_or_after=ending_on_or_after,
        )
    ]


__all__ = [
    "RuleReading",
    "has_ended",
    "placed_occurrences",
    "placed_periods",
    "read_rule",
    "resolved_recurrence",
    "resolved_line",
    "rule_occurrences",
]
