"""Open, change and delete a purchase with a thumb, in a real browser.

step#6659 (ruling#7416).  On a phone the whole purchase is its pencil's press area and Delete is in
the form it opens; a computer keeps the pencil and the X.  Which of the two a page is, how large a
press area comes out, what it covers and what a tap on it does are the stylesheet's, so only a
browser shows them: ``tests/test_routes/test_a_purchase_opens_at_a_tap.py`` holds what is drawn and
what each press sends.

A phone is graded at 390 and 360 pixels in each place that draws the list: the card on the owner's
grid, the sheet Open Full brings up, and the companion's page.

The browser talks to the app in-process (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_purchase_opens_at_a_tap.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable, Iterator
from datetime import timedelta
from decimal import Decimal
from itertools import combinations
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
from tests.manual._app_window import COMPUTER, AppWindow, chromium

#: The least a thumb needs each way (WCAG 2.5.5, Apple's guidelines).
THUMB = 44

#: A phone upright, a common one and the narrowest the app is drawn for.
PHONES = {390: {"width": 390, "height": 844}, 360: {"width": 360, "height": 740}}

#: Where a phone draws the list.
PLACES = ("card", "sheet", "companion")

#: A store as long as the longest on record, 33 letters: it wraps on a narrow phone.
_LONG_STORE = "Farmers market stand by the river"

#: Each thing in the list a finger can press or type in, and where: a stretched button's area is
#: its row, a tick's is its box and its label, and what is not drawn is left out.
_PRESSED = """(list) => {
    const box = (r) => ({left: r.left, top: r.top, right: r.right, bottom: r.bottom});
    const drawn = (e) => e.checkVisibility({visibilityProperty: true});
    const area = (e) => {
        if (getComputedStyle(e, '::after').position === 'absolute') {
            return box(e.closest('.purchase').getBoundingClientRect());
        }
        if (e.type !== 'checkbox') return box(e.getBoundingClientRect());
        return box(e.closest('.form-check').getBoundingClientRect());
    };
    return Array.from(list.querySelectorAll('button, input:not([type=hidden]), select'))
        .filter((e) => drawn(e) && !e.closest('.purchase-form'))
        .map((e) => ({
            what: e.ariaLabel || e.name || e.textContent.trim() || e.className, ...area(e),
        }));
}"""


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
        self.visit("/companion" if self.place == "companion" else "/grid")
        if self.place == "computer":
            self.page.locator(f"#txn-cell-{envelope.id} .txn-open").click()
        else:
            self.page.locator(f'[data-mobile-txn-id="{envelope.id}"]').first.tap()
        self.settle()
        if self.place == "sheet":
            self.page.locator(f'.txn-expand-btn[data-txn-id="{envelope.id}"]:visible').tap()
            self.settle()

    @property
    def list(self) -> Locator:
        """The list on the screen; the card under an open sheet draws one of its own."""
        bare = self.place in ("sheet", "computer")
        return self.page.locator(
            '.txn-full-edit-popover [id^="entry-list-"]' if bare
            else '.mobile-card-expansion.show [id^="entry-list-"]')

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
        """Each control of the list and its press area."""
        return self.list.evaluate(_PRESSED)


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
    """Show Groceries' purchases: ``shown("sheet", 360)``, or ``shown("computer")``."""
    windows = []

    def show(place: str, width: int = 390) -> Purchases:
        phone = {"viewport": PHONES[width], "has_touch": True, "is_mobile": True}
        window = browser.new_context(**({"viewport": COMPUTER} if place == "computer" else phone))
        windows.append(window)
        client = sign_in_seed_companion(app) if place == "companion" else auth_client
        purchases = Purchases(window.new_page(), client, place)
        purchases.show(world.groceries)
        return purchases

    yield show
    for window in windows:
        window.close()


def _overlaps(one: dict, other: dict) -> bool:
    """Whether two press areas share any of the screen, a touching edge aside."""
    return (
        min(one["right"], other["right"]) - max(one["left"], other["left"]) > 0.5
        and min(one["bottom"], other["bottom"]) - max(one["top"], other["top"]) > 0.5
    )


def _amounts(envelope: Transaction) -> dict[str, Decimal]:
    """What each purchase of *envelope* cost, by its store, as stored now."""
    db.session.expire_all()
    return {one.description: one.amount for one in purchases_of(envelope)}


@pytest.mark.parametrize("width", PHONES)
@pytest.mark.parametrize("place", PLACES)
class TestAThumbOnAPhone:
    """Each place a phone draws the list, at each width."""

    @pytest.mark.parametrize("opened", [False, True], ids=["closed", "open"])
    def test_each_press_area_fits_a_thumb_and_no_two_overlap(self, shown, place, width, opened):
        """The card's own add form, above the list, is step#7082's and is not graded here."""
        purchases = shown(place, width)
        if opened:
            purchases.tap_the_store("Kroger")

        pressed = purchases.pressed()

        assert pressed
        assert not [
            one for one in pressed
            if one["right"] - one["left"] < THUMB or one["bottom"] - one["top"] < THUMB
        ]
        assert not [
            (one["what"], other["what"]) for one, other in combinations(pressed, 2)
            if _overlaps(one, other)
        ]
        assert purchases.page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def test_a_tap_on_the_store_opens_it_and_save_saves_it(self, shown, world, place, width):
        """The farthest from the pencil a finger can land."""
        purchases = shown(place, width)

        purchases.tap_the_store("Aldi")
        purchases.form.locator('[name="amount"]').fill("6.00")
        purchases.tap(purchases.form.get_by_role("button", name="Save"))

        assert _amounts(world.groceries)["Aldi"] == Decimal("6.00")
        assert sorted(purchases.stores()) == sorted(["Kroger", _LONG_STORE, "Aldi"])

    def test_another_purchase_waits_for_the_open_one(self, shown, place, width):
        """What was typed stands after a tap on another; once Cancel is pressed, it opens."""
        purchases = shown(place, width)
        store = purchases.form.locator('[name="description"]')

        purchases.tap_the_store("Kroger")
        store.fill("Kroger Fuel")
        purchases.tap_the_store("Aldi")
        assert store.input_value() == "Kroger Fuel"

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


@pytest.mark.parametrize("place", ["card", "sheet"])
def test_the_link_in_a_row_still_leads_to_the_match(shown, seed_user, world, place):
    """Kroger and Aldi share a bank line: the row opens, and the link in it goes to the match."""
    matched(
        a_bank_line(
            seed_user, an_import(seed_user), amount="-17.34", posted_on=display_today(),
            description="TWO THINGS",
        ),
        world.kroger, world.aldi,
    )
    db.session.commit()
    purchases = shown(place)

    purchases.tap(purchases.row("Kroger").get_by_role("link", name="undo the match"))

    assert "#act-" in purchases.page.url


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
