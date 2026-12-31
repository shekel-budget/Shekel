"""A bill the bank could not take on its due day is on time through the next day it opens.

"Bills on time", and the average beside it (ruling#7859).  Due Saturday, Jan 10, 2026, the bank
opens next on Monday the 12th.  Whether the item goes the business day before or after is no part
of it, so the count of a month already past stays as it is when that answer is changed.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.spending_report_service import compute_spending_report
from tests._events import paid, transferred
from tests._recurring_items import monthly_item, row_answering

from ._helpers import _pp_window

_JAN_10 = date(2026, 1, 10)


@pytest.fixture(name="item", params=["bill", "transfer"])
def _item(request, seed_user):
    """$100.00 every month from Saturday, Jan 10, a bill and then a transfer to savings."""
    request.getfixturevalue("seed_periods")
    return monthly_item(seed_user, request.param, _JAN_10)


@pytest.mark.parametrize("before", [False, True], ids=["goes after", "goes before"])
@pytest.mark.parametrize("paid_on, days_early", [
    # 10 - 9 = 1; the due day and the wait to Monday the 12th are 0; 10 - 13 = -3.
    (9, "1.00"), (10, "0.00"), (11, "0.00"), (12, "0.00"), (13, "-3.00"),
])
def test_the_wait_is_neither_early_nor_late(seed_periods, item, before, paid_on, days_early):
    """The days from the due day, but for a day of the wait, which is none: late below zero."""
    item.business_day_before = before
    row = row_answering(item, _JAN_10)
    press = transferred if isinstance(row, Transfer) else paid
    press(row, on=date(2026, 1, paid_on))
    db.session.commit()

    report = compute_spending_report(
        BalanceContext.build(item.user_id), _pp_window(seed_periods[0]),
        user_settings=None,
    )

    late = int(days_early.startswith("-"))
    assert report.hero.payment_timing == {
        "total_bills_paid": 1, "paid_on_time": 1 - late, "paid_late": late,
        "avg_days_before_due": Decimal(days_early),
    }
