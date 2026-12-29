"""What the engine refuses rather than answering wrongly: a business-day shift, a non-positive
interval, a unit with no walk and a placement with no rule; the month stride refusing a unit it
cannot measure, a unit naming a day always having one, and both walks taking the same stride; a
nominal day that disagrees with its date, refused at construction; and an empty schedule
excusing neither a broken value nor a broken placement.
"""

from dataclasses import replace
from datetime import date

import pytest

from app.enums import BusinessDayShiftEnum, RecurrenceUnitEnum
from app.exceptions import ShekelError
from app.services.recurrence import (
    RecurrenceGenerationError,
    RecurrenceResolutionError,
    has_day_of_month_coordinate,
    occurrence_placements,
    occurrences,
    place,
)
from app.services.recurrence import _months

from tests.test_services._resolved_recurrence import resolved_value
from tests.test_services.test_recurrence_resolution import build_calendar

from ._helpers import _empty_calendar


class TestRefusals:
    """What the engine refuses rather than answering wrongly."""

    @pytest.mark.parametrize("shift", [
        BusinessDayShiftEnum.PRIOR, BusinessDayShiftEnum.NEXT,
    ])
    def test_a_business_day_shift_is_refused_until_step_r8(self, shift):
        """Generating unshifted dates would silently ignore the user's choice.

        Refused EAGERLY -- the call itself raises, not the first ``next()`` --
        so a caller that builds the iterator and hands it on sees the failure
        where it was caused.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            shift=shift,
        )

        with pytest.raises(RecurrenceGenerationError, match="business-day"):
            occurrences(value, calendar, through=date(2026, 12, 31))

    @pytest.mark.parametrize("interval", [0, -1])
    def test_a_non_positive_interval_is_refused(self, interval):
        """A zero stride emits the same date forever; refuse, do not spin."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            interval_n=interval,
        )

        with pytest.raises(RecurrenceGenerationError, match="must be positive"):
            occurrences(value, calendar, through=date(2026, 12, 31))

    def test_a_unit_with_no_walk_is_refused(self):
        """A value outside the enum raises instead of firing nowhere.

        Unreachable through the type, and that is the point: an unrecognised
        unit answering "no occurrences" would read as a rule that never fires,
        which is a silently missing bill.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
        )
        not_a_unit = replace(
            value, stretches=(replace(value.newest, unit=object()),),
        )

        with pytest.raises(RecurrenceGenerationError, match="no occurrence walk"):
            occurrences(not_a_unit, calendar, through=date(2026, 12, 31))

    def test_a_unit_that_names_a_day_always_has_a_stride(self):
        """The sibling refusal is gone, because its state is unconstructible.

        **This case used to manufacture the defect and assert the guard; plan
        step R7b-1 deleted both** (adversarial review, 2026-08-12).  There were
        two refusals -- "this unit names no day" and "this unit names a day but
        has no stride" -- and the second was reachable only when the
        day-of-month unit set and ``_months``' month-span table disagreed about
        which units are calendar units.  Two hand-written statements of one
        class, and the only way to exercise the guard between them was to
        monkeypatch them apart, which is what this case did.

        They are ONE statement: since step#2302 (ruling#2748)
        :func:`~app.services.recurrence.has_day_of_month_coordinate` reads the
        unit's ``ref.recurrence_units.has_day_of_month``, which the DATABASE
        generates from the same ``months_per_unit`` ``months_per_step`` reads.
        A unit that names a day of the month therefore has a stride by
        construction, and the guard that used to say so was a fence over an
        impossible state.

        **Each home it has had, this case followed.**  R7b-1 left
        ``_resolution._DAY_OF_MONTH_UNITS = MONTH_SPANNING_UNITS``, one code
        tuple wearing two names, whose identity this case asserted; R8-a
        deleted the alias; step#2302 deleted the tuple and its month-span
        table for the reference row, so there is no second name left to
        compare and the property is asserted over the two READERS instead:
        for every unit, the flag says a day exactly where the stride answers.
        A separate list that agrees passes here; ``test_recurrence_unit_months``
        changes the row to grade each reader.

        The refusal itself is not untested -- ``months_per_step`` still refuses
        a unit with no month span, asserted on the function directly by
        :meth:`test_the_month_stride_refuses_a_unit_it_cannot_measure`.  What
        can no longer happen is REACHING it from either of this package's two
        walks.
        """
        naming_a_day = tuple(
            unit for unit in RecurrenceUnitEnum
            if has_day_of_month_coordinate(unit)
        )

        # Written out by hand: the units measured in months.  Without it a
        # flag answering False for every unit would make the loop below
        # vacuous on its first half.
        assert naming_a_day == (RecurrenceUnitEnum.MONTH, RecurrenceUnitEnum.YEAR)
        for unit in RecurrenceUnitEnum:
            if has_day_of_month_coordinate(unit):
                assert _months.months_per_step(unit, 1) >= 1, unit
            else:
                with pytest.raises(_months.MonthStepError):
                    _months.months_per_step(unit, 1)

    @pytest.mark.parametrize(
        "unit", [RecurrenceUnitEnum.PERIOD, RecurrenceUnitEnum.WEEK],
    )
    def test_the_month_stride_refuses_a_unit_it_cannot_measure(self, unit):
        """``months_per_step`` is partial over the enum and says so.

        Unreachable from either walk -- see the case above for why -- and
        asserted on the function itself because a THIRD caller that does not
        prove membership first would meet it.  A ``ShekelError`` since plan
        step R7b-1, so such a caller fails inside the hierarchy every other
        refusal in this package raises into rather than beside it.
        """
        with pytest.raises(_months.MonthStepError, match="no reading in months"):
            _months.months_per_step(unit, 1)

        assert isinstance(
            _months.MonthStepError("probe"), ShekelError,
        ), "a refusal outside ShekelError escapes every handler written for it"

    def test_the_two_walks_take_the_same_stride(self):
        """The anchor's month step and the occurrence walk's are one call.

        They were two spellings of one fact until plan step R7b-1 -- a
        ``month_step`` column on the pattern table for the anchor, and
        ``interval_n * MONTHS_PER_YEAR`` computed inline here for the walk --
        in the two functions whose own docstrings say they are "the SAME walk
        seeded differently".  They agreed; nothing made them.

        Asserted where it can actually fail: a YEAR cadence's first TWO
        occurrences must be twelve months apart, which is the case a second
        spelling gets wrong.  The anchor is the walk's first element by
        construction, so comparing the walk's own step to the anchor's is what
        a re-divergence would break.
        """
        calendar = build_calendar()
        yearly = resolved_value(
            unit=RecurrenceUnitEnum.YEAR, starts_on=date(2026, 4, 15),
            interval_n=2,
        )

        dates = [
            occurrence.day for occurrence in occurrences(
                yearly, calendar, through=date(2032, 12, 31),
            )
        ]

        assert dates[:3] == [
            date(2026, 4, 15), date(2028, 4, 15), date(2030, 4, 15),
        ]
        assert _months.months_per_step(RecurrenceUnitEnum.YEAR, 2) == 24

    def test_a_placement_with_no_rule_is_refused(self):
        """Same reasoning on the placement axis."""
        calendar = build_calendar()

        with pytest.raises(RecurrenceGenerationError, match="has no rule"):
            place(date(2026, 4, 15), calendar, object())

    def test_a_nominal_day_that_disagrees_with_its_date_cannot_be_built(self):
        """The walk cannot be handed the pair at all, so it need not check.

        ``nominal_day`` exists only because the first occurrence's MONTH was
        too short to hold the day the user meant (ruling R-R3), so
        ``min(nominal_day, days in that month)`` must be the date's own day.
        Walking from a disagreeing pair would fire on a day the date does not
        name, which nothing downstream would notice.

        **Until plan step R7c-b a walk-time guard caught this**, because the
        column CHECK admitted the pair -- it graded ``nominal_day BETWEEN 29
        AND 31`` and nothing else.  That step completed the constraint and put
        the same rule in ``__post_init__``, so the refusal is now at
        construction and the guard is deleted.  ``RecurrenceSpec``'s half of
        it is
        ``test_recurrence_resolution.TestTheNominalDayPair
        .test_a_contradictory_pair_cannot_be_constructed``; this is
        ``ResolvedRecurrence``'s, which is the value the walk actually reads.
        """
        # April HAS a 15th, so a day-31 rule could never START on the 15th.
        with pytest.raises(RecurrenceResolutionError, match="nominal_day 31"):
            resolved_value(
                unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
                nominal_day=31,
            )

    # ``{"nominal_day": 31}`` was a third case here until plan step R7c-b.
    # It is gone because it can no longer be CONSTRUCTED, which is a stronger
    # refusal than the one this test grades -- see the test just above.
    @pytest.mark.parametrize("broken", [
        {"shift": BusinessDayShiftEnum.PRIOR},
        {"interval_n": 0},
    ])
    def test_an_empty_schedule_does_not_excuse_a_broken_value(self, broken):
        """The composition refuses what ``occurrences`` refuses, always.

        ``occurrence_placements`` short-circuits to ``()`` for a schedule with
        no periods, and a neutral review measured that the short-circuit ran
        BEFORE the refusals -- so a business-day shift or a zero interval was
        silently accepted there and raised everywhere else.  The guards now run
        first.
        """
        empty = _empty_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            **broken,
        )

        with pytest.raises(RecurrenceGenerationError):
            occurrence_placements(value, empty)

    def test_an_empty_schedule_does_not_excuse_a_broken_placement(self):
        """Same, for the placement axis, which resolves before the walk."""
        empty = _empty_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            placement=object(),
        )

        with pytest.raises(RecurrenceGenerationError, match="has no rule"):
            occurrence_placements(value, empty)
