"""A goal's money through its forms: what it starts with, the rest handed over, and moved.

step#7072, **ruling#7654**.  Every form is posted as the page draws it.  What the acts come to
is ``tests/test_services/test_goal_money_acts.py``'s.
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.savings_goal import SavingsGoal
from tests._companions import text_of
from tests._form_controls import rendered_form_controls
from tests._goal_splits import a_goal, a_named_goal, a_split
from tests._other_user_fixtures import add_other_owner
from tests._test_helpers import LoanSpec, create_loan_account, create_savings_account

_THE_BOX = "This goal has everything in the account that no other goal has"


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A savings account of $900.00."""
    account = create_savings_account(seed_user, db.session, "Savings", Decimal("900.00"))
    db.session.commit()
    return account


def _make(client, **typed):
    """Fill in the new goal's form as drawn, save it, and return the page it answers."""
    page = client.get("/savings/goals/new").text
    form = rendered_form_controls(page, "/savings/goals")
    return client.post("/savings/goals", data=form | {
        key: [str(value)] for key, value in ({"target_amount": "1000.00"} | typed).items()
    }, follow_redirects=True).text


def _edit(client, goal, **typed):
    """Fill in *goal*'s form as drawn, save it, and return the page it answers.

    ``takes_the_rest`` is the box: ticked, its "true" is posted before its twin's "false".
    """
    page = client.get(f"/savings/goals/{goal.id}/edit").text
    form = rendered_form_controls(page, f"/savings/goals/{goal.id}")
    if "takes_the_rest" in typed:
        assert form["takes_the_rest"][-1] == "false"
        form["takes_the_rest"] = ["true"] * typed.pop("takes_the_rest") + ["false"]
    return client.post(f"/savings/goals/{goal.id}", data=form | {
        key: [str(value)] for key, value in typed.items()
    }, follow_redirects=True).text


def _stored(name):
    """Whether the goal of that name has the rest, and what was put in it by hand."""
    goal = db.session.query(SavingsGoal).filter_by(name=name).one()
    db.session.refresh(goal)
    return goal.takes_the_rest, goal.put_in_by_hand


class TestWhatItStartsWith:
    """A new goal's own money, out of the goal with the rest, in the same save."""

    def test_the_form_says_where_it_comes_from(self, auth_client, savings):
        """The account's $900.00, of which Trip has 200.00 and Emergency the other 700.00."""
        a_goal(savings, "Emergency")
        a_named_goal(savings, "Trip", "200.00")
        db.session.commit()

        shown = text_of(auth_client.get("/savings/goals/new").text)

        assert (
            "Savings has $900.00. This comes out of Emergency, which has $700.00 and keeps "
            "everything else. Nothing moves at the bank."
        ) in shown

    def test_it_is_its_own_from_the_start(self, auth_client, savings):
        """$150.00 of Emergency's $900.00, and Emergency holds no figure of its own."""
        a_goal(savings, "Emergency")
        db.session.commit()

        shown = _make(auth_client, account_id=savings.id, name="Trip", starts_with="150.00")

        assert "Savings goal &#39;Trip&#39; created." in shown
        assert (_stored("Trip"), _stored("Emergency")) == (
            (False, Decimal("150.00")), (True, Decimal("0.00")),
        )

    def test_left_empty_it_is_nothing(self, auth_client, savings):
        """The box is not one he has to fill in."""
        a_goal(savings, "Emergency")
        db.session.commit()

        _make(auth_client, account_id=savings.id, name="Trip")

        assert _stored("Trip") == (False, Decimal("0.00"))

    def test_more_than_the_other_has_is_refused(self, auth_client, savings):
        """$900.01 of $900.00."""
        a_goal(savings, "Emergency")
        db.session.commit()

        shown = _make(auth_client, account_id=savings.id, name="Trip", starts_with="900.01")

        assert (
            "What it starts with comes out of Emergency, which has $900.00, so it cannot be more "
            "than that."
        ) in shown
        assert db.session.query(SavingsGoal).filter_by(name="Trip").count() == 0

    def test_the_first_goal_has_the_account(self, auth_client, savings):
        """It says so, and an amount beside that is refused rather than dropped."""
        assert "This goal will have everything in Savings: $900.00." in text_of(
            auth_client.get("/savings/goals/new").text
        )

        shown = _make(auth_client, account_id=savings.id, name="Trip", starts_with="150.00")
        assert "This goal has everything in Savings that no other goal has" in shown

        _make(auth_client, account_id=savings.id, name="Trip")
        assert _stored("Trip") == (True, Decimal("0.00"))

    def test_one_made_after_the_rest_was_let_go_has_what_is_left(self, auth_client, savings):
        """The $700.00 no goal has."""
        a_named_goal(savings, "Roof", "200.00")
        db.session.commit()

        assert (
            "This goal will have everything in Savings that no other goal has: $700.00."
        ) in text_of(auth_client.get("/savings/goals/new").text)


class TestTheRestOnAnEdit:
    """One box, ticked on the goal that has everything no other goal has."""

    @pytest.fixture(name="goals")
    def _goals(self, savings):
        """Emergency has the rest, $700.00, and Trip $200.00."""
        goals = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")
        db.session.commit()
        return goals

    def test_each_form_says_what_its_goal_has(self, auth_client, goals):
        """And what ticking or unticking the box would do."""
        rest, trip = (
            text_of(auth_client.get(f"/savings/goals/{goal.id}/edit").text) for goal in goals
        )

        assert _THE_BOX in rest and _THE_BOX in trip
        assert (
            "Untick it and this goal keeps the $700.00 it has, and what comes later is in no goal."
        ) in rest
        assert "It has $200.00." in trip
        assert (
            "Tick this to send them here from now on: Emergency keeps the $700.00 it has."
        ) in trip

    def test_an_edit_of_something_else_changes_no_goals_money(self, auth_client, goals):
        """Each form posted as drawn, but for a new target."""
        for goal in goals:
            assert "updated." in _edit(auth_client, goal, target_amount="2000.00")

        assert (_stored("Emergency"), _stored("Trip")) == (
            (True, Decimal("0.00")), (False, Decimal("200.00")),
        )

    def test_ticked_it_takes_over(self, auth_client, goals):
        """Emergency keeps its $700.00 as its own."""
        assert "Savings goal &#39;Trip&#39; updated." in _edit(
            auth_client, goals[1], takes_the_rest=True,
        )

        assert (_stored("Emergency"), _stored("Trip")) == (
            (False, Decimal("700.00")), (True, Decimal("0.00")),
        )

    def test_unticked_none_does(self, auth_client, goals):
        """It keeps its $700.00, and Trip's form then offers what no goal has."""
        _edit(auth_client, goals[0], takes_the_rest=False)

        assert _stored("Emergency") == (False, Decimal("700.00"))
        assert "Tick this to give it the $0.00 no goal has" in text_of(
            auth_client.get(f"/savings/goals/{goals[1].id}/edit").text
        )

    def test_a_form_older_than_the_goal_changes_nothing(self, auth_client, goals):
        """A second press of a form that already handed the rest over."""
        page = auth_client.get(f"/savings/goals/{goals[1].id}/edit").text
        form = rendered_form_controls(page, f"/savings/goals/{goals[1].id}")
        form["takes_the_rest"] = ["true", "false"]
        for answer in ("updated.", "was changed by another action while you were editing"):
            assert answer in auth_client.post(
                f"/savings/goals/{goals[1].id}", data=form, follow_redirects=True,
            ).text

        assert _stored("Emergency") == (False, Decimal("700.00"))


class TestMovedToAnotherAccount:
    """A goal with money of its own stays where that money is."""

    @pytest.fixture(name="other")
    def _other(self, seed_user):
        """Another savings account, whose goal Boat has all of its $50.00."""
        account = create_savings_account(seed_user, db.session, "Other", Decimal("50.00"))
        a_goal(account, "Boat")
        db.session.commit()
        return account

    def test_with_money_put_in_by_hand(self, auth_client, savings, other):
        """$200.00 that was never in the other account."""
        a_goal(savings, "Emergency")
        trip = a_named_goal(savings, "Trip", "200.00")
        db.session.commit()

        assert (
            "Trip has $200.00 of what is in Savings, so it stays there. Move that to another "
            "goal first, or make a new goal instead."
        ) in _edit(auth_client, trip, account_id=other.id)
        assert trip.account_id == savings.id

    def test_once_a_transfer_was_marked_for_it(self, auth_client, savings, other):
        """The money is where the transfer put it."""
        a_goal(savings, "Emergency")
        trip = a_named_goal(savings, "Trip")
        a_split(savings, (trip, None))
        db.session.commit()

        assert (
            "A transfer has been marked for Trip, so it stays on Savings. Make a new goal on the "
            "other account instead."
        ) in _edit(auth_client, trip, account_id=other.id)
        assert trip.account_id == savings.id

    def test_with_none_it_goes_and_starts_with_nothing(self, auth_client, savings, other):
        """The form says so before it is saved, whatever its box said about the account it left."""
        emergency = a_goal(savings, "Emergency")
        db.session.commit()

        assert (
            "It starts with nothing in Other, where Boat has everything no other goal has."
        ) in text_of(auth_client.get(f"/savings/goals/{emergency.id}/edit").text)
        assert "updated." in _edit(auth_client, emergency, account_id=other.id)

        assert emergency.account_id == other.id
        assert (_stored("Emergency"), _stored("Boat")) == (
            (False, Decimal("0.00")), (True, Decimal("0.00")),
        )


class TestTheDeleteQuestion:
    """It says where the goal's money goes, where the account has another goal."""

    @staticmethod
    def _asked(client, goal):
        """The question the Delete button of *goal*'s form asks, as text."""
        page = client.get(f"/savings/goals/{goal.id}/edit").text
        return page.partition('data-confirm="')[2].partition('"')[0].replace("&#34;", "&quot;")

    def test_alone_it_is_the_question_it_was(self, auth_client, savings):
        """The money is the account's, as it was."""
        goal = a_goal(savings, "Emergency")
        db.session.commit()

        assert self._asked(auth_client, goal) == (
            "Delete the goal &quot;Emergency&quot;? It stops showing on your pages."
        )

    def test_with_another(self, auth_client, savings):
        """Trip's goes to the goal with the rest, and that goal's to no goal."""
        goals = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")
        db.session.commit()

        assert [
            self._asked(auth_client, goal).partition("pages.")[2] for goal in goals
        ] == [
            " Its $700.00 will be in no goal. Nothing moves at the bank.",
            " Its $200.00 goes to Emergency. Nothing moves at the bank.",
        ]


def test_a_deleted_goals_form_is_not_found(auth_client, savings):
    """It has no money to say anything of; pressing Delete again is no error."""
    a_goal(savings, "Emergency")
    trip = a_named_goal(savings, "Trip", "200.00")
    db.session.commit()
    for _ in range(2):
        assert "deactivated." in auth_client.post(
            f"/savings/goals/{trip.id}/delete", follow_redirects=True,
        ).text

    assert auth_client.get(f"/savings/goals/{trip.id}/edit").status_code == 404
    assert auth_client.post(f"/savings/goals/{trip.id}", data={
        "takes_the_rest": "true",
    }).status_code == 404
    assert _stored("Emergency") == (True, Decimal("0.00"))


def test_a_debts_goal_is_asked_for_no_money(auth_client, seed_user):
    """Neither the box on an edit, nor a start on a new one, and a save saying some is refused."""
    loan = create_loan_account(seed_user, db.session, LoanSpec(
        name="Car", principal=Decimal("12000.00"), rate=Decimal("0.00000"), term=24,
    ))
    goal = a_named_goal(loan, "Under")
    db.session.commit()
    refusal = "A goal on a debt has no money of its own."

    assert _THE_BOX not in auth_client.get(f"/savings/goals/{goal.id}/edit").text
    assert refusal in auth_client.post(f"/savings/goals/{goal.id}", data={
        "takes_the_rest": "true",
    }, follow_redirects=True).text
    assert refusal in _make(auth_client, account_id=loan.id, name="Paid", starts_with="1.00")


class TestTheMoveDoor:
    """``POST /savings/accounts/<id>/goal-money``."""

    @pytest.fixture(name="goals")
    def _goals(self, savings):
        """Emergency has the rest, $700.00, and Trip $200.00."""
        goals = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")
        db.session.commit()
        return goals

    @staticmethod
    def _move(client, account, goals, amount):
        """Move *amount* out of the first of *goals* into the second."""
        out_of, into = goals
        return client.post(f"/savings/accounts/{account.id}/goal-money", data={
            "amount": amount, "from_goal_id": out_of.id, "to_goal_id": into.id,
            "goals_version": ",".join(
                f"{goal.id}:{goal.version_id}" for goal in sorted(goals, key=lambda goal: goal.id)
            ),
        }, follow_redirects=True)

    def test_it_moves_and_says_so(self, auth_client, savings, goals):
        """$100.00 to the trip."""
        shown = self._move(auth_client, savings, goals, "100.00").text

        assert "Moved $100.00 between the goals of Savings." in shown
        assert _stored("Trip") == (False, Decimal("300.00"))

    @pytest.mark.parametrize("amount, refusal", [
        ("700.01", "Emergency has $700.00, so no more than that can move out of it."),
        ("0.00", "Enter an amount above $0.00 to move between two goals."),
        ("", "Enter an amount above $0.00 to move between two goals."),
    ])
    def test_a_refusal_is_said(self, auth_client, savings, goals, amount, refusal):
        """And nothing is written."""
        assert refusal in self._move(auth_client, savings, goals, amount).text
        assert _stored("Trip") == (False, Decimal("200.00"))

    def test_another_owners_account_is_not_found(self, auth_client, savings, goals):
        """As one that does not exist is not."""
        savings.user_id = add_other_owner().id
        for goal in goals:
            goal.user_id = savings.user_id
        db.session.commit()

        assert self._move(auth_client, savings, goals, "100.00").status_code == 404
        assert _stored("Trip") == (False, Decimal("200.00"))
