"""Every shape the baseline covers: one builder per family, and the set in label order.

The pay-period-space sweep, every day of the month, the calendar cycles crossed with the
clamp days, the validity-window shapes, the first-occurrence shapes, the D10 shapes past
the last payday and the long-cadence D3 shapes, each builder adding to one accumulator.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from app.services.recurrence._months import clamped_day, month_ordinal

from tests._cadences import (
    EVERY_PERIOD,
    EVERY_N_PERIODS,
    MONTHLY,
    MONTHLY_FIRST,
    QUARTERLY,
    SEMI_ANNUAL,
    ANNUAL,
)

from ._schedules import SCHEDULE_START, SCHEDULE_CADENCE_DAYS
from ._shape import RuleShape


#: Days swept for the patterns that take a month AND a day.  1 and 15 are the
#: ordinary cases; 28-31 are every distinct month-length clamp (February in a
#: common year, February in a leap year, the 30-day months, the 31-day months).
#: See the package's docstring for why 2-14 and 16-27 add no branch.
_CLAMP_DAYS: tuple[int, ...] = (1, 15, 28, 29, 30, 31)


@dataclass
class _ShapeAccumulator:
    """Mutable shape list under construction, so each builder appends once."""

    shapes: list[RuleShape] = field(default_factory=list)

    def add(self, shape: RuleShape) -> None:
        """Append one shape."""
        self.shapes.append(shape)


def _cycle_start(
    cycle_month: int, day: int, months_per_cycle: int,
) -> tuple[date, int | None]:
    """Return the first occurrence a ``(cycle_month, day)`` cadence names.

    **The translation plan step R7c-b's vocabulary move needed**, and it is a
    statement of the SHAPE rather than a copy of the resolver: a cycle that
    skips months fires in a RESIDUE CLASS of them, so "quarterly, cycle month
    November" first fires in whichever month of that class the schedule's
    opening month reaches first -- February 2024, not November.  Sweeping the
    twelve cycle months is what covers every residue class of every cycle
    length, and keeping the sweep keyed on the cycle month is what keeps each
    shape's label naming the shape it always named.

    That month's ordinal is the first at or after the opening's to leave the
    remainder ``cycle_month - 1`` leaves on dividing by *months_per_cycle*, so
    it is ``opening + (cycle_month - 1 - opening) % months_per_cycle``, with no
    walk and whatever month the schedule opens in: a month ordinal is
    ``year * 12 + month - 1`` (:func:`~app.utils.dates.month_ordinal`) and
    every cycle length here divides 12, so the year drops out.

    Args:
        cycle_month: The cycle's start month, 1-12.
        day: The day of the month the rule means, before clamping.
        months_per_cycle: 3 for quarterly, 6 for semi-annual, 12 for annual.

    Returns:
        ``(starts_on, nominal_day)`` -- the clamped first occurrence, and the
        day it MEANT when that month was too short to hold it.
    """
    opening = month_ordinal(SCHEDULE_START)
    ordinal = opening + (cycle_month - 1 - opening) % months_per_cycle
    starts_on = clamped_day(ordinal, day)
    return starts_on, (day if day > starts_on.day else None)


def _add_period_space_shapes(acc: _ShapeAccumulator) -> None:
    """Every shape of the two pay-period-space patterns.

    ``EVERY_PERIOD`` has no parameters.  ``EVERY_N_PERIODS`` is swept over
    every interval 1..8 crossed with every legal phase for that interval (a
    phase is only meaningful modulo ``interval_n``, so ``0..n-1`` is the
    complete space, not a sample).  ``MONTHLY_FIRST`` takes no parameters
    either.

    **The phase is REACHED through the opening bound, since plan step
    R7b-4**, and the captured blob does not move.  It was authored directly
    (``offset_periods=offset``) while the phase was a column a caller could
    state; it is derived from the paycheck the rule STARTS in now, so a shape
    phased at ``k`` is one whose ``starts_on`` is period index ``k``'s own
    payday.  The two reach the identical residue class, which is why every
    line of the frozen snapshot survives the change unedited:

      * BEFORE -- the bound was the schedule opening (index 0) and the anchor
        advanced to the first period at or after it satisfying the stored
        phase, i.e. index ``k``;
      * AFTER -- the bound IS index ``k``'s payday, its own ordinal derives
        ``k % interval == k``, and the anchor is that bound.

    Both then walk ``k, k+n, k+2n, ...``.  Sweeping the bound rather than the
    phase is also the stronger sweep, because it exercises the DERIVATION over
    the whole space instead of assuming it.
    """
    acc.add(RuleShape("every_period", EVERY_PERIOD))
    acc.add(RuleShape("monthly_first", MONTHLY_FIRST))
    for interval in range(1, 9):
        for offset in range(interval):
            acc.add(RuleShape(
                f"every_n_periods.n{interval:02d}.off{offset:02d}",
                EVERY_N_PERIODS,
                interval_n=interval,
                starts_on=SCHEDULE_START + timedelta(
                    days=SCHEDULE_CADENCE_DAYS * offset,
                ),
            ))


def _add_monthly_shapes(acc: _ShapeAccumulator) -> None:
    """Every scheduling day for the monthly pattern, 1..31.

    Swept in full rather than at the clamp boundaries: for ``MONTHLY`` the day
    is the entire rule, and day 31 is also the app's only idiom for "last day
    of the month" (it clamps), so no day here is redundant with another.
    """
    for day in range(1, 32):
        # January holds every day 1-31, so a monthly shape's first occurrence
        # is that day of the schedule's opening month and no clamp arises.
        acc.add(RuleShape(
            f"monthly.dom{day:02d}",
            MONTHLY,
            starts_on=date(
                SCHEDULE_START.year, SCHEDULE_START.month, day,
            ),
        ))


def _add_calendar_cycle_shapes(acc: _ShapeAccumulator) -> None:
    """Every cycle-start month crossed with the clamp-relevant days.

    Covers ``QUARTERLY``, ``SEMI_ANNUAL`` and ``ANNUAL``.  The month axis is
    complete (1..12); the day axis is :data:`_CLAMP_DAYS`, which the package's
    docstring justifies branch by branch.
    """
    cycles = (
        ("quarterly", QUARTERLY, 3),
        ("semi_annual", SEMI_ANNUAL, 6),
        ("annual", ANNUAL, 12),
    )
    for name, pattern, months_per_cycle in cycles:
        for month in range(1, 13):
            for day in _CLAMP_DAYS:
                starts_on, nominal_day = _cycle_start(
                    month, day, months_per_cycle,
                )
                acc.add(RuleShape(
                    f"{name}.moy{month:02d}.dom{day:02d}",
                    pattern,
                    starts_on=starts_on,
                    nominal_day=nominal_day,
                ))


def _add_bound_shapes(acc: _ShapeAccumulator) -> None:
    """The validity-window shapes.

Both bounds are UNBYPASSABLE by a caller's ``effective_from`` -- the property
    that lets a loan payment refuse to generate before origination.  Each is
    placed mid-period and on a period boundary, in both directions, because the
    reverse matcher's comparisons were ASYMMETRIC: ``start_date`` was tested
    against a period's END and ``end_date`` against its START, which is what
    let it generate a row dated outside the window (defect D5).  Plan step R4a
    moved both onto the occurrence and four of these eight shapes dropped a row
    each -- exactly the rows ruling R-R6 predicted.  Seven since plan step
    R7d-g; the comment on the tuple says which left and why.
    """
    # **Each ``starts_on`` is the date the OLD derivation answered for that
    # shape's opening bound**, computed on the pre-cutover tree over all 434
    # shapes and pinned here rather than recomputed: a day-15 monthly rule
    # bounded at 2024-06-05 first occurred 2024-06-15, one bounded at
    # 2024-06-16 first occurred 2024-07-15, and an unbounded one first occurred
    # 2024-01-15.  The blob is what proves the pinning: a wrong date here moves
    # that shape's own lines and no others.
    #
    # **``window.inverted`` LEFT this set at plan step R7d-g** (re-frozen: one
    # ``(none)`` line fewer, nothing else moved).  A stop before the first
    # occurrence is a pair the table refuses since that step
    # (``ck_recurrence_rules_valid_window``) and the write door refuses before
    # it -- ``build_transient_rule`` IS that door, and a shape it refuses to
    # build is not an engine behaviour production can reach.  The walk's
    # answer for an empty window is still graded, from the direction that
    # exists: ``recurrence.Empty`` (a loan cleared before its payment's first
    # installment) in ``test_recurrence_closing`` and
    # ``test_loan_bound_at_generation``.
    bounds = (
        ("start.midperiod", date(2024, 6, 15), None),
        ("start.on_period_start", date(2024, 6, 15), None),
        ("start.on_period_end", date(2024, 7, 15), None),
        ("end.midperiod", date(2024, 1, 15), date(2025, 6, 5)),
        ("end.on_period_start", date(2024, 1, 15), date(2025, 6, 2)),
        ("end.on_period_end", date(2024, 1, 15), date(2025, 6, 15)),
        ("window.both", date(2024, 6, 15), date(2025, 6, 5)),
    )
    for name, starts_on, end in bounds:
        acc.add(RuleShape(
            f"bounds.{name}",
            MONTHLY,
            starts_on=starts_on,
            end_date=end,
        ))


def _add_anchor_normalisation_shapes(acc: _ShapeAccumulator) -> None:
    """The shapes where the FIRST OCCURRENCE is not the opening bound.

    **An oracle hole this builder closes, measured 2026-08-15 while preparing
    plan step R7c-b**: over all 430 shapes the set held until then,
    ``anchor_date`` equalled ``first_occurrence`` in every single one -- so no
    line of the blob varied along the axis that step moves.  Two families were
    missing and each hides a different way of getting the first occurrence
    wrong:

    * **A pay-period-space rule bounded MID-PERIOD.**  Ruling R-R8 anchors such
      a rule on the bound itself, and the first occurrence is the payday of the
      paycheck that bound falls IN -- earlier than the bound (plan ledger row
      **D6**).  Every period-space shape above states a bound that is already a
      payday (``SCHEDULE_START + 14k``), where the two coincide, so the
      asymmetry was invisible.  ``n03`` carries it into the PHASE as well: the
      cycle is read off the paycheck the bound lands in, not off the bound.
    * **A calendar rule whose ANCHOR MONTH is too short to hold its day.**  The
      schedule opens 1 January, which holds a 31st, so ``monthly.dom31`` never
      clamped and no ``MONTHLY`` shape reached ``nominal_day`` at all -- the 22
      that do are all quarterly / semi-annual / annual.  A day-31 monthly bill
      first falling in February is the ordinary "last day of the month" case.

    Added BEFORE the cutover and captured against the engine as it stood, so
    the lines they contribute are frozen the same way every other line is.
    """
    # The mid-period date is stated VERBATIM rather than pre-normalised, which
    # is the whole point of these two: the write door answers the payday of the
    # paycheck 2024-06-05 falls in (2024-06-03), so a shape declaring the raw
    # date and one declaring the payday must capture identically.  That is the
    # axis no other shape varies along.
    for name, starts_on in (
        ("period.midperiod_bound", date(2024, 6, 5)),
        ("period.on_period_start", date(2024, 6, 3)),
    ):
        acc.add(RuleShape(
            f"anchor.{name}", EVERY_PERIOD,
            starts_on=starts_on,
        ))
    acc.add(RuleShape(
        "anchor.period.n03.midperiod_bound",
        EVERY_N_PERIODS,
        interval_n=3,
        starts_on=date(2024, 6, 5),
    ))
    acc.add(RuleShape(
        "anchor.monthly.dom31.short_anchor_month",
        MONTHLY,
        starts_on=date(2024, 2, 29),
        nominal_day=31,
    ))


def _add_horizon_bound_shapes(acc: _ShapeAccumulator) -> None:
    """``Monthly First`` rules whose first occurrence is past the last payday.

    **Plan ledger row D10, added at plan step R4b-2**, while that pattern's
    first occurrence was DERIVED: the resolver scanned the schedule's own
    months for the first whose own first paycheck cleared the rule's opening
    bound, and past the last payday, with no month left to inspect, it fell
    back to "the 1st of the month after the bound" -- an answer extending the
    schedule could move a month earlier.  No shape reached that branch, so the
    re-freeze at plan step R4a gated an unmeasured code path -- a hole in a
    baseline is not a smaller baseline, it is a green gate over behaviour
    nobody looked at.  Plan step R7c-b deleted the scan and its fallback, and
    closed D10, when a rule came to state its first occurrence: each shape
    states the date the fallback answered for its old bound, 2027-02-01 for
    2027-01-05 and 2026-11-01 for 2026-10-01.
    ``test_recurrence_resolution.TestTheFirstOccurrenceIsAuthored`` asserts
    the property that replaced the row.

    Both shapes capture ``(none)``, and that is all a blob keyed on PERIODS
    can say: a rule first occurring past the last payday generates NOTHING.
    The two lines do not pin the dates: either shape's first occurrence moved
    a month earlier or later still captures ``(none)`` (measured 2026-11-14).
    What pins what they emit is
    ``tests/test_services/test_recurrence_occurrence/test_the_parallel_run.py``'s
    ``_EXPECTED_UNPLACED``, which these shapes FEED and which names every
    unplaced occurrence date exactly.  The two reach ``(none)`` differently:

    * ``biweekly`` (first occurrence 2027-02-01, last payday 2026-12-28,
      horizon 2027-01-10) -- past the horizon, so the walk emits no
      occurrence at all, and the dict holds no entry for it;
    * ``long_cadence`` (first occurrence 2026-11-01, last payday 2026-09-17,
      horizon 2026-12-15) -- INSIDE the horizon, so two occurrences are
      emitted and both fail to place, because ``PERIOD_STARTING_ON_OR_AFTER``
      needs a paycheck opening on or after them and the schedule has none.
      It is the only shape whose lines are dropped ENTIRELY by
      ``placed_occurrences``; ``monthly_first`` loses its last occurrence and
      ``long_cadence.monthly_first`` its last three the same way.
    """
    acc.add(RuleShape(
        "horizon_bound.monthly_first",
        MONTHLY_FIRST,
        starts_on=date(2027, 2, 1),
    ))
    acc.add(RuleShape(
        "horizon_bound.long_cadence.monthly_first",
        MONTHLY_FIRST,
        starts_on=date(2026, 11, 1),
        long_cadence=True,
    ))


def _add_long_cadence_shapes(acc: _ShapeAccumulator) -> None:
    """The shapes that expose defect D3, captured against a 90-day schedule.

    The reverse matcher read only a period's ``start_date`` and ``end_date``
    months, so a period spanning four months could match at most two of them.
    These shapes froze that behaviour -- WRONG but current -- so plan step
    R4a's forward-placement cutover changed exactly these lines and no others.
    They now freeze the answer that replaced it: every month a monthly bill is
    owed in, whatever the pay cadence.

    **Every pattern whose matcher reads endpoints is covered here, and that is
    a rule rather than a selection.**  The first cut of this builder covered
    ``MONTHLY`` and ``QUARTERLY`` only, and the gap was not free: plan step
    R3's parallel run reproduced 414 of 423 shapes and could say nothing at
    all about ``MONTHLY_FIRST``, ``SEMI_ANNUAL`` or ``ANNUAL`` at a long
    cadence, because no shape asked.  ``MONTHLY_FIRST`` turned out to be the
    one that matters -- its occurrences DEFER onto the next paycheck rather
    than landing in a containing one, so several months collapse onto one
    paycheck (see the plan's ledger).  A hole in a baseline is not a smaller
    baseline; it is a green gate over an unmeasured behaviour.

    ``EVERY_PERIOD`` is captured too, as the control: pay-period-space
    generation reads no months at all, so it must NOT move at any cadence.

    **The added shapes paid for themselves immediately.**  ``ANNUAL``'s period
    selection agreed at 90 days -- the reverse matcher deduped by YEAR, which
    is total at this cadence -- but its captured ``due=`` column did not:

    ```text
    long_cadence.annual.moy01.dom01 idx=004 ... due=2025-03-01
    ```

    A January annual rule dated 1 March.  ``compute_due_date`` picks its base
    month by asking which of a period's two ENDPOINT months contains the
    ``day_of_month`` target and never consults ``month_of_year``, so at a
    cadence where the firing month is neither endpoint it dates the row in the
    wrong month entirely.  Latent at 14 days, where the firing month always is
    an endpoint.  Frozen here as it behaved until plan step R5-a dated a row
    from its OCCURRENCE (plan ledger row D18, closed there), which moved this
    line onto the January occurrence the rule names.
    """
    for day in (1, 15, 31):
        acc.add(RuleShape(
            f"long_cadence.monthly.dom{day:02d}",
            MONTHLY,
            starts_on=date(SCHEDULE_START.year, SCHEDULE_START.month, day),
            long_cadence=True,
        ))
    cycles = (
        ("quarterly", QUARTERLY),
        ("semi_annual", SEMI_ANNUAL),
        ("annual", ANNUAL),
    )
    for name, pattern in cycles:
        for day in (1, 15):
            # Cycle month 1 IS the schedule's opening month, so every cycle
            # length aligns there and the first occurrence is that day of it.
            acc.add(RuleShape(
                f"long_cadence.{name}.moy01.dom{day:02d}",
                pattern,
                starts_on=date(
                    SCHEDULE_START.year, SCHEDULE_START.month, day,
                ),
                long_cadence=True,
            ))
    acc.add(RuleShape(
        "long_cadence.monthly_first",
        MONTHLY_FIRST,
        long_cadence=True,
    ))
    acc.add(RuleShape(
        "long_cadence.every_period",
        EVERY_PERIOD,
        long_cadence=True,
    ))


def build_shapes() -> list[RuleShape]:
    """Return every shape the baseline covers, in stable label order.

    Sorted by label so the blob's line order is a property of the shape set
    rather than of the order the builders happen to run in -- adding a builder
    must not reshuffle unrelated lines in the diff.

    Returns:
        The shape list, deduplicated by construction (each builder owns a
        disjoint label prefix).
    """
    acc = _ShapeAccumulator()
    _add_period_space_shapes(acc)
    _add_monthly_shapes(acc)
    _add_calendar_cycle_shapes(acc)
    _add_bound_shapes(acc)
    _add_anchor_normalisation_shapes(acc)
    _add_horizon_bound_shapes(acc)
    _add_long_cadence_shapes(acc)
    return sorted(acc.shapes, key=lambda shape: shape.label)
