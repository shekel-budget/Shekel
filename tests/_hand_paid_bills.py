"""A bill its owner pays by hand (step#7066), for the tests of what says so."""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from tests._test_helpers import (
    bare_expense_template,
    generate_row_of,
    make_cadence_rule,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY


def monthly_bill(
    seed_user: dict, period: PayPeriod, day: int, *, name: str = "Phone", amount: str = "50.00",
) -> Transaction:
    """Return *period*'s row of a new monthly bill its owner pays by hand.

    Args:
        seed_user: The seeded user bundle.
        period: The paycheck whose row is wanted.
        day: The day of the month it is due on.
        name: What it is called.
        amount: What it comes to, from Jan 2 on.
    """
    template = bare_expense_template(db.session, seed_user, name)
    template.paid_by_hand = True
    state_template_price(template, Decimal(amount), effective_on=date(2026, 1, 2))
    make_cadence_rule(template, MONTHLY, fires_on_day=day)
    return generate_row_of(template, period)
