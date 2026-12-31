"""Pick which goal a transfer is for in a real browser, split it, and see what is shown and saved.

step#7072 (ruling#7655, ruling#7676).  The transfer form draws a box for each account that has
more than one goal, and ``goal_box.js`` shows the chosen account's; "Split it between goals" opens
an amount for each goal, on the form and in the popup.  What is out of view is turned off, so it
posts nothing and holds up no save.  A repeat's form lists each change of its goals still to come,
and there gives the goals a day of their own to start.  pytest reads every box as drawn, so only a
browser shows which is in view, what it posts, and what the browser's Back leaves.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_which_goal_a_transfer_is_for.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from playwright.sync_api import Locator

from app.extensions import db
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.utils.dates import display_today
from tests._goal_splits import a_goal, a_named_goal, parts_by_name
from tests._recurring_items import repeating_transfer
from tests._test_helpers import create_savings_account
from tests.manual._app_window import COMPUTER, AppWindow, chromium
from tests.oracles.recurrence_baseline import MONTHLY

#: A phone upright, the narrowest the app is drawn for.
_PHONE = {"width": 360, "height": 740}

#: The least a control a finger presses is tall (``grid.css``, the popup's touch targets).
_TOUCH = 44


class TransferPage(AppWindow):
    """A page holding a goal box, the form's or a popup's."""

    def in_view(self) -> list[str]:
        """What each box in view asks, then the words of what stands beside each amount in view."""
        shown = self.page.locator("[data-goal-box]:visible")
        return [
            *shown.locator("> label").all_inner_texts(),
            *shown.locator(".goal-parts__goal:visible > :first-child").all_inner_texts(),
        ]

    def picks(self, goal: str) -> None:
        """Pick *goal* in the one box in view."""
        self.page.locator("[data-goal-pick]:visible").select_option(label=goal)

    def types(self, goal: str, amount: str) -> None:
        """Type *amount* for *goal*."""
        self._amount(goal).fill(amount)

    def typed(self, goal: str) -> str:
        """What *goal*'s amount in view holds."""
        return self._amount(goal).input_value()

    def _amount(self, goal: str) -> Locator:
        """The amount in view for *goal*."""
        return self.page.locator(".goal-parts__goal:visible", has_text=goal).locator("input")

    def sends_none_of_it_from_what_is_hidden(self) -> bool:
        """Whether every control of a box, or of its amounts, that is out of view is off."""
        return self.page.evaluate("""() => [...document.querySelectorAll(
            '[data-goal-box] select, [data-goal-box] input'
        )].every((one) => one.closest('.d-none') === null || one.matches(':disabled'))""")

    def opens(self, xfer: Transfer) -> None:
        """Open *xfer*'s window from the budget page, by its cell or its card, then Edit."""
        self.visit("/grid")
        if self.page.viewport_size == COMPUTER:
            self.page.locator(f'.grid-table [data-xfer-id="{xfer.id}"]:visible').first.click()
        else:
            self.page.locator(f'[data-mobile-leg^="{xfer.id}-"]:visible').first.click()
            self.page.wait_for_timeout(500)
            self.page.locator(f'.txn-expand-btn[data-xfer-id="{xfer.id}"]:visible').first.click()
        self.page.locator("#txn-popover button:visible", has_text="Edit").click()
        self.settle()

    def heights(self) -> list[float]:
        """How tall each control of the boxes in view is drawn."""
        return self.page.evaluate("""() => [...document.querySelectorAll(
            '[data-goal-box] select, [data-goal-box] input:not([type=hidden])'
        )].map((one) => one.getBoundingClientRect().height).filter((tall) => tall > 0)""")

    def spills(self) -> list[str]:
        """What of the boxes in view is drawn past the edge of the page or of the box it is in."""
        return self.page.evaluate("""() => {
            const wide = document.documentElement.clientWidth;
            return [...document.querySelectorAll('[data-goal-box] *')].filter((one) => {
                const at = one.getBoundingClientRect();
                const box = one.closest('[data-goal-box]').getBoundingClientRect();
                return at.width > 1 && (at.right > wide || at.right > box.right + 1);
            }).map((one) => one.outerHTML.slice(0, 80));
        }""")


@pytest.fixture(name="made")
def _made(request, seed_user):
    """Savings, shared by Emergency Fund, Homeschool and Roof; Trips by Maine and Beach; Other."""
    request.getfixturevalue("seed_periods_today")
    savings, trips, other = (
        create_savings_account(seed_user, db.session, name, Decimal("900.00"))
        for name in ("Savings", "Trips", "Other")
    )
    made = SimpleNamespace(
        checking=seed_user["account"], savings=savings, trips=trips, other=other,
        emergency=a_goal(savings, "Emergency Fund"), maine=a_goal(trips, "Maine"),
    )
    for account, name in ((savings, "Homeschool"), (savings, "Roof"), (trips, "Beach")):
        a_named_goal(account, name)
    db.session.commit()
    return made


@pytest.fixture(name="form", params=[COMPUTER, _PHONE], ids=["computer", "phone"])
def _form(request, auth_client) -> Iterator[TransferPage]:
    """The app in one browser window."""
    with chromium() as browser:
        yield TransferPage(browser.new_page(viewport=request.param), auth_client)


_FOR, _FROM = "Which goal is it for?", "Which goal does it come out of?"
_AMOUNTS = ["Homeschool", "Roof", "Emergency Fund"]


def _choose(form, side, account):
    """Choose *account* in the form's *side* list."""
    form.page.select_option(f"#{side}_account_id", str(account.id))


def _created(form):
    """Fill what else the form asks for, press Create, and return what it made."""
    form.page.fill("#name", "To Savings")
    form.page.fill("#amount", "250.00")
    form.page.click("button[type=submit]:has-text('Create')")
    form.settle()
    db.session.expire_all()
    return db.session.query(TransferTemplate).filter_by(name="To Savings").one()


def test_the_box_follows_the_account(form, made):
    """Each account's own goals; none for an account with none; one a side where both have some."""
    form.visit("/transfers/new")
    assert not form.in_view() and form.sends_none_of_it_from_what_is_hidden()

    _choose(form, "to", made.savings)
    assert form.in_view() == [_FOR]
    form.picks("Split it between goals")
    assert form.in_view() == [_FOR, *_AMOUNTS] and not form.spills()

    _choose(form, "to", made.trips)
    assert form.in_view() == [_FOR]
    _choose(form, "to", made.other)
    assert not form.in_view() and form.sends_none_of_it_from_what_is_hidden()

    _choose(form, "from", made.savings)
    _choose(form, "to", made.trips)
    assert form.in_view() == [_FROM, _FOR]


def test_a_split_is_saved(form, made):
    """$50.00 for Homeschool, nothing typed for Roof, and what is left Emergency Fund's."""
    form.visit("/transfers/new")
    _choose(form, "to", made.savings)
    form.picks("Split it between goals")
    form.types("Homeschool", "50.00")

    saved = _created(form)

    assert parts_by_name(saved.to_goal_split_id) == {
        "Homeschool": Decimal("50.00"), "Emergency Fund": None,
    }


def test_an_amount_left_wrong_out_of_view_stops_no_save(form, made):
    """-5 typed for Homeschool, then all of it given to Roof: nobody sees the -5, nor asks."""
    form.visit("/transfers/new")
    _choose(form, "to", made.savings)
    form.picks("Split it between goals")
    form.types("Homeschool", "-5")
    form.picks("Roof")

    assert form.in_view() == [_FOR]
    assert parts_by_name(_created(form).to_goal_split_id) == {"Roof": None}


def test_back_shows_what_was_picked(form, made):
    """The browser puts the account, the split and its amount back with no event."""
    form.visit("/transfers/new")
    _choose(form, "to", made.savings)
    form.picks("Split it between goals")
    form.types("Homeschool", "50.00")
    form.visit("/savings")
    form.page.go_back()
    form.settle()

    assert form.in_view() == [_FOR, *_AMOUNTS]
    assert parts_by_name(_created(form).to_goal_split_id) == {
        "Homeschool": Decimal("50.00"), "Emergency Fund": None,
    }


def test_a_planned_change(form, seed_user, made):
    """$50.00 for Homeschool now, $100.00 planned from 60 days on, then the plan taken back."""
    later = display_today() + timedelta(days=60)
    repeat = repeating_transfer(seed_user, made.savings, "250.00", MONTHLY, "Put by")

    def _edits(homeschool=None, **typed):
        """Open its form, split it with *homeschool* where given, type the rest, and save it."""
        form.visit(f"/transfers/{repeat.id}/edit")
        if homeschool is not None:
            form.picks("Split it between goals")
            form.types("Homeschool", homeschool)
        for control, day in typed.items():
            form.page.locator(f"[name^={control}]:visible").fill(day.isoformat())
        form.page.click("button[type=submit]:has-text('Update')")
        form.settle()

    planned = form.page.locator("[data-goal-box]:visible li")
    _edits("50.00")
    _edits("100.00", effective_from=later)
    form.visit(f"/transfers/{repeat.id}/edit")
    assert planned.all_inner_texts() == [
        f"Planned from {later:%b %-d, %Y}: $100.00 for Homeschool and what is left for "
        "Emergency Fund."
    ]
    assert form.typed("Homeschool") == "50.00"
    assert not form.spills()

    # The account it does not go to has no plan to show, and what is hidden posts nothing.
    _choose(form, "to", made.trips)
    assert not planned.count() and form.sends_none_of_it_from_what_is_hidden()

    _edits(to_goal_starts=later)
    form.visit(f"/transfers/{repeat.id}/edit")
    assert not planned.count()
    assert form.typed("Homeschool") == "50.00"


def test_the_popup(form, made):
    """From the grid, or a phone's card: split there, and drawn split when it is next opened."""
    form.visit("/transfers/new")
    _choose(form, "to", made.savings)
    _created(form)
    xfer = db.session.query(Transfer).one()
    assert parts_by_name(xfer.to_goal_split_id) == {"Emergency Fund": None}

    form.opens(xfer)
    assert form.in_view() == [_FOR]
    form.picks("Split it between goals")
    assert form.in_view() == [_FOR, *_AMOUNTS] and not form.spills()
    if form.page.viewport_size == _PHONE:
        assert min(form.heights()) >= _TOUCH
    form.types("Roof", "75.00")
    form.page.locator("#txn-popover button:visible:has-text('Save')").click()
    form.settle()
    db.session.expire_all()

    assert parts_by_name(xfer.to_goal_split_id) == {
        "Roof": Decimal("75.00"), "Emergency Fund": None,
    }
    form.opens(xfer)
    assert form.in_view() == [_FOR, *_AMOUNTS]
