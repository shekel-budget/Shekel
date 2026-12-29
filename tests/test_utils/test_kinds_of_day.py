"""The day money moved and the day a typed balance was true cannot be compared by accident.

finding#1338: while both were plain dates, any module could put one against the other and answer
which balance holds which money a second way.
"""

import operator
from dataclasses import FrozenInstanceError
from datetime import date

import pytest

from app.utils.kinds_of_day import MovedOn, ObservedOn
from tests._test_helpers import an_entered_day

_DAY, _NEXT = date(2026, 1, 5), date(2026, 1, 6)
_ENTERED = an_entered_day(_DAY).basis
_MOVED, _OBSERVED = MovedOn(_DAY, _ENTERED), ObservedOn(_DAY)


@pytest.mark.parametrize("compared", [
    operator.lt, operator.le, operator.gt, operator.ge, operator.eq, operator.ne,
])
@pytest.mark.parametrize(("one", "other"), [
    pytest.param(_MOVED, _OBSERVED, id="the two kinds"),
    pytest.param(_MOVED, _DAY, id="the day money moved and a plain date"),
    pytest.param(_OBSERVED, _DAY, id="a balance's day and a plain date"),
])
def test_two_kinds_never_compare(compared, one, other):
    """All six comparisons raise, whichever is on the left, though both are Jan 5."""
    for left, right in ((one, other), (other, one)):
        with pytest.raises(TypeError, match="each compares with its own kind alone"):
            compared(left, right)


@pytest.mark.parametrize("day", [_MOVED, _OBSERVED], ids=["money moved", "balance"])
def test_neither_is_a_key(day):
    """A mapping keyed by the other kind would answer "not there", so neither goes in one."""
    with pytest.raises(TypeError, match="unhashable"):
        _ = {day: "a figure"}


@pytest.mark.parametrize("name", ["civil", "basis", "note"])
@pytest.mark.parametrize("day", [_MOVED, _OBSERVED], ids=["money moved", "balance"])
def test_neither_takes_a_write(day, name):
    """A day of either kind is a value: no name is set on one, its own field or any other."""
    with pytest.raises(FrozenInstanceError):
        setattr(day, name, _NEXT)


@pytest.mark.parametrize("day", [_MOVED, _OBSERVED], ids=["money moved", "balance"])
def test_no_day_is_not_that_day(day):
    """``None`` is no day at all, so it is never equal to one, and it has no order."""
    assert (
        operator.eq(day, None), operator.eq(None, day), operator.ne(day, None),
    ) == (False, False, True)
    with pytest.raises(TypeError):
        _ = day < None


@pytest.mark.parametrize(("earlier", "same", "later"), [
    pytest.param(_MOVED, MovedOn(_DAY, _ENTERED), MovedOn(_NEXT, _ENTERED), id="money moved"),
    pytest.param(_OBSERVED, ObservedOn(_DAY), ObservedOn(_NEXT), id="balance"),
])
def test_one_kind_sorts_by_its_day(earlier, same, later):
    """Jan 5 is Jan 5 and comes before Jan 6."""
    assert earlier == same
    assert earlier != later
    assert earlier < later
    assert later > earlier
    assert earlier <= same <= later
    assert later >= earlier
    assert sorted([later, earlier]) == [earlier, later]
    assert later.civil == _NEXT
