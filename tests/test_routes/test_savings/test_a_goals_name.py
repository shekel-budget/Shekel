"""A goal's name is its own on its account: made, renamed or moved there."""

from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models.savings_goal import SavingsGoal
from tests._goal_splits import a_goal, a_named_goal
from tests._test_helpers import create_savings_account


@pytest.fixture(name="made")
def _made(seed_user):
    """Two savings accounts: one with goals Emergency and Trip, the other with a Trip."""
    savings, other = (
        create_savings_account(seed_user, db.session, name, Decimal("900.00"))
        for name in ("Savings", "Other")
    )
    made = SimpleNamespace(
        savings=savings, other=other, emergency=a_goal(savings, "Emergency"),
        trip=a_named_goal(savings, "Trip"),
    )
    a_goal(other, "Trip")
    db.session.commit()
    return made


def _save(client, goal, **said):
    """Save *goal*'s form with *said* changed, and return the page it answers."""
    return client.post(f"/savings/goals/{goal.id}", data={
        "account_id": goal.account_id, "name": goal.name, "target_amount": "1000.00",
        "version_id": goal.version_id,
    } | said, follow_redirects=True).text


def test_renamed_onto_another_it_is_refused(auth_client, made):
    """The form comes back saying so, and the goal keeps its name."""
    shown = _save(auth_client, made.trip, name="Emergency")

    assert "A goal called Emergency already exists on Savings." in shown
    assert "Edit Savings Goal" in shown
    assert db.session.query(SavingsGoal).filter_by(id=made.trip.id, name="Trip").count() == 1


def test_moved_beside_its_namesake_it_is_refused(auth_client, made):
    """The other account's Trip has the name there."""
    shown = _save(auth_client, made.trip, account_id=made.other.id)

    assert "A goal called Trip already exists on Other." in shown
    assert db.session.get(SavingsGoal, made.trip.id).account_id == made.savings.id


def test_saved_with_its_own_name_it_is_saved(auth_client, made):
    """A goal is not its own namesake."""
    assert "Savings goal &#39;Trip&#39; updated." in _save(auth_client, made.trip)


def test_a_deleted_goals_name_says_it_was_deleted(auth_client, made):
    """No page shows that goal, so "already has" would send him looking for it."""
    auth_client.post(f"/savings/goals/{made.trip.id}/delete")
    refusal = "You deleted a goal called Trip on Savings, and its name stays taken."

    assert refusal in _save(auth_client, made.emergency, name="Trip")
    assert refusal in auth_client.post("/savings/goals", data={
        "account_id": made.savings.id, "name": "Trip", "target_amount": "50.00",
    }, follow_redirects=True).text
