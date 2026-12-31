"""
Shekel Budget App -- one saved payday put on another day, and where its paycheck is then

``payday_move.PaydayMove`` and ``line_on_new_paydays.restated`` over a change that moves one
row of ``budget.pay_periods`` and leaves every other (step#7747): an employer who pays on
another day once, for a holiday or a closed office.  What a rebuild does, which deletes the
rows and records others, is ``test_payday_move.py`` and ``test_line_on_new_paydays.py``.

Paydays are every second Friday from Dec 5, 2025, the first six saved: Dec 5 and 19, Jan 2, 16
and 30, Feb 13.  Every date is worked by hand.
"""

from datetime import date

import pytest

from app.enums import BusinessDayShiftEnum, RecurrenceUnitEnum
from app.services.line_on_new_paydays import restated
from app.services.pay_calendar import PayCalendar
from app.services.pay_rhythm import Era, FixedDays, Rhythm
from app.services.payday_move import PaydayMove
from app.services.recurrence import (
    NEVER_ENDS,
    AuthoredLine,
    DueOn,
    EarlierTerms,
    EndsOnDate,
    RecurrenceSpec,
)

_DEC_3 = date(2025, 12, 3)
_DEC_5 = date(2025, 12, 5)
_DEC_19 = date(2025, 12, 19)
_DEC_31 = date(2025, 12, 31)
_JAN_2 = date(2026, 1, 2)
_JAN_5 = date(2026, 1, 5)
_JAN_16 = date(2026, 1, 16)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_FEB_11 = date(2026, 2, 11)
_FEB_13 = date(2026, 2, 13)
_FEB_27 = date(2026, 2, 27)

_SAVED = (_DEC_5, _DEC_19, _JAN_2, _JAN_16, _JAN_30, _FEB_13)
_EVERY_TWO_WEEKS = ((_DEC_5, 14),)


def _calendar(paydays, eras=_EVERY_TWO_WEEKS, started=None):
    """An owner's calendar: *paydays* saved, each the row of its position."""
    return PayCalendar.from_paydays(
        paydays=list(enumerate(paydays, start=1)),
        eras=tuple(
            Era(effective_from=day, rhythm=Rhythm(
                cadence=FixedDays(days), shift=BusinessDayShiftEnum.NONE,
            )) for day, days in eras
        ),
        user_id=1, history_opens_on=started,
    )


def _put(was, now, *, saved=_SAVED, **calendar):
    """The change that puts the saved payday *was* on *now* and touches no other."""
    return PaydayMove(
        before=_calendar(saved, **calendar),
        after=_calendar([now if day == was else day for day in saved], **calendar),
    )


class TestWhichPaydayBecameWhich:
    """The row says it: position would give Jan 2's place to Jan 16."""

    @pytest.mark.parametrize("was, now", [
        (_JAN_2, _DEC_31), (_JAN_2, _JAN_5), (_DEC_5, _DEC_3), (_FEB_13, _FEB_11),
    ])
    def test_it_is_on_its_new_day_and_every_other_stays(self, was, now):
        """Earlier, later, the first saved and the last, with Feb 27 past the saved ones."""
        moved = _put(was, now)
        answers = {day: moved.taken_by(day) for day in (*_SAVED, _FEB_27)}

        assert answers == {day: day for day in (*_SAVED, _FEB_27)} | {was: now}
        assert {day: moved.day_taking(day) for day in answers} == answers
        assert all(moved.keeps_its_rhythm(day) for day in answers)
        assert was not in moved.standing

    def test_what_is_put_in_it_by_hand_stays_in_it(self):
        """The paycheck taking Jan 2's is the same row, on Dec 31."""
        paycheck = _put(_JAN_2, _DEC_31).paycheck_taking(_JAN_2)

        assert (paycheck.period_id, paycheck.start_date) == (3, _DEC_31)

    def test_the_only_payday_saved(self):
        """Jan 2 is Jan 5, and Jan 16, not saved yet, is still the one after it."""
        moved = _put(_JAN_2, _JAN_5, saved=(_JAN_2,), eras=((_JAN_2, 14),))

        assert [moved.taken_by(day) for day in (_JAN_2, _JAN_16)] == [_JAN_5, _JAN_16]

    def test_the_first_saved_keeps_the_paydays_before_the_record(self):
        """Paid since Jun 1: Nov 21 and Nov 7 stand, and an item may start on either."""
        moved = _put(_DEC_5, _DEC_3, started=date(2025, 6, 1))

        assert {date(2025, 11, 7), date(2025, 11, 21)} <= moved.standing
        assert moved.taken_by(_DEC_5) == _DEC_3

    def test_the_first_of_another_rhythm(self):
        """Every week from Jan 30, paid Jan 29: still that rhythm's first paycheck."""
        moved = _put(
            _JAN_30, _JAN_29, saved=(*_SAVED[:5], date(2026, 2, 6)),
            eras=((_DEC_5, 14), (_JAN_30, 7)),
        )

        assert [moved.taken_by(day) for day in (_JAN_30, date(2026, 2, 6), _FEB_13)] == [
            _JAN_29, date(2026, 2, 6), _FEB_13,
        ]

    def test_a_day_between_two_paydays_stays_with_the_paycheck_that_reads_it(self):
        """Dec 25 is first read by Jan 2's, paid Dec 31.  Jan 1 is too, and Jan 16's would."""
        moved = _put(_JAN_2, _DEC_31)

        assert moved.day_taking(date(2025, 12, 25)) == date(2025, 12, 25)
        assert moved.day_taking(date(2026, 1, 1)) == _DEC_31


def _every_paycheck(starts_on, place=1, *, every=1, limit=None, end=None):
    """Terms that repeat by paycheck, first due *starts_on* at *place*."""
    return RecurrenceSpec(
        user_id=1, unit=RecurrenceUnitEnum.PERIOD, interval_n=every,
        starts_on=DueOn(starts_on), starts_at_place=place, max_per_month=limit,
        end_bound=NEVER_ENDS if end is None else EndsOnDate(on=end),
    )


def _start(spec, move, **asked):
    """``(day, place)`` where *spec*, the whole of its line, starts after *move*."""
    new = restated(AuthoredLine(spec), move, **asked).newest
    return new.stated_day, new.starts_at_place


class TestWhereALineStarts:
    """On its paycheck's new day, at the place it had."""

    @pytest.mark.parametrize("has_bills", [True, False])
    @pytest.mark.parametrize("every", [1, 2])
    @pytest.mark.parametrize("now", [_DEC_31, _JAN_5])
    def test_it_goes_with_its_paycheck(self, now, every, has_bills):
        """Left on Jan 2 with pay on Dec 31 it would start a paycheck late, Jan 16."""
        spec = _every_paycheck(_JAN_2, 3, every=every)

        assert _start(spec, _put(_JAN_2, now), has_bills=has_bills) == (now, 3)

    @pytest.mark.parametrize("starts_on", [_DEC_5, _DEC_19, _JAN_16, _FEB_27])
    def test_one_that_starts_in_another_paycheck_is_as_stored(self, starts_on):
        """Before it, after it, and past the saved paydays."""
        line = AuthoredLine(_every_paycheck(starts_on, 2))

        assert restated(line, _put(_JAN_2, _DEC_31)) == line

    def test_older_terms_go_with_their_own_paycheck(self):
        """Two from Jan 2, then other terms from Jan 30, which stay."""
        line = AuthoredLine(
            newest=_every_paycheck(_JAN_30, 3),
            earlier=(EarlierTerms(_every_paycheck(_JAN_2), through_place=2),),
        )

        new = restated(line, _put(_JAN_2, _DEC_31))

        assert new.newest == line.newest
        assert new.earlier == (EarlierTerms(_every_paycheck(_DEC_31), through_place=2),)

    @pytest.mark.parametrize("now, due", [
        # Dec 31 to Jan 15 covers Jan 5, and Jan 7 to Jan 15 does not.
        (_DEC_31, _JAN_5), (date(2026, 1, 7), date(2026, 1, 7)),
    ])
    def test_a_day_its_owner_typed_stands_while_its_paycheck_covers_it(self, now, due):
        """First due Jan 5, which Jan 2's paycheck pays."""
        assert _start(_every_paycheck(_JAN_5, 3), _put(_JAN_2, now)) == (due, 3)

    def test_moved_and_moved_back(self):
        """Dec 31 was a mistake: Jan 2 again, at the place it had."""
        there = restated(AuthoredLine(_every_paycheck(_JAN_2, 3)), _put(_JAN_2, _DEC_31))
        back = PaydayMove(
            before=_put(_JAN_2, _DEC_31).after, after=_calendar(_SAVED),
        )

        assert restated(there, back) == AuthoredLine(_every_paycheck(_JAN_2, 3))


@pytest.mark.parametrize("now, end, ends", [
    # Jan 2's is the last: due Jan 5 now, and still owed.
    (_JAN_5, _JAN_2, _JAN_5),
    # Due Dec 31 now, which Jan 2 admits as it did.
    (_DEC_31, _JAN_2, _JAN_2),
    # Jan 2's was stopped, and Dec 31 is inside Jan 1: it ends the day before.
    (_DEC_31, date(2026, 1, 1), date(2025, 12, 30)),
    (_DEC_31, _JAN_16, _JAN_16),
])
def test_an_end_stops_the_bills_it_did(now, end, ends):
    """Every paycheck from Dec 5, ending on or about Jan 2's."""
    new = restated(AuthoredLine(_every_paycheck(_DEC_5, end=end)), _put(_JAN_2, now))

    assert new.newest.end_bound == EndsOnDate(on=ends)


class TestAMonthlyLimit:
    """January's second payday is its first once Jan 2 is paid in December."""

    @pytest.mark.parametrize("limit, starts", [
        # December's third payday now, so its bill is January's still: Jan 16.
        (1, (_JAN_16, 3)), (2, (_JAN_16, 3)),
        # Three a month lets Dec 31 through.
        (3, (_DEC_31, 3)),
    ])
    def test_the_line_starts_on_the_payday_that_moved(self, limit, starts):
        """From Jan 2, at place 3, moved to Dec 31."""
        assert _start(
            _every_paycheck(_JAN_2, 3, limit=limit), _put(_JAN_2, _DEC_31),
        ) == starts

    def test_the_line_starts_later_in_the_month_it_left(self):
        """At most 2 a month from Jan 16, January's second.

        Jan 16 and 30 are January's two now, so the line would have a bill on Jan 30 it never
        had.  Jan 16's stays by itself, and the line goes on Feb 13 at place 6.
        """
        assert _start(
            _every_paycheck(_JAN_16, 5, limit=2), _put(_JAN_2, _DEC_31),
        ) == (_FEB_13, 6)

    @pytest.mark.parametrize("limit", [1, 2, 3])
    def test_a_line_from_before_it_is_as_stored(self, limit):
        """From Dec 5: which of January's paydays has a bill is asked when it is read."""
        line = AuthoredLine(_every_paycheck(_DEC_5, limit=limit))

        assert restated(line, _put(_JAN_2, _DEC_31)) == line
        assert restated(line, _put(_JAN_2, _JAN_5)) == line
