"""An answer for every day: what holds now, and what held up to an earlier day.

step#5218's task#7044, :mod:`app.utils.by_day`.
"""

from datetime import date

import pytest

from app.utils.by_day import ByDay

_FEB_9, _FEB_10 = date(2026, 2, 9), date(2026, 2, 10)
_FEB_28, _MAR_1 = date(2026, 2, 28), date(2026, 3, 1)

#: "old" up to Feb 9, "middle" up to Feb 28, and "new" since.
_CHANGED_TWICE = ByDay("new", ((_FEB_9, "old"), (_FEB_28, "middle")))


@pytest.mark.parametrize("day, answer", [
    (date.min, "old"), (_FEB_9, "old"), (_FEB_10, "middle"), (_FEB_28, "middle"),
    (_MAR_1, "new"), (date.max, "new"),
])
def test_each_day_has_the_answer_that_held_it(day, answer):
    """An answer holds its last day itself, and the next one the day after."""
    assert _CHANGED_TWICE.on(day) == answer


@pytest.mark.parametrize("day, first", [
    (date.min, date.min), (_FEB_9, date.min), (_FEB_10, _FEB_10), (_FEB_28, _FEB_10),
    (_MAR_1, _MAR_1), (date.max, _MAR_1),
])
def test_the_first_day_an_answer_holds(day, first):
    """The day after the one before it ended; the first has held since ever."""
    assert _CHANGED_TWICE.since(day) == first


def test_every_answer_the_newest_last():
    """What a reader that needs all of them loads."""
    assert _CHANGED_TWICE.answers == ("old", "middle", "new")
    assert ByDay("only").answers == ("only",)


def test_an_earlier_answer_equal_to_the_next_is_one_with_it():
    """The day between two that agree divides nothing."""
    assert ByDay.of("new", [(_FEB_9, "old"), (_FEB_28, "old")]) == ByDay(
        "new", ((_FEB_28, "old"),),
    )
    assert ByDay.of("new", [(_FEB_9, "new"), (_FEB_28, "new")]) == ByDay("new")


def test_what_is_made_of_each_holds_the_same_days():
    """Two made alike are joined, though what they were made of differ."""
    assert _CHANGED_TWICE.map(str.upper) == ByDay(
        "NEW", ((_FEB_9, "OLD"), (_FEB_28, "MIDDLE")),
    )
    assert _CHANGED_TWICE.map(lambda answer: answer == "new") == ByDay(
        True, ((_FEB_28, False),),
    )


@pytest.mark.parametrize("first, last, held", [
    (date(2026, 1, 1), date(2026, 1, 31), ("old",)),
    (_FEB_9, _FEB_10, ("old", "middle")),
    (_FEB_10, _FEB_28, ("middle",)),
    (_FEB_28, None, ("middle", "new")),
    (_MAR_1, None, ("new",)),
    (date(2026, 1, 1), None, ("old", "middle", "new")),
])
def test_what_held_during_some_days(first, last, held):
    """Each answer with a day of its own among them, both ends counted."""
    assert _CHANGED_TWICE.during(first, last) == held


@pytest.mark.parametrize("first, begins", [
    (date(2026, 1, 1), _FEB_10), (_FEB_10, _FEB_10), (date(2026, 2, 20), date(2026, 2, 20)),
])
def test_the_first_day_of_an_answer(first, begins):
    """The day asked from where the answer holds it, else the day the answer began."""
    assert _CHANGED_TWICE.first_day(first, lambda one: one != "old") == begins


def test_the_first_day_of_an_answer_that_never_changed():
    """The day asked from."""
    assert ByDay("only").first_day(_FEB_9, lambda one: one == "only") == _FEB_9


@pytest.mark.parametrize("starts, ended", [
    # Neither moves.
    ({_FEB_10: _FEB_10, _MAR_1: _MAR_1}, ((_FEB_9, "old"), (_FEB_28, "middle"))),
    # Each to a day of its own, one later and one earlier.
    ({_FEB_10: date(2026, 2, 12), _MAR_1: date(2026, 2, 27)},
     ((date(2026, 2, 11), "old"), (date(2026, 2, 26), "middle"))),
    # "middle" would start on the day "new" does, or after it, so "old" holds up to that day.
    ({_FEB_10: _MAR_1, _MAR_1: _MAR_1}, ((_FEB_28, "old"),)),
    ({_FEB_10: _MAR_1, _MAR_1: _FEB_10}, ((_FEB_9, "old"),)),
])
def test_each_answer_starts_on_the_day_it_is_given(starts, ended):
    """The first held since ever, so it is asked of the two after it alone."""
    assert _CHANGED_TWICE.starting(starts.__getitem__) == ByDay("new", ended)


def test_two_that_agree_once_the_one_between_them_goes():
    """On, then off for some days, then on: with no day left to be off, it never changed."""
    assert ByDay("on", ((_FEB_9, "on"), (_FEB_28, "off"))).starting(
        lambda day: _MAR_1,
    ) == ByDay("on")
