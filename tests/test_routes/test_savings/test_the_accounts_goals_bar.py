"""How the goals of one account divide it, over their cards on /savings and on the dashboard.

step#7072, **ruling#7655** (1A: a bar, then today's cards) and **ruling#7654** (2A: goals with
more than the account holds are said to be, and nothing is settled for him).
"""

import re
from decimal import Decimal

import pytest

from app.extensions import db
from tests._companions import text_of
from tests._dropdowns import read_dropdowns
from tests._form_controls import rendered_form_controls
from tests._goal_splits import a_goal, a_named_goal
from tests._test_helpers import create_savings_account

_BAR = '<div class="goal-acct">'
_OVER = '<div class="goals-over">'


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A savings account of $900.00."""
    account = create_savings_account(seed_user, db.session, "Savings", Decimal("900.00"))
    db.session.commit()
    return account


def _section(client):
    """The goals of the savings page, as HTML."""
    page = client.get("/savings").text
    return page.partition('<div class="savings-goals">')[2].partition("</section>")[0]


def _widths(section):
    """The width of each stretch of the bar, of 100, in the order drawn."""
    drawn = section.partition('<div class="goal-acct__bar"')[2].partition("</div>")[0]
    return re.findall(r'data-progress-pct="([\d.]+)"', drawn)


class TestAnAccountInParts:
    """One bar over the cards of the goals that share an account."""

    def test_two_goals(self, auth_client, savings):
        """Trip has $225.00 of the $900.00, a quarter, and is drawn first, though made second."""
        a_goal(savings, "Emergency")
        a_named_goal(savings, "Trip", "225.00")
        db.session.commit()

        section = _section(auth_client)

        assert section.count(_BAR) == 1 and _OVER not in section
        assert (
            "Savings $900.00 Trip $225.00 Emergency (everything else) $675.00 Move money"
        ) in text_of(section)
        assert _widths(section) == ["25.00", "75.00"]
        # The bar names the account, so the two cards under it do not.
        assert section.count("Savings") == 1

    def test_money_in_no_goal(self, auth_client, savings):
        """One goal without the rest: $675.00 is in none, and says so."""
        a_named_goal(savings, "Trip", "225.00")
        db.session.commit()

        assert "Savings $900.00 Trip $225.00 No goal $675.00 Move money" in text_of(
            _section(auth_client)
        )

    def test_a_goal_alone_keeps_its_card(self, auth_client, savings):
        """No bar, and the card names its account as it did."""
        a_goal(savings, "Emergency")
        db.session.commit()

        section = _section(auth_client)

        assert _BAR not in section and "Move money" not in section
        assert '<small class="text-muted">Savings</small>' in section

    def test_each_account_has_its_own(self, auth_client, seed_user, savings):
        """Goals made in turn on two accounts are drawn account by account."""
        other = create_savings_account(seed_user, db.session, "Other", Decimal("50.00"))
        for account, name, put_in in (
            (savings, "Trip", "225.00"), (other, "Boat", "10.00"), (savings, "Roof", "75.00"),
        ):
            a_named_goal(account, name, put_in)
        db.session.commit()

        section = _section(auth_client)

        assert section.count(_BAR) == 2
        assert re.findall(r"<h[36][^>]*>(?:<i [^>]*></i> )?([^<]+)</h", section) == [
            "Savings", "Trip", "Roof", "Other", "Boat",
        ]


class TestMoreThanTheAccountHolds:
    """$1,000.00 for the trip in an account of $900.00: the rest is -100.00."""

    @pytest.fixture(name="goals")
    def _goals(self, savings):
        """Emergency with the rest, and Trip with $1,000.00."""
        goals = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "1000.00")
        db.session.commit()
        return goals

    @pytest.mark.usefixtures("goals")
    def test_the_savings_page_says_so(self, auth_client):
        """And draws the bar of what there is: all of it the trip's."""
        section = _section(auth_client)

        assert (
            "Your goals have $100.00 more than this account holds. Move money out of a goal to "
            "settle it."
        ) in text_of(section)
        assert "Emergency (everything else) -$100.00" in text_of(section)
        assert _widths(section) == ["100.00"]

    @pytest.mark.usefixtures("goals")
    def test_the_dashboard_says_so_once(self, auth_client):
        """Naming the account, which nothing near it does."""
        page = auth_client.get("/dashboard").text

        assert page.count(_OVER) == 1
        assert "Your goals have $100.00 more than Savings holds." in text_of(page)

    def test_with_room_the_dashboard_does_not(self, auth_client, goals):
        """$900.00 of $900.00 is all of it, and no more."""
        goals[1].put_in_by_hand = Decimal("900.00")
        db.session.commit()

        assert _OVER not in auth_client.get("/dashboard").text

    def test_the_form_opens_on_what_settles_it(self, auth_client, savings, goals):
        """Out of the trip, into the one below zero; posted as drawn, but for the amount."""
        rest, trip = goals
        door = f"/savings/accounts/{savings.id}/goal-money"
        form = rendered_form_controls(auth_client.get("/savings").text, door)
        assert (form["from_goal_id"], form["to_goal_id"]) == ([str(trip.id)], [str(rest.id)])

        shown = auth_client.post(door, data=form | {"amount": ["100.00"]}, follow_redirects=True)

        assert "Moved $100.00 between the goals of Savings." in shown.text
        assert _OVER not in shown.text
        assert "Trip $900.00 Emergency (everything else) $0.00" in text_of(shown.text)

    def test_a_second_press_of_move_moves_nothing_more(self, auth_client, savings, goals):
        """The form is older than the goals once its first press is answered."""
        door = f"/savings/accounts/{savings.id}/goal-money"
        form = rendered_form_controls(auth_client.get("/savings").text, door)
        for answer in ("Moved $100.00", "changed after this page was opened"):
            assert answer in auth_client.post(
                door, data=form | {"amount": ["100.00"]}, follow_redirects=True,
            ).text

        db.session.refresh(goals[1])
        assert goals[1].put_in_by_hand == Decimal("900.00")


def test_what_the_move_form_opens_on(auth_client, savings):
    """With every goal above zero it is out of the goal with the rest, into the first other."""
    rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "225.00")
    a_named_goal(savings, "Roof")
    db.session.commit()

    form = rendered_form_controls(
        auth_client.get("/savings").text, f"/savings/accounts/{savings.id}/goal-money",
    )

    assert (form["from_goal_id"], form["to_goal_id"]) == ([str(rest.id)], [str(trip.id)])


def test_the_lists_of_goals_read_a_to_z(auth_client, savings):
    """Whatever the capitals and the bar's order, under the choice no goal has (step#6377)."""
    for name in ("Trip", "roof", "Boat"):
        a_named_goal(savings, name, "100.00")
    db.session.commit()

    lists = read_dropdowns(_section(auth_client)).dropdowns

    assert [(box.name, box.words, box.opens_on) for box in lists] == [
        ("from_goal_id", ["No goal", "Boat", "roof", "Trip"], "No goal"),
        ("to_goal_id", ["No goal", "Boat", "roof", "Trip"], "Trip"),
    ]


def test_money_in_no_goal_is_given_to_one(auth_client, savings):
    """The empty choice is what no goal has."""
    trip = a_named_goal(savings, "Trip", "225.00")
    db.session.commit()
    door = f"/savings/accounts/{savings.id}/goal-money"
    form = rendered_form_controls(auth_client.get("/savings").text, door)
    assert (form["from_goal_id"], form["to_goal_id"]) == ([""], [str(trip.id)])

    shown = auth_client.post(door, data=form | {"amount": ["675.00"]}, follow_redirects=True)

    assert "Moved $675.00 between the goals of Savings." in shown.text
    assert _BAR not in shown.text
