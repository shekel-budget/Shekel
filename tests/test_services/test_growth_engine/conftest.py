"""The fixtures every part of this package shares: the module-level fixtures of
``tests/test_services/test_growth_engine.py``, moved verbatim by ``tools/split``.  A fixture
here reaches exactly the tests that module held, at the scope it declared.
"""

from datetime import date

import pytest

from tests._test_helpers import biweekly_window


# ── Fixtures ─────────────────────────────────────────────────────
#
# Every axis this package hands the engine that holds a period is a real
# ``PeriodWindow`` DERIVED from paydays (plan step C2-e).  These fixtures were
# hand-built ``FakePeriod`` objects until then -- an id, a start and an end,
# supplied independently -- which is precisely the shape ledger row **P17**
# records: anything carrying those three attributes satisfied the engine, so a
# test could hand it a state the pay calendar cannot produce (a gap between two
# periods, an ordinal out of date order, an end below its own start) and pin
# behaviour that no owner can ever reach.


@pytest.fixture
def biweekly_periods():
    """10 biweekly periods starting Jan 2, 2026."""
    return biweekly_window(date(2026, 1, 2), 10)


@pytest.fixture
def cross_year_periods():
    """Periods that cross a year boundary (Dec 2026 to Jan 2027)."""
    return biweekly_window(date(2026, 12, 5), 4)
