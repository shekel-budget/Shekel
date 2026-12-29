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

#: A phone upright: a common one, and a narrow one.
PHONES = {390: {"width": 390, "height": 844}, 360: {"width": 360, "height": 740}}

#: Where a phone draws the list.
PLACES = ("card", "sheet", "companion")

#: A store as long as the longest on record, 33 letters: it wraps on a narrow phone.
_LONG_STORE = "Farmers market stand by the river"

#: How far apart, in pixels, the points are that ask what a tap reaches.
_STEP = 2

#: Each control the list shows, and where a tap reaches it, asked of the page point by point: a
#: stretched button or label is reached where it is stretched to, and one under another is not.
_PRESSED = """(list, step) => {
    const reached = (x, y) => {
        const at = document.elementFromPoint(x, y)?.closest('button, a, input, select, label');
        return at?.control || at;
    };
    return Array.from(list.querySelectorAll('button, input:not([type=hidden]), select'))
        .filter((e) => e.checkVisibility({visibilityProperty: true}))
        .filter((e) => !e.closest('.purchase-form') && !e.disabled)
        .map((e) => {
            e.scrollIntoView({block: 'center', behavior: 'instant'});
            const middle = e.getBoundingClientRect().top + e.offsetHeight / 2;
            const top = Math.max(0, middle - 120), end = Math.min(innerHeight, middle + 120);
            const xs = [], ys = [];
            for (let y = top; y < end; y += step)
                for (let x = 0; x < innerWidth; x += step)
                    if (reached(x, y) === e) { xs.push(x); ys.push(y); }
            return {
                what: e.ariaLabel || e.name || e.textContent.trim() || e.className,
                points: xs.length,
                width: Math.max(...xs) - Math.min(...xs) + step,
                height: Math.max(...ys) - Math.min(...ys) + step,
            };
        });
}"""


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
        self.visit("/companion" if self.place == "companion" else "/grid")
        if self.place == "computer":
            self.page.locator(f'[id^="txn-cell-{envelope.id}-"] .txn-open').click()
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
        """Each control of the list and where a tap reaches it."""
        return self.list.evaluate(_PRESSED, _STEP)

    def in_view(self, target: Locator) -> bool:
        """Whether all of *target* is on the screen, and a tap at its foot reaches it."""
        return target.evaluate("""(e) => {
            const r = e.getBoundingClientRect();
            const foot = document.elementFromPoint(r.left + r.width / 2, r.bottom - 4);
            return r.top >= 0 && r.bottom <= innerHeight && e.contains(foot);
        }""")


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


def _too_small(pressed: list[dict]) -> list[dict]:
    """The controls a thumb could miss: under 44 pixels a way, or with a hole in what it covers.

    A rounded corner takes a few points from a full one.
    """
    return [
        one for one in pressed
        if one["width"] < THUMB or one["height"] < THUMB
        or one["points"] * _STEP ** 2 < 0.95 * one["width"] * one["height"]
    ]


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

        pressed = purchases.pressed()

        assert pressed
        assert not _too_small(pressed)
        assert purchases.page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    def test_what_a_tap_opens_is_on_the_screen(self, shown, place, width):
        """From a row at the screen's foot, its form was drawn below the edge."""
        purchases = shown(place, width)
        purchases.row("Kroger").evaluate(
            "(row) => row.scrollIntoView({block: 'end', behavior: 'instant'})")

        purchases.tap_the_store("Kroger")

        assert purchases.in_view(purchases.form)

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
        assert purchases.in_view(why)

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
@pytest.mark.parametrize("place", ["card", "sheet"])
def test_a_purchase_that_shares_its_line_leads_to_the_match_once_open(shown, place):
    """The row is one press, with no link in it; the form it opens holds the link."""
    purchases = shown(place)
    assert not _too_small(purchases.pressed())
    assert not purchases.list.locator(".purchase a:visible").count()

    purchases.tap_the_store("Kroger")
    purchases.form.get_by_text("To delete it, undo the match first.").get_by_role("link").tap()

    purchases.page.wait_for_url("**#act-*")


@pytest.mark.parametrize("width", PHONES)
def test_the_sheets_own_save_and_close_are_a_thumbs_size_and_apart(shown, width):
    """A thumb aimed at Close stored what was typed and meant to be dropped (ruling#7431)."""
    foot = shown("sheet", width).page.locator(".popover-action-footer")

    save, close = (
        foot.get_by_role("button", name=name).bounding_box() for name in ("Save", "Close"))

    assert min(box[side] for box in (save, close) for side in ("width", "height")) >= THUMB
    assert close["x"] - (save["x"] + save["width"]) >= 12


def test_a_computers_pencil_opens_another_over_a_changed_one(shown):
    """As it did: the hold is a phone's (ruling#7416, "the computer stays as it is")."""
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
