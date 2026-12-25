"""Each unit's walk: pay-period occurrences on paydays, a bound inside a paycheck billing that
paycheck, saved and projected past the horizon, where they place nowhere, with the phase and a
count bound running across it and the walk ending at the calendar's last day; MONTH and YEAR at
any interval, placed in the period containing the date; the paydays below the record, for an
owner who stated when their paychecks began; WEEK strides, ending on the calendar's
last day and firing once for a huge interval; the per-month ceiling, counted on the calendar's
paydays and applied before a count bound; month-end clamping, which recovers the nominal day;
and the month walk reaching the calendar's last month, then stopping.
"""

from datetime import date, timedelta

import pytest

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.services.pay_calendar import paydays_in_month_through
from app.services.recurrence import DayOfMonth, occurrence_placements
from app.services.recurrence import _months, _occurrence
from app.services.recurrence import EndsAfterOccurrences

from tests.test_services.test_recurrence_resolution import build_calendar

from ._helpers import resolved_value, dates_through, placed_indices


@pytest.mark.usefixtures("app")
class TestThePeriodUnit:
    """Pay-period-space occurrences: paychecks, not calendar dates.

    The developer's own schedule shape throughout (first payday 2026-03-26,
    14-day cadence, 61 periods), so period 0 covers 2026-03-26..2026-04-08 and
    period 1 opens 2026-04-09.
    """

    def test_every_paycheck_fires_on_every_payday(self):
        """Interval 1 emits one occurrence per period, each on its payday."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
        )

        emitted = dates_through(value, calendar, calendar.horizon())

        assert len(emitted) == 61
        assert emitted[0] == date(2026, 3, 26)
        # 2026-03-26 + 14 days.
        assert emitted[1] == date(2026, 4, 9)
        assert placed_indices(value, calendar) == list(range(61))

    def test_a_start_inside_a_paycheck_is_due_that_day_and_paid_by_it(self):
        """A start inside period 0 bills period 0 on that day, and then every payday.

        The day an owner typed for the first (**ruling#6630**, step#5216's task#6624).
        A loan's first installment falling mid-period bills in THAT period too (plan
        step C9a), and is the paycheck's payday before the walk sees it: ``resolve``
        normalises it, which ``test_recurrence_resolution`` grades.
        """
        calendar = build_calendar()
        # 2026-04-01 sits inside period 0 (2026-03-26..2026-04-08).
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 4, 1),
        )

        emitted = dates_through(value, calendar, calendar.horizon())

        assert emitted[:3] == [
            date(2026, 4, 1), date(2026, 4, 9), date(2026, 4, 23),
        ]
        assert placed_indices(value, calendar) == list(range(61))
        assert len(emitted) == 61

    def test_a_bound_on_a_payday_starts_that_paycheck(self):
        """A bound equal to a payday opens on that paycheck, not the previous."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 4, 9),
        )

        emitted = dates_through(value, calendar, calendar.horizon())

        assert emitted[0] == date(2026, 4, 9)
        # 61 periods less the one that ended before the bound.
        assert len(emitted) == 60
        assert placed_indices(value, calendar)[0] == 1

    def test_a_phased_rule_fires_on_every_nth_paycheck(self):
        """Every 3 paychecks phased at 2 fires on indices 2, 5, 8, ..., 59."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD,
            # Period 2's payday: the first occurrence is the phase.
            starts_on=date(2026, 3, 26) + timedelta(days=28),
            interval_n=3,
        )

        indices = placed_indices(value, calendar)

        # 2, 5, ... 59 -- (59 - 2) / 3 + 1 = 20 occurrences.
        assert indices == list(range(2, 61, 3))
        assert len(indices) == 20

    def test_placement_is_inert_under_the_period_unit(self):
        """Both placements answer identically for a pay-period-space rule.

        Every occurrence the unit emits from a payday is a period's own
        ``start_date``, and both rules carry such a date back to that same
        period.  A start inside a paycheck is a day of its own
        (:meth:`TestThePeriodUnit.test_a_start_inside_a_paycheck_is_due_that_day_and_paid_by_it`),
        which ``CONTAINING_DATE`` alone carries back, and that is the one
        placement a paycheck cadence is authorable with.
        """
        calendar = build_calendar()
        containing = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
            placement=PeriodPlacementEnum.CONTAINING_DATE,
        )
        on_or_after = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
            placement=PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
        )

        # 61 periods, every one of them, under either reading.  Asserted as
        # a VALUE and not merely as agreement: two empty lists are equal too.
        assert placed_indices(containing, calendar) == list(range(61))
        assert placed_indices(on_or_after, calendar) == list(range(61))

    def test_a_rule_starting_past_the_horizon_fires_on_projected_paydays(self):
        """The cadence names paydays the SAVED schedule has not reached.

        **The control for plan step R16-b-1**, and it asserted the opposite
        until then: ``_period_walk`` iterated the saved periods, so a rule
        anchored past the horizon answered ``[]`` and raised nothing.  Its
        premise -- "no paycheck exists past the schedule" -- is the thing that
        step measures false.  A saved schedule is where rows have been
        MATERIALISED; the owner goes on being paid, so the cadence goes on
        firing.

        The expected dates are computed from the schedule's OWN arithmetic
        (first payday plus 14n), never read off the engine: 61 saved periods
        run out at index 60 / ``2028-07-13``, the first paycheck not ending
        before ``2030-01-01`` is index 98 / ``2029-12-27``, which pays the first
        on the day it starts, and index 228 /
        ``2034-12-21`` is the last opening on or before ``2035-01-01``.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2030, 1, 1),
        )

        emitted = dates_through(value, calendar, date(2035, 1, 1))

        assert emitted == [date(2030, 1, 1), *(
            date(2026, 3, 26) + timedelta(days=14 * index)
            for index in range(99, 229)
        )]
        assert len(emitted) == 131
        assert emitted[1] == date(2030, 1, 10)
        assert emitted[-1] == date(2034, 12, 21)

    def test_an_occurrence_past_the_horizon_places_nowhere(self):
        """Firing is a fact about the CADENCE; placing is one about the schedule.

        The half of the retired
        ``test_a_bound_past_the_horizon_fires_nowhere`` that is still true, and
        keeping the two apart is the whole distinction plan step R16-b-1 draws:
        a projected payday is not a row either placement search can return, so
        ``occurrence_placements`` still answers ``()`` while
        :meth:`test_a_rule_starting_past_the_horizon_fires_on_projected_paydays`
        gets 131 dates from the same value.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2030, 1, 1),
        )

        assert occurrence_placements(value, calendar) == ()
        # And with the window stated explicitly, every pair carries no period
        # rather than the composition dropping them.
        past_horizon = occurrence_placements(
            value, calendar, through=date(2030, 3, 1),
        )
        assert len(past_horizon) == 5
        assert all(pair.period is None for pair in past_horizon)

    def test_the_phase_keeps_stepping_across_the_saved_horizon(self):
        """A multi-period cadence does not restart or skip at the boundary.

        The projected paychecks continue the saved ``period_index`` sequence
        (:func:`app.services.pay_calendar._projection.project_period_after`), so
        ``(index - offset) % interval_n`` spans the boundary.  Index 60 is the
        last saved and IS in phase for a 3-period rule anchored at index 0, so
        a walk that restarted its count past the horizon would emit index 61 or
        62 next instead of 63.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD,
            starts_on=date(2026, 3, 26),
            interval_n=3,
        )

        emitted = dates_through(value, calendar, date(2028, 10, 1))

        assert emitted == [
            date(2026, 3, 26) + timedelta(days=14 * index)
            for index in range(0, 64, 3)
        ]
        # The saved run ends at index 60 (2028-07-13); the next in-phase
        # paycheck is 63, not 61 or 62.
        assert emitted[-2] == date(2028, 7, 13)
        assert emitted[-1] == date(2028, 8, 24)

    def test_a_count_bound_counts_paychecks_the_schedule_has_not_saved(self):
        """"Stop after 70" fires 70 times on a 61-period schedule.

        :class:`~app.services.recurrence.EndsAfterOccurrences` states that the
        count is of occurrences the CADENCE names, "including any the saved
        schedule does not reach and never places".  That was a documented
        contract this unit did not honour: the truncating walk ran out of saved
        periods at 61, so the bound was satisfied by the schedule's length
        rather than by the rule's own count.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD,
            starts_on=date(2026, 3, 26),
            end_bound=EndsAfterOccurrences(count=70),
        )

        emitted = dates_through(value, calendar, date(2040, 1, 1))

        assert len(emitted) == 70
        # The 70th occurrence is index 69, nine paychecks past the saved run.
        assert emitted[-1] == date(2028, 11, 16)

    def test_the_walk_stops_at_the_applications_last_calendar_day(self):
        """An unbounded rule asked past the calendar TERMINATES.

        :func:`~app.services.recurrence._occurrence._bounded` stops on the
        first occurrence past the caller's window, so a walk whose window lies
        beyond every date this application can express has to run out on its
        own.
        :func:`~app.services.pay_calendar.paydays_from` bounds it
        at :data:`~app.utils.dates.CALENDAR_DATE_MAX` exactly as
        :func:`~app.services.recurrence._months.walk_months` does, so the
        sequence is finite and a consumer that forgets to stop pulling does not
        hang.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
        )

        emitted = dates_through(value, calendar, date(2200, 1, 1))

        # 2026-03-26 + 14 x 1950 = 2100-12-23; the next payday, 2101-01-06,
        # is past CALENDAR_DATE_MAX and is never named.
        assert emitted[-1] == date(2100, 12, 23)
        assert len(emitted) == 1951


@pytest.mark.usefixtures("app")
class TestAPaycheckRuleBelowTheRecord:
    """A paycheck rule on the paydays an owner's stated history reaches (step#1084).

    The record opens 2026-03-26, every 14 days, and the owner said their
    paychecks began 2025-01-01.  Counted back by hand from 03-26: 03-12,
    02-26, 02-12, 01-29, 01-15 and 01-01, so January 2026 holds three.
    """

    HISTORY = date(2025, 1, 1)

    def _dates(self, through, *, history=HISTORY, **value):
        """The rule's dates through *through*, on the default schedule."""
        return dates_through(
            resolved_value(unit=RecurrenceUnitEnum.PERIOD, **value),
            build_calendar(history_opens_on=history), through,
        )

    def test_every_second_paycheck_keeps_its_phase_across_the_record(self):
        """From 01-15 every 28 days: 02-12, 03-12, and 04-09 inside the record."""
        assert self._dates(date(2026, 5, 6), starts_on=date(2026, 1, 15), interval_n=2) == [
            date(2026, 1, 15), date(2026, 2, 12), date(2026, 3, 12), date(2026, 4, 9),
        ]

    def test_the_same_rule_with_no_history_stated_starts_at_the_record(self):
        """No payday below 03-26 is known, so the rule fires on 03-26 and 04-23."""
        assert self._dates(
            date(2026, 5, 6), history=None, starts_on=date(2026, 1, 15), interval_n=2,
        ) == [date(2026, 3, 26), date(2026, 4, 23)]

    def test_a_rule_started_on_a_months_second_payday_skips_the_third(self):
        """01-15 is January's second payday and 01-29 its third, at most 2 a month.

        02-12 and 02-26 are February's two; 03-12 and 03-26 March's, one on
        each side of the record's opening.
        """
        assert self._dates(date(2026, 4, 8), starts_on=date(2026, 1, 15), max_per_month=2) == [
            date(2026, 1, 15), date(2026, 2, 12), date(2026, 2, 26),
            date(2026, 3, 12), date(2026, 3, 26),
        ]

    def test_a_skipped_paycheck_still_takes_its_place_in_the_month(self):
        """Every 2nd paycheck from 01-01, at most 1 a month: January's first, and no other.

        In phase: 01-01 (January's 1st), 01-29 (3rd), 02-26 (2nd), 03-26
        (2nd), 04-23 (2nd).  Counting the rule's own dates would admit all but
        01-29.
        """
        assert self._dates(
            date(2026, 5, 6), starts_on=date(2026, 1, 1), interval_n=2, max_per_month=1,
        ) == [date(2026, 1, 1)]

    def test_the_records_first_paycheck_is_its_months_second(self):
        """At most 1 a month from 03-26: 03-12 was March's first, so April's 04-09 is next.

        With no history stated 03-26 is the first March payday known, and stays.
        """
        value = {"starts_on": date(2026, 3, 26), "max_per_month": 1}
        assert self._dates(date(2026, 4, 30), **value) == [date(2026, 4, 9)]
        assert self._dates(date(2026, 4, 30), history=None, **value) == [
            date(2026, 3, 26), date(2026, 4, 9),
        ]

    def test_a_count_bound_counts_the_paychecks_below_the_record(self):
        """Five paychecks from 02-12: three below the record and two in it."""
        assert self._dates(
            date(2026, 12, 31), starts_on=date(2026, 2, 12),
            end_bound=EndsAfterOccurrences(count=5),
        ) == [
            date(2026, 2, 12), date(2026, 2, 26), date(2026, 3, 12),
            date(2026, 3, 26), date(2026, 4, 9),
        ]

    def test_the_calendar_is_asked_for_one_month_however_long_the_walk(self, monkeypatch):
        """The month's position is asked once and tallied after that (finding#1492).

        It was asked per occurrence, a search of the month's paydays each.
        2025-01-02 to 2028-07-13 is 1,288 days, so 93 paydays, and eight months
        in it hold three (January and July 2025; January, July and December
        2026; July and December 2027; June 2028): 93 - 8 = 85.
        """
        asked = []

        def _counted(calendar, day):
            asked.append(day)
            return paydays_in_month_through(calendar, day)

        monkeypatch.setattr(_occurrence, "paydays_in_month_through", _counted)

        assert len(self._dates(
            date(2028, 7, 13), starts_on=date(2025, 1, 2), max_per_month=2,
        )) == 85
        assert asked == [date(2025, 1, 2)]


@pytest.mark.usefixtures("app")
class TestTheCalendarUnits:
    """MONTH and YEAR, including the two cadences the old enum could not name."""

    def test_monthly_walks_one_month_at_a_time(self):
        """Interval 1 MONTH fires on the anchor's day every month."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
        )

        assert dates_through(value, calendar, date(2026, 8, 31)) == [
            date(2026, 4, 15), date(2026, 5, 15), date(2026, 6, 15),
            date(2026, 7, 15), date(2026, 8, 15),
        ]

    def test_every_other_month_is_expressible(self):
        """Interval 2 MONTH -- one of the two cadences that had nowhere to live.

        The plan's root cause: Monthly / Quarterly / Semi-Annual / Annual are
        the same idea with the integer baked into the NAME, so "every other
        month" was inexpressible.  With the interval a value, it is one line.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            interval_n=2,
        )

        assert dates_through(value, calendar, date(2026, 8, 31)) == [
            date(2026, 4, 15), date(2026, 6, 15), date(2026, 8, 15),
        ]

    def test_quarterly_is_the_same_walk_at_interval_three(self):
        """Interval 3 MONTH reproduces the Quarterly pattern."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            interval_n=3,
        )

        assert dates_through(value, calendar, date(2027, 1, 31)) == [
            date(2026, 4, 15), date(2026, 7, 15), date(2026, 10, 15),
            date(2027, 1, 15),
        ]

    def test_annual_walks_a_year_at_a_time(self):
        """Interval 1 YEAR is the twelve-month stride."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.YEAR, starts_on=date(2026, 4, 15),
        )

        assert dates_through(value, calendar, date(2029, 1, 1)) == [
            date(2026, 4, 15), date(2027, 4, 15), date(2028, 4, 15),
        ]

    def test_every_two_years_is_expressible(self):
        """Interval 2 YEAR -- the second cadence the old enum could not name."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.YEAR, starts_on=date(2026, 4, 15),
            interval_n=2,
        )

        assert dates_through(value, calendar, date(2031, 1, 1)) == [
            date(2026, 4, 15), date(2028, 4, 15), date(2030, 4, 15),
        ]

    def test_a_calendar_occurrence_lands_in_the_period_containing_it(self):
        """CONTAINING_DATE puts the row in the paycheck the date falls inside."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
        )

        placements = occurrence_placements(value, calendar)

        # 2026-04-15 falls inside period 1 (2026-04-09..2026-04-22).
        assert placements[0].occurrence == date(2026, 4, 15)
        assert placements[0].period.period_index == 1
        assert placements[0].period.start_date == date(2026, 4, 9)


@pytest.mark.usefixtures("app")
class TestTheWeekUnit:
    """Weeks: walked since plan step R3, authorable since plan step R8-b."""

    def test_weekly_strides_seven_days(self):
        """Interval 1 WEEK fires every seventh day from the anchor."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.WEEK, starts_on=date(2026, 3, 26),
        )

        assert dates_through(value, calendar, date(2026, 4, 23)) == [
            date(2026, 3, 26), date(2026, 4, 2), date(2026, 4, 9),
            date(2026, 4, 16), date(2026, 4, 23),
        ]

    def test_biweekly_by_date_strides_fourteen_days(self):
        """Interval 2 WEEK is the biweekly-by-DATE bill the old set lacked."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.WEEK, starts_on=date(2026, 3, 26),
            interval_n=2,
        )

        assert dates_through(value, calendar, date(2026, 4, 23)) == [
            date(2026, 3, 26), date(2026, 4, 9), date(2026, 4, 23),
        ]

    def test_the_walk_ends_on_the_applications_last_calendar_day(self):
        """A weekly walk asked past the calendar stops at CALENDAR_DATE_MAX.

        Bounded on day ordinals at plan step R8-b, as the month walk is on
        month ordinals, so the three walks stop at one day.  Thursday
        2100-12-02 weekly: 12-02, 12-09, 12-16, 12-23, 12-30; the next,
        2101-01-06, is past 2100-12-31 and is never named.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.WEEK, starts_on=date(2100, 12, 2),
        )

        assert dates_through(value, calendar, date(2200, 1, 1)) == [
            date(2100, 12, 2), date(2100, 12, 9), date(2100, 12, 16),
            date(2100, 12, 23), date(2100, 12, 30),
        ]

    def test_a_walk_landing_exactly_on_the_last_day_names_it(self):
        """The bound is INCLUSIVE: 2100-12-24 + 7 days is 2100-12-31, named.

        The case that grades the bound's edge; a stop one day early would
        drop the calendar's own last day.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.WEEK, starts_on=date(2100, 12, 24),
        )

        assert dates_through(value, calendar, date(2200, 1, 1)) == [
            date(2100, 12, 24), date(2100, 12, 31),
        ]

    @pytest.mark.parametrize(
        "interval_n",
        [
            # 70,000 days: 2217, past the calendar but a date ``date`` holds.
            10_000,
            # 3,150,000 days: past ``date.max``, which the old walk raised
            # OverflowError for at its second yield.
            450_000,
            # The interval column's ceiling: the old ``timedelta`` stride
            # raised OverflowError before yielding anything.
            2_147_483_647,
        ],
    )
    def test_a_huge_interval_fires_once_without_an_error(self, interval_n):
        """A stride whose second occurrence leaves the calendar fires ONCE.

        Every interval the form's box admits is authorable for the week unit
        since plan step R8-b, so none of these may raise: the honest answer is
        the first occurrence alone, as ``walk_months`` gives a month stride
        that leaves the calendar.  Asked through ``date.max``, so the caller's
        window cannot be what stops the 2217 date the old walk named.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.WEEK, starts_on=date(2026, 3, 26),
            interval_n=interval_n,
        )

        assert dates_through(value, calendar, date.max) == [
            date(2026, 3, 26),
        ]


class TestThePerMonthCeiling:
    """The cadence's third value (plan step salary:R15-a, ruling R-SAL29).

    On the developer's own schedule shape (first payday 2026-03-26, 14-day
    cadence, 61 periods through 2028-07-13) a calendar month holds a THIRD
    payday five times: 2026-07-30, 2026-12-31, 2027-07-29, 2027-12-30 and
    2028-06-29 -- counted by an independent per-month tally of the paydays,
    not by the engine.  A payroll benefit taken on a month's first two
    paychecks skips exactly those five, and "every paycheck, at most 2 a
    month" is how the vocabulary now says so.
    """

    #: The five third paydays of the default schedule, from the tally above.
    _THIRD_PAYDAYS = (
        date(2026, 7, 30), date(2026, 12, 31), date(2027, 7, 29),
        date(2027, 12, 30), date(2028, 6, 29),
    )

    def test_at_most_two_a_month_skips_exactly_the_third_paychecks(self):
        """Ceiling 2 on every-paycheck admits 56 of 61 and drops the five thirds.

        The developer's eleven 24-per-year deductions and his Health
        Insurance Allowance, stated as a rule: what the paycheck engine's
        month-ordinal rule (``_deduction_applies_at``, deleted at plan step
        salary:R15-b, which made a deduction's cadence a recurrence rule on
        its row) skipped, this skips, at every phase the schedule reaches.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
            max_per_month=2,
        )
        every = dates_through(
            resolved_value(
                unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
            ),
            calendar, calendar.horizon(),
        )

        emitted = dates_through(value, calendar, calendar.horizon())

        assert len(every) == 61
        assert len(emitted) == 56
        assert set(every) - set(emitted) == set(self._THIRD_PAYDAYS)
        # Ascending and a strict subsequence: nothing re-ordered, nothing
        # invented.
        assert emitted == [day for day in every if day in set(emitted)]

    def test_at_most_one_a_month_is_the_months_first_paycheck(self):
        """Ceiling 1 on every-paycheck agrees with Monthly First on a biweekly owner.

        The two spellings of "the first paycheck of each month" -- a paycheck
        rule ceilinged at one, and a month rule on the 1st placed on the first
        paycheck on or after it -- land on the same paychecks wherever every
        month holds a payday, which a 14-day cadence guarantees.  Graded
        against the placed periods, since a month rule's occurrences are
        dates rather than paydays.

        **They agree from the record's first whole month**, and in its opening
        month once the owner says their paychecks reach it (step#1084): the
        record opens 2026-03-26, two weeks after 03-12, so March's 1st is
        03-12's to fund and the month rule names no saved paycheck for it.
        The ceiling counts the paydays the calendar KNOWS, so it reads 03-26 as
        March's first until a history is stated and as its second after.
        """
        ceilinged = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
            max_per_month=1,
        )
        monthly_first = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 3, 1),
            placement=PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
        )

        stated = build_calendar(history_opens_on=date(2025, 1, 1))
        from_april = placed_indices(monthly_first, stated)
        # The 28 calendar months from April 2026 to July 2028.
        assert len(from_april) == 28
        assert placed_indices(ceilinged, stated) == from_april
        unstated = build_calendar()
        assert placed_indices(monthly_first, unstated) == from_april
        assert placed_indices(ceilinged, unstated) == [0, *from_april]

    def test_a_paycheck_rule_counts_the_CALENDARS_paydays_not_its_own(self):
        """Every 2 paychecks at most 1 a month admits only in-phase MONTH-FIRST paydays.

        The developer's amendment to R-SAL29 (2026-09-13), pinned in the
        direction he ruled.  Phased on 2026-04-09, the in-phase paydays of
        2026 and their calendar ordinals, tallied independently: 04-09 (1),
        05-07 (1), 06-04 (1), 07-02 (1), 07-30 (3), 08-27 (2), 09-24 (2),
        10-22 (2), 11-19 (2), 12-17 (2).  Counting the rule's OWN occurrences
        would admit 08-27 and every later one -- each is the first the rule
        names in its month; counting the CALENDAR's paydays reads each as its
        month's second and drops it, so August through December get nothing.
        That is the cost the ruling accepts for a composition nothing
        authors, and 2026-08-27 is the payday that tells the two readings
        apart.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 4, 9),
            interval_n=2, max_per_month=1,
        )

        emitted = dates_through(value, calendar, date(2026, 12, 31))

        assert date(2026, 8, 27) not in emitted
        assert emitted == [
            date(2026, 4, 9), date(2026, 5, 7), date(2026, 6, 4),
            date(2026, 7, 2),
        ]

    def test_a_rule_started_on_a_months_second_payday_skips_that_months_third(self):
        """A benefit started 2026-07-16 is not taken on 2026-07-30, July's third payday.

        The case the adversarial review measured against the first build,
        which counted the rule's own occurrences and would have admitted
        2026-07-30 as the rule's second of July -- a ``$100.00`` allowance
        row the employer does not pay, ledger row **D59**'s defect for one
        month.  The employer's rule is the calendar's: July's first two
        paydays are the 2nd and the 16th, whatever day the election began.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 7, 16),
            max_per_month=2,
        )

        emitted = dates_through(value, calendar, date(2026, 8, 31))

        assert emitted == [
            date(2026, 7, 16), date(2026, 8, 13), date(2026, 8, 27),
        ]

    def test_the_ceiling_is_applied_BEFORE_the_count_bound(self):
        """At most 2 a month FOR 12 occurrences runs six months, not five and a third.

        A count bound counts occurrences the rule NAMES (ruling R-R6), and a
        paycheck the ceiling drops is one the rule does not name.  Composed
        the other way the twelfth occurrence would be the schedule's twelfth
        payday, 2026-08-27, with the July third already spent against the
        count; the twelfth ADMITTED payday is 2026-09-10.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
            max_per_month=2, end_bound=EndsAfterOccurrences(count=12),
        )

        emitted = dates_through(value, calendar, calendar.horizon())

        assert len(emitted) == 12
        assert date(2026, 7, 30) not in emitted
        assert emitted[-1] == date(2026, 9, 10)

    def test_the_week_unit_takes_a_ceiling_too(self):
        """The walk is total: weekly at most 2 a month keeps each month's first two.

        Reachable through the form since plan step R8-b opened the unit, and
        implemented before then rather than refused for the reason the WEEK
        walk itself was: a ceiling a unit silently ignored would be a wrong
        answer.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.WEEK, starts_on=date(2026, 3, 26),
            max_per_month=2,
        )

        assert dates_through(value, calendar, date(2026, 6, 30)) == [
            date(2026, 3, 26),
            date(2026, 4, 2), date(2026, 4, 9),
            date(2026, 5, 7), date(2026, 5, 14),
            date(2026, 6, 4), date(2026, 6, 11),
        ]

    def test_no_ceiling_admits_every_occurrence(self):
        """``None`` is the rule every existing definition means: nothing dropped.

        Stated beside the ceilinged cases rather than left to the parallel
        run, so the filter's pass-through arm is graded where its dropping arm
        is.
        """
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 3, 26),
            max_per_month=None,
        )

        assert len(dates_through(value, calendar, calendar.horizon())) == 61


@pytest.mark.usefixtures("app")
class TestMonthEndClamping:
    """Ruling R-R3: the anchor's day must not decay as the walk advances."""

    def test_a_day_31_rule_takes_the_last_day_of_every_month(self):
        """Day 31 clamps per month and recovers the 31st where it exists."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 1, 31),
        )

        assert dates_through(value, calendar, date(2026, 7, 31)) == [
            # 2026 is not a leap year, so February clamps to the 28th.
            date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31),
            date(2026, 4, 30), date(2026, 5, 31), date(2026, 6, 30),
            date(2026, 7, 31),
        ]

    def test_a_clamped_anchor_recovers_its_nominal_day(self):
        """``nominal_day`` is what stops a month-end rule decaying forever.

        Ruling R-R3's own measurement, made executable.  A day-31 rule whose
        first occurrence falls in April carries ``starts_on`` 2026-04-30 --
        April has no 31st -- and the nominal day in the
        ``recurrence_month_anchors`` subtype.  Without it the walk would take
        the STORED date's day, 30, and every later 31-day month would be wrong.
        """
        calendar = build_calendar()
        with_subtype = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 30),
            nominal_day=31,
        )
        without_subtype = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 30),
        )

        assert dates_through(with_subtype, calendar, date(2026, 7, 31)) == [
            date(2026, 4, 30), date(2026, 5, 31), date(2026, 6, 30),
            date(2026, 7, 31),
        ]
        # The regression the subtype exists to prevent: 2 of these 4 are wrong.
        assert dates_through(without_subtype, calendar, date(2026, 7, 31)) == [
            date(2026, 4, 30), date(2026, 5, 30), date(2026, 6, 30),
            date(2026, 7, 30),
        ]

    def test_an_annual_leap_day_rule_clamps_only_in_common_years(self):
        """February 29 comes back in the next leap year, not once and never."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.YEAR, starts_on=date(2024, 2, 29),
        )

        assert dates_through(value, calendar, date(2028, 12, 31)) == [
            date(2024, 2, 29), date(2025, 2, 28), date(2026, 2, 28),
            date(2027, 2, 28), date(2028, 2, 29),
        ]

    def test_a_day_28_rule_is_never_clamped(self):
        """Every month holds a 28th, so the common case costs nothing."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 1, 28),
        )

        assert dates_through(value, calendar, date(2026, 4, 30)) == [
            date(2026, 1, 28), date(2026, 2, 28), date(2026, 3, 28),
            date(2026, 4, 28),
        ]


class TestTheMonthWalkReachesTheCalendarsLastMonth:
    """``_months.walk_months`` yields through the calendar's LAST month, then stops.

    Its stop is the month of the last grid day on or before
    ``CALENDAR_DATE_MAX`` (2100-12-31), read from the monthly-grid set beside
    the clamp since plan step recurrence:R25 (ruling R-R122).  A mutation that
    stopped the walk one month early survived the whole recurrence suite until
    these were written: no other case reaches December 2100.
    """

    def test_a_monthly_walk_ends_on_the_last_day_the_calendar_holds(self):
        """The 31st from January 2100: twelve dates, the last 2100-12-31."""
        walked = list(_months.walk_months(
            _months.month_ordinal(date(2100, 1, 1)), DayOfMonth(31).date_in, 1,
        ))
        assert len(walked) == 12
        assert walked[1] == date(2100, 2, 28)
        assert walked[-1] == date(2100, 12, 31)

    def test_a_mid_month_walk_from_the_last_month_yields_that_month_alone(self):
        """The 15th, monthly, from December 2100: exactly one date.

        The stop is the LAST grid day ON OR BEFORE 2100-12-31.  A stop read
        as the first ON OR AFTER would let this walk name 2101-01-15, past
        the calendar; the 31st cannot tell the two apart (both are Dec 31),
        so this is the case that grades the stop's direction.
        """
        assert list(_months.walk_months(
            _months.month_ordinal(date(2100, 12, 1)), DayOfMonth(15).date_in, 1,
        )) == [date(2100, 12, 15)]

    def test_a_stride_landing_past_the_calendar_fires_once(self):
        """Yearly from March 2100: March 2101 is past the calendar, so one date."""
        assert list(_months.walk_months(
            _months.month_ordinal(date(2100, 3, 1)), DayOfMonth(15).date_in, 12,
        )) == [date(2100, 3, 15)]
