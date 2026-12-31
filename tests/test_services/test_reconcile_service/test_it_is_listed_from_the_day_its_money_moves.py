"""An unpaid item is listed to tick from the day its bank can take it, not its due day (step#1253).

A statement typed for Saturday cannot show a bill the bank takes on Monday, and one typed for
Friday can show a bill due Saturday that went the business day before.  Each item is $100.00
every month from Saturday, Jan 10, 2026.
"""

from datetime import date

import pytest

from tests._empty import EMPTY_LIST
from tests._recurring_items import monthly_item

from ._helpers import _transaction_arm_offered

_JAN_9, _JAN_10, _JAN_11, _JAN_12 = (date(2026, 1, day) for day in (9, 10, 11, 12))


def _listed(seed_user, observed_on):
    """The day each item is listed by, on the panel of a balance typed for *observed_on*."""
    return [
        offer.attributed_on
        for offer in _transaction_arm_offered(seed_user, observed_on=observed_on).values()
    ]


@pytest.mark.usefixtures("seed_periods")
@pytest.mark.parametrize("kind", ["bill", "transfer"])
class TestADueDayTheBankIsClosed:
    """The day it is listed from, and by, each way it can go."""

    def test_one_taken_the_business_day_after(self, seed_user, kind):
        """On neither day of the weekend, and on Monday, by Monday's date."""
        monthly_item(seed_user, kind, _JAN_10)
        assert [_listed(seed_user, day) for day in (_JAN_10, _JAN_11, _JAN_12)] == [
            EMPTY_LIST, EMPTY_LIST, [_JAN_12],
        ]

    def test_one_taken_the_business_day_before(self, seed_user, kind):
        """On Friday, by Friday's date, though it is due on Saturday."""
        monthly_item(seed_user, kind, _JAN_10).business_day_before = True
        assert _listed(seed_user, date(2026, 1, 8)) == EMPTY_LIST
        assert _listed(seed_user, _JAN_9) == [_JAN_9]
