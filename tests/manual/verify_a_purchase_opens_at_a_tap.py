"""Open, change and delete a purchase with a thumb, in a real browser.

step#6659 (ruling#7416).  On a phone the whole purchase is its pencil's press area and Delete is in
the form it opens; a computer keeps the pencil and the X.  Which of the two a page is, how large a
press area comes out, what it covers and what a tap on it does are the stylesheet's, so only a
browser shows them: ``tests/test_routes/test_a_purchase_opens_at_a_tap.py`` holds what is drawn and
what each press sends.

A phone is graded at 390 and 360 pixels in each place that draws the list: the card on the owner's
grid and the companion's page, which a computer is graded on too.  The owner's window has a list of
its own (``verify_an_envelopes_window.py``).

The browser talks to the app in-process (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_purchase_opens_at_a_tap.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable, Iterator
from datetime import timedelta
from decimal import Decimal
from typing import NamedTuple

import pytest
from playwright.sync_api import Browser, Locator

from app.extensions import db
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._cards import add_card
from tests._events import Event, bought, matched, purchases_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import current_pay_period, generate_row_of, make_expense_template
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.manual._app_window import (
    COMPUTER,
    PHONES,
    AppWindow,
    chromium,
    in_view,
    pressed,
    too_small,
)

#: Where a phone draws the list.
PLACES = ("card", "companion")

#: A store as long as the longest on record, 33 letters: it wraps on a narrow phone.
_LONG_STORE = "Farmers market stand by the river"

#: A change to an open purchase, by each kind of control its form has.
_CHANGES = {
    "typed": lambda form: form.locator('[name="description"]').fill("Kroger Fuel"),
    "picked": lambda form: form.locator('[name="direction"]').select_option("refund"),
    "ticked": lambda form: form.locator(".form-check-label").tap(),
}


class World(NamedTuple):
    """An envelope and three purchases in it."""

    groceries: Transaction
    kroger: Event
    market: Event
    aldi: Event


class Purchases(AppWindow):
    """The purchase list in one browser window, wherever that window draws it."""

    def __init__(self, page, client, place: str) -> None:
        """Answer *page* by *client*; the list is the one *place* draws."""
        super().__init__(page, client)
        self.place = place

    def show(self, envelope: Transaction) -> None:
        """Open the page and *envelope*'s list on it."""
        self.visit("/grid" if self.place == "card" else "/companion")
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


@pytest.fixture(name="world")
def _world(request, seed_user) -> World:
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
    made = World(
        row,
        bought(row, Decimal("12.34"), today, description="Kroger"),
        bought(row, Decimal("1204.50"), today - timedelta(days=40), account=visa,
               description=_LONG_STORE),
        bought(row, Decimal("5.00"), today, description="Aldi"),
    )
    db.session.commit()
    return made


@pytest.fixture(name="browser", scope="module")
def _browser() -> Iterator[Browser]:
    """One Chromium for the module, each case in a window of its own."""
    with chromium() as browser:
        yield browser


@pytest.fixture(name="shown")
def _shown(app, browser, auth_client, world) -> Iterator[Callable[..., Purchases]]:
    """Show Groceries' purchases: ``shown("card", 360)``, or ``shown("computer")``."""
    windows = []

    def show(place: str, width: int = 390) -> Purchases:
        phone = {"viewport": PHONES[width], "has_touch": True, "is_mobile": True}
        window = browser.new_context(**({"viewport": COMPUTER} if place == "computer" else phone))
        windows.append(window)
        client = auth_client if place == "card" else sign_in_seed_companion(app)
        purchases = Purchases(window.new_page(), client, place)
        purchases.show(world.groceries)
        return purchases

    yield show
    for window in windows:
        window.close()


def _amounts(envelope: Transaction) -> dict[str, Decimal]:
    """What each purchase of *envelope* cost, by its store, as stored now."""
    db.session.expire_all()
    return {one.description: one.amount for one in purchases_of(envelope)}


@pytest.mark.parametrize("width", PHONES)
@pytest.mark.parametrize("place", PLACES)
class TestAThumbOnAPhone:
    """Each place a phone draws the list, at each width."""

    @pytest.mark.parametrize("opened", [False, True], ids=["closed", "open"])
    def test_a_tap_reaches_each_control_over_a_thumbs_width(self, shown, place, width, opened):
        """The card's own add form, above the list, is step#7082's and is not graded here."""
        purchases = shown(place, width)
        if opened:
            purchases.tap_the_store("Kroger")

        controls = purchases.pressed()

        assert controls
        assert not too_small(controls)
        assert purchases.page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def test_what_a_tap_opens_is_on_the_screen(self, shown, place, width):
        """From a row at the screen's foot, its form was drawn below the edge."""
        purchases = shown(place, width)
        purchases.row("Kroger").evaluate(
            "(row) => row.scrollIntoView({block: 'end', behavior: 'instant'})")

        purchases.tap_the_store("Kroger")

        assert in_view(purchases.form)

    def test_a_tap_on_the_store_opens_it_and_save_saves_it(self, shown, world, place, width):
        """The farthest from the pencil a finger can land."""
        purchases = shown(place, width)

        purchases.tap_the_store("Aldi")
        purchases.form.locator('[name="amount"]').fill("6.00")
        purchases.tap(purchases.form.get_by_role("button", name="Save"))

        assert _amounts(world.groceries)["Aldi"] == Decimal("6.00")
        assert sorted(purchases.stores()) == sorted(["Kroger", _LONG_STORE, "Aldi"])

    def test_a_tap_on_another_opens_it_where_nothing_was_changed(self, shown, place, width):
        """A thumb that opened the wrong one goes on to the right one (ruling#7433)."""
        purchases = shown(place, width)

        purchases.tap_the_store(_LONG_STORE)
        purchases.tap_the_store("Aldi")

        assert purchases.form.locator('[name="description"]').input_value() == "Aldi"

    @pytest.mark.parametrize("change", _CHANGES)
    def test_a_changed_one_stays_open_and_says_why(self, shown, place, width, change):
        """Nothing typed or picked is lost; once Cancel is pressed, the other opens."""
        purchases = shown(place, width)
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

    def test_delete_asks_and_then_deletes(self, shown, world, place, width):
        """It is the one way to delete a purchase on a phone: the X is not there."""
        purchases = shown(place, width)
        assert not purchases.list.locator("[hx-delete]:visible").count()

        purchases.tap_the_store("Kroger")
        purchases.tap(purchases.form.get_by_role("button", name="Delete this purchase"))
        assert "Kroger" in _amounts(world.groceries), "it asks first"
        purchases.tap(purchases.page.locator("#confirmModalYes"))

        assert set(_amounts(world.groceries)) == {_LONG_STORE, "Aldi"}
        assert sorted(purchases.stores()) == sorted([_LONG_STORE, "Aldi"])


@pytest.fixture(name="one_line")
def _one_line(seed_user, world) -> None:
    """Kroger and Aldi share a bank line of $17.34, so neither can be deleted."""
    matched(
        a_bank_line(
            seed_user, an_import(seed_user), amount="-17.34", posted_on=display_today(),
            description="TWO THINGS",
        ),
        world.kroger, world.aldi,
    )
    db.session.commit()


@pytest.mark.usefixtures("one_line")
def test_a_purchase_that_shares_its_line_leads_to_the_match_once_open(shown):
    """The row is one press, with no link in it; the form it opens holds the link."""
    purchases = shown("card")
    assert not too_small(purchases.pressed())
    assert not purchases.list.locator(".purchase a:visible").count()

    purchases.tap_the_store("Kroger")
    purchases.form.get_by_role("link", name="undo the match").tap()

    purchases.page.wait_for_url("**#act-*")


def test_a_computers_pencil_opens_another_over_a_changed_one(shown):
    """The companion's page holds a phone's press alone (ruling#7416: a computer stays as is)."""
    computer = shown("computer")

    computer.row("Kroger").get_by_role("button", name="Edit entry").click()
    computer.settle()
    computer.form.locator('[name="description"]').fill("Kroger Fuel")
    computer.row("Aldi").get_by_role("button", name="Edit entry").click()
    computer.settle()

    assert computer.form.locator('[name="description"]').input_value() == "Aldi"


def test_a_computer_keeps_the_pencil_and_the_x(shown, world):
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
    assert set(_amounts(world.groceries)) == {"Kroger", _LONG_STORE}
