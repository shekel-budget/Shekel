"""The parallel run: the shipped forward engine against the committed R1 snapshot over every
baseline shape; each bounds shape firing only inside its own window, and the four rows ruling
R-R6 named gone; the long-cadence shapes against an independent day-by-day sweep placed by
linear scan, every month owed and Monthly First deferring several months onto one paycheck;
every emitted occurrence placed or declared in advance; and each rule's first occurrence on the
date it states, or on a payday for a pay-period rule.  Then the firing controls, which show the
snapshot gate and the totality test turn red when the engine changes.
"""

import calendar as calendar_module
from datetime import date, timedelta

import pytest

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.services.recurrence import Occurrence, occurrence_placements, resolve
from app.services.recurrence import _placement

from tests.oracles import recurrence_baseline
from tests.oracles.recurrence_baseline import BASELINE_PATH

from ._helpers import _baseline_schedules, _baseline_calendars


#: The four ``bounds.*`` shapes ruling R-R6 predicted would move, each mapped
#: to the ONE ``(period_index, occurrence date)`` it drops.  Occurrence-bounded
#: generation refuses a row dated outside its own rule's window; every entry
#: here is such a row, and the dates are read off the committed blob's ``due=``
#: column, which for these day-15 rules IS the occurrence date.
_BOUND_DIVERGENCES: dict[str, tuple[int, date]] = {
    # start_date 2024-06-16, on period 11's last day: the June occurrence is
    # the 15th, one day BEFORE the rule begins.
    "bounds.start.on_period_end": (11, date(2024, 6, 15)),
    # end_date 2025-06-05, mid-period: the June occurrence is the 15th, ten
    # days AFTER the rule ends.
    "bounds.end.midperiod": (37, date(2025, 6, 15)),
    # end_date 2025-06-02, on period 37's first day: same June occurrence.
    "bounds.end.on_period_start": (37, date(2025, 6, 15)),
    # start 2024-06-05 + end 2025-06-05: only the end side moves.
    "bounds.window.both": (37, date(2025, 6, 15)),
}


#: The eight ``long_cadence.*`` shapes that move, each mapped to the calendar
#: cycle it names as ``(base_month, month_step, nominal_day, placement)`` --
#: read off the shape's own label, not off the engine.
#: :func:`_day_sweep_occurrences` rebuilds the occurrence list from these by
#: inspecting every calendar day, and the placement picks which independent
#: linear placer carries them onto a paycheck.
_LONG_CADENCE_DIVERGENCES: dict[
    str, tuple[int, int, int, PeriodPlacementEnum],
] = {
    "long_cadence.monthly.dom01": (1, 1, 1, PeriodPlacementEnum.CONTAINING_DATE),
    "long_cadence.monthly.dom15": (1, 1, 15, PeriodPlacementEnum.CONTAINING_DATE),
    "long_cadence.monthly.dom31": (1, 1, 31, PeriodPlacementEnum.CONTAINING_DATE),
    "long_cadence.quarterly.moy01.dom01": (
        1, 3, 1, PeriodPlacementEnum.CONTAINING_DATE,
    ),
    "long_cadence.quarterly.moy01.dom15": (
        1, 3, 15, PeriodPlacementEnum.CONTAINING_DATE,
    ),
    "long_cadence.semi_annual.moy01.dom01": (
        1, 6, 1, PeriodPlacementEnum.CONTAINING_DATE,
    ),
    "long_cadence.semi_annual.moy01.dom15": (
        1, 6, 15, PeriodPlacementEnum.CONTAINING_DATE,
    ),
    # The one that DEFERS rather than contains: its occurrences are the 1st of
    # every month and each is carried onto the next paycheck, so at a 90-day
    # cadence three months land on one.  See
    # ``TestTheParallelRun.test_monthly_first_defers_several_months_onto_one_paycheck``.
    "long_cadence.monthly_first": (
        1, 1, 1, PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
    ),
}


#: The occurrences the schedule cannot host, per shape, and the ONLY ones.
#:
#: **Declared because the comparison is otherwise not total.**  The committed
#: snapshot records PERIODS, so an occurrence that places nowhere has no line
#: in it and simply vanishes from an index-to-index diff -- a neutral review
#: demonstrated a mutant that emits one unplaceable occurrence per rule and
#: left every test in this package green.  Every entry is real, and THREE are
#: ``PERIOD_STARTING_ON_OR_AFTER``: an occurrence dated after the last
#: PAYDAY has no paycheck to defer onto, even when it is still inside the
#: schedule's covered span.  The biweekly schedule's last payday is 2026-12-28
#: against a horizon of 2027-01-10, so January 2027's occurrence is emitted and
#: unplaced.
#:
#: **Every one of them is the ordinary tail rather than a schedule HOLE**, a
#: distinction plan step R4b-2 introduced as :class:`PlacementOutcome` and plan
#: step C2-b2 dissolved: derived periods tile their covered span, so a hole is
#: unconstructible and ``period is None`` has one meaning.  Both baseline
#: schedules were contiguous anyway; conflating the two is what made
#: generation's first draft report a healthy schedule as corrupt.
_EXPECTED_UNPLACED: dict[str, list[date]] = {
    # The two CONTAINING_DATE entries, since step#1253: due Saturday, Jan 9 and
    # Sunday, Jan 10, 2027, the schedule's last days, and taken by the bank on
    # Monday, Jan 11, in the paycheck after them, which no row can sit in yet.
    "monthly.dom09": [date(2027, 1, 9)],
    "monthly.dom10": [date(2027, 1, 10)],
    "monthly_first": [date(2027, 1, 1)],
    "long_cadence.monthly_first": [
        date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1),
    ],
    # Plan step R4b-2's ledger row D10 shape: a ``Monthly First`` rule whose
    # first occurrence, 2026-11-01, is past the long schedule's last payday
    # 2026-09-17, so under ``PERIOD_STARTING_ON_OR_AFTER`` no paycheck can
    # host either occurrence.  That date is the one
    # ``_resolution._first_of_month_anchor``'s fallback answered for the
    # rule's old bound, 2026-10-01: plan step R7c-b deleted that scan of the
    # schedule, whose answer could move a month as the schedule grew, and the
    # ``test_recurrence_resolution`` class that measured it, when a rule came
    # to state its first occurrence.
    #
    # **This dict, not the two ``(none)`` blob lines, is what gates the D10
    # shapes.**  A blob keyed on PERIODS cannot record an occurrence that has
    # none, so ``(none)`` says only "generated nothing" and is insensitive to
    # the anchor moving by a month -- which is D10's own failure direction.
    # Measured by a neutral review: two one-month mutants of the fallback left
    # the blob unmoved and turned the assertion over this dict RED.
    "horizon_bound.long_cadence.monthly_first": [
        date(2026, 11, 1), date(2026, 12, 1),
    ],
}


def _day_sweep_occurrences(
    first_day: date, last_day: date, base_month: int, month_step: int,
    nominal_day: int,
) -> list[date]:
    """Return a calendar cycle's occurrences by INSPECTING every day.

    The independent oracle for the long-cadence divergences.  Deliberately a
    different algorithm from the engine's: the engine STRIDES over absolute
    month ordinals, this filters the calendar one day at a time.  Two
    implementations of one idea that agree are evidence; the engine agreeing
    with itself is not.

    Args:
        first_day: The first day of the span to sweep.
        last_day: The last day of the span to sweep.
        base_month: The cycle's start month, 1-12.
        month_step: Months between occurrences.
        nominal_day: The day of the month the rule means, before clamping.

    Returns:
        The occurrence dates in the span, ascending.
    """
    found = []
    day = first_day
    while day <= last_day:
        last_of_month = calendar_module.monthrange(day.year, day.month)[1]
        if (
            day.day == min(nominal_day, last_of_month)
            and (day.month - base_month) % month_step == 0
        ):
            found.append(day)
        day += timedelta(days=1)
    return found


def _linear_place(
    day: date, periods: list, placement: PeriodPlacementEnum,
    cadence_days: int,
) -> int | None:
    """Return the index of the period *day* places into, by linear scan.

    The independent oracle for placement: no bisect, no calendar object, and
    the two rules written out separately rather than shared with the engine.

    **The ordinal is the POSITION and the span is computed**, since plan step
    ``pay_calendar:C4-c`` dropped both columns this used to read off the row.
    That makes the oracle more independent rather than less: it had been
    reading values the application's own writer had materialised, and it now
    states the rule itself through
    ``recurrence_baseline.period_last_covered_day``.

    Args:
        day: The date to place.
        periods: Pay periods in payday order, which is ordinal order.
        placement: Which placement rule to apply.
        cadence_days: The cadence *periods* was built at, which is what the
            LAST period's end is projected from.

    Returns:
        The period's ordinal, or ``None`` when none qualifies.
    """
    if placement is PeriodPlacementEnum.CONTAINING_DATE:
        for index, period in enumerate(periods):
            end = recurrence_baseline.period_last_covered_day(
                periods, cadence_days, index,
            )
            if period.start_date <= day <= end:
                return index
        return None
    for index, period in enumerate(periods):
        if period.start_date >= day:
            return index
    return None


def _new_engine_placements() -> dict[str, list[tuple[date, int | None]]]:
    """Drive the NEW engine through every baseline shape.

    Requires an app context: ``resolve`` reads ``ref_cache`` for the pattern
    id.  Each shape is resolved against the SAME schedule the R1 capture used,
    then generated and placed with the engine's default window (the schedule's
    horizon).

    **Every EMITTED occurrence is returned, placed or not.**  Filtering the
    unplaced ones out here is what made an earlier version of this harness
    blind to them; see :data:`_EXPECTED_UNPLACED`.

    Returns:
        ``{shape label: [(occurrence, period_index or None), ...]}``,
        duplicates kept and in occurrence order.
    """
    biweekly, long_cadence = _baseline_schedules()
    calendars = _baseline_calendars(biweekly, long_cadence)
    answers = {}
    for shape in recurrence_baseline.build_shapes():
        calendar = calendars[shape.long_cadence]
        resolved = resolve(
            recurrence_baseline.build_shape_spec(shape), calendar,
        )
        answers[shape.label] = [
            (
                item.occurrence,
                None if item.period is None else item.period.period_index,
            )
            for item in occurrence_placements(resolved, calendar)
        ]
    return answers


def _new_engine_indices() -> dict[str, list[int]]:
    """Return only the PLACED period indices, for the snapshot comparison.

    Returns:
        ``{shape label: [period_index, ...]}``, directly comparable to
        :func:`tests.oracles.recurrence_baseline.parse_baseline`'s output.
    """
    return {
        label: [index for _occurrence, index in pairs if index is not None]
        for label, pairs in _new_engine_placements().items()
    }


def _new_engine_unplaced() -> dict[str, list[date]]:
    """Return the occurrences the schedule could not host, per shape.

    Returns:
        ``{shape label: [occurrence, ...]}``, shapes with none omitted.
    """
    unplaced = {}
    for label, pairs in _new_engine_placements().items():
        dates = [occurrence for occurrence, index in pairs if index is None]
        if dates:
            unplaced[label] = dates
    return unplaced


def _committed_rows() -> dict[str, list[tuple[int, date]]]:
    """Return the committed R1 snapshot, parsed to ``(index, due date)`` rows.

    Returns:
        ``{shape label: [(period_index, due date), ...]}``.
    """
    return recurrence_baseline.parse_baseline_rows(
        BASELINE_PATH.read_text(encoding="utf-8"),
    )


def _committed_indices() -> dict[str, list[int]]:
    """Return the committed R1 snapshot, parsed to period indices.

    Returns:
        ``{shape label: [period_index, ...]}``.
    """
    return recurrence_baseline.parse_baseline(
        BASELINE_PATH.read_text(encoding="utf-8"),
    )


class TestTheParallelRun:
    """The shipped engine against the snapshot and an independent oracle."""

    def test_the_snapshot_records_exactly_what_the_engine_answers(self):
        """Every shape: the committed blob IS the forward engine's answer.

        **This assertion changed meaning at plan step R4a, and the change is
        the step.**  It used to compare the new engine against a snapshot
        frozen from the OLD one, with 12 shapes declared to differ; the cutover
        made the forward engine the engine, so the snapshot was re-frozen from
        it and the old-versus-new comparison now lives in that commit's diff
        (+122 / -4 lines over exactly those 12 shapes) rather than in a running
        assertion.  A snapshot is a record of what shipped, not of what was
        replaced.

        What it asserts now is not tautological, and the difference is the
        adapter: the snapshot is captured through
        ``recurrence.rule_occurrences``, whose callers map ``DerivedPeriod``
        values back to the caller's own period rows, applies the per-call
        ``effective_from`` floor, and preserves occurrence order including
        repeats.  This side drives ``resolve`` and ``occurrence_placements``
        directly.  Equal lists prove the adapter REPORTS the engine rather
        than reshaping it -- which is the whole of what R4a claims.
        """
        new = _new_engine_indices()
        committed = _committed_indices()

        assert set(new) == set(committed), (
            "the shape set moved between the snapshot and this run"
        )
        # 434 until plan step R7d-g retired ``bounds.window.inverted`` (the
        # comment on the oracle's bound shapes says why); 433 until plan step
        # recurrence:R5-a removed the 124 ``due_sweep.`` shapes with the
        # column they swept (ruling R-R96).
        assert len(committed) == 309, f"{len(committed)} shapes captured"
        for label in sorted(committed):
            assert new[label] == committed[label], (
                f"{label}: forward engine answers {new[label]}, the committed "
                f"snapshot records {committed[label]}"
            )

    def test_no_occurrence_is_unplaceable_without_being_declared(self):
        """Every emitted occurrence either places or is named in advance.

        **This is what makes the comparison TOTAL**, and it was missing.  The
        committed snapshot records PERIODS, so an occurrence with nowhere to
        live has no line in it and disappears from an index-to-index diff: a
        neutral review built a mutant emitting one unplaceable occurrence per
        rule and left every other test in this package green.  Declaring the
        unplaced set exactly closes that -- a new one fails, and a declared
        one that stops happening fails too.
        """
        assert _new_engine_unplaced() == _EXPECTED_UNPLACED

    def test_every_bounds_shape_fires_only_inside_its_own_window(self):
        """No ``bounds.*`` shape emits an occurrence outside its own window.

        Ruling R-R6's property, stated over the whole family rather than over
        the four members that happened to move.  The reverse matcher used to
        bound PERIODS -- ``end_date`` against a period's START and
        ``start_date`` against its END -- so a period straddling the bound was
        admitted and generated a row whose own occurrence date lay outside the
        window the user set (plan defect D5).  Bounds now bind the occurrence,
        and this asserts it for every occurrence of every bounded shape, so a
        future change cannot re-open the defect on a shape this file does not
        name individually.
        """
        shapes = {
            shape.label: shape for shape in recurrence_baseline.build_shapes()
        }
        placements = _new_engine_placements()
        bounded = sorted(
            label for label in shapes if label.startswith("bounds.")
        )

        assert len(bounded) == 7, f"{len(bounded)} bounds shapes"
        for label in bounded:
            shape = shapes[label]
            for occurrence, _index in placements[label]:
                assert occurrence >= shape.starts_on, (
                    f"{label}: fired {occurrence}, before its first "
                    f"occurrence {shape.starts_on}"
                )
                assert (
                    shape.end_date is None or occurrence <= shape.end_date
                ), (
                    f"{label}: fired {occurrence}, after its end_date "
                    f"{shape.end_date}"
                )
        # An inverted window names no day at all, so it must fire nowhere --
        # stated because "every occurrence is inside the window" is vacuously
        # true of a shape that stopped emitting for an unrelated reason.
        # Built through the PURE resolver since plan step R7d-g, not through
        # the oracle's shape set: the write door refuses to build the pair
        # (``EmptyAuthoredWindowError``) and the table refuses to hold it
        # (``ck_recurrence_rules_valid_window``), but a stored pair can still
        # READ as inverted after a pay-schedule rebuild lifts its normalised
        # start past its stop, and the walk's answer for that -- zero
        # occurrences, never an error -- is what keeps that refusal out of
        # ``resolve`` (the error's own docstring).
        biweekly, _long_cadence = _baseline_schedules()
        inverted = resolve(
            recurrence_baseline.build_shape_spec(recurrence_baseline.RuleShape(
                "bounds.window.inverted", recurrence_baseline.MONTHLY,
                starts_on=date(2025, 6, 15), end_date=date(2024, 6, 5),
            )),
            _baseline_calendars(biweekly, _long_cadence)[False],
        )
        assert not occurrence_placements(inverted, _baseline_calendars(
            biweekly, _long_cadence,
        )[False]), "an inverted window fired"

    def test_each_declared_bound_row_is_gone_and_was_period_bounded(self):
        """The four rows ruling R-R6 named are absent, and each was real.

        The history half, kept because the +122 / -4 snapshot diff is the only
        other record of it and a diff is not re-checked on every run.  Each
        entry is asserted from three independent directions, so a stale
        declaration fails rather than passing silently:

        * the occurrence date is one the shape's own day-15 monthly cadence
          names, computed here rather than trusted;
        * the pay period at the declared index CONTAINS it, which is exactly
          why a period-bounded matcher generated the row;
        * and it is outside the rule's stated window, which is why an
          occurrence-bounded one does not.

        Asserting only "the index is absent from the snapshot" would pass for
        an index that was never there.
        """
        shapes = {
            shape.label: shape for shape in recurrence_baseline.build_shapes()
        }
        biweekly, _long = _baseline_schedules()
        # The ordinal is the POSITION in payday order: these rows are the
        # oracle's own unsaved ones, so no calendar holds them and there is no
        # stored ordinal to read since plan step ``pay_calendar:C4-c``.
        by_index = dict(enumerate(biweekly))
        committed = _committed_rows()

        for label, (index, occurrence) in _BOUND_DIVERGENCES.items():
            shape = shapes[label]
            assert shape.starts_on.day == occurrence.day, (
                f"{label}: {occurrence} is not a day-{shape.starts_on.day} "
                f"occurrence of its own cadence"
            )
            period = by_index[index]
            period_end = recurrence_baseline.period_last_covered_day(
                biweekly, recurrence_baseline.SCHEDULE_CADENCE_DAYS, index,
            )
            assert period.start_date <= occurrence <= period_end, (
                f"{label}: period {index} ({period.start_date}.."
                f"{period_end}) does not contain {occurrence}, so it is "
                f"not the row a period-bounded matcher would have generated"
            )
            # The opening side needs no ``is not None`` guard since plan step
            # R7c-b: a shape ALWAYS states its first occurrence, and a rule
            # never fires before it.
            outside_start = occurrence < shape.starts_on
            outside_end = (
                shape.end_date is not None and occurrence > shape.end_date
            )
            assert outside_start or outside_end, (
                f"{label}: {occurrence} lies INSIDE the rule's window "
                f"({shape.starts_on}..{shape.end_date}), so dropping it "
                f"would be a regression, not defect D5's fix"
            )
            assert (index, occurrence) not in committed[label], (
                f"{label}: the snapshot still records idx={index} dated "
                f"{occurrence}, which the rule's own window excludes"
            )

    def test_each_long_cadence_divergence_matches_an_independent_day_sweep(self):
        """The gained rows are the occurrences a day-by-day sweep finds.

        Plan defect D3.  The expectation is rebuilt from the shape's own cycle
        by inspecting every calendar day in the schedule's span and placing
        each hit by linear scan -- two algorithms unrelated to the engine's
        stride-and-bisect, so agreement is evidence rather than tautology.
        """
        _biweekly, long_periods = _baseline_schedules()
        calendar = recurrence_baseline.build_shape_calendar(
            long_periods, recurrence_baseline.LONG_CADENCE_DAYS,
        )
        placements = _new_engine_placements()
        first_day = long_periods[0].start_date
        last_day = calendar.horizon()

        for label, cycle in _LONG_CADENCE_DIVERGENCES.items():
            base_month, month_step, nominal_day, placement = cycle
            swept = _day_sweep_occurrences(
                first_day, last_day, base_month, month_step, nominal_day,
            )
            expected = [
                (day, _linear_place(
                    day, long_periods, placement,
                    recurrence_baseline.LONG_CADENCE_DAYS,
                ))
                for day in swept
            ]
            assert placements[label] == expected, (
                f"{label}: forward engine answers {placements[label]}, the "
                f"independent day sweep finds {expected}"
            )

    def test_the_long_cadence_shapes_no_longer_drop_months(self):
        """D3 named the loss in months; this asserts every month is owed.

        The 90-day schedule spans 2024-01-01..2026-12-15, thirty-six calendar
        months.  The counts the reverse matcher used to answer, from the
        snapshot plan step R1 froze and plan step R4a replaced, are named in
        the comments: they are what a PERIOD-scanning matcher can find when a
        period spans four months and it inspects two.
        """
        counts = {
            label: len(rows)
            for label, rows in _new_engine_indices().items()
        }

        # A monthly bill is owed in all 36 months.  Was 13 -- and 13 rows over
        # 12 distinct paychecks, so one period was named TWICE: the
        # IntegrityError D3 predicts, since a repeated period is two rows in
        # one (template, period, scenario).
        assert counts["long_cadence.monthly.dom01"] == 36
        # Quarterly starting January: 2024/2025/2026 x Jan/Apr/Jul/Oct.  Was 1.
        assert counts["long_cadence.quarterly.moy01.dom01"] == 12
        # Semi-annual starting January: 2024/2025/2026 x Jan/Jul.  Was 1 -- a
        # worse loss than quarterly's, and invisible until plan step R3 added
        # this shape to the oracle.
        assert counts["long_cadence.semi_annual.moy01.dom01"] == 6
        # The control: pay-period-space generation reads no months at all, so
        # it must not have moved at any cadence.  Asserted against the
        # snapshot as well, which is where a move would show.
        assert (
            _new_engine_indices()["long_cadence.every_period"]
            == _committed_indices()["long_cadence.every_period"]
            == list(range(12))
        )

    def test_monthly_first_defers_several_months_onto_one_paycheck(self):
        """A month with no payday still owes; its bill defers to the next one.

        The behaviour both neutral reviews of plan step R3 surfaced, pinned
        here so it is CHOSEN rather than discovered.  ``Monthly First``
        occurrences are the 1st of every month and the placement carries each
        onto the first paycheck on or after it, so at a 90-day cadence several
        months land on one paycheck.  The old matcher walked PAYCHECKS instead
        and emitted one row each, which silently dropped 24 of the 36 months a
        monthly bill is owed for -- defect D3 reaching a pattern D3 never
        named.

        **The rows stay separate; only the grid sums them** (developer ruling,
        2026-08-07).  Two months of rent funded by one paycheck are two
        obligations: summing at generation would lose which month is unpaid,
        break an amount that changes mid-group, and put one row in front of
        two events.  The paycheck-keyed index could not hold them, which is why
        generation REFUSED such a cadence outright; plan step **R17** re-keyed
        it onto ``(template, scenario, occurs_on)``, so both rows are now
        written and stored and this producer's answer is one a pass can act on.
        """
        _biweekly, long_periods = _baseline_schedules()
        placements = _new_engine_placements()["long_cadence.monthly_first"]
        committed = _committed_indices()["long_cadence.monthly_first"]

        # 36 months owed over 2024-01..2026-12; the last three have no paycheck
        # left to defer onto (the final payday is 2026-09-17).
        assert len(placements) == 36
        assert sum(1 for _o, index in placements if index is None) == 3
        # The 33 that DO place are the snapshot's rows.  The reverse matcher
        # answered once per paycheck -- list(range(12)), 12 rows for 36 months
        # -- which plan step R4a's re-freeze replaced.
        assert committed == [
            index for _occurrence, index in placements if index is not None
        ]
        assert len(committed) == 33
        # February's and March's bills both fund from the 2024-03-31 paycheck,
        # which opens period 1 -- neither month contains a payday of its own.
        assert placements[1] == (date(2024, 2, 1), 1)
        assert placements[2] == (date(2024, 3, 1), 1)
        assert long_periods[1].start_date == date(2024, 3, 31)

    def test_a_calendar_units_first_occurrence_is_the_date_it_states(self):
        """``resolve``'s date and the engine's first occurrence agree.

        The seam between the two halves of the model.  ``resolve`` answers a
        calendar cadence's ``starts_on`` unchanged and the engine walks from
        it; if the walk clamped differently, every rule would fire one day off
        in its first month and nothing else would say so.
        """
        biweekly, long_cadence = _baseline_schedules()
        calendars = _baseline_calendars(biweekly, long_cadence)
        checked = 0
        skipped = []
        for shape in recurrence_baseline.build_shapes():
            calendar = calendars[shape.long_cadence]
            resolved = resolve(
                recurrence_baseline.build_shape_spec(shape), calendar,
            )
            if resolved.newest.unit is RecurrenceUnitEnum.PERIOD:
                continue
            emitted = occurrence_placements(resolved, calendar)
            if not emitted:
                # One shape, deliberate (two until plan step R7d-g retired
                # ``bounds.window.inverted``, whose end date preceded its
                # anchor).  ``horizon_bound.monthly_first`` states a first
                # occurrence, 2027-02-01, past the biweekly schedule's
                # horizon, 2027-01-10, so the walk emits nothing at all --
                # plan ledger row D10's shape on the SHORT cadence, where its
                # long-cadence twin instead emits two occurrences that fail to
                # place (:data:`_EXPECTED_UNPLACED`).
                # Counted, not skipped silently -- a threshold plus a silent
                # skip lets a shape that quietly stops emitting hide.
                skipped.append(shape.label)
                continue
            assert emitted[0].occurrence == resolved.newest.starts_on, shape.label
            checked += 1
        assert skipped == ["horizon_bound.monthly_first"], skipped
        # 309 captured shapes less the 41 pay-period-space ones, less the one
        # above that fires nowhere.  Plan step R7c-b's four new
        # ``anchor.*`` shapes split 3 period-space to 1 calendar; plan step
        # recurrence:R5-a's removal of the 124 ``due_sweep.`` shapes (every
        # one a monthly, calendar-unit rule) took this from 391.
        assert checked == 267, f"{checked} calendar-unit shapes checked"

    def test_a_period_units_first_occurrence_is_a_payday(self):
        """A pay-period-space rule fires on paydays, whatever day it states.

        A rule paid by the paycheck may state a day that is no payday, which
        ruling R-R8 reads as a bound.  Every date the walk emits for one is a
        qualifying paycheck's own payday, asserted over every period-space
        shape, two ``anchor.*`` ones stating such a day (the oracle's
        ``_add_anchor_normalisation_shapes``).  WHICH paycheck a stated day
        falls in is ``resolve``'s answer, and this case passes whatever it is:
        ``test_the_bounds_and_the_first_occurrence.py`` grades that.
        """
        biweekly, long_cadence = _baseline_schedules()
        starts = {
            False: {period.start_date for period in biweekly},
            True: {period.start_date for period in long_cadence},
        }
        calendars = _baseline_calendars(biweekly, long_cadence)
        checked = 0
        for shape in recurrence_baseline.build_shapes():
            calendar = calendars[shape.long_cadence]
            resolved = resolve(
                recurrence_baseline.build_shape_spec(shape), calendar,
            )
            if resolved.newest.unit is not RecurrenceUnitEnum.PERIOD:
                continue
            for placement in occurrence_placements(resolved, calendar):
                assert placement.occurrence in starts[shape.long_cadence], (
                    f"{shape.label}: {placement.occurrence} is not a payday"
                )
                assert placement.period is not None
                assert placement.occurrence == placement.period.start_date
            checked += 1
        # 36 ``every_n_periods`` shapes (intervals 1-8 x every legal phase)
        # plus ``every_period`` and its long-cadence twin = 38, plus the three
        # period-space ``anchor.*`` shapes plan step R7c-b added = 41.
        # ``Monthly First`` is NOT period-space: it resolves to the MONTH unit.
        assert checked == 41, f"{checked} period-space shapes"


class TestTheParallelRunFiringControls:
    """The gate must FAIL when the engine changes -- shown, not asserted.

    Verification standard: "every guard gets a negative control that is shown
    to fire", and "ask of every harness: can it SEE the code under test?"
    Each of the three controls patches inside
    ``app.services.recurrence._placement`` -- the module that BINDS the two
    names the composition reads, ``_searches`` (read by
    ``occurrence_placements``) and ``occurrences`` (read by ``_walk``), since
    plan step salary:R15-a moved the placement half there; a patch on
    ``_occurrence`` would leave this leaf's own binding untouched and fire
    nothing -- which is the only patch target that proves the composition
    resolves its parts at CALL time rather than having bound them at import.
    So ``_placement`` is imported here as a module: patching a name imported
    from it would leave ``occurrence_placements`` calling the real one.
    """

    def test_a_shifted_placement_turns_the_gate_red(self, monkeypatch):
        """Placing every occurrence one period later FAILS the snapshot test.

        Runs the gate's own assertion under the patch rather than comparing
        two captures: "the answers moved" proves only that the harness is
        sighted, and a perturbation confined to the 12 declared divergences
        would satisfy it while the gate stayed green.
        """
        real_searches = _placement._searches

        def shifted(calendar, placement):
            searches = real_searches(calendar, placement)

            def one_later(day):
                placed = searches.saved(day)
                if placed is None:
                    return None
                return calendar.period_starting_on_or_after(
                    placed.end_date + timedelta(days=1),
                )

            return searches._replace(saved=one_later)

        # ``_searches`` and not ``place``: the composition resolves the
        # search ONCE per call rather than going through the public wrapper, so
        # patching ``place`` leaves the harness blind.  This control caught
        # exactly that when the eager-refusal restructure introduced it.
        monkeypatch.setattr(_placement, "_searches", shifted)

        with pytest.raises(AssertionError):
            TestTheParallelRun().\
                test_the_snapshot_records_exactly_what_the_engine_answers()

    def test_a_dropped_occurrence_turns_the_gate_red(self, monkeypatch):
        """Dropping the first occurrence of every rule FAILS the snapshot test."""
        real_occurrences = _placement.occurrences

        def one_fewer(resolved, calendar, *, through):
            emitted = list(real_occurrences(resolved, calendar, through=through))
            return iter(emitted[1:])

        monkeypatch.setattr(_placement, "occurrences", one_fewer)

        with pytest.raises(AssertionError):
            TestTheParallelRun().\
                test_the_snapshot_records_exactly_what_the_engine_answers()

    def test_an_extra_unplaceable_occurrence_turns_the_gate_red(
        self, monkeypatch,
    ):
        """The mutant that used to pass everything now fails the totality test.

        A neutral review built exactly this: emit one occurrence per rule that
        no paycheck can host.  It moved no PLACED index, so every
        snapshot-comparison test stayed green while the engine invented an
        occurrence.
        :meth:`TestTheParallelRun.test_no_occurrence_is_unplaceable_without_being_declared`
        is what closes it, and this is the control proving it fires.
        """
        real_occurrences = _placement.occurrences

        def one_extra(resolved, calendar, *, through):
            emitted = list(real_occurrences(resolved, calendar, through=through))
            # A day past every payday but inside the covered span: emitted, and
            # placeable by neither rule.  It takes the line's next place, as
            # any occurrence the walk names does (step#5216).
            next_place = (
                emitted[-1].place_in_line + 1 if emitted
                else resolved.newest.from_place
            )
            return iter(emitted + [Occurrence(next_place, calendar.horizon())])

        monkeypatch.setattr(_placement, "occurrences", one_extra)

        with pytest.raises(AssertionError):
            TestTheParallelRun().\
                test_no_occurrence_is_unplaceable_without_being_declared()
