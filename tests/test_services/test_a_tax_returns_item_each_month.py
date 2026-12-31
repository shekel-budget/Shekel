"""What a tax return's four items cost, and count each month, on the Recurring and savings pages.

Each shows its next one, and counts a twelfth of it in the month as every yearly item does
(step#7648, its Decision).  Read on 2027-04-20, after each item's first day, so all four are the
2028 ones, for 2027, that ``tests/_tax_returns.py`` works out by hand.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import TxnTypeEnum
from app.extensions import db
from app.services import definition_price, obligations_aggregator, recurring_view
from app.services.balance_at import BalanceContext
from app.utils.money import round_money
from tests._tax_returns import (
    FEDERAL,
    FEDERAL_OWED_2027,
    STATE,
    STATE_2027,
    the_four,
    years_of_pay,
)

_REFUND = TxnTypeEnum.INCOME
_OWED = TxnTypeEnum.EXPENSE
_READ_ON = date(2027, 4, 20)
_NEXT = {_REFUND: date(2028, 3, 15), _OWED: date(2028, 4, 15)}
_WORTH = {
    (FEDERAL, _REFUND): Decimal("0.00"), (FEDERAL, _OWED): FEDERAL_OWED_2027,
    (STATE, _REFUND): STATE_2027, (STATE, _OWED): Decimal("0.00"),
}


@pytest.fixture(name="job")
def _job(seed_user):
    """The filer's job, over forty saved paychecks."""
    return years_of_pay(seed_user, saved=40)


def _pass(owner):
    """A fresh read pass on :data:`_READ_ON`."""
    return BalanceContext.build(owner["user"].id, as_of=_READ_ON)


@pytest.mark.usefixtures("job")
def test_each_shows_its_next_one(seed_user):
    """The amount, its day, and that it is a figure."""
    items = the_four(seed_user)

    prices = definition_price.todays_price(items.values(), _pass(seed_user))

    assert {which: prices[item] for which, item in items.items()} == {
        (kind, txn_type): definition_price.TodaysPrice(amount, _NEXT[txn_type], True)
        for (kind, txn_type), amount in _WORTH.items()
    }


@pytest.mark.usefixtures("job")
def test_each_counts_a_twelfth_and_one_worth_nothing_counts_nothing(seed_user):
    """522.75 / 12 = 43.5625 comes in and 37.84 / 12 = 3.1533 goes out, to the cent below.

    What goes out is what the savings page's emergency fund counts too: one reader answers both.
    """
    items = the_four(seed_user)
    refunds = [item for item in items.values() if item.is_income]
    owed = [item for item in items.values() if not item.is_income]

    view = recurring_view.build_view(refunds, owed, [], _pass(seed_user))

    assert {
        row.template: row.equivalent.monthly
        for section in (view.income, view.expenses) for row in section.rows
    } == {
        items[FEDERAL, _REFUND]: None, items[STATE, _REFUND]: Decimal("43.56"),
        items[FEDERAL, _OWED]: Decimal("3.15"), items[STATE, _OWED]: None,
    }
    assert round_money(
        obligations_aggregator.committed_monthly(owed, _pass(seed_user)),
    ) == Decimal("3.15")


def test_a_year_not_worked_out_counts_nothing_and_says_so(seed_user, job):
    """The job turned off: each keeps its next day, and none has a figure."""
    items = the_four(seed_user)
    job.is_active = False
    db.session.commit()

    prices = definition_price.todays_price(items.values(), _pass(seed_user))
    monthly = obligations_aggregator.template_monthly_or_none(items.values(), _pass(seed_user))

    for (_kind, txn_type), item in items.items():
        assert prices[item] == definition_price.TodaysPrice(
            Decimal("0.00"), _NEXT[txn_type], False,
        )
        assert monthly[item] is None
