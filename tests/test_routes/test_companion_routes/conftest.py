"""The fixture this package's files share: today's paycheck, among ten."""

import pytest

from tests._test_helpers import current_pay_period


@pytest.fixture(name="now")
def _now(seed_user, seed_periods_today):
    """The paycheck that is open today, of the ten ``seed_periods_today`` saves."""
    today = current_pay_period(seed_user["user"].id)
    assert today in seed_periods_today
    return today
