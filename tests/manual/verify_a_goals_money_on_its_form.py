"""Choose a goal's account in a real browser, and see what the form then says and posts of money.

step#7072.  The goal form draws one block an account saying what choosing it does, and
``goal_mode_toggle.js`` shows the chosen one's: a new goal is asked what it starts with only where
another goal there has the rest, and an edit's box for the rest is turned off while an account the
goal is not on is chosen.  pytest reads every block as drawn, so only a browser shows which one
is in view, what a box turned off posts, and what the browser's Back leaves.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_goals_money_on_its_form.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.extensions import db
from app.models.savings_goal import SavingsGoal
from tests._goal_splits import a_goal, a_named_goal
from tests._test_helpers import LoanSpec, create_loan_account, create_savings_account
from tests.manual._app_window import COMPUTER, AppWindow, chromium

_START = "#starts_with"
_THE_REST = "#takes_the_rest"


class GoalForm(AppWindow):
    """A goal's form, open."""

    def choose(self, account) -> None:
        """Choose *account*."""
        self.page.select_option("#account_id", str(account.id))

    def says(self) -> str:
        """What the form says of the chosen account's money."""
        blocks = self.page.locator("[data-goal-money-of]:visible").all_inner_texts()
        return " ".join(" ".join(blocks).split())

    def shows(self, control: str) -> bool:
        """Whether *control* is in view and can be typed in."""
        box = self.page.locator(control)
        return box.is_visible() and box.is_enabled()


@pytest.fixture(name="made")
def _made(seed_user):
    """Savings, where Emergency has $700.00 of $900.00; an empty Other of $50.00; and a loan."""
    savings, other = (
        create_savings_account(seed_user, db.session, name, Decimal(held))
        for name, held in (("Savings", "900.00"), ("Other", "50.00"))
    )
    loan = create_loan_account(seed_user, db.session, LoanSpec(
        name="Car", principal=Decimal("12000.00"), rate=Decimal("0.00000"), term=24,
    ))
    made = SimpleNamespace(
        savings=savings, other=other, loan=loan, emergency=a_goal(savings, "Emergency"),
        trip=a_named_goal(savings, "Trip", "200.00"),
    )
    db.session.commit()
    return made


@pytest.fixture(name="form")
def _form(auth_client) -> Iterator[GoalForm]:
    """The app in one browser window."""
    with chromium() as browser:
        yield GoalForm(browser.new_page(viewport=COMPUTER), auth_client)


def test_a_new_goal_is_asked_for_a_start_only_where_one_can_be_taken(form, made):
    """And a start typed, then hidden by another account, is not posted."""
    form.visit("/savings/goals/new")

    form.choose(made.savings)
    assert form.shows(_START)
    assert form.says().startswith("Savings has $900.00. This comes out of Emergency, which has")
    form.page.fill(_START, "150.00")

    form.choose(made.loan)
    assert not form.shows(_START) and form.says() == ""
    form.choose(made.other)
    assert not form.shows(_START)
    assert form.says() == "This goal will have everything in Other: $50.00."

    form.page.fill("#name", "Boat")
    form.page.fill("#target_amount", "500.00")
    form.page.click("button[type=submit]:has-text('Create')")
    form.settle()
    boat = db.session.query(SavingsGoal).filter_by(account_id=made.other.id).one()
    assert (boat.takes_the_rest, boat.put_in_by_hand) == (True, Decimal("0.00"))


def test_back_shows_what_the_chosen_account_says(form, made):
    """The browser puts the account back with no event, and the start with it."""
    form.visit("/savings/goals/new")
    form.choose(made.savings)
    form.page.fill(_START, "150.00")
    form.visit("/savings")
    form.page.go_back()
    form.settle()

    assert form.page.locator("#account_id").input_value() == str(made.savings.id)
    assert form.shows(_START) and form.page.locator(_START).input_value() == "150.00"
    assert form.says().startswith("Savings has $900.00.")


def test_the_box_for_the_rest_is_about_the_account_the_goal_is_on(form, made):
    """With another chosen it is out of view and off, and the form says what the goal has there."""
    form.visit(f"/savings/goals/{made.emergency.id}/edit")
    assert form.shows(_THE_REST) and form.page.locator(_THE_REST).is_checked()
    assert form.says() == ""

    form.choose(made.other)
    assert not form.shows(_THE_REST)
    assert form.says() == "This goal will have everything in Other: $50.00."

    form.choose(made.savings)
    assert form.shows(_THE_REST) and form.says() == ""


def test_the_rest_is_handed_over(form, made):
    """Ticked on the other goal, by the browser's own post."""
    form.visit(f"/savings/goals/{made.trip.id}/edit")
    form.page.check(_THE_REST)
    form.page.click("button[type=submit]:has-text('Update')")
    form.settle()

    db.session.expire_all()
    assert (made.trip.takes_the_rest, made.trip.put_in_by_hand) == (True, Decimal("0.00"))
    assert (made.emergency.takes_the_rest, made.emergency.put_in_by_hand) == (
        False, Decimal("700.00"),
    )
