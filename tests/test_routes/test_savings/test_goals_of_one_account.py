"""Goals of one savings account divide its money: what the goal form's saves leave stored.

step#7072, **ruling#7654**: one goal of an account has what no other has.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.savings_goal import SavingsGoal
from tests._test_helpers import create_savings_account


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A savings account with no goal."""
    account = create_savings_account(seed_user, db.session, "Savings", Decimal("900.00"))
    db.session.commit()
    return account


@pytest.fixture(name="other")
def _other(seed_user):
    """Another savings account with no goal."""
    account = create_savings_account(seed_user, db.session, "Other", Decimal("50.00"))
    db.session.commit()
    return account


def _make(client, account, name):
    """Save a new $1,000.00 goal through the form, and return it as stored."""
    shown = client.post("/savings/goals", data={
        "account_id": account.id, "name": name, "target_amount": "1000.00",
    }, follow_redirects=True)
    assert f"Savings goal &#39;{name}&#39; created." in shown.text
    return db.session.query(SavingsGoal).filter_by(name=name).one()


def _move(client, goal, account):
    """Save the goal's form with another account chosen, and return the page it answers."""
    return client.post(f"/savings/goals/{goal.id}", data={
        "account_id": account.id, "name": goal.name, "target_amount": "1000.00",
        "version_id": goal.version_id,
    }, follow_redirects=True).text


class TestWhoTakesTheRest:
    """The first goal of an account, until it is deleted; then the next one put there."""

    def test_the_first_goal_does_and_the_second_starts_with_nothing(self, auth_client, savings):
        """So the first has all of the account, as every goal did before."""
        first, second = (_make(auth_client, savings, name) for name in ("Emergency", "Trip"))

        assert (first.takes_the_rest, second.takes_the_rest) == (True, False)
        assert second.put_in_by_hand == Decimal("0.00")

    def test_a_goal_made_after_it_was_deleted_does(self, auth_client, savings):
        """A deleted goal takes nothing, so its place is free."""
        first = _make(auth_client, savings, "Emergency")
        auth_client.post(f"/savings/goals/{first.id}/delete")

        assert _make(auth_client, savings, "Trip").takes_the_rest is True

    def test_a_moved_goal_does_where_no_goal_of_its_new_account_does(
        self, auth_client, savings, other,
    ):
        """And does not where one does."""
        first, second = (_make(auth_client, savings, name) for name in ("Emergency", "Trip"))

        assert "Savings goal &#39;Trip&#39; updated." in _move(auth_client, second, other)
        assert (second.account_id, second.takes_the_rest) == (other.id, True)

        assert "Savings goal &#39;Emergency&#39; updated." in _move(auth_client, first, other)
        assert (first.account_id, first.takes_the_rest) == (other.id, False)

    def test_a_save_that_leaves_it_where_it_is_leaves_it_so(self, auth_client, savings):
        """Each keeps its place through an edit of its name or its target."""
        goals = [_make(auth_client, savings, name) for name in ("Emergency", "Trip")]
        for goal in goals:
            _move(auth_client, goal, savings)

        assert [goal.takes_the_rest for goal in goals] == [True, False]
