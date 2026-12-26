"""Each occurrence's place in its schedule's line (step#5216, ruling#5682): the walk numbers every
date it names from the place the line's current dates start at, for every unit -- the month walk
(MONTH and YEAR), WEEK, every paycheck over the owner's calendar, and a card's due dates; the
per-month ceiling drops an occurrence before it takes a place; a count bound stops at a place; the
books drop an occurrence from the rows and never from the line; and each placement carries its
date's place.  Every case but the refusal starts its line at a place other than the first, which
``resolve`` answers for every rule until the rule stores a starting place.
"""

import dataclasses
from datetime import date
from types import SimpleNamespace

import pytest

from app.enums import RecurrenceUnitEnum
from app.services.card_statement import DueDateSchedule
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    EMPTY,
    FIRST_PLACE_IN_LINE,
    ClosesOn,
    EndsAfterOccurrences,
    Occurrence,
    RecurrenceResolutionError,
    RecurrenceSpec,
    occurrence_placements,
    occurrence_walk,
    occurrences,
    resolve,
    stop_on_closing_date,
)
from app.utils.by_day import ByDay

from tests._test_helpers import eras_of
from tests.test_services.test_recurrence_resolution import build_calendar

from ._helpers import resolved_value

#: The owner every calendar here names.
_USER_ID = 1


def _walk(resolved, calendar, through):
    """Return every occurrence the walk names through *through*, as a list.

    Args:
        resolved: The two-axis value.
        calendar: The owner's schedule.
        through: The last day to walk to.

    Returns:
        The :class:`~app.services.recurrence.Occurrence` values, ascending.
    """
    return list(occurrences(resolved, calendar, through=through))


def _paid_on(*paydays):
    """Return a calendar paid on exactly *paydays*, every 14 days by its era.

    Args:
        *paydays: The paydays, ascending.

    Returns:
        The :class:`~app.services.pay_calendar.PayCalendar`.
    """
    pairs = [(index + 1, payday) for index, payday in enumerate(paydays)]
    return PayCalendar.from_paydays(
        paydays=pairs, eras=eras_of(pairs, 14), user_id=_USER_ID,
        history_opens_on=None,
    )


def _due_dates(due_day, days):
    """Return a card's due-date schedule under one terms version from Jan 1 2026.

    Args:
        due_day: The payment due day.
        days: How many days before it a statement closes.

    Returns:
        The :class:`~app.services.card_statement.DueDateSchedule`.
    """
    return DueDateSchedule.of([SimpleNamespace(
        effective_date=date(2026, 1, 1), payment_due_day=due_day,
        days_from_close_to_due=days,
    )])


def _due_date_repeat(schedule, starts_at_place):
    """Return a repeat on each statement's due date from Dec 4 2026, its dates attached.

    Args:
        schedule: The card's due dates, as the read pass attaches them.
        starts_at_place: The place the line's current dates start at.

    Returns:
        The :class:`~app.services.recurrence.ResolvedRecurrence`.
    """
    return dataclasses.replace(
        resolved_value(
            unit=RecurrenceUnitEnum.DUE_DATE, starts_on=date(2026, 12, 4),
            starts_at_place=starts_at_place,
        ),
        due_dates=ByDay(schedule),
    )


@pytest.mark.usefixtures("app")
class TestEachUnitNumbersItsLine:
    """Every unit numbers the dates it names from the line's starting place."""

    def test_the_month_walk_numbers_each_month(self):
        """Monthly on the 15th from its 6th place: Jan 15 is the 6th, Apr 15 the 9th."""
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 1, 15),
            starts_at_place=6,
        )

        assert _walk(value, build_calendar(), date(2026, 4, 30)) == [
            Occurrence(6, date(2026, 1, 15)),
            Occurrence(7, date(2026, 2, 15)),
            Occurrence(8, date(2026, 3, 15)),
            Occurrence(9, date(2026, 4, 15)),
        ]

    def test_the_year_walk_numbers_each_year(self):
        """Yearly on Mar 1 from its 3rd place: 2026 is the 3rd, 2028 the 5th."""
        value = resolved_value(
            unit=RecurrenceUnitEnum.YEAR, starts_on=date(2026, 3, 1),
            starts_at_place=3,
        )

        assert _walk(value, build_calendar(), date(2028, 12, 31)) == [
            Occurrence(3, date(2026, 3, 1)),
            Occurrence(4, date(2027, 3, 1)),
            Occurrence(5, date(2028, 3, 1)),
        ]

    def test_the_week_walk_numbers_each_stride(self):
        """Every two weeks from Mon Jan 5 at its 4th place: Jan 19 is the 5th."""
        value = resolved_value(
            unit=RecurrenceUnitEnum.WEEK, starts_on=date(2026, 1, 5),
            interval_n=2, starts_at_place=4,
        )

        assert _walk(value, build_calendar(), date(2026, 2, 2)) == [
            Occurrence(4, date(2026, 1, 5)),
            Occurrence(5, date(2026, 1, 19)),
            Occurrence(6, date(2026, 2, 2)),
        ]

    def test_every_paycheck_numbers_each_payday(self):
        """Every paycheck from Apr 9 at its 2nd place, paid every 14 days from Mar 26."""
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 4, 9),
            starts_at_place=2,
        )

        assert _walk(value, build_calendar(), date(2026, 5, 7)) == [
            Occurrence(2, date(2026, 4, 9)),
            Occurrence(3, date(2026, 4, 23)),
            Occurrence(4, date(2026, 5, 7)),
        ]

    def test_a_payday_a_rebuild_moves_keeps_its_place(self):
        """The Jan 23 payday moved to Jan 22 is the same paycheck: both are the 5th.

        A $50 bill every paycheck from Jan 9 at its 4th place, paid early
        for the Jan 23 payday: a rebuild that puts Jan 22 in its place, the
        paydays before it kept, leaves the walk naming Jan 22 at the place
        Jan 23 held, so what was paid for the 5th place still answers it.
        """
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 1, 9),
            starts_at_place=4,
        )
        before = _paid_on(
            date(2026, 1, 9), date(2026, 1, 23), date(2026, 2, 6),
            date(2026, 2, 20),
        )
        after = _paid_on(
            date(2026, 1, 9), date(2026, 1, 22), date(2026, 2, 6),
            date(2026, 2, 20),
        )

        assert _walk(value, before, date(2026, 2, 6)) == [
            Occurrence(4, date(2026, 1, 9)),
            Occurrence(5, date(2026, 1, 23)),
            Occurrence(6, date(2026, 2, 6)),
        ]
        assert _walk(value, after, date(2026, 2, 6)) == [
            Occurrence(4, date(2026, 1, 9)),
            Occurrence(5, date(2026, 1, 22)),
            Occurrence(6, date(2026, 2, 6)),
        ]

    def test_a_cards_due_dates_are_numbered_from_the_start(self):
        """Due the 15th, 25 days, from Dec 4 at its 7th place: Dec 15 is the 7th."""
        value = _due_date_repeat(_due_dates(15, 25), starts_at_place=7)

        assert _walk(value, build_calendar(), date(2027, 2, 28)) == [
            Occurrence(7, date(2026, 12, 15)),
            Occurrence(8, date(2027, 1, 15)),
            Occurrence(9, date(2027, 2, 15)),
        ]

    def test_a_corrected_closing_day_keeps_each_due_dates_place(self):
        """The close corrected from 25 days before to 10: Dec 15 is still the 7th.

        25 days before it, the Dec 15 payment is the Nov 20 statement's; 10
        days before, it is the Dec 5 statement's.
        Either way the first due date on or after Dec 4 is Dec 15, so every
        due date holds the place it held.
        """
        corrected = _due_date_repeat(_due_dates(15, 10), starts_at_place=7)

        assert _walk(corrected, build_calendar(), date(2027, 2, 28)) == [
            Occurrence(7, date(2026, 12, 15)),
            Occurrence(8, date(2027, 1, 15)),
            Occurrence(9, date(2027, 2, 15)),
        ]

    def test_a_due_date_moved_before_the_start_shifts_every_later_place(self):
        """Due day corrected from the 15th to the 1st: Jan 1 takes the 7th place.

        What the walk alone does, pinned so the re-dating that must answer it
        cannot miss it.  Due the 1st and closing 11 days before, the Nov 20
        statement falls due Dec 1, before the repeat's first day (Dec 4), so
        the walk's first due date is the Dec 21 statement's Jan 1 and it takes
        the 7th place the Nov 20 statement's Dec 15 held.  A re-dating keeps
        the first unpaid occurrence on its old day where its new day has
        passed (ruling#5204) by starting the new dates at the next place,
        which the walk reads off the starting place rather than working out.
        """
        corrected = _due_date_repeat(_due_dates(1, 11), starts_at_place=7)

        assert _walk(corrected, build_calendar(), date(2027, 2, 28)) == [
            Occurrence(7, date(2027, 1, 1)),
            Occurrence(8, date(2027, 2, 1)),
        ]


@pytest.mark.usefixtures("app")
class TestThePlaceIsGivenOnce:
    """Places are given after the ceiling and before the bounds and the books."""

    def test_the_ceiling_drops_an_occurrence_before_it_takes_a_place(self):
        """At most two paychecks a month: July's third payday takes no place.

        Paid every 14 days from Mar 26, so July is paid Jul 2, Jul 16 and
        Jul 30.  From Jun 4 at its 10th place the walk numbers Jun 4, Jun 18,
        Jul 2 and Jul 16 10-13, drops Jul 30, and numbers Aug 13 the 14th.
        """
        value = resolved_value(
            unit=RecurrenceUnitEnum.PERIOD, starts_on=date(2026, 6, 4),
            max_per_month=2, starts_at_place=10,
        )

        assert _walk(value, build_calendar(), date(2026, 8, 13)) == [
            Occurrence(10, date(2026, 6, 4)),
            Occurrence(11, date(2026, 6, 18)),
            Occurrence(12, date(2026, 7, 2)),
            Occurrence(13, date(2026, 7, 16)),
            Occurrence(14, date(2026, 8, 13)),
        ]

    def test_a_count_bound_stops_at_a_place(self):
        """After 12 times, re-dated from the 6th place: seven months, Jun-Dec.

        Places 1-5 are the line's earlier dates, so the walk names the 6th
        through the 12th (``12 - 6 + 1 = 7``) and stops: counting the dates
        it names, as it did until step#5216, would have walked twelve more.
        """
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 6, 1),
            end_bound=EndsAfterOccurrences(count=12), starts_at_place=6,
        )

        walked = _walk(value, build_calendar(), date(2027, 12, 31))

        assert [occurrence.place_in_line for occurrence in walked] == list(
            range(6, 13),
        )
        assert walked[-1] == Occurrence(12, date(2026, 12, 1))

    def test_each_placement_carries_its_dates_place(self):
        """Monthly on the 15th from Apr 15 at its 6th place, placed on paychecks."""
        value = resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
            starts_at_place=6,
        )

        placements = occurrence_placements(value, build_calendar())

        assert [
            (placement.occurrence, placement.place_in_line)
            for placement in placements[:3]
        ] == [
            (date(2026, 4, 15), 6),
            (date(2026, 5, 15), 7),
            (date(2026, 6, 15), 8),
        ]

    def test_the_books_drop_rows_never_places(self):
        """Books opening May 20: Apr 15 and May 15 are dropped and keep places 6 and 7.

        A monthly bill on the 15th is due on its date, so with the books
        opening at the close of May 20 its Apr 15 and May 15 rows are inside
        the opening balance (ruling R-PC86).  They still happened, so they
        hold their places and the first row the walk keeps is the 8th.
        """
        value = dataclasses.replace(
            resolved_value(
                unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
                starts_at_place=6,
            ),
            books_opened=ByDay(date(2026, 5, 20)),
        )

        walk = occurrence_walk(value, build_calendar())

        assert [
            (placement.occurrence, placement.place_in_line)
            for placement in walk.below_the_books
        ] == [(date(2026, 4, 15), 6), (date(2026, 5, 15), 7)]
        assert (
            walk.kept[0].occurrence, walk.kept[0].place_in_line,
        ) == (date(2026, 6, 15), 8)


@pytest.mark.usefixtures("app")
class TestTheStartingPlace:
    """Where a line's current dates start, as the resolved value carries it."""

    def test_resolve_starts_every_rule_at_the_first_place(self):
        """No rule stores a starting place yet, so every one starts at the 1st."""
        resolved = resolve(
            RecurrenceSpec(
                user_id=_USER_ID, unit=RecurrenceUnitEnum.MONTH,
                starts_on=date(2026, 4, 15),
            ),
            build_calendar(user_id=_USER_ID),
        )

        assert resolved.newest.from_place == FIRST_PLACE_IN_LINE == 1

    def test_a_place_below_the_first_is_refused(self):
        """A line counted from 0 would number an occurrence no line holds."""
        with pytest.raises(RecurrenceResolutionError, match="place 0"):
            resolved_value(
                unit=RecurrenceUnitEnum.MONTH, starts_on=date(2026, 4, 15),
                starts_at_place=0,
            )


class TestAClosingDateBeforeTheCurrentDatesStart:
    """What a closing date before ``starts_on`` says depends on the place that takes it."""

    @staticmethod
    def _monthly_from_jan_15(place):
        """A monthly definition whose current dates start Jan 15 2027 at *place*."""
        return resolved_value(
            unit=RecurrenceUnitEnum.MONTH, starts_on=date(2027, 1, 15),
            starts_at_place=place,
        )

    def test_at_the_first_place_it_never_fires(self):
        """Closed Dec 28, first due Jan 15: there is no payment before it to have made."""
        assert stop_on_closing_date(
            date(2026, 12, 28), self._monthly_from_jan_15(FIRST_PLACE_IN_LINE),
        ) is EMPTY

    def test_at_a_later_place_it_closed_on_that_day(self):
        """Its sixth payment, Dec 28, paid the loan off; the seventh would be Jan 15.

        Answered EMPTY, the unpaid Dec 28 payment was read as one that never happens
        (step#5216).
        """
        stop = stop_on_closing_date(date(2026, 12, 28), self._monthly_from_jan_15(7))
        assert stop == ClosesOn(on=date(2026, 12, 28))
        assert stop.admits(date(2026, 12, 28))
        assert not stop.admits(date(2027, 1, 15))
