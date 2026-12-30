"""The one sequence of the paydays a pay calendar knows, and the two searches over it (step#1084).

Every date here is worked by hand on one rhythm: every 14 days through 2026-03-26, so
2025-12-18, 2026-01-01, 01-15, 01-29, 02-12, 02-26, 03-12, 03-26, 04-09, 04-23, 05-07, 05-21.
The record opens on 2026-03-26 and holds three paydays, so 04-23 is the last one saved and
05-07 the first projected.  No database: the calendar is a pure value.
"""

from datetime import date, timedelta
from itertools import islice

import pytest

from app.enums import BusinessDayShiftEnum
from app.services.pay_calendar import (
    PayCalendar,
    paid_below_record,
    payday_covering,
    payday_on_or_after,
    paydays_from,
    paydays_in_month_through,
)
from app.utils.dates import CALENDAR_DATE_MAX, CALENDAR_DATE_MIN

from tests._test_helpers import era_of, eras_of

_OPENING = date(2026, 3, 26)


def _calendar(history=None, shift=BusinessDayShiftEnum.NONE, count=3):
    """The record of *count* fortnightly paydays from 2026-03-26, with *history* stated."""
    return PayCalendar.from_paydays(
        [(number + 1, _OPENING + timedelta(days=14 * number)) for number in range(count)],
        (era_of(_OPENING, 14, shift),), 1, history_opens_on=history,
    )


def _first(calendar, day, count):
    """The first *count* paydays from *day* on."""
    return list(islice(paydays_from(calendar, day), count))


class TestTheSequence:
    """:func:`paydays_from`: below the record, in it, and past it, as one run."""

    def test_a_stated_history_runs_through_the_record_and_on(self):
        """02-20 is in the paycheck of 02-12, so the run starts there and crosses both seams."""
        assert _first(_calendar(date(2025, 1, 1)), date(2026, 2, 20), 8) == [
            date(2026, 2, 12), date(2026, 2, 26), date(2026, 3, 12),  # below the record
            date(2026, 3, 26), date(2026, 4, 9), date(2026, 4, 23),   # recorded
            date(2026, 5, 7), date(2026, 5, 21),                      # projected
        ]

    def test_an_unstated_history_starts_at_the_record(self):
        """Nobody said when this owner's paychecks began: the first known is the first saved."""
        assert _first(_calendar(), date(2026, 2, 20), 4) == [
            date(2026, 3, 26), date(2026, 4, 9), date(2026, 4, 23), date(2026, 5, 7),
        ]

    def test_a_day_before_the_stated_history_starts_at_the_first_payday_after_it(self):
        """The floor 2026-01-20 is no payday: 01-15 is under it and 01-29 is the first above."""
        assert _first(_calendar(date(2026, 1, 20)), date(2019, 1, 1), 2) == [
            date(2026, 1, 29), date(2026, 2, 12),
        ]

    def test_a_day_past_the_record_starts_at_the_paycheck_covering_it(self):
        """2026-05-20 is the last day of the projected paycheck of 05-07."""
        assert _first(_calendar(), date(2026, 5, 20), 2) == [date(2026, 5, 7), date(2026, 5, 21)]

    def test_a_floor_above_the_record_leaves_the_record(self):
        """A reset can leave the floor above the rebuilt record, whose rows still count."""
        assert _first(_calendar(date(2026, 4, 1)), date(2026, 1, 1), 2) == [
            date(2026, 3, 26), date(2026, 4, 9),
        ]

    def test_it_stops_at_the_applications_last_day(self):
        """The last payday on or before 2100-12-31, and nothing after it."""
        last = list(paydays_from(_calendar(), CALENDAR_DATE_MAX))
        # 2026-03-26 to 2100-12-31 is 27,308 days: 1,950 fortnights and 8 days.
        assert last == [CALENDAR_DATE_MAX - timedelta(days=8)] == [date(2100, 12, 23)]

    def test_an_owner_with_no_payday_has_none(self):
        """An empty record knows no payday in either direction, a stated history included."""
        empty = PayCalendar.from_paydays(
            [], eras_of([], 14), 1, history_opens_on=date(2025, 1, 1),
        )
        assert not list(paydays_from(empty, date(2026, 1, 1)))
        assert payday_covering(empty, date(2026, 1, 1)) is None
        assert payday_on_or_after(empty, date(2026, 1, 1)) is None


class TestTheSearches:
    """:func:`payday_covering` looks back from a day and :func:`payday_on_or_after` looks on."""

    @pytest.mark.parametrize("day, covering, following", [
        # Both sides of a payday below the record, and the payday itself.
        (date(2026, 3, 11), date(2026, 2, 26), date(2026, 3, 12)),
        (date(2026, 3, 12), date(2026, 3, 12), date(2026, 3, 12)),
        (date(2026, 3, 13), date(2026, 3, 12), date(2026, 3, 26)),
        # The seam into the record, and the seam out of it.
        (date(2026, 3, 25), date(2026, 3, 12), date(2026, 3, 26)),
        (date(2026, 5, 6), date(2026, 4, 23), date(2026, 5, 7)),
        # The floor: 2025-01-01 is itself no payday, and 01-02 is the first above it
        # (2026-01-01 less 26 fortnights).
        (date(2025, 1, 2), date(2025, 1, 2), date(2025, 1, 2)),
        (date(2025, 1, 1), None, date(2025, 1, 2)),
        (CALENDAR_DATE_MIN, None, date(2025, 1, 2)),
    ])
    def test_with_a_history_stated_from_2025(self, day, covering, following):
        """One paycheck covers each day from the first payday on; before it, none does."""
        calendar = _calendar(date(2025, 1, 1))
        assert payday_covering(calendar, day) == covering
        assert payday_on_or_after(calendar, day) == following

    @pytest.mark.parametrize("day, covering", [
        (date(2019, 1, 1), None),
        (date(2026, 3, 25), None),
        (date(2026, 3, 26), date(2026, 3, 26)),
    ])
    def test_with_no_history_stated(self, day, covering):
        """Nothing covers a day before the record, and the record's first payday follows it."""
        assert payday_covering(_calendar(), day) == covering
        assert payday_on_or_after(_calendar(), day) == _OPENING

    def test_a_payday_moved_off_a_holiday_is_found_on_the_day_it_was_paid(self):
        """New Year's Day 2026 is closed: the payday due then is paid 2025-12-31, or 01-02.

        So 12-31 is covered by the paycheck of 12-31 under ``prior`` and by 12-18's under
        ``next``, whose own reading of 01-01 is still 12-18's: the grid day is no payday.
        """
        prior = _calendar(date(2025, 1, 1), BusinessDayShiftEnum.PRIOR)
        following = _calendar(date(2025, 1, 1), BusinessDayShiftEnum.NEXT)
        assert payday_covering(prior, date(2025, 12, 31)) == date(2025, 12, 31)
        assert payday_covering(prior, date(2025, 12, 30)) == date(2025, 12, 18)
        assert payday_on_or_after(prior, date(2026, 1, 1)) == date(2026, 1, 15)
        assert payday_covering(following, date(2026, 1, 1)) == date(2025, 12, 18)
        assert payday_covering(following, date(2026, 1, 2)) == date(2026, 1, 2)
        assert payday_on_or_after(following, date(2025, 12, 31)) == date(2026, 1, 2)

    def test_a_moved_payday_is_held_to_the_floor_by_the_day_it_was_paid(self):
        """History from 2026-01-01: ``prior`` pays that paycheck 12-31, before it: not known."""
        prior = _calendar(date(2026, 1, 1), BusinessDayShiftEnum.PRIOR)
        assert payday_covering(prior, date(2026, 1, 10)) is None
        assert payday_on_or_after(prior, date(2026, 1, 1)) == date(2026, 1, 15)

    @pytest.mark.parametrize("recorded, shift", [
        # Recorded on Thanksgiving itself, by an owner whose rule pays the day before.
        (date(2026, 11, 26), BusinessDayShiftEnum.PRIOR),
        # Scheduled for Thanksgiving, by a rule that moves nothing, and recorded a day late.
        (date(2026, 11, 27), BusinessDayShiftEnum.NONE),
    ])
    def test_a_first_payday_recorded_off_its_planned_day_is_one_paycheck(self, recorded, shift):
        """The day the plan would have paid the first recorded paycheck is no payday of its own.

        The plan pays that paycheck 11-25 in the first case and 11-26 in the
        second, both before the day recorded.  The day before the record is in the
        paycheck of 11-12, two weeks before 11-26, not in one paid on the planned day.
        """
        thanksgiving = date(2026, 11, 26)
        calendar = PayCalendar.from_paydays(
            [(1, recorded), (2, thanksgiving + timedelta(days=14))],
            (era_of(thanksgiving, 14, shift),), 1, history_opens_on=date(2026, 1, 1),
        )
        day = recorded - timedelta(days=1)
        assert payday_covering(calendar, day) == date(2026, 11, 12)
        assert payday_on_or_after(calendar, day) == recorded
        assert _first(calendar, day, 3) == [date(2026, 11, 12), recorded, date(2026, 12, 10)]

    def test_the_searches_and_the_sequence_agree_on_every_day(self):
        """Read against the listed paydays, day by day from below the floor to past the record.

        The list is the sequence's own, so this grades the two searches against it and not the
        list, which the cases above state by hand.
        """
        for shift in BusinessDayShiftEnum:
            calendar = _calendar(date(2025, 6, 10), shift)
            known = _first(calendar, date(2025, 1, 1), 40)
            assert known == sorted(set(known)) and known[0] >= date(2025, 6, 10)
            assert known[-1] > date(2026, 10, 1)
            for number in range(480):
                day = date(2025, 6, 1) + timedelta(days=number)
                before = [payday for payday in known if payday <= day]
                after = [payday for payday in known if payday >= day]
                assert payday_covering(calendar, day) == (before[-1] if before else None)
                assert payday_on_or_after(calendar, day) == after[0]


class TestMayHaveBeenPaidBelowTheRecord:
    """:func:`paid_below_record`: whether a span may hold a paycheck the record lacks (step#7663).

    The payday just below the record is 2026-03-12.
    """

    @pytest.mark.parametrize("history, after, through, may", [
        # Nobody said when the paychecks began: 2026 may hold 03-12 and the ones before it.
        (None, date(2025, 12, 31), date(2026, 12, 31), True),
        # The next year is wholly in the record and past it.
        (None, date(2026, 12, 31), date(2027, 12, 31), False),
        # A year wholly below the record, and what is left of it after its last payday, 12-18.
        (None, date(2024, 12, 31), date(2025, 12, 31), True),
        (None, date(2025, 12, 17), date(2025, 12, 31), True),
        (None, date(2025, 12, 18), date(2025, 12, 31), False),
        # Counted through 03-12 there is nothing between it and the record; through 03-11, it.
        (None, date(2026, 3, 11), date(2026, 12, 31), True),
        (None, date(2026, 3, 12), date(2026, 12, 31), False),
        # A stated history that reaches 03-12, and one that starts the day after it.
        (date(2026, 3, 12), date(2025, 12, 31), date(2026, 12, 31), True),
        (date(2026, 3, 13), date(2025, 12, 31), date(2026, 12, 31), False),
        (date(2020, 1, 1), date(2025, 12, 31), date(2026, 12, 31), True),
    ])
    def test_the_last_payday_below_the_record_decides(self, history, after, through, may):
        """The rhythm's last payday of the span below 03-26, against *after* and the history."""
        assert paid_below_record(_calendar(history), after, through) is may

    @pytest.mark.parametrize("shift, may", [
        # The paycheck due New Year's Day 2026 was paid 2025-12-31, so 2026 holds none of it.
        (BusinessDayShiftEnum.PRIOR, False),
        (BusinessDayShiftEnum.NONE, True),
        (BusinessDayShiftEnum.NEXT, True),
    ])
    def test_a_moved_payday_counts_on_the_day_it_was_paid(self, shift, may):
        """A record opening 2026-01-15: the payday below it is due 01-01, a closed day."""
        opening = date(2026, 1, 15)
        calendar = PayCalendar.from_paydays(
            [(1, opening)], (era_of(opening, 14, shift),), 1, history_opens_on=None,
        )
        assert paid_below_record(calendar, date(2025, 12, 31), date(2026, 12, 31)) is may

    def test_a_record_with_no_payday_may_lack_any(self):
        """An empty record holds none of the owner's paychecks, so any span may lack one."""
        empty = PayCalendar.from_paydays([], eras_of([], 14), 1, history_opens_on=None)
        assert paid_below_record(empty, date(2025, 12, 31), date(2026, 12, 31)) is True


def test_a_month_is_a_slice_of_the_sequence():
    """March 2026 holds 03-12, known from the stated history alone, and 03-26."""
    assert paydays_in_month_through(_calendar(date(2025, 1, 1)), date(2026, 3, 31)) == (
        date(2026, 3, 12), date(2026, 3, 26),
    )
    assert paydays_in_month_through(_calendar(), date(2026, 3, 31)) == (date(2026, 3, 26),)
