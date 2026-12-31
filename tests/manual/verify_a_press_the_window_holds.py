"""Press a button that pays nothing with a payment's boxes changed, in a real browser.

step#7758.  Behind "Another day or account" stand the day and the account of a payment.  Beside a
press that makes none, "Only change the plan" or a Save, the server refuses either, and a refusal
would shut the window with everything typed in it.  So the script holds the press
(``static/js/popup_form.js``) and the browser says why at the box: only a browser shows whether it
does.  ``tests/test_routes/test_a_day_changed_beside_credit.py`` holds the words and the refusal.

And what a close records is said of the envelope's plan as drawn, so it is not said while another
plan is typed.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_press_the_window_holds.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from datetime import timedelta
from decimal import Decimal

import pytest
from playwright.sync_api import Locator

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._cards import add_savings
from tests._popups import recorded
from tests._test_helpers import add_txn, create_envelope_txn, current_pay_period
from tests.manual._app_window import AppWindow, in_view

SIZES = pytest.mark.parametrize("size", ["computer", 390])


class ItemWindow(AppWindow):
    """The grid in one browser window, with an item's window open over it."""

    def show(self, item: Transaction) -> None:
        """Open the grid, and *item*'s window by its phone's row or its cell's amount."""
        self.visit("/grid")
        self.page.locator(f'[data-txn-id="{item.id}"]:visible').first.click()
        self.settle()

    @property
    def window(self) -> Locator:
        """The window on the screen."""
        return self.page.locator("#txn-popover .item-window")

    def press(self, says: str) -> None:
        """Press the window's button that says *says*, and wait for what follows."""
        self.window.get_by_role("button", name=says, exact=True).click()
        self.settle()

    def saves(self) -> int:
        """How many saves were sent."""
        return sum(one.startswith("PATCH ") for one in self.sent)


@pytest.fixture(name="water")
def _water(seed_user, seed_periods_today) -> Transaction:
    """$61.00 due today from checking, with savings to pay it from."""
    assert seed_periods_today
    add_savings(seed_user, observed_on=display_today() - timedelta(days=10))
    row = add_txn(
        db.session, seed_user, current_pay_period(seed_user["user"].id), "Water", "61.00",
        due_date=display_today(),
    )
    db.session.commit()
    return row


#: Each box: its name, and what is put in it.
_BOXES = {
    "moved_on": lambda box: box.fill((display_today() - timedelta(days=2)).isoformat()),
    "tender_account_id": lambda box: box.select_option(label="Savings"),
}


@SIZES
@pytest.mark.parametrize("name", _BOXES)
def test_a_press_that_pays_nothing_is_held(a_page, auth_client, water, size, name):
    """Nothing is sent, the box says why, and Paid then takes the $64.12 typed and the box."""
    shows = ItemWindow(a_page(size), auth_client)
    shows.show(water)
    shows.window.locator("[data-amount]").fill("64.12")
    shows.press("Another day or account")
    box = shows.window.locator(f'[name="{name}"]')
    _BOXES[name](box)

    shows.press("Only change the plan")

    assert shows.saves() == 0
    assert "Water is not being marked paid" in box.evaluate("(e) => e.validationMessage")
    assert in_view(box)
    assert shows.window.locator("[data-amount]").input_value() == "64.12"

    pays = "Paid from Savings" if name == "tender_account_id" else "Paid from Checking"
    shows.press(pays)

    assert shows.saves() == 1
    assert recorded(water.id)[:2] == (ref_cache.status_id(StatusEnum.DONE), Decimal("64.12"))


@SIZES
def test_the_box_put_back_lets_it_go(a_page, auth_client, water, size):
    """Savings picked and held, then checking again: the plan alone is changed."""
    shows = ItemWindow(a_page(size), auth_client)
    shows.show(water)
    shows.window.locator("[data-amount]").fill("64.12")
    shows.press("Another day or account")
    account = shows.window.locator('[name="tender_account_id"]')
    account.select_option(label="Savings")
    shows.press("Only change the plan")
    assert shows.saves() == 0

    account.select_option(label="Checking")
    shows.press("Only change the plan")

    assert shows.saves() == 1
    assert recorded(water.id)[0] == ref_cache.status_id(StatusEnum.PROJECTED)


@SIZES
def test_a_close_says_nothing_of_a_plan_being_changed(
    a_page, auth_client, seed_user, seed_periods_today, size,
):
    """$120.00 planned and nothing bought; $100.00 typed, and then $120.00 again."""
    assert seed_periods_today
    gas = create_envelope_txn(
        seed_user, db.session, current_pay_period(seed_user["user"].id), "Gas", "120.00",
    )
    db.session.commit()
    shows = ItemWindow(a_page(size), auth_client)
    shows.show(gas)
    says = shows.window.get_by_text("Records the whole $120.00 as spent.")

    shows.press("Close envelope")
    assert says.is_visible()

    shows.press("Edit")
    shows.window.get_by_label("Planned").fill("100.00")
    shows.press("Close envelope")
    assert not says.is_visible()

    shows.press("Edit")
    shows.window.get_by_label("Planned").fill("120")
    shows.press("Close envelope")
    assert says.is_visible()
