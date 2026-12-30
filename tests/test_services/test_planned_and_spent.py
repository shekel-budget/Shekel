"""What a plan was to cost against what was used of it: left, over and the signed difference.

Every figure is worked by hand in the case that asserts it.
"""

from decimal import Decimal

import pytest

from app.services.planned_and_spent import PlannedAndSpent, planned_amounts
from tests._cards import add_card
from tests._events import bought, paid
from tests._plans import a_plan, day_of, savings_of
from tests._test_helpers import create_transfer, money_of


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
    money = PlannedAndSpent(Decimal(planned), Decimal(spent), taken=Decimal("0"))

    assert (money.left, money.over, money.variance) == (
        Decimal(left), Decimal(over), Decimal(variance),
    )


@pytest.mark.parametrize("spent, taken, left, over, variance", [
    # $350.00 set aside and an $80.00 order: 350 - 80 = $270.00.
    ("0", "80.00", "270.00", "0", "-270.00"),
    # $20.00 bought inside it as well: 350 - 20 - 80 = $250.00.
    ("20.00", "80.00", "250.00", "0", "-250.00"),
    # Used to the cent.
    ("0", "350.00", "0", "0", "0"),
    # $1,096.00 of repairs: nothing is left, and 1096 - 350 = $746.00 over.
    ("0", "1096.00", "0", "746.00", "746.00"),
    # A $30.00 refund inside it is $30.00 more to use: 350 + 30 - 80 = $300.00.
    ("-30.00", "80.00", "300.00", "0", "-300.00"),
])
def test_what_one_time_expenses_took_is_used_too(spent, taken, left, over, variance):
    """$350.00 set aside for them: what they took is off what is left, as its own spending is."""
    money = PlannedAndSpent(Decimal("350.00"), Decimal(spent), Decimal(taken))

    assert (money.left, money.over, money.variance) == (
        Decimal(left), Decimal(over), Decimal(variance),
    )


def test_the_amounts_alone():
    """A page that shows what each plan was to cost reads it off the same map."""
    assert planned_amounts({
        7: PlannedAndSpent(Decimal("350.00"), Decimal("20.00"), Decimal("80.00")),
        (3, 1): PlannedAndSpent(Decimal("500.00"), Decimal("0"), Decimal("0")),
    }) == {7: Decimal("350.00"), (3, 1): Decimal("500.00")}


class TestAskedOfAPlan:
    """The amount model finds all three itself, whatever kind of plan it is."""

    def test_an_envelope_partly_refunded(self, seed_user):
        """$80.00 bought, $30.00 back and $25.00 on a card: 100 - (80 - 30 + 25) = $25.00 left."""
        groceries = a_plan(seed_user, "Groceries", "100.00", is_envelope=True)
        bought(groceries, Decimal("80.00"), day_of(seed_user), bank_day=day_of(seed_user, 1))
        bought(groceries, Decimal("-30.00"), day_of(seed_user, 2))
        bought(groceries, Decimal("25.00"), day_of(seed_user, 2), account=add_card(seed_user))

        assert money_of(groceries) == PlannedAndSpent(
            Decimal("100.00"), Decimal("75.00"), taken=Decimal("0"),
        )
        assert money_of(groceries).left == Decimal("25.00")

    def test_a_bill_paid_above_its_figure(self, seed_user):
        """Electric, $120.00 planned and $131.40 paid: a payment is spent as a purchase is."""
        electric = a_plan(seed_user, "Electric", "120.00")
        paid(electric, amount=Decimal("131.40"))

        assert money_of(electric).over == Decimal("11.40")

    def test_a_transfer_not_sent(self, seed_user):
        """Nothing has moved, so all $500.00 is left."""
        transfer = create_transfer(
            seed_user, seed_user["account"], savings_of(seed_user), seed_user["bootstrap_period"],
            amount=Decimal("500.00"),
        )

        assert money_of(transfer).left == Decimal("500.00")
