"""What a plan was to cost against what was spent on it: left, over and the signed difference.

Every figure is worked by hand in the case that asserts it.
"""

from decimal import Decimal

import pytest

from app.services.planned_and_spent import PlannedAndSpent, planned_and_spent
from tests._cards import add_card
from tests._events import bought, paid
from tests._test_helpers import create_transfer

# Pylint: ``shekel-private-module-import`` -- the plans the event package's own tests are made on.
# pylint: disable=shekel-private-module-import
from tests.test_events._plans import a_plan, day_of, savings_of


@pytest.mark.parametrize("planned, spent, left, over, variance", [
    # Groceries, $100.00 planned, $90.00 spent.
    ("100.00", "90.00", "10.00", "0", "-10.00"),
    # Spent to the cent.
    ("500.00", "500.00", "0", "0", "0"),
    # $130.00 of $100.00: nothing is left, never -$30.00, and it is $30.00 over.
    ("100.00", "130.00", "0", "30.00", "30.00"),
    # Nothing spent.
    ("100.00", "0", "100.00", "0", "-100.00"),
    # One $50.00 refund and nothing else: 100 - (-50) = $150.00 left (ruling bank_import:R-IK).
    ("100.00", "-50.00", "150.00", "0", "-150.00"),
    # Planned at nothing and $50.00 spent on it.
    ("0", "50.00", "0", "50.00", "50.00"),
    # The widest figures the column holds.
    ("9999999999.99", "9999999999.98", "0.01", "0", "-0.01"),
])
def test_the_three_figures(planned, spent, left, over, variance):
    """One subtraction: at most one of left and over is above zero, and variance has its sign."""
    money = PlannedAndSpent(Decimal(planned), Decimal(spent))

    assert (money.left, money.over, money.variance) == (
        Decimal(left), Decimal(over), Decimal(variance),
    )


class TestAskedOfAPlan:
    """``planned_and_spent`` takes the figure it is given and finds what was spent itself."""

    def test_an_envelope_partly_refunded(self, app, seed_user):
        """$80.00 bought, $30.00 back and $25.00 on a card: 100 - (80 - 30 + 25) = $25.00 left."""
        del app
        groceries = a_plan(seed_user, "Groceries", "100.00", is_envelope=True)
        bought(groceries, Decimal("80.00"), day_of(seed_user), bank_day=day_of(seed_user, 1))
        bought(groceries, Decimal("-30.00"), day_of(seed_user, 2))
        bought(groceries, Decimal("25.00"), day_of(seed_user, 2), account=add_card(seed_user))

        money = planned_and_spent(groceries, Decimal("100.00"))

        assert (money.planned, money.spent, money.left) == (
            Decimal("100.00"), Decimal("75.00"), Decimal("25.00"),
        )

    def test_the_figure_handed_in_is_the_plan(self, app, seed_user):
        """An envelope carrying $60.00 in is planned at $160.00, whatever its own figure says."""
        del app
        groceries = a_plan(seed_user, "Groceries", "100.00", is_envelope=True)
        bought(groceries, Decimal("130.00"), day_of(seed_user))

        assert planned_and_spent(groceries, Decimal("160.00")).left == Decimal("30.00")
        assert planned_and_spent(groceries, Decimal("100.00")).over == Decimal("30.00")

    def test_a_bill_paid_above_its_figure(self, app, seed_user):
        """Electric, $120.00 planned and $131.40 paid: a payment is spent as a purchase is."""
        del app
        electric = a_plan(seed_user, "Electric", "120.00")
        paid(electric, amount=Decimal("131.40"))

        assert planned_and_spent(electric, Decimal("120.00")).over == Decimal("11.40")

    def test_a_transfer_not_sent(self, app, seed_user):
        """Nothing has moved, so all $500.00 is left."""
        del app
        transfer = create_transfer(
            seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
            amount=Decimal("500.00"),
        )

        assert planned_and_spent(transfer, Decimal("500.00")).left == Decimal("500.00")
