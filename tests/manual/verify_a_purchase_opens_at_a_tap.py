"""Open, change and delete a purchase with a thumb, in a real browser.

step#6659 (ruling#7416).  On a phone the whole purchase is its pencil's press area and Delete is in
the form it opens; a computer keeps the pencil and the X.  Which of the two a page is, how large a
press area comes out, what it covers and what a tap on it does are the stylesheet's, so only a
browser shows them: ``tests/test_routes/test_a_purchase_opens_at_a_tap.py`` holds what is drawn and
what each press sends.

The list is the companion's page's, graded on a phone at 390 and 360 pixels and on a computer.  The
owner's purchases are in the item's window (``verify_an_envelopes_window.py``).

The browser talks to the app in-process (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_purchase_opens_at_a_tap.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal

import pytest
from playwright.sync_api import Locator

from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._cards import add_card
from tests._events import bought, purchases_of
from tests._test_helpers import current_pay_period, generate_row_of, make_expense_template
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.manual._app_window import (
    PHONES,
    AppWindow,
    in_view,
    pressed,
    too_small,
)

#: A store as long as the longest on record, 33 letters: it wraps on a narrow phone.
_LONG_STORE = "Farmers market stand by the river"

#: A change to an open purchase, by each kind of control its form has.
_CHANGES = {
    "typed": lambda form: form.locator('[name="description"]').fill("Kroger Fuel"),
    "picked": lambda form: form.locator('[name="direction"]').select_option("refund"),
    "ticked": lambda form: form.locator(".form-check-label").tap(),
}


class Purchases(AppWindow):
    """The purchase list of a companion's page in one browser window."""

    def show(self, envelope: Transaction) -> None:
        """Open the page and *envelope*'s list on it."""
        self.visit("/companion")
        self.page.locator(f'[data-mobile-txn-id="{envelope.id}"]').first.click()
        self.settle()

    @property
    def list(self) -> Locator:
        """The list on the screen."""
        return self.page.locator('.mobile-card-expansion.show [id^="entry-list-"]')

    def row(self, store: str) -> Locator:
        """*store*'s purchase in the list."""
        return self.list.locator(".purchase", has_text=store)

    @property
    def form(self) -> Locator:
        """What the open purchase shows in its row's place."""
        return self.list.locator(".purchase-edit")

    def tap(self, target: Locator, position: "dict[str, float] | None" = None) -> None:
        """Tap *target*, at *position* in it, and wait for what follows."""
        target.tap(position=position)
        self.settle()

    def tap_the_store(self, store: str) -> None:
        """Tap *store*'s name, the far end of its row from the pencil, wherever it lands."""
        self.row(store).scroll_into_view_if_needed()
        at = self.row(store).locator(".text-break").bounding_box()
        self.page.touchscreen.tap(at["x"] + 20, at["y"] + at["height"] / 2)
        self.settle()

    def stores(self) -> list[str]:
        """The store of each purchase the list shows closed, in its order."""
        names = self.list.locator(".purchase .text-break").all_inner_texts()
        return [name.strip() for name in names]

    def pressed(self) -> list[dict]:
        """Each control of the list but the add form's, and where a tap reaches it."""
        return pressed(self.list, but=".purchase-form")


@pytest.fixture(name="groceries")
def _groceries(request, seed_user) -> Transaction:
    """Kroger on checking, a long-named store on Visa bought before the paycheck, and Aldi."""
    request.getfixturevalue("seed_periods_today")
    request.getfixturevalue("seed_companion")
    visa = add_card(seed_user)
    row = generate_row_of(
        make_expense_template(
            db.session, seed_user, amount="500.00", name="Groceries", is_envelope=True,
            companion_visible=True,
        ),
        current_pay_period(seed_user["user"].id),
    )
    db.session.commit()
    today = display_today()
    bought(row, Decimal("12.34"), today, description="Kroger")
    bought(
        row, Decimal("1204.50"), today - timedelta(days=40), account=visa,
        description=_LONG_STORE,
    )
    bought(row, Decimal("5.00"), today, description="Aldi")
    db.session.commit()
    return row


@pytest.fixture(name="shown")
def _shown(a_page, app, groceries) -> Callable[..., Purchases]:
    """Show Groceries' purchases: ``shown(360)``, or ``shown("computer")``."""
    def show(size: "str | int") -> Purchases:
        purchases = Purchases(a_page(size), sign_in_seed_companion(app))
        purchases.show(groceries)
        return purchases

    return show


def _amounts(envelope: Transaction) -> dict[str, Decimal]:
    """What each purchase of *envelope* cost, by its store, as stored now."""
    db.session.expire_all()
    return {one.description: one.amount for one in purchases_of(envelope)}


@pytest.mark.parametrize("width", PHONES)
class TestAThumbOnAPhone:
    """At each width a phone draws the list."""

    @pytest.mark.parametrize("opened", [False, True], ids=["closed", "open"])
    def test_a_tap_reaches_each_control_over_a_thumbs_width(self, shown, width, opened):
        """The card's own add form, above the list, is step#7082's and is not graded here."""
        purchases = shown(width)
        if opened:
            purchases.tap_the_store("Kroger")

        controls = purchases.pressed()

        assert controls
        assert not too_small(controls)
        assert purchases.page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def test_what_a_tap_opens_is_on_the_screen(self, shown, width):
        """From a row at the screen's foot, its form was drawn below the edge."""
        purchases = shown(width)
        purchases.row("Kroger").evaluate(
            "(row) => row.scrollIntoView({block: 'end', behavior: 'instant'})")

        purchases.tap_the_store("Kroger")

        assert in_view(purchases.form)

    def test_a_tap_on_the_store_opens_it_and_save_saves_it(self, shown, groceries, width):
        """The farthest from the pencil a finger can land."""
        purchases = shown(width)

        purchases.tap_the_store("Aldi")
        purchases.form.locator('[name="amount"]').fill("6.00")
        purchases.tap(purchases.form.get_by_role("button", name="Save"))

        assert _amounts(groceries)["Aldi"] == Decimal("6.00")
        assert sorted(purchases.stores()) == sorted(["Kroger", _LONG_STORE, "Aldi"])

    def test_a_tap_on_another_opens_it_where_nothing_was_changed(self, shown, width):
        """A thumb that opened the wrong one goes on to the right one (ruling#7433)."""
        purchases = shown(width)

        purchases.tap_the_store(_LONG_STORE)
        purchases.tap_the_store("Aldi")

        assert purchases.form.locator('[name="description"]').input_value() == "Aldi"

    @pytest.mark.parametrize("change", _CHANGES)
    def test_a_changed_one_stays_open_and_says_why(self, shown, width, change):
        """Nothing typed or picked is lost; once Cancel is pressed, the other opens."""
        purchases = shown(width)
        store = purchases.form.locator('[name="description"]')
        why = purchases.form.get_by_text("Save or Cancel this one first.")

        purchases.tap_the_store("Kroger")
        assert not why.is_visible()
        _CHANGES[change](purchases.form)
        purchases.tap_the_store("Aldi")
        assert store.input_value().startswith("Kroger")
        assert in_view(why)

        purchases.tap(purchases.form.get_by_role("button", name="Cancel"))
        purchases.tap_the_store("Aldi")
        assert store.input_value() == "Aldi"

    def test_delete_asks_and_then_deletes(self, shown, groceries, width):
        """It is the one way to delete a purchase on a phone: the X is not there."""
        purchases = shown(width)
        assert not purchases.list.locator("[hx-delete]:visible").count()

        purchases.tap_the_store("Kroger")
        purchases.tap(purchases.form.get_by_role("button", name="Delete this purchase"))
        assert "Kroger" in _amounts(groceries), "it asks first"
        purchases.tap(purchases.page.locator("#confirmModalYes"))

        assert set(_amounts(groceries)) == {_LONG_STORE, "Aldi"}
        assert sorted(purchases.stores()) == sorted([_LONG_STORE, "Aldi"])


def test_a_computers_pencil_opens_another_over_a_changed_one(shown):
    """The companion's page holds a phone's press alone (ruling#7416: a computer stays as is)."""
    computer = shown("computer")

    computer.row("Kroger").get_by_role("button", name="Edit entry").click()
    computer.settle()
    computer.form.locator('[name="description"]').fill("Kroger Fuel")
    computer.row("Aldi").get_by_role("button", name="Edit entry").click()
    computer.settle()

    assert computer.form.locator('[name="description"]').input_value() == "Aldi"


def test_a_computer_keeps_the_pencil_and_the_x(shown, groceries):
    """Its row is no button, its form ends in the tick and the cross, and the X deletes."""
    computer = shown("computer")

    computer.row("Kroger").locator(".text-break").click()
    computer.settle()
    assert not computer.form.count()

    computer.row("Kroger").get_by_role("button", name="Edit entry").click()
    computer.settle()
    assert computer.form.get_by_role("button", name="Save").is_visible()
    assert not computer.form.get_by_role("button", name="Delete this purchase").count()
    assert computer.row("Aldi").get_by_role("button", name="Edit entry").is_visible()

    computer.row("Aldi").get_by_role("button", name="Delete entry").click()
    computer.settle()
    computer.page.locator("#confirmModalYes").click()
    computer.settle()
    assert set(_amounts(groceries)) == {"Kroger", _LONG_STORE}
