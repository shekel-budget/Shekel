"""The acts on a goal's money: moved between two goals, and handed over with the rest.

step#7072, **ruling#7654**: neither moves anything at the bank, so the account's balance is the
same before and after, and so is what its goals come to.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.goal_money_acts import hand_over_the_rest, move
from app.services.savings_dashboard_service import goal_money_of
from tests._goal_splits import READ_ON, a_goal, a_named_goal, a_split, shared_savings
from tests._test_helpers import create_savings_account, create_settled_transfer


@pytest.fixture(name="savings")
def _savings(monkeypatch, request, seed_user):
    """The account the goals share: $900.00, read on 2026-03-01."""
    return shared_savings(monkeypatch, request, seed_user)


def _pass(account):
    """A read pass of the account's owner, made now."""
    db.session.commit()
    return BalanceContext.build(account.user_id, as_of=READ_ON)


def _money(account):
    """The account's money divided between its goals, as stored now."""
    return goal_money_of([account], _pass(account))[account.id]


def _has(account):
    """What each goal has, by its name, and what no goal has under ``None``."""
    money = _money(account)
    return {goal.name: money.has[goal.id] for goal in money.goals} | {None: money.left}


def _move(account, amount, out_of, into, **said):
    """Move *amount* between two goals, each a goal or ``None``, and return the refusal."""
    ends = tuple(None if goal is None else goal.id for goal in (out_of, into))
    refusal = move(
        account, Decimal(amount), ends, ctx=_pass(account),
        drawn_at=said.get("drawn_at", _money(account).version),
    )
    db.session.commit()
    return refusal


class TestMoved:
    """What one goal loses the other gains, and no other goal moves."""

    def test_out_of_the_goal_with_the_rest(self, savings):
        """$100.00 of its $700.00: 600.00, and the trip's 200.00 becomes 300.00."""
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")

        assert _move(savings, "100.00", rest, trip) is None

        assert _has(savings) == {
            "Emergency": Decimal("600.00"), "Trip": Decimal("300.00"), None: Decimal("0.00"),
        }

    def test_into_the_goal_with_the_rest(self, savings):
        """All of the trip's $200.00: the account's 900.00 is the other's."""
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")

        assert _move(savings, "200.00", trip, rest) is None

        assert _has(savings) == {
            "Emergency": Decimal("900.00"), "Trip": Decimal("0.00"), None: Decimal("0.00"),
        }

    def test_between_two_others(self, savings):
        """The goal with the rest keeps its 900.00 - 300.00."""
        a_goal(savings, "Emergency")
        trip = a_named_goal(savings, "Trip", "200.00")
        roof = a_named_goal(savings, "Roof", "100.00")

        assert _move(savings, "50.00", trip, roof) is None

        assert _has(savings) == {
            "Emergency": Decimal("600.00"), "Trip": Decimal("150.00"),
            "Roof": Decimal("150.00"), None: Decimal("0.00"),
        }

    def test_out_of_what_no_goal_has(self, savings):
        """$700.00 is in no goal once the one with the rest is gone; $300.00 of it is given."""
        trip = a_named_goal(savings, "Trip", "200.00")

        assert _move(savings, "300.00", None, trip) is None
        assert _has(savings) == {"Trip": Decimal("500.00"), None: Decimal("400.00")}

        assert _move(savings, "500.00", trip, None) is None
        assert _has(savings) == {"Trip": Decimal("0.00"), None: Decimal("900.00")}

    def test_money_a_transfer_brought_moves_too(self, seed_user, seed_periods, savings):
        """The trip's $250.00 all came by transfer; $100.00 of it is taken back by hand."""
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip")
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("250.00"),
            settled_on=date(2026, 2, 28),
        ).to_goal_split_id = a_split(savings, (trip, None)).id

        assert _move(savings, "100.00", trip, rest) is None

        # 250.00 - 100.00, and 900.00 + 250.00 - 150.00.
        assert _has(savings) == {
            "Emergency": Decimal("1000.00"), "Trip": Decimal("150.00"), None: Decimal("0.00"),
        }
        assert trip.put_in_by_hand == Decimal("-100.00")

    def test_a_goal_below_zero_is_settled(self, savings):
        """The trip has $1,000.00 of an account of $900.00: the rest is -100.00 until given."""
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "1000.00")

        assert _move(savings, "100.00", trip, rest) is None

        assert _has(savings) == {
            "Emergency": Decimal("0.00"), "Trip": Decimal("900.00"), None: Decimal("0.00"),
        }


class TestRefusedMoves:
    """Each says why, and leaves every goal with what it had."""

    @pytest.mark.parametrize("amount, out_of, into, refusal", [
        ("200.01", "Trip", "Emergency",
         "Trip has $200.00, so no more than that can move out of it."),
        ("700.01", "Emergency", "Trip",
         "Emergency has $700.00, so no more than that can move out of it."),
        ("1.00", "Roof", "Trip", "Roof has no money, so there is none to move."),
        ("1.00", "Trip", "Trip", "Choose two different goals."),
        ("1.00", None, "Trip", "Choose two goals of Savings."),
        ("1.00", "Trip", None, "Choose two goals of Savings."),
    ])
    def test_it_is_refused(self, savings, amount, out_of, into, refusal):
        """More than there is, nowhere to move it, or money no goal has where one takes it."""
        goals = {
            None: None, "Emergency": a_goal(savings, "Emergency"),
            "Trip": a_named_goal(savings, "Trip", "200.00"),
            "Roof": a_named_goal(savings, "Roof"),
        }

        assert _move(savings, amount, goals[out_of], goals[into]) == refusal

        assert _has(savings) == {
            "Emergency": Decimal("700.00"), "Trip": Decimal("200.00"),
            "Roof": Decimal("0.00"), None: Decimal("0.00"),
        }

    def test_more_than_no_goal_has(self, savings):
        """$700.00 is in no goal; and once it is all given, there is none."""
        trip = a_named_goal(savings, "Trip", "200.00")
        assert _move(savings, "700.01", None, trip) == (
            "$700.00 of Savings is in no goal, so no more than that can move out of it."
        )

        trip.put_in_by_hand = Decimal("900.00")
        assert _move(savings, "1.00", None, trip) == (
            "No money of Savings is outside its goals, so there is none to move."
        )

    def test_a_goal_of_another_account(self, seed_user, savings):
        """No goal of this account by that id, and it is not said whose it is."""
        other = create_savings_account(seed_user, db.session, "Other", Decimal("50.00"))
        rest, elsewhere = a_goal(savings, "Emergency"), a_named_goal(other, "Trip")

        assert _move(savings, "1.00", rest, elsewhere) == "Choose two goals of Savings."
        assert elsewhere.put_in_by_hand == Decimal("0.00")

    def test_a_second_press_of_the_same_form(self, savings):
        """The first moved the money, so the page it was drawn on is out of date."""
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")
        drawn_at = _money(savings).version

        assert _move(savings, "100.00", rest, trip, drawn_at=drawn_at) is None
        assert _move(savings, "100.00", rest, trip, drawn_at=drawn_at) == (
            "The goals of Savings changed after this page was opened, so nothing was moved. Look "
            "at what each one has now, and move it again if it still needs it."
        )

        assert _has(savings)["Trip"] == Decimal("300.00")

    def test_a_page_drawn_before_a_goal_was_added(self, savings):
        """The goals it lists are not the account's any more."""
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")
        drawn_at = _money(savings).version
        a_named_goal(savings, "Roof")

        assert _move(savings, "100.00", rest, trip, drawn_at=drawn_at).startswith(
            "The goals of Savings changed after this page was opened"
        )


class TestTheRestHandedOver:
    """No goal's figure moves as another takes the rest; what comes later is the new one's."""

    @pytest.fixture(name="goals")
    def _goals(self, seed_user, seed_periods, savings):
        """Emergency has the rest and Trip has $200.00; a paid $250.00 is 50.00 Trip's by a split
        and 150.00 Emergency's by name, with its last 50.00 said to be nobody's.
        """
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("250.00"),
            settled_on=date(2026, 2, 28),
        ).to_goal_split_id = a_split(savings, (trip, "50.00"), (rest, "150.00")).id
        return rest, trip

    def test_each_keeps_its_figure(self, savings, goals):
        """1,150.00 is 900.00 and 250.00 before and after; Emergency's own is 900.00 - 150.00."""
        rest, trip = goals
        before = _has(savings)

        hand_over_the_rest(trip, True, _pass(savings))

        assert _has(savings) == before == {
            "Emergency": Decimal("900.00"), "Trip": Decimal("250.00"), None: Decimal("0.00"),
        }
        assert (rest.takes_the_rest, rest.put_in_by_hand) == (False, Decimal("750.00"))
        assert (trip.takes_the_rest, trip.put_in_by_hand) == (True, Decimal("0.00"))

    def test_handed_back_to_the_older_goal(self, savings, goals):
        """The account has two goals taking the rest at no moment, whichever is written first."""
        before = _has(savings)
        for goal in reversed(goals):
            hand_over_the_rest(goal, True, _pass(savings))

        assert _has(savings) == before
        # 250.00 less the 50.00 a transfer brought it.
        assert goals[1].put_in_by_hand == Decimal("200.00")

    def test_what_comes_later_is_the_new_ones(self, seed_user, seed_periods, savings, goals):
        """$40.00 more naming no goal: Trip's 250.00 becomes 290.00."""
        hand_over_the_rest(goals[1], True, _pass(savings))
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("40.00"),
            settled_on=date(2026, 3, 1),
        )

        assert _has(savings) == {
            "Emergency": Decimal("900.00"), "Trip": Decimal("290.00"), None: Decimal("0.00"),
        }

    def test_let_go_with_no_other(self, seed_user, seed_periods, savings, goals):
        """Emergency keeps its 900.00, and $40.00 that comes later is in no goal."""
        hand_over_the_rest(goals[0], False, _pass(savings))
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("40.00"),
            settled_on=date(2026, 3, 1),
        )

        assert _has(savings) == {
            "Emergency": Decimal("900.00"), "Trip": Decimal("250.00"), None: Decimal("40.00"),
        }

    def test_a_goal_alone_lets_go_of_what_a_transfer_named_it_for(
        self, seed_user, seed_periods, savings,
    ):
        """$250.00 marked for the only goal is in the 1,150.00 it keeps, once."""
        only = a_goal(savings, "Emergency")
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("250.00"),
            settled_on=date(2026, 2, 28),
        ).to_goal_split_id = a_split(savings, (only, None)).id

        hand_over_the_rest(only, False, _pass(savings))

        assert _has(savings) == {"Emergency": Decimal("1150.00"), None: Decimal("0.00")}
        assert only.put_in_by_hand == Decimal("900.00")

    def test_taken_where_no_goal_had_it(self, savings):
        """What no goal had is the goal's: 200.00 and 700.00."""
        trip = a_named_goal(savings, "Trip", "200.00")

        hand_over_the_rest(trip, True, _pass(savings))

        assert _has(savings) == {"Trip": Decimal("900.00"), None: Decimal("0.00")}
