"""The two days a person gives refuse a ``datetime``, on every write through the object layer.

``datetime`` subclasses ``date``, so no annotation catches it, and PostgreSQL would cut an evening
in the owner's timezone to the next day in UTC (finding N-179).  ``Transaction.closed_on`` has the
same refusal (``test_computed_properties.py``), by the one function.
"""

from datetime import date, datetime, timezone

import pytest

from app.models.financial_event import EventSide, FinancialEvent

#: 11:30 PM Eastern on March 3, which UTC calls March 4.
_LATE_ON_MARCH_3 = datetime(2026, 3, 4, 4, 30, tzinfo=timezone.utc)

_DAYS = pytest.mark.parametrize("model, day", [
    (FinancialEvent, "occurred_on"), (EventSide, "stated_bank_day"),
])


@_DAYS
def test_an_instant_is_refused_as_it_is_made(model, day):
    """The constructor assigns through ``setattr``, so the one validator covers it."""
    with pytest.raises(TypeError, match="must be a date"):
        model(**{day: _LATE_ON_MARCH_3})


@_DAYS
@pytest.mark.parametrize("stated", [date(2026, 3, 3), None])
def test_a_plain_assignment_is_refused_and_changes_nothing(model, day, stated):
    """CONTROL first: a civil day, and none, are taken."""
    row = model(**{day: stated})

    with pytest.raises(TypeError, match="must be a date"):
        setattr(row, day, _LATE_ON_MARCH_3)

    assert getattr(row, day) == stated
