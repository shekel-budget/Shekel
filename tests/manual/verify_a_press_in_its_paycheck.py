"""Press the grid's cells, cards and popups in a real browser, and see each say its paycheck.

step#6533.  A cell is named by its plan and its paycheck, and a press says which paycheck's cell or
card it came from, so it is answered for that one and its answer lands there.  The element around a
cell or a card says it once: htmx hands it down to every request made inside, and the scripts that
open a popup, press Credit by a key or run the palette read it there.

``tests/test_routes/test_a_press_is_answered_in_its_paycheck.py`` holds what the page says and what
each door answers.  Only a browser shows what this grades: that each press sends it, once, and that
the answer lands in the cell it was made in.  Each press is made twice: on a page that is up to
date, and on one whose items were moved to the next paycheck in another tab, where the item is no
longer in the paycheck the page draws it in.

The browser talks to the app in-process (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_press_in_its_paycheck.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Iterator
from decimal import Decimal
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

import pytest
from flask.testing import FlaskClient
from playwright.sync_api import Browser, Locator, Page, Request

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from tests._cards import add_card
from tests._form_controls import press
from tests._popups import bills_popup, recorded
from tests.manual._app_window import COMPUTER, AppWindow, chromium
from tests.manual._grid_items import three_items

#: A phone held upright.
PHONE = {"width": 390, "height": 844}

#: ``seed_periods_today``'s paycheck holding today.
_NOW = 4


class World(NamedTuple):
    """An envelope, a bill and a transfer of today's paycheck, and the ids a case names.

    Attributes:
        checking: The account the transfer leaves.
        card: The owner's one card.
        now: Today's paycheck.
        after: The next one.
    """

    groceries: Transaction
    water: Transaction
    transfer: Transfer
    checking: int
    card: int
    now: int
    after: int


@pytest.fixture(name="world")
def _world(seed_user, seed_periods_today) -> World:
    """The three items in today's paycheck, and one card to put Water on."""
    now, after = seed_periods_today[_NOW:_NOW + 2]
    card = add_card(seed_user)
    made = World(
        *three_items(seed_user, now),
        checking=seed_user["account"].id, card=card.id, now=now.id, after=after.id,
    )
    db.session.commit()
    return made


class Grid(AppWindow):
    """The grid in one browser window, and the paycheck each request about an item said.

    Attributes:
        said: For each request about a transaction or a transfer since the page was opened, what
            it asked and every paycheck it said, ``("PATCH /transactions/3", ["12"])``.
    """

    def __init__(self, page: Page, client: FlaskClient) -> None:
        """Answer *page* by *client*, letting no script error by."""
        super().__init__(page, client)
        self.said: list[tuple[str, list[str]]] = []
        self.errors: list[str] = []
        page.on("request", self._hear)
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.on("console", lambda line: (
            self.errors.append(line.text) if "htmx:" in line.text else None
        ))

    def _hear(self, request: Request) -> None:
        """Keep what *request* says of its paycheck, in its address and in its body."""
        parts = urlsplit(request.url)
        if parts.path.startswith(("/transactions/", "/transfers/")):
            sent = parse_qs(parts.query, keep_blank_values=True).get("shown_in", [])
            sent += parse_qs(request.post_data or "", keep_blank_values=True).get("shown_in", [])
            self.said.append((f"{request.method} {parts.path}", sent))

    def open_the_grid(self) -> None:
        """Open the grid, what it asks counted from here."""
        self.visit("/grid")
        self.said.clear()

    def cell(self, name: str) -> Locator:
        """The one element around the cell called *name*."""
        found = self.page.locator(f"#{name}")
        assert found.count() == 1, f"{found.count()} cells are called {name}"
        return found

    def says(self, name: str) -> str:
        """The words of the cell called *name*, and what a screen reader is told of it."""
        cell = self.cell(name)
        amount = cell.locator(".txn-open")
        return f"{' '.join(cell.inner_text().split())} {amount.get_attribute('aria-label')}"

    def open_popup(self, name: str) -> None:
        """Press the amount in the cell called *name*, and wait for its popup."""
        self.cell(name).locator(".txn-open").click()
        self.wait_for_the_popup()

    def wait_for_the_popup(self) -> None:
        """Wait for the window, and what draws it to end."""
        self.page.wait_for_selector("#txn-popover [data-item-name]")
        self.settle()

    def in_the_popup(self, says: str) -> None:
        """Press the popup's button that says *says*."""
        self.page.locator("#txn-popover button:visible", has_text=says).first.click()
        self.settle()

    def shut_the_popup(self) -> None:
        """Press the window's X."""
        self.page.locator('#txn-popover [data-action="close-popover"]').click()
        self.settle()

    def tick(self, name: str) -> None:
        """Press the check in the cell called *name*, which pointing at its amount shows."""
        self.cell(name).locator(".txn-open").hover()
        self.cell(name).locator(".paybtn").click()
        self.settle()

    def popup_is_open(self) -> bool:
        """Whether a popup is on the screen."""
        return self.page.locator("#txn-popover:not(.d-none)").count() == 1

    def put_the_cursor_on(self, name: str) -> None:
        """Click the cell called *name* as a script does, which moves the keyboard's cursor."""
        self.cell(name).evaluate(
            "(cell) => cell.closest('td').dispatchEvent(new MouseEvent('click', {bubbles: true}))")

    def key(self, key: str) -> None:
        """Press *key* on the page."""
        self.page.keyboard.press(key)
        self.settle()

    def palette(self, asks: str) -> None:
        """Open the palette by its keys, type *asks* and take the first answer."""
        self.page.keyboard.press("Control+k")
        self.page.wait_for_timeout(400)
        self.page.keyboard.type(asks)
        self.page.wait_for_timeout(200)
        self.key("Enter")

    def buy(self, envelope: Transaction, amount: str, *, on: str = "") -> None:
        """Add a purchase of *amount* to *envelope*'s list, on a card's when *on* names it."""
        form = f"#entry-list-{on}{envelope.id} form[hx-post]"
        self.page.fill(f'{form} [name="amount"]', amount)
        self.page.fill(f'{form} [name="description"]', "Store")
        self.page.locator(f"{form} button[type=submit]").click()
        self.settle()

    def every_request_said(self, paycheck: int) -> None:
        """Assert that each request about an item said *paycheck*, once, and no script failed."""
        assert self.said
        assert self.said == [(asked, [str(paycheck)]) for asked, _sent in self.said]
        assert not self.errors, self.errors


@pytest.fixture(name="browser", scope="module")
def _browser() -> Iterator[Browser]:
    """One Chromium for the module, each case in a window of its own."""
    with chromium() as browser:
        yield browser


def _move_them(client: FlaskClient, world: World) -> None:
    """Move all three items to the next paycheck, as a popup in another tab does."""
    for row in (world.groceries, world.water):
        moved = press(bills_popup(client, row), "Save", pay_period_id=str(world.after))
        assert moved.send(client).status_code == 200
    moved = client.patch(
        f"/transfers/instance/{world.transfer.id}", data={"pay_period_id": world.after},
    )
    assert moved.status_code == 200
    db.session.expire_all()
    assert {
        row.pay_period_id for row in (world.groceries, world.water, world.transfer)
    } == {world.after}


@pytest.fixture(name="moved", params=(False, True), ids=("up to date", "moved in another tab"))
def _moved(request) -> bool:
    """Whether the items are moved in another tab once the page is open."""
    return request.param


def _window(browser: Browser, client: FlaskClient, world: World, moved: bool, **kind):
    """The grid in a window of *kind*, open since before its items moved where they are."""
    window = browser.new_context(**kind)
    grid = Grid(window.new_page(), client)
    grid.open_the_grid()
    if moved:
        _move_them(client, world)
    yield grid
    window.close()


@pytest.fixture(name="computer")
def _computer(browser, auth_client, world, moved) -> Iterator[Grid]:
    """The grid on a computer."""
    yield from _window(browser, auth_client, world, moved, viewport=COMPUTER)


@pytest.fixture(name="phone")
def _phone(browser, auth_client, world, moved) -> Iterator[Grid]:
    """The grid on a phone."""
    yield from _window(
        browser, auth_client, world, moved, viewport=PHONE, has_touch=True, is_mobile=True,
    )


def _water(world: World) -> str:
    """The name of Water's cell in today's paycheck, where the page drew it."""
    return f"txn-cell-{world.water.id}-{world.now}"


def _groceries(world: World) -> str:
    """The name of Groceries' cell in today's paycheck."""
    return f"txn-cell-{world.groceries.id}-{world.now}"


def _transfer(world: World) -> str:
    """The name of the transfer's cell in today's paycheck, on checking's side."""
    return f"xfer-leg-{world.transfer.id}-{world.checking}-{world.now}"


class TestAPopupLandsInTheCellThatOpenedIt:
    """Opened by a click on the amount, and by the keyboard's Enter."""

    @pytest.mark.parametrize("by", ("click", "Enter"))
    @pytest.mark.parametrize("button", ("Only change the plan", "Paid"))
    def test_a_bills(self, computer, world, by, button):
        """$64.12 over $61.00: the cell says $64, and is paid when Paid was pressed."""
        if by == "click":
            computer.open_popup(_water(world))
        else:
            computer.put_the_cursor_on(_water(world))
            computer.key("Enter")
            computer.wait_for_the_popup()
        computer.page.fill('#txn-popover [name="estimated_amount"]', "64.12")
        computer.in_the_popup(button)

        assert not computer.popup_is_open()
        said = computer.says(_water(world))
        assert "$64" in said and ("Paid" in said) == (button == "Paid"), said
        computer.every_request_said(world.now)

    def test_a_transfers(self, computer, world):
        """$64.12 over $50.00, saved from checking's side."""
        computer.open_popup(_transfer(world))
        computer.page.fill('#txn-popover [name="amount"]', "64.12")
        computer.in_the_popup("Only change the plan")

        assert not computer.popup_is_open()
        assert "$64" in computer.says(_transfer(world))
        computer.every_request_said(world.now)

    def test_a_purchase_in_it_draws_the_cell_again(self, computer, world):
        """$30.00 bought with the popup open: its cell follows at once, and is still one cell."""
        computer.open_popup(_groceries(world))
        computer.buy(world.groceries, "30.00")

        assert computer.popup_is_open()
        assert "$30 / $200" in computer.says(_groceries(world))
        computer.every_request_said(world.now)

        computer.shut_the_popup()
        computer.open_popup(_groceries(world))
        computer.every_request_said(world.now)


class TestAPressInTheCell:
    """Its check, the keyboard's Space and C, and the palette's three acts."""

    @pytest.mark.parametrize("by", ("check", "Space", "palette"))
    def test_paid(self, computer, world, by):
        """The cell the press was made in says Paid."""
        if by == "check":
            computer.tick(_water(world))
        elif by == "Space":
            computer.put_the_cursor_on(_water(world))
            computer.key("Space")
        else:
            computer.palette("pay water")

        assert "Paid" in computer.says(_water(world))
        assert [asked for asked, _said in computer.said] == [
            f"POST /transactions/{world.water.id}/mark-done",
        ]
        computer.every_request_said(world.now)

    def test_a_transfer_paid_by_its_check(self, computer, world):
        """The press says the side it was made on and the paycheck both."""
        computer.tick(_transfer(world))

        assert [asked for asked, _said in computer.said] == [
            f"POST /transfers/instance/{world.transfer.id}/mark-done",
        ]
        computer.every_request_said(world.now)

    @pytest.mark.parametrize("by", ("C", "palette"))
    def test_credit(self, computer, world, by):
        """Water goes on the card: the press a script makes says the cell's paycheck too."""
        if by == "C":
            computer.put_the_cursor_on(_water(world))
            computer.key("c")
        else:
            computer.palette("credit water")

        assert computer.said[0][0] == f"POST /transactions/{world.water.id}/mark-credit"
        computer.every_request_said(world.now)
        assert recorded(world.water.id)[1:3] == (Decimal("61.00"), world.card)

    def test_open_from_the_palette(self, computer, world):
        """The popup it opens is told the paycheck as one opened by a click is."""
        computer.palette("open water")
        computer.wait_for_the_popup()

        assert computer.said[0][0] == f"GET /transactions/{world.water.id}/full-edit"
        computer.every_request_said(world.now)


class TestAPhonesCard:
    """Each press on a card, and the popup it opens."""

    def _open(self, phone: Grid, item: Transaction) -> None:
        """Tap *item*'s card."""
        phone.page.locator(f'[data-mobile-txn-id="{item.id}"]:visible').first.tap()
        phone.settle()

    def _open_full(self, phone: Grid, item: Transaction) -> None:
        """Open *item*'s popup from its card, which is open."""
        phone.page.locator(f'.txn-expand-btn[data-txn-id="{item.id}"]:visible').first.tap()
        phone.wait_for_the_popup()

    def test_mark_paid_then_its_popup(self, phone, world):
        """The card drawn again says the same paycheck, so the popup it opens saves.

        $61.00 paid, then corrected to $64.12.
        """
        self._open(phone, world.water)
        phone.page.locator(
            '.mobile-card-expansion.show button[aria-label^="Mark "]:visible').first.tap()
        phone.settle()
        self._open(phone, world.water)
        self._open_full(phone, world.water)
        phone.in_the_popup("Edit")
        phone.page.fill('#txn-popover [name="settled_amount"]', "64.12")
        phone.in_the_popup("Save")

        assert not phone.popup_is_open()
        assert recorded(world.water.id)[1] == Decimal("64.12")
        assert [asked for asked, _said in phone.said] == [
            f"POST /transactions/{world.water.id}/mark-done",
            f"GET /transactions/{world.water.id}/full-edit",
            f"PATCH /transactions/{world.water.id}",
        ]
        phone.every_request_said(world.now)

    def test_a_purchase_on_it(self, phone, world, moved):
        """Its list says it with a purchase added, and is drawn again holding it.

        The card's own figure follows by the read of what This Period holds, so an item moved
        out of it keeps the old one until the page is loaded again.
        """
        self._open(phone, world.groceries)
        phone.buy(world.groceries, "30.00", on="tp-")

        assert phone.said[-1][0] == f"POST /transactions/{world.groceries.id}/entries"
        assert "$30.00" in phone.page.locator(
            f"#entry-list-tp-{world.groceries.id}").inner_text()
        assert moved or "$30 / $200" in phone.page.locator(
            f"#card-tp-{world.groceries.id} .mobile-txn-card").first.inner_text()
        phone.every_request_said(world.now)

    def test_the_popup_it_opens(self, phone, world):
        """Open Full is told the card's paycheck, and says it with a save."""
        self._open(phone, world.water)
        self._open_full(phone, world.water)
        phone.page.fill('#txn-popover [name="estimated_amount"]', "64.12")
        phone.in_the_popup("Only change the plan")

        assert [asked for asked, _said in phone.said] == [
            f"GET /transactions/{world.water.id}/full-edit",
            f"PATCH /transactions/{world.water.id}",
        ]
        phone.every_request_said(world.now)
