"""What a plan was to cost against what was used of it: left, over and the signed difference.

Every figure is worked by hand in the case that asserts it.
"""

from decimal import Decimal
from itertools import product

import pytest

from app.services.planned_and_spent import PlannedAndSpent, divided, planned_amounts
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


def _divided(planned, spent, rest_at, *, taken="0"):
    """Return a plan's figures in each paycheck as ``(planned, spent, left, over)``."""
    each = [Decimal(one) for one in spent]
    plan = PlannedAndSpent(Decimal(planned), sum(each, Decimal("0")), Decimal(taken))
    return [
        (part.planned, part.spent, part.left, part.over)
        for part in divided(plan, each, rest_at)
    ]


def _figures(*parts):
    """Return each of *parts*, four figures a part, as :func:`_divided` does."""
    return [tuple(Decimal(one) for one in part.split()) for part in parts]


class TestDividedBetweenPaychecks:
    """One plan paid in several paychecks: what each planned, what was spent, left and over."""

    @pytest.mark.parametrize("planned, spent, rest_at, parts", [
        # $40.00 bought in one and the rest waiting in the next: 100 - 40 = $60.00 is left there.
        ("100.00", ("40.00", "0"), 1, ("40 40 0 0", "60 0 60 0")),
        # $70.00 and then $50.00: $30.00 was left for the second, which is 50 - 30 = $20.00 over.
        ("100.00", ("70.00", "50.00"), 1, ("70 70 0 0", "30 50 0 20")),
        # All of it and $20.00 more, before the paycheck it waits in: over where it was spent.
        ("100.00", ("120.00", "0"), 1, ("100 120 0 20", "0 0 0 0")),
        # Paid in full in one paycheck, $5.00 under: that one is the whole plan.
        ("120.00", ("115.00",), 0, ("120 115 5 0",)),
        # Closed in the second at 20 + 50 + 30 = $100.00 of $120.00: its $20.00 left is there.
        ("120.00", ("20.00", "50.00", "30.00"), 1, ("20 20 0 0", "70 50 20 0", "30 30 0 0")),
        # The same of $80.00: 80 - 20 - 50 = $10.00 was left for the third, which is $20.00 over.
        ("80.00", ("20.00", "50.00", "30.00"), 1, ("20 20 0 0", "50 50 0 0", "10 30 0 20")),
        # $60.00, $60.00 and $10.00, waiting in the last: 100 - 60 = $40.00 was left for the
        # second, $20.00 over, and nothing for the third, $10.00 over.
        ("100.00", ("60.00", "60.00", "10.00"), 2, ("60 60 0 0", "40 60 0 20", "0 10 0 10")),
        # Nothing bought: a plan in one paycheck alone is as it was.
        ("100.00", ("0",), 0, ("100 0 100 0",)),
    ])
    def test_each_plans_what_was_spent_in_it(self, planned, spent, rest_at, parts):
        """And no more than was left of the plan by then; its own paycheck has the rest."""
        assert _divided(planned, spent, rest_at) == _figures(*parts)

    @pytest.mark.parametrize("planned, spent, rest_at, parts", [
        # $20.00 back in the first, nothing spent: 100 + 20 = $120.00 is left where it waits.
        ("100.00", ("-20.00", "0"), 1, ("-20 -20 0 0", "120 0 120 0")),
        # $120.00 spent and $30.00 of it back in the next: 100 - 120 + 30 = $10.00 is left.
        ("100.00", ("120.00", "-30.00"), 1, ("120 120 0 0", "-20 -30 10 0")),
        # $150.00 and $30.00 back: 150 - 30 - 100 = $20.00 over, where the $150.00 was spent.
        ("100.00", ("150.00", "-30.00"), 1, ("130 150 0 20", "-30 -30 0 0")),
    ])
    def test_money_refunded_is_there_to_spend_again(self, planned, spent, rest_at, parts):
        """In any of them, so what is left where it waits is what is left of the whole."""
        assert _divided(planned, spent, rest_at) == _figures(*parts)

    def test_what_one_time_expenses_took_is_in_its_own_paycheck(self):
        """$350.00 set aside, $20.00 bought from it early and $80.00 taken: $250.00 is left."""
        early, own = divided(
            PlannedAndSpent(Decimal("350.00"), Decimal("20.00"), Decimal("80.00")),
            [Decimal("20.00"), Decimal("0")], 1,
        )

        assert early == PlannedAndSpent(Decimal("20.00"), Decimal("20.00"), Decimal("0"))
        assert own == PlannedAndSpent(Decimal("330.00"), Decimal("0"), Decimal("80.00"))
        assert own.left == Decimal("250.00")

    def test_every_figure_adds_up_to_the_plans(self):
        """Whatever was spent, back or taken, and whichever is its own, all that is left there.

        Three paychecks, each of six amounts on either side of a $100.00 plan and of nothing.
        """
        amounts = [Decimal(one) for one in ("-50.00", "-0.01", "0", "33.33", "100.00", "120.00")]
        for spent, taken, own_at in product(
            product(amounts, repeat=3), (Decimal("-30.00"), Decimal("0"), Decimal("80.00")),
            range(3),
        ):
            plan = PlannedAndSpent(Decimal("100.00"), sum(spent), taken)

            parts = divided(plan, spent, own_at)

            for figure in ("planned", "spent", "taken", "left", "over"):
                assert sum(getattr(part, figure) for part in parts) == getattr(plan, figure), (
                    figure, spent, taken, own_at,
                )
            assert parts[own_at].left == plan.left, (spent, taken, own_at)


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
