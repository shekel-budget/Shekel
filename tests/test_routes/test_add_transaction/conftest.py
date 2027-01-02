"""What the tests of Add Transaction begin with: amounts planned around today's paycheck."""

from collections.abc import Callable
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from tests._events import bought
from tests._test_helpers import add_txn


@pytest.fixture(name="now")
def _now(seed_periods_today) -> PayPeriod:
    """``seed_periods_today``'s paycheck holding today."""
    return seed_periods_today[4]


@pytest.fixture(name="ahead")
def _ahead(seed_periods_today) -> PayPeriod:
    """The paycheck after it."""
    return seed_periods_today[5]


@pytest.fixture(name="before")
def _before(seed_periods_today) -> PayPeriod:
    """The paycheck before it, which ended the day before its payday."""
    return seed_periods_today[3]


@pytest.fixture(name="plan")
def _plan(seed_user, now) -> Callable[..., Transaction]:
    """Return what plans an amount of a name in today's paycheck, or in *period*, and saves it.

    It is filed under Groceries, as another category would be another row, unless the test says
    another.
    """
    def made(name: str, amount: str, *, period: PayPeriod = now, **said: object) -> Transaction:
        row = add_txn(
            db.session, seed_user, period, name, amount, **{"category_key": "Groceries", **said},
        )
        db.session.commit()
        return row
    return made


@pytest.fixture(name="groceries")
def _groceries(plan) -> Transaction:
    """$600.00 set aside for Groceries in today's paycheck, $264.00 of it spent on the payday."""
    row = plan("Groceries", "600.00", is_envelope=True)
    bought(row, Decimal("264.00"), row.pay_period.start_date, description="Food Lion")
    db.session.commit()
    return row
