"""What a one-time expense says of its paycheck's Unplanned money (step#6129).

:mod:`app.services.one_time_answer` alone: what a row says when it is added, once its tick is
pressed, and after each move, on a day the case names.  The doors that write it are graded in
``tests/test_routes/test_a_one_time_expense_says_of_unplanned.py``.

Every case reads the ``seed_periods`` paydays, two weeks apart from Friday 2026-01-02, on
Friday 2026-02-20: paychecks 0 to 2 have ended, 3 (Feb 13 to Feb 26) is running and 4 on have
not begun.
"""

from dataclasses import dataclass
from datetime import date

import pytest

from app.enums import OneTimeAnswerEnum
from app.services.one_time_answer import (
    COMES_OUT,
    NOT_ASKED,
    OneTimeTerms,
    terms_after_a_move,
    terms_when_added,
    terms_when_counted,
)
from app.services.pay_calendar import calendar_for

_TODAY = date(2026, 2, 20)

_ON_TOP = OneTimeTerms(OneTimeAnswerEnum.ON_TOP)
_LEFT_OUT = OneTimeTerms(OneTimeAnswerEnum.LEFT_OUT)


@dataclass(frozen=True)
class _Move:
    """One move, in words: what the row says, the paychecks by index, and what it says then."""

    says: str
    left: int
    entered: int
    then: str


class TestWhenItIsAdded:
    """A paycheck that has begun is one whose first day is today or before it."""

    @pytest.mark.parametrize(("payday", "says"), [
        pytest.param(date(2026, 1, 2), COMES_OUT, id="an ended paycheck"),
        pytest.param(date(2026, 2, 13), COMES_OUT, id="the running one"),
        pytest.param(date(2026, 2, 20), COMES_OUT, id="one that begins today"),
        pytest.param(date(2026, 2, 21), _ON_TOP, id="one that begins tomorrow"),
        pytest.param(date(2026, 5, 8), _ON_TOP, id="one far ahead"),
    ])
    def test_an_expense(self, payday, says):
        """It comes out of a begun paycheck's money and is on top of a later one's."""
        assert terms_when_added(is_income=False, payday=payday, today=_TODAY) == says

    @pytest.mark.parametrize("payday", [date(2026, 2, 13), date(2026, 5, 8)])
    def test_income_is_not_asked(self, payday):
        """Money in comes out of nothing."""
        assert terms_when_added(is_income=True, payday=payday, today=_TODAY) == NOT_ASKED


@pytest.mark.parametrize(("says", "counted", "added_on", "then"), [
    pytest.param("out", False, date(2026, 2, 20), "left out", id="unticked"),
    pytest.param("on top", False, date(2026, 2, 1), "left out", id="unticked, on top"),
    pytest.param("out of 2", False, date(2026, 1, 20), "left out of 2",
                 id="unticked, an ended paycheck's"),
    pytest.param("left out", True, date(2026, 2, 13), "out",
                 id="ticked, added once the paycheck had begun"),
    pytest.param("left out", True, date(2026, 2, 12), "on top",
                 id="ticked, added before it began"),
    pytest.param("left out of 2", True, date(2026, 2, 13), "out of 2",
                 id="ticked, an ended paycheck's"),
    pytest.param("on top", True, date(2026, 2, 20), "on top",
                 id="ticked already, by an answer he picked himself"),
    pytest.param("left out", False, date(2026, 2, 20), "left out",
                 id="unticked already"),
])
def test_what_a_tick_makes_it_say(seed_periods, says, counted, added_on, then):
    """Left out it says so; counted again it says what it said when it was added.

    Each is an expense of the paycheck that began Feb 13.
    """
    assert terms_when_counted(
        _terms(says, seed_periods), counted,
        payday=date(2026, 2, 13), added_on=added_on,
    ) == _terms(then, seed_periods)


class TestAfterAMove:
    """One row for each kind of move, by the paychecks it leaves and enters."""

    @pytest.mark.parametrize("move", [
        pytest.param(_Move("out", 2, 3, "out of 2"), id="ended to running"),
        pytest.param(_Move("out", 0, 2, "out of 0"), id="ended to a later ended one"),
        pytest.param(_Move("out", 2, 6, "out of 2"), id="ended to one not begun"),
        pytest.param(_Move("out", 2, 1, "out"), id="ended to an earlier one"),
        pytest.param(_Move("out", 3, 1, "out"), id="running back to an ended one"),
        pytest.param(_Move("out", 3, 5, "on top"), id="running put off"),
        pytest.param(_Move("on top", 5, 3, "out"), id="not begun brought forward to running"),
        pytest.param(_Move("on top", 5, 1, "out"), id="not begun brought forward to an ended one"),
        pytest.param(_Move("on top", 5, 7, "on top"), id="between two not begun"),
        pytest.param(_Move("on top", 2, 3, "on top"), id="ended to running, on top"),
        pytest.param(_Move("out", 5, 7, "out"), id="between two not begun, coming out"),
        pytest.param(_Move("left out", 2, 3, "left out"), id="ended to running, left out"),
        pytest.param(_Move("left out", 3, 5, "left out"), id="running put off, left out"),
        pytest.param(_Move("left out", 5, 3, "left out"), id="brought forward, left out"),
        pytest.param(_Move("nothing", 2, 3, "nothing"), id="a row that is not asked"),
        pytest.param(_Move("nothing", 3, 5, "nothing"), id="a row that is not asked, put off"),
    ])
    def test_the_first_move(self, seed_periods, move):
        """What a row that moved on from no ended paycheck says next."""
        assert _after(move, seed_periods) == _terms(move.then, seed_periods)

    @pytest.mark.parametrize("move", [
        pytest.param(_Move("out of 1", 3, 5, "out of 1"), id="put off"),
        pytest.param(_Move("out of 1", 5, 3, "out of 1"), id="brought forward again"),
        pytest.param(_Move("out of 1", 2, 3, "out of 1"), id="carried a second time"),
        pytest.param(_Move("out of 1", 3, 2, "out of 1"), id="back, but not all the way"),
        pytest.param(_Move("out of 1", 3, 1, "out"), id="back to the one it comes out of"),
        pytest.param(_Move("out of 1", 3, 0, "out"), id="back before it"),
        pytest.param(_Move("on top of 1", 3, 5, "on top of 1"), id="on top by his word since"),
        pytest.param(_Move("left out of 1", 3, 1, "left out"), id="left out since, and back"),
    ])
    def test_a_later_move(self, seed_periods, move):
        """What it goes on coming out of, once it has moved on from an ended paycheck.

        Paycheck 1's money, set to carry over, passed on what was left with the expense
        already off it.  Every move but one back to it or before keeps that so.
        """
        assert _after(move, seed_periods) == _terms(move.then, seed_periods)

    def test_a_paycheck_on_its_last_day_has_not_ended(self, seed_periods):
        """On Feb 26 paycheck 3 still runs, so an expense put off to paycheck 4 is on top.

        The next day it has ended, and the expense goes on coming out of it.
        """
        put_off = _Move("out", 3, 4, "on top")

        assert _after(put_off, seed_periods, date(2026, 2, 26)) == _ON_TOP
        assert _after(put_off, seed_periods, date(2026, 2, 27)) == OneTimeTerms(
            OneTimeAnswerEnum.COMES_OUT, seed_periods[3].id,
        )

    @pytest.mark.parametrize("move, the_day_before", [
        pytest.param(_Move("on top", 5, 4, "out"), "on top", id="brought forward into it"),
        pytest.param(_Move("out", 4, 5, "on top"), "out", id="put off out of it"),
    ])
    def test_a_paycheck_has_begun_on_its_payday(self, seed_periods, move, the_day_before):
        """Paycheck 4's payday is Feb 27.  On Feb 26 neither paycheck has begun."""
        assert _after(move, seed_periods, date(2026, 2, 27)) == _terms(move.then, seed_periods)
        assert _after(move, seed_periods, date(2026, 2, 26)) == _terms(
            the_day_before, seed_periods,
        )


def _after(move, periods, today=_TODAY):
    """What a row says once *move* is made between two of *periods*."""
    return terms_after_a_move(
        _terms(move.says, periods), calendar_for(periods[0].user_id),
        left_id=periods[move.left].id, entered_id=periods[move.entered].id, today=today,
    )


def _terms(says, periods):
    """The terms a case spells in words: an answer, and "of N" for the ended paycheck N."""
    answer, _, ended = says.partition(" of ")
    return OneTimeTerms(
        {
            "out": OneTimeAnswerEnum.COMES_OUT,
            "on top": OneTimeAnswerEnum.ON_TOP,
            "left out": OneTimeAnswerEnum.LEFT_OUT,
            "nothing": None,
        }[answer],
        periods[int(ended)].id if ended else None,
    )
