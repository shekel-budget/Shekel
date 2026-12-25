"""Placement and the horizon: an occurrence date carried onto the pay period its row lives in,
under either placement, the composition placing exactly as place does; the projecting
composition agreeing with the saved one inside the schedule, placing past the horizon on a
projected paycheck, and before the record nowhere but for the days after the payday below it,
which are the first recorded paycheck's; every search a placement names; the paydays a payroll
line is taken on; the default generation window
ending at the horizon, a wider one reporting what lies past it unplaced, and an empty schedule
placing nothing; and the calendar's horizon and the tiling its searches rely on.
"""

from datetime import date, timedelta
from itertools import islice

import pytest

from app.enums import BusinessDayShiftEnum, PeriodPlacementEnum, RecurrenceUnitEnum
from app.services.pay_calendar import (
    PayCalendar,
    earlier_paydays,
    projected_payday,
    span_starting_on_or_after,
)
from app.services.recurrence import (
    RecurrenceGenerationError,
    occurrence_placements,
    occurrences,
    place,
    paydays_taken,
    projected_occurrence_placements,
)
from app.services.recurrence import _placement

from tests._test_helpers import era_of
from tests.test_services.test_recurrence_resolution import build_calendar

from ._helpers import _USER_ID, resolved_value, _empty_calendar


@pytest.mark.usefixtures("app")
class TestPlacement:
    """Carrying one occurrence DATE onto the pay period the row lives in."""

    def test_containing_date_finds_the_period_a_day_falls_inside(self):
        """The first, a middle and the last day of a period all place in it."""
        calendar = build_calendar()

        for day in (date(2026, 4, 9), date(2026, 4, 15), date(2026, 4, 22)):
            found = place(
                day, calendar, PeriodPlacementEnum.CONTAINING_DATE,
            )
            assert found is not None and found.period_index == 1, day

    def test_containing_date_answers_none_outside_the_schedule(self):
        """Before the first payday and after the horizon both answer None."""
        calendar = build_calendar()

        assert place(
            date(2026, 3, 25), calendar, PeriodPlacementEnum.CONTAINING_DATE,
        ) is None
        assert place(
            date(2028, 7, 27), calendar, PeriodPlacementEnum.CONTAINING_DATE,
        ) is None

    def test_starting_on_or_after_takes_the_next_payday(self):
        """A date ON a payday takes that one; a later date takes the next."""
        calendar = build_calendar()
        on_or_after = PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER

        exact = place(date(2026, 4, 9), calendar, on_or_after)
        one_day_later = place(date(2026, 4, 10), calendar, on_or_after)

        assert exact is not None and exact.period_index == 1
        assert one_day_later is not None and one_day_later.period_index == 2

    def test_the_composition_places_exactly_as_place_does(self):
        """The public ``place`` is not a second implementation.

        ``occurrence_placements`` resolves the search once per call instead of
        calling :func:`~app.services.recurrence.place` per occurrence, so the
        two could in principle drift.  They cannot -- both go through
        ``_searches`` -- and this asserts it over both placements
        rather than leaving it to a reader of the source.

        The window runs PAST the horizon so the comparison covers the unplaced
        answer as well as the placed one; stopping at the default would compare
        only the cases where both return a period.
        """
        calendar = build_calendar()
        for placement in PeriodPlacementEnum:
            value = resolved_value(
                unit=RecurrenceUnitEnum.MONTH, starts_on=date(2028, 5, 20),
                placement=placement,
            )
            items = occurrence_placements(
                value, calendar, through=date(2028, 10, 20),
            )
            assert any(item.period is None for item in items), placement
            for item in items:
                assert item.period == place(
                    item.occurrence, calendar, placement,
                ), (placement, item.occurrence)

    def test_starting_on_or_after_answers_none_past_the_last_payday(self):
        """"Not yet" rather than "never" -- the schedule will extend."""
        calendar = build_calendar()

        assert place(
            date(2028, 7, 14), calendar,
            PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
        ) is None


@pytest.mark.usefixtures("app")
class TestProjectedPlacement:
    """:func:`~app.services.recurrence.projected_occurrence_placements`, plan step **R16-b-2**.

    The balance seam's ESTIMATED loan tier needs to know where a row WOULD
    live, saved or not, so it can date an occurrence no row answers yet
    exactly as generation would date the row (ruling **R-R69**).  These pin
    that the projecting composition agrees with the saved one wherever the
    saved one answers, keeps answering past the horizon where it does not, and
    refuses before the opening bound under ``CONTAINING_DATE`` -- the boundary
    ruling **R-R64** carries.
    """

    def test_it_agrees_with_the_saved_composition_inside_the_schedule(self):
        """Every occurrence the saved search places, this places identically."""
        calendar = build_calendar()
        for placement in PeriodPlacementEnum:
            value = resolved_value(
                unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 20),
                placement=placement,
            )
            saved = occurrence_placements(value, calendar)
            projected = projected_occurrence_placements(
                value, calendar, through=calendar.horizon(),
            )
            assert [item.occurrence for item in projected] == [
                item.occurrence for item in saved
            ], placement
            for saved_item, projected_item in zip(saved, projected):
                if saved_item.period is not None:
                    assert projected_item.period == saved_item.period, (
                        placement, saved_item.occurrence,
                    )

    def test_past_the_horizon_it_places_on_a_projected_paycheck(self):
        """Where the saved search says ``None``, this names the projected paycheck.

        Every occurrence past the horizon lands on a period with no id whose
        span holds the occurrence (``CONTAINING_DATE``) or opens on or after
        it (``PERIOD_STARTING_ON_OR_AFTER``) -- the same two rules, continued.
        """
        calendar = build_calendar()
        horizon = calendar.horizon()
        for placement in PeriodPlacementEnum:
            value = resolved_value(
                unit=RecurrenceUnitEnum.MONTH, starts_on=date(2028, 5, 20),
                placement=placement,
            )
            items = projected_occurrence_placements(
                value, calendar, through=date(2029, 5, 20),
            )
            beyond = [item for item in items if item.occurrence > horizon]
            assert len(beyond) >= 10, placement
            for item in beyond:
                assert item.period is not None, (placement, item.occurrence)
                assert item.period.period_id is None, (placement, item.occurrence)
                if placement is PeriodPlacementEnum.CONTAINING_DATE:
                    assert item.period.covers(item.occurrence), item
                else:
                    assert item.period.start_date >= item.occurrence, item
                    # ...and it is the FIRST such paycheck: the one before it
                    # opened earlier.
                    assert (
                        item.period.start_date - timedelta(days=calendar.cadence.cadence.days)
                        < item.occurrence
                    ), item

    def test_a_date_an_earlier_paycheck_funds_is_placed_nowhere(self):
        """A monthly rule from 400 days before the record, under both placements.

        The record opens 2026-03-26, so the rule is dated 2025-02-19 and the
        19th of every month after: fourteen dates before it, 02-19-2025 to
        03-19-2026.  ``CONTAINING_DATE`` places none of them, the R-R64
        boundary: neither generated nor estimated.  Under
        ``PERIOD_STARTING_ON_OR_AFTER`` only 03-19 falls after the payday below
        the record, 03-12, and it is the record's first paycheck's; all
        fourteen were until step#1084 (finding#1507).
        """
        calendar = build_calendar()
        opening = calendar.opening_bound()
        early = opening - timedelta(days=400)
        assert early == date(2025, 2, 19)
        placed = {}
        for placement in PeriodPlacementEnum:
            before = [
                item for item in projected_occurrence_placements(
                    resolved_value(
                        unit=RecurrenceUnitEnum.MONTH, starts_on=early, placement=placement,
                    ),
                    calendar, through=opening + timedelta(days=60),
                )
                if item.occurrence < opening
            ]
            assert len(before) == 14
            placed[placement] = [
                (item.occurrence, item.period.period_index)
                for item in before if item.period is not None
            ]
        assert placed == {
            PeriodPlacementEnum.CONTAINING_DATE: [],
            PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER: [(date(2026, 3, 19), 0)],
        }

    def test_every_placement_names_all_its_searches(self):
        """One table, so a member with a rule for rows and none for payroll cannot exist.

        An unknown member is refused rather than defaulted: answering ``None``
        for it would read as a schedule that cannot host the row.
        """
        calendar = build_calendar()
        for placement in PeriodPlacementEnum:
            searches = _placement._searches(calendar, placement)
            assert searches.saved(date(2026, 4, 9)).start_date == date(2026, 4, 9)
            assert searches.projecting(date(2026, 4, 9)).start_date == date(2026, 4, 9)
            assert searches.payday(date(2026, 4, 9)) == date(2026, 4, 9)
        with pytest.raises(RecurrenceGenerationError):
            _placement._searches(calendar, "not a placement")


def _record(opening, shift=BusinessDayShiftEnum.NONE, count=6):
    """A record of *count* fortnightly paydays from *opening*, moved off holidays by *shift*."""
    era = era_of(opening, 14, shift)
    return PayCalendar.from_paydays(
        [
            (number + 1, projected_payday(opening, era.rhythm, number))
            for number in range(count)
        ],
        (era,), _USER_ID, history_opens_on=None,
    )


@pytest.mark.usefixtures("app")
class TestTheFirstRecordedPaychecksEdge:
    """The first recorded paycheck funds the days after the payday before it (finding#1507).

    Under "the first paycheck on or after the date" it answered for every
    earlier day, so a bill repeating since 2019 wrote a row a month into it.
    """

    ON_OR_AFTER = PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER

    @pytest.mark.parametrize("history", [None, date(2025, 1, 1), date(2026, 3, 26)])
    @pytest.mark.parametrize("day, placed", [
        (date(2019, 1, 1), None),
        # The payday below the record funds the days through its own.
        (date(2026, 3, 11), None),
        (date(2026, 3, 12), None),
        (date(2026, 3, 13), date(2026, 3, 26)),
        (date(2026, 3, 25), date(2026, 3, 26)),
        (date(2026, 3, 26), date(2026, 3, 26)),
        (date(2026, 3, 27), date(2026, 4, 9)),
    ])
    def test_the_days_around_the_record(self, history, day, placed):
        """The record opens 2026-03-26 and the payday two weeks before is 03-12.

        The same for an owner who never said when their paychecks began, who
        said 2025, and whose first paycheck was the record's: the edge says
        which days a paycheck funds and counts no paycheck.
        """
        calendar = build_calendar(history_opens_on=history)
        searches = _placement._searches(calendar, self.ON_OR_AFTER)
        for search in (searches.saved, searches.projecting):
            found = search(day)
            assert (None if found is None else found.start_date) == placed
        assert place(day, calendar, self.ON_OR_AFTER) == searches.saved(day)

    @pytest.mark.parametrize("shift, paid", [
        (BusinessDayShiftEnum.NONE, date(2026, 1, 1)),
        (BusinessDayShiftEnum.PRIOR, date(2025, 12, 31)),
        (BusinessDayShiftEnum.NEXT, date(2026, 1, 2)),
    ])
    def test_the_edge_is_the_day_the_payday_below_was_paid(self, shift, paid):
        """The record opens 2026-01-15; two weeks before is New Year's Day, a holiday.

        Paid the day before it or the day after it by the owner's rule, so a
        bill dated 01-01 is the record's under ``prior`` and not otherwise.
        """
        calendar = _record(date(2026, 1, 15), shift)
        assert place(paid, calendar, self.ON_OR_AFTER) is None
        assert place(paid + timedelta(days=1), calendar, self.ON_OR_AFTER).period_index == 0

    def test_two_bills_between_the_paydays_are_both_kept(self):
        """A weekly bill from 2026-03-01 is due 03-15 and 03-22 before the record opens.

        Both fall after 03-12, so both are the first recorded paycheck's; 03-01
        and 03-08 are earlier paychecks'.
        """
        value = resolved_value(
            unit=RecurrenceUnitEnum.WEEK, starts_on=date(2026, 3, 1), placement=self.ON_OR_AFTER,
        )
        assert [
            (item.occurrence, None if item.period is None else item.period.start_date)
            for item in occurrence_placements(value, build_calendar(), through=date(2026, 3, 29))
        ] == [
            (date(2026, 3, 1), None), (date(2026, 3, 8), None),
            (date(2026, 3, 15), date(2026, 3, 26)), (date(2026, 3, 22), date(2026, 3, 26)),
            (date(2026, 3, 29), date(2026, 4, 9)),
        ]

    @pytest.mark.parametrize("shift, days_funded", [
        # From the day after 2025-12-04 through 2026-01-01, 2025-12-31 or
        # 2026-01-02, the day the payday below the record is paid.
        (BusinessDayShiftEnum.NONE, 28),
        (BusinessDayShiftEnum.PRIOR, 27),
        (BusinessDayShiftEnum.NEXT, 29),
    ])
    def test_adding_earlier_paychecks_moves_no_date(self, shift, days_funded):
        """What "Add earlier paychecks" records funds only dates that had no paycheck.

        Every day from 100 before the record to its end: a day the record
        placed is placed on the same payday once two earlier ones are added,
        and the days it placed on none are the added paychecks' or none's.
        """
        opening = date(2026, 1, 15)
        calendar = _record(opening, shift)
        opened = calendar.opening_bound()
        era, added = earlier_paydays(calendar.eras, opened, 2)
        assert len(added) == 2 and added[-1] < opened
        longer = PayCalendar.from_paydays(
            [(None, payday) for payday in added]
            + [(period.period_id, period.start_date) for period in calendar.periods],
            (era,), _USER_ID, history_opens_on=None,
        )
        filled = 0
        for number in range(170):
            day = opened - timedelta(days=100) + timedelta(days=number)
            was = place(day, calendar, self.ON_OR_AFTER)
            now = place(day, longer, self.ON_OR_AFTER)
            if was is not None:
                assert now.start_date == was.start_date, (shift, day)
            elif now is not None:
                assert now.start_date in added, (shift, day)
                filled += 1
        assert filled == days_funded

    def test_the_calendars_own_search_keeps_its_answer(self):
        """"Which saved paycheck opens next" has no edge: its readers are not placing a bill.

        ``None`` there means past the horizon, and the projecting twin steps
        forward from it.
        """
        calendar = build_calendar()
        day = date(2019, 1, 1)
        assert calendar.period_starting_on_or_after(day).period_index == 0
        assert span_starting_on_or_after(calendar, day).period_index == 0


@pytest.mark.usefixtures("app")
class TestThePaydaysTaken:
    """:func:`~app.services.recurrence.paydays_taken`, a payroll line's question (step#1084).

    The record opens 2026-03-26, every 14 days; counted back by hand the
    paydays before it are 03-12, 02-26, 02-12, 01-29 and 01-15.
    """

    #: Every unit a payroll line's rule can carry: the rest is a card's due
    #: dates, which only a card's payment walks.
    UNITS = tuple(
        unit for unit in RecurrenceUnitEnum if unit is not RecurrenceUnitEnum.DUE_DATE
    )

    @staticmethod
    def _taken(value, calendar, count):
        """The first *count* paydays the rule is taken on."""
        return list(islice(paydays_taken(value, calendar), count))

    @pytest.mark.parametrize("placement, first", [
        # The 1st of February is in the paycheck of 01-29, of March in 02-26's,
        # of April in 03-26's.
        (PeriodPlacementEnum.CONTAINING_DATE,
         [date(2026, 1, 29), date(2026, 2, 26), date(2026, 3, 26)]),
        # The first payday on or after each: 02-12, 03-12, and 04-09.
        (PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
         [date(2026, 2, 12), date(2026, 3, 12), date(2026, 4, 9)]),
    ])
    def test_a_stated_history_is_reached(self, placement, first):
        """A monthly rule from 2026-02-01 is taken on the paydays before the record too."""
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 2, 1), placement=placement,
        )
        assert self._taken(
            value, build_calendar(history_opens_on=date(2025, 1, 1)), 3,
        ) == first

    def test_a_date_before_every_known_payday(self):
        """History from 2026-01-20, so 01-29 is the first payday known.

        A rule dated the 1st from December: 12-01 and 01-01 are taken on 01-29
        under "on or after", once each, and on none under "containing".
        """
        calendar = build_calendar(history_opens_on=date(2026, 1, 20))
        for placement, first in (
            (PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
             [date(2026, 1, 29), date(2026, 1, 29), date(2026, 2, 12)]),
            (PeriodPlacementEnum.CONTAINING_DATE,
             [date(2026, 1, 29), date(2026, 2, 26), date(2026, 3, 26)]),
        ):
            value = resolved_value(
                unit=RecurrenceUnitEnum.MONTH, starts_on=date(2025, 12, 1), placement=placement,
            )
            assert self._taken(value, calendar, 3) == first, placement

    def test_with_no_history_stated_it_is_the_calendars_own_search(self):
        """An owner nobody asked: the paycheck each date falls in or opens next, as it was.

        So a date before their record is taken on its first paycheck under "on
        or after", where a bill's row no longer is: the rhythm's earlier payday
        says which days a paycheck funds, and may not be counted as one
        (ruling#127).
        """
        calendar = build_calendar(count=6)
        for placement, search in (
            (PeriodPlacementEnum.CONTAINING_DATE, calendar.span_containing),
            (PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
             lambda day: span_starting_on_or_after(calendar, day)),
        ):
            for unit in self.UNITS:
                value = resolved_value(unit=unit, starts_on=date(2026, 1, 20), placement=placement)
                found = [
                    search(occurrence.day)
                    for occurrence in occurrences(value, calendar, through=date(2032, 1, 1))
                ]
                opened = [period.start_date for period in found if period is not None]
                assert len(opened) >= 4, (placement, unit)
                assert self._taken(value, calendar, len(opened)) == opened, (placement, unit)

    def test_an_owner_with_no_payday_is_taken_on_none(self):
        """No payday, no paycheck to take from, whatever the unit."""
        for unit in self.UNITS:
            value = resolved_value(unit=unit, starts_on=date(2026, 1, 20))
            assert not list(paydays_taken(value, _empty_calendar())), unit


@pytest.mark.usefixtures("app")
class TestTheGenerationWindowAndTheHorizon:
    """What the default generation window means, and what lies past it.

    **This class used to open on finding D7** -- an occurrence falling in a
    schedule HOLE, reported with ``period=None`` rather than dropped.  Plan step
    C2-b2 made that state unconstructible (derived periods tile their covered
    span), so the one remaining way to be unplaced is to lie past the horizon,
    which is what the rest of this class was already about.
    """

    def test_the_default_window_ends_at_the_schedules_horizon(self):
        """Past the last covered day no placement can succeed, so none is asked."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2028, 6, 15),
        )

        placements = occurrence_placements(value, calendar)

        # The schedule's last covered day is 2028-07-26, so July is the last
        # occurrence inside the default window and August is outside it.
        assert [item.occurrence for item in placements] == [
            date(2028, 6, 15), date(2028, 7, 15),
        ]

    def test_a_wider_window_reports_the_occurrences_beyond_the_horizon(self):
        """Explicitly asked for, they come back explicitly unplaced."""
        calendar = build_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2028, 6, 15),
        )

        placements = occurrence_placements(
            value, calendar, through=date(2028, 9, 30),
        )

        assert [item.occurrence for item in placements] == [
            date(2028, 6, 15), date(2028, 7, 15), date(2028, 8, 15),
            date(2028, 9, 15),
        ]
        assert [item.period is None for item in placements] == [
            False, False, True, True,
        ]

    def test_an_empty_schedule_places_nothing(self):
        """No periods, no window, no placements -- and no exception.

        ``resolve`` already refuses an empty schedule, so a resolved value
        never pairs with one in the application; the engine answers rather
        than raising because "generate nothing" is what
        ``generate_for_template`` does today for an empty period list.
        """
        calendar = _empty_calendar()
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
        )

        assert occurrence_placements(value, calendar) == ()


@pytest.mark.usefixtures("app")
class TestTheScheduleSearches:
    """The calendar surface the occurrence engine reads, and its tiling."""

    def test_the_horizon_is_the_last_covered_day(self):
        """The symmetric partner of ``opening_bound``."""
        calendar = build_calendar()

        assert calendar.opening_bound() == date(2026, 3, 26)
        # 61 periods x 14 days from 2026-03-26 ends 2028-07-26.
        assert calendar.horizon() == date(2028, 7, 26)

    def test_an_empty_schedule_has_no_horizon(self):
        """``None`` rather than a fabricated date."""
        assert _empty_calendar().horizon() is None

    def test_the_covered_span_has_no_hole_in_it(self):
        """A gapped, overlapping or reversed schedule is UNCONSTRUCTIBLE.

        **This replaces three tests plan step C2-b2 made unwritable.**  They
        built a calendar from stored spans -- one with a hole, one overlapping,
        one running backwards -- and asserted that the first was accepted and
        the other two raised ``RecurrenceScheduleError``.  A calendar now holds
        PAYDAYS and derives every end from the next one, so none of the three
        states can be expressed as an input at all, and the refusals were
        deleted with the class that raised them.  What is left to assert is the
        property they were policing, which is now a consequence of the
        construction: consecutive paydays tile ``[opening, horizon]``.

        The derivation's own refusals -- a duplicate payday, a bad cadence --
        are graded on ``derive_periods`` by
        ``tests/test_services/test_pay_calendar_derivation/test_what_the_derivation_refuses.py``,
        and the value's tiling, each day of the saved span in exactly one
        period, by ``TestThePeriodsTile`` in
        ``tests/test_services/test_pay_calendar_value/test_what_the_value_is.py``,
        over seven payday shapes, each under one fixed-days era.  This is the
        recurrence engine's own stake in it: generation takes a ``None`` from
        the saved search as an occurrence the schedule has not reached yet and
        skips it (``app/services/recurrence_engine/_plan.py``), so a day inside
        the span that ``period_containing`` answered ``None`` would drop a
        ``CONTAINING_DATE`` bill silently.
        """
        # Paydays 21 days apart at a stored cadence of 14: the middle period
        # runs to the day before the NEXT payday, not to payday + 13, which is
        # exactly the shape that used to leave a week uncovered.
        calendar = PayCalendar.from_paydays(
            paydays=[
                (1, date(2026, 1, 1)),
                (2, date(2026, 1, 22)),
                (3, date(2026, 2, 12)),
            ],
            eras=(era_of(date(2026, 1, 1), 14),),
            user_id=_USER_ID,
            history_opens_on=None,
        )

        day = calendar.opening_bound()
        while day <= calendar.horizon():
            assert calendar.period_containing(day) is not None, (
                f"{day} is inside the covered span and seats in no period"
            )
            day += timedelta(days=1)
        assert calendar.horizon() == date(2026, 2, 25)
