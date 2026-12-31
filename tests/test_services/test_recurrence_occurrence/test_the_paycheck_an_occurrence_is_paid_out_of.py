"""An occurrence is in the paycheck holding the day its money moves, saved or not (step#1253).

A closed bank takes a bill on another day than the one it is due, and that day can be in another
paycheck.  What is pinned: which one it is in, which items keep the paycheck of the day they are
due, and that each occurrence is in one paycheck and one only, however many are saved.

**Paid each Monday from Dec 29, 2025**, so two bank holidays are paydays: Jan 19, Dr. King's, and
Feb 16, Presidents'.  Three closed days run together there, the Saturday and Sunday that end one
paycheck and the Monday that starts the next.  Every expected day is read off a calendar by hand.
"""

import dataclasses
from datetime import date, timedelta
from itertools import islice

import pytest

from app.enums import PeriodPlacementEnum, RecurrenceUnitEnum
from app.services.pay_calendar import PayCalendar
from app.services.recurrence import (
    Occurrence,
    occurrence_placements,
    paydays_taken,
    placed,
    placed_if_saved,
    projected_occurrence_placements,
)
from app.utils.by_day import ByDay
from app.utils.leftover import EnvelopePaychecks, EnvelopeTurn
from app.utils.money_day import ClosedDays

from tests._empty import EMPTY_TUPLE
from tests._test_helpers import eras_of
from tests.test_services._resolved_recurrence import resolved_value

_FIRST_PAYDAY = date(2025, 12, 29)
_WEEK = timedelta(days=7)

_JAN_12 = date(2026, 1, 12)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)

#: ``(the day it is due, whether it goes the day before, the payday of its paycheck)``.
_PAID_OUT_OF = [
    # Before, all three go on Friday, Jan 16.
    (_JAN_17, True, _JAN_12), (_JAN_18, True, _JAN_12), (_JAN_19, True, _JAN_12),
    # After, all three go on Tuesday, Jan 20.
    (_JAN_17, False, _JAN_19), (_JAN_18, False, _JAN_19), (_JAN_19, False, _JAN_19),
]


def _paid_mondays(count, first=_FIRST_PAYDAY):
    """The calendar of an owner with *count* paychecks saved, a week apart from *first*.

    Mondays, unless a case names another day to start on.
    """
    pairs = [(number + 1, first + number * _WEEK) for number in range(count)]
    return PayCalendar.from_paydays(
        paydays=pairs, eras=eras_of(pairs, 7), user_id=1, history_opens_on=None,
    )


def _monthly(due, before, **says):
    """An item due each month from *due*, *says* whatever else its definition says of it."""
    repeat = {name: says.pop(name) for name in ("unit", "placement") if name in says}
    return dataclasses.replace(
        resolved_value(**{"unit": RecurrenceUnitEnum.MONTH, "starts_on": due, **repeat}),
        **{"closed_days": ClosedDays(before=before), **says},
    )


def _payday(placement):
    """The first day of the paycheck *placement* is in, or ``None`` for none."""
    return None if placement.period is None else placement.period.start_date


def _paydays(item, due):
    """The payday of *item*'s first, due *due*: each of the four ways it is asked.

    Its paychecks saved through Feb 22, and then one saved alone.
    """
    saved, one_saved, first = _paid_mondays(8), _paid_mondays(1), Occurrence(1, due)
    return [_payday(one) for one in (
        occurrence_placements(item, saved)[0],
        placed_if_saved(item, saved, first),
        projected_occurrence_placements(item, one_saved, through=date(2026, 2, 8))[0],
        placed(item, one_saved, first),
    )]


class TestWhichPaycheckItIsIn:
    """The one with its money in it, asked of a walk or of one occurrence, saved or not."""

    @pytest.mark.parametrize("due, before, payday", _PAID_OUT_OF)
    def test_the_one_holding_the_day_its_money_moves(self, due, before, payday):
        """It is still due the day it is due, whichever pays it."""
        item = _monthly(due, before)
        assert _paydays(item, due) == [payday] * 4
        assert occurrence_placements(item, _paid_mondays(8))[0].occurrence == due

    @pytest.mark.parametrize("due, before, payday", [
        (_JAN_18, False, _JAN_12), (_JAN_19, True, _JAN_19),
    ])
    @pytest.mark.parametrize("says", [
        {"closed_days": ClosedDays(on_a_card=ByDay(True))},
        {"closed_days": ClosedDays(before=True, on_a_card=ByDay(True))},
        {"envelopes": EnvelopePaychecks(first=True)},
    ])
    def test_one_no_bank_moves_is_in_the_paycheck_of_its_due_day(self, due, before, payday, says):
        """On a card, or money set aside: neither is taken on one day."""
        assert _paydays(_monthly(due, before, **says), due) == [payday] * 4

    @pytest.mark.parametrize("due, before", [(_JAN_18, False), (_JAN_19, True)])
    def test_one_a_later_paycheck_pays_is_in_that_one(self, due, before):
        """Funded from the first paycheck on or after its date: Jan 19's, holiday or not."""
        item = _monthly(
            due, before, placement=PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER,
        )
        assert _paydays(item, due) == [_JAN_19] * 4

    @pytest.mark.parametrize("before", [True, False])
    def test_one_that_repeats_by_paycheck_is_in_its_own(self, before):
        """Every paycheck from Jan 19, a holiday: due that day, in that day's."""
        item = _monthly(_JAN_19, before, unit=RecurrenceUnitEnum.PERIOD)
        assert _paydays(item, _JAN_19) == [_JAN_19] * 4

    @pytest.mark.parametrize("due, before, payday", [
        (_JAN_18, False, _JAN_19), (_JAN_19, True, _JAN_19),
    ])
    def test_an_envelope_from_a_paycheck_on_is_asked_of_the_one_it_is_due_in(
        self, due, before, payday,
    ):
        """An envelope from Jan 19's: Sunday's is a bill still, and Monday's is set aside."""
        item = _monthly(due, before, envelopes=EnvelopePaychecks(
            turns=(EnvelopeTurn(_JAN_19, True),),
        ))
        assert _paydays(item, due) == [payday] * 4

    def test_one_that_goes_to_a_card_from_a_day_is_asked_of_the_day_it_is_due(self):
        """On checking through Jan 31 and on a card after it.

        January's, due Sunday, Jan 18, is checking's still and leaves on Tuesday.  February's,
        due Wednesday, Feb 18, and none after it is moved by a bank.
        """
        item = _monthly(_JAN_18, False, closed_days=ClosedDays(
            on_a_card=ByDay(True, ((date(2026, 1, 31), False),)),
        ))
        placements = projected_occurrence_placements(
            item, _paid_mondays(8), through=date(2026, 4, 30),
        )
        assert [(one.occurrence, _payday(one)) for one in placements] == [
            (_JAN_18, _JAN_19), (date(2026, 2, 18), date(2026, 2, 16)),
            (date(2026, 3, 18), date(2026, 3, 16)),
            # A Saturday, the day before that paycheck ends.
            (date(2026, 4, 18), date(2026, 4, 13)),
        ]


    @pytest.mark.parametrize("before", [True, False])
    @pytest.mark.parametrize("due, payday", [(_JAN_18, _JAN_12), (_JAN_19, _JAN_19)])
    def test_a_payroll_line_is_taken_from_the_paycheck_of_its_own_day(self, before, due, payday):
        """A deduction comes out of a paycheck and no bank takes it, whatever a bill would do."""
        taken = paydays_taken(_monthly(due, before), _paid_mondays(8))
        # February's is due on the 18th or the 19th, in the paycheck of Monday, Feb 16.
        assert list(islice(taken, 2)) == [payday, date(2026, 2, 16)]


class TestAtTheFirstPaycheckOnRecord:
    """Paid from Jan 19, the holiday: no paycheck before it is known, so none is made up."""

    def test_one_paid_before_it_is_in_none(self):
        """Due that day and gone on Friday, Jan 16, it was some earlier paycheck's."""
        calendar = _paid_mondays(4, first=_JAN_19)
        item, first = _monthly(_JAN_19, True), Occurrence(1, _JAN_19)
        assert _payday(occurrence_placements(item, calendar)[0]) is None
        assert _payday(placed_if_saved(item, calendar, first)) is None
        assert _payday(placed(item, calendar, first)) is None

    @pytest.mark.parametrize("due", [_JAN_17, _JAN_18])
    def test_one_due_before_it_and_paid_out_of_it_is_in_it(self, due):
        """The weekend before the first payday, and taken on Tuesday, Jan 20."""
        calendar, item = _paid_mondays(4, first=_JAN_19), _monthly(due, False)
        assert _payday(occurrence_placements(item, calendar)[0]) == _JAN_19
        assert _payday(placed(item, calendar, Occurrence(1, due))) == _JAN_19


#: The closed weekdays of January to April 2026, after New Year's.
_HOLIDAYS = {date(2026, 1, 19), date(2026, 2, 16)}


def _taken_on(due, before):
    """The day a bank takes what is due on *due*, found a day at a time."""
    while due.weekday() >= 5 or due in _HOLIDAYS:
        due += timedelta(days=-1 if before else 1)
    return due


def _each_month(day, before):
    """``{the day it is due: its payday}`` of one due on the *day*th, January to April."""
    due_days = [date(2026, month, day) for month in range(1, 5)]
    return {
        due: _FIRST_PAYDAY + (_taken_on(due, before) - _FIRST_PAYDAY) // _WEEK * _WEEK
        for due in due_days
    }


@pytest.mark.parametrize("before", [True, False])
class TestEachIsInOnePaycheck:
    """Due on each day from the 12th to the 26th, January to April: every edge of 17 weeks."""

    def test_none_is_counted_twice_or_lost_however_many_are_saved(self, before):
        """Saved or still to come, each is in one, and the same one."""
        through = date(2026, 4, 30)
        for day in range(12, 27):
            item, expected = _monthly(date(2026, 1, day), before), _each_month(day, before)
            for count in range(1, 18):
                calendar = _paid_mondays(count)
                saved = {
                    one.occurrence: _payday(one) for one in occurrence_placements(item, calendar)
                    if one.period is not None
                }
                to_come = {
                    one.occurrence: _payday(one)
                    for one in projected_occurrence_placements(
                        item, calendar, through=through,
                    )
                    if one.period.is_projected
                }
                assert saved.keys().isdisjoint(to_come), (day, count)
                assert saved | to_come == expected, (day, count)

    def test_a_list_through_a_day_holds_each_due_by_then_or_paid_by_then(self, before):
        """So the list through a paycheck's last day has all it pays, and a longer one has more."""
        calendar = _paid_mondays(1)
        for day in range(12, 27):
            item, expected = _monthly(date(2026, 1, day), before), _each_month(day, before)
            for ahead in range(120):
                through = date(2026, 1, 1) + timedelta(days=ahead)
                assert [
                    one.occurrence for one in projected_occurrence_placements(
                        item, calendar, through=through,
                    )
                ] == [
                    due for due, payday in expected.items()
                    if due <= through or payday + timedelta(days=6) <= through
                ], (day, through)


def test_the_days_after_the_last_saved_paycheck_are_asked_and_no_further():
    """Three weeks saved, the last ending Sunday, Jan 18, and an item due Monday, Jan 19.

    Gone on Friday, Jan 16, it is the last saved paycheck's, so the saved list has it.  Gone on
    Tuesday, it is none's yet and the list stops short of it.  Due Tuesday, the 20th, it is past
    the closed days, whichever way it goes.
    """
    calendar = _paid_mondays(3)
    assert [
        (one.occurrence, _payday(one))
        for one in occurrence_placements(_monthly(_JAN_19, True), calendar)
    ] == [(_JAN_19, _JAN_12)]
    assert occurrence_placements(_monthly(_JAN_19, False), calendar) == EMPTY_TUPLE
    assert occurrence_placements(_monthly(date(2026, 1, 20), True), calendar) == EMPTY_TUPLE


@pytest.mark.parametrize("due", [_JAN_17, _JAN_18, _JAN_19])
def test_every_closed_day_after_the_last_saved_paycheck_is_asked(due):
    """Paid each Saturday, the third and last paycheck saved ends on Friday, Jan 16.

    The banks are closed the next three days, and what is due on any of them and goes before is
    taken that Friday.
    """
    calendar, item = _paid_mondays(3, first=date(2025, 12, 27)), _monthly(due, True)
    assert [
        (one.occurrence, _payday(one)) for one in occurrence_placements(item, calendar)
    ] == [(due, date(2026, 1, 10))]
