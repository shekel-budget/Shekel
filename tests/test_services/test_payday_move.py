"""
Shekel Budget App -- the day a setting that starts with a paycheck has once the paydays move

``payday_move.PaydayMove.day_taking`` over calendars built from plain paydays (step#6852, its
task#7005).  A change of an item's answer for money left over is stored as its paycheck's
first day, so the paycheck being paid on another day has to take the change with it.  What a
rebuild then stores, and what each paycheck does, is
``tests/test_routes/test_a_pay_rebuild_keeps_when_an_answer_changes.py``.

Paydays are every second Friday, Jan 2 to Jul 3, 2026: Jun 19 is Juneteenth and Jul 3 the day
Independence Day is observed.  Every date is worked by hand.
"""

from datetime import date, timedelta

import pytest

from app.enums import BusinessDayShiftEnum
from app.services.pay_calendar import PayCalendar
from app.services.pay_rhythm import Era, FixedDays, Rhythm
from tests._test_helpers import paydays_changed

_NONE = BusinessDayShiftEnum.NONE
_PRIOR = BusinessDayShiftEnum.PRIOR

_JAN_2 = date(2026, 1, 2)
_JUN_5 = date(2026, 6, 5)
_JUN_10 = date(2026, 6, 10)
_JUN_18 = date(2026, 6, 18)
_JUN_19 = date(2026, 6, 19)
_JUN_22 = date(2026, 6, 22)
_JUN_24 = date(2026, 6, 24)
_JUN_25 = date(2026, 6, 25)
_JUN_26 = date(2026, 6, 26)
_JUL_2 = date(2026, 7, 2)
_JUL_3 = date(2026, 7, 3)
_JUL_6 = date(2026, 7, 6)
_JUL_9 = date(2026, 7, 9)
_JUL_17 = date(2026, 7, 17)

#: The paydays through Jun 5, which every case below but one keeps.
_THROUGH_JUN_5 = tuple(_JAN_2 + timedelta(days=14 * step) for step in range(12))


def _calendar(paydays, *eras):
    """An owner's calendar: *paydays* saved, on *eras*' ``(from, days apart, shift)``."""
    return PayCalendar.from_paydays(
        paydays=list(enumerate(paydays, start=1)),
        eras=tuple(
            Era(effective_from=day, rhythm=Rhythm(cadence=FixedDays(days), shift=shift))
            for day, days, shift in eras
        ),
        user_id=1, history_opens_on=None,
    )


_EVERY_TWO_WEEKS = _calendar((*_THROUGH_JUN_5, _JUN_19, _JUL_3), (_JAN_2, 14, _NONE))


def _rebuilt(*paydays, days=14, shift=_NONE, before=_EVERY_TWO_WEEKS):
    """The change that keeps every payday through Jun 5 and records *paydays* after it."""
    return paydays_changed(
        before=before,
        after=_calendar(
            (*_THROUGH_JUN_5, *paydays),
            (_JAN_2, 14, _NONE), (paydays[0], days, shift),
        ),
        kept=frozenset(_THROUGH_JUN_5),
    )


class TestADayThatIsAPayday:
    """It goes to the day its paycheck is paid now."""

    @pytest.mark.parametrize("moved, now", [
        (_rebuilt(_JUN_22, _JUL_6), _JUN_22),
        (_rebuilt(date(2026, 6, 17), date(2026, 7, 1)), date(2026, 6, 17)),
    ])
    def test_later_or_earlier(self, moved, now):
        """Jun 19 paid Jun 22, or Jun 17."""
        assert moved.day_taking(_JUN_19) == now

    @pytest.mark.parametrize("day, now", [
        (_JUN_5, _JUN_5), (_JUN_19, _JUN_18), (_JUL_3, _JUL_2),
        # Past the saved ones, on a day no holiday moves.
        (_JUL_17, _JUL_17),
    ])
    def test_paid_the_business_day_before_a_holiday(self, day, now):
        """The card's own rebuild: from Jan 30, on the same Fridays but the two holidays."""
        kept = _THROUGH_JUN_5[:2]
        moved = paydays_changed(
            before=_EVERY_TWO_WEEKS,
            after=_calendar(
                (*_THROUGH_JUN_5, _JUN_18, _JUL_2),
                (_JAN_2, 14, _NONE), (_THROUGH_JUN_5[2], 14, _PRIOR),
            ),
            kept=frozenset(kept),
        )
        assert moved.day_taking(day) == now

    def test_another_rhythm_leaves_it(self):
        """Every three weeks from Jun 5: Jun 26 is no longer Jun 19's paycheck."""
        assert _rebuilt(_JUN_26, _JUL_17, days=21).day_taking(_JUN_19) == _JUN_19

    def test_another_rhythm_leaves_the_day_its_first_paycheck_came(self):
        """Weekly from Jun 19, whose paycheck came on Jun 18; now every two weeks again.

        Jun 18 is before the weekly rhythm's first payday, and is on it all the same.
        """
        moved = paydays_changed(
            before=_calendar(
                (*_THROUGH_JUN_5, _JUN_18, _JUN_26, _JUL_3),
                (_JAN_2, 14, _NONE), (_JUN_19, 7, _NONE),
            ),
            after=_EVERY_TWO_WEEKS,
            kept=frozenset(_THROUGH_JUN_5),
        )
        assert moved.day_taking(_JUN_18) == _JUN_18


class TestADayThatIsNoPayday:
    """Left there by a changed rhythm: the paycheck that reads it first says where it goes."""

    def test_it_stands_while_that_paycheck_still_reads_it_first(self):
        """Jun 10, read by Jun 19 and now by Jun 22, the same paycheck."""
        assert _rebuilt(_JUN_22, _JUL_6).day_taking(_JUN_10) == _JUN_10

    def test_it_goes_with_it_where_an_earlier_one_would_read_it(self):
        """Jun 24, read by Jul 3; left there, Jun 19's paycheck, paid Jun 25, would."""
        assert _rebuilt(_JUN_25, _JUL_9).day_taking(_JUN_24) == _JUL_9

    def test_an_added_paycheck_leaves_it_and_the_mistake_put_right_finds_it(self):
        """Every three weeks by mistake, a paycheck added, then every two weeks again.

        Jun 19 stands through all three, so Jun 19's paycheck is the first to read it.
        """
        wrong = _rebuilt(_JUN_26, _JUL_17, days=21)
        recorded = tuple(day for _id, day in wrong.after.paydays)
        longer = _calendar(
            (*recorded, date(2026, 8, 7)), (_JAN_2, 14, _NONE), (_JUN_26, 21, _NONE),
        )
        added = paydays_changed(before=wrong.after, after=longer, kept=frozenset(recorded))
        righted = _rebuilt(_JUN_19, _JUL_3, before=longer)

        day = _JUN_19
        for move in (wrong, added, righted):
            day = move.day_taking(day)
            assert day == _JUN_19


class TestADayNoPaycheckIsKnownFor:
    """There is none to follow, so it stands."""

    def test_before_the_first_paycheck(self):
        """Jun 5, on a paycheck the owner removed: theirs again now that they add it back.

        The first one known was Jun 19's, so read by it, Jun 5 would become Jun 19.
        """
        moved = paydays_changed(
            before=_calendar((_JUN_19, _JUL_3), (_JUN_19, 14, _NONE)),
            after=_calendar((_JUN_5, _JUN_19, _JUL_3), (_JUN_5, 14, _NONE)),
            kept=frozenset((_JUN_19, _JUL_3)),
        )
        assert moved.day_taking(_JUN_5) == _JUN_5

    def test_with_no_schedule_to_read(self):
        """A reset of one the application cannot derive."""
        moved = paydays_changed(
            before=None, after=_calendar((_JUN_22, _JUL_6), (_JUN_22, 14, _NONE)),
            kept=frozenset(),
        )
        assert moved.day_taking(_JUN_19) == _JUN_19
