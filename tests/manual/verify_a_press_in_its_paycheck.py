"""Press the grid's cells, rows and windows in a real browser, and see each say its paycheck.

step#6533.  A cell is named by its plan and its paycheck, and a press says which paycheck's cell or
card it came from, so it is answered for that one and its answer lands there.  The element around a
cell or a card says it once: htmx hands it down to every request made inside, and the scripts that
open a popup, press Credit by a key or run the palette read it there.

``tests/test_routes/test_a_press_is_answered_in_its_paycheck.py`` holds what the page says and what
each door answers.  Only a browser shows what this grades: that each press sends it, once, and that
the answer lands in the cell it was made in.  Each press is made twice: on a page that is up to
date, and on one whose items were moved to the next paycheck in another tab.  There the item is no
longer in the paycheck the page draws it in, so the page is loaded again and the item stands where
it is (step#6537): at once, or as the window shuts where the press leaves it open.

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
from tests._grid_reads import cell_id
from tests._popups import bills_popup, recorded
from tests.manual._app_window import COMPUTER, AppWindow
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

    def buy(self, form: str, amount: str) -> None:
        """Add a purchase of *amount* by the window's *form*."""
        self.page.fill(f'{form} [name="amount"]', amount)
        self.page.fill(f'{form} [name="description"]', "Store")
        self.page.locator(f"{form} button[type=submit]").click()
        self.settle()

    def was_loaded_again(self) -> bool:
        """Whether the grid's page was asked for since it was opened."""
        return "GET /grid" in self.sent

    def every_request_said(self, paycheck: int) -> None:
        """Assert that each request about an item said *paycheck*, once, and no script failed."""
        assert self.said
        assert self.said == [(asked, [str(paycheck)]) for asked, _sent in self.said]
        assert not self.errors, self.errors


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


def _water(world: World, moved: bool = False) -> str:
    """The name of Water's cell: in today's paycheck, or the next one's once it is *moved*."""
    return cell_id(world.water, world.after if moved else world.now)


def _groceries(world: World, moved: bool = False) -> str:
    """The name of Groceries' cell, as :func:`_water`'s."""
    return cell_id(world.groceries, world.after if moved else world.now)


def _transfer(world: World, moved: bool = False) -> str:
    """The name of the transfer's cell on checking's side, as :func:`_water`'s."""
    return (
        f"xfer-leg-{world.transfer.id}-{world.checking}-{world.after if moved else world.now}"
    )


class TestAPopupLandsInTheCellThatOpenedIt:
    """Opened by a click on the amount, and by the keyboard's Enter."""

    @pytest.mark.parametrize("by", ("click", "Enter"))
    @pytest.mark.parametrize("button", ("Only change the plan", "Paid"))
    def test_a_bills(self, computer, world, moved, by, button):
        """$64.12 over $61.00: the cell says $64, and is paid when Paid was pressed.

        Paid today, it is in today's paycheck wherever it was planned (ruling#8017), so the cell
        pressed says it all though the item was moved; only its plan changed, it is in the other.
        """
        if by == "click":
            computer.open_popup(_water(world))
        else:
            computer.put_the_cursor_on(_water(world))
            computer.key("Enter")
            computer.wait_for_the_popup()
        computer.page.fill('#txn-popover [name="estimated_amount"]', "64.12")
        computer.in_the_popup(button)

        elsewhere = moved and button != "Paid"
        assert not computer.popup_is_open()
        assert computer.was_loaded_again() is elsewhere
        said = computer.says(_water(world, elsewhere))
        assert "$64" in said and ("Paid" in said) == (button == "Paid"), said
        computer.every_request_said(world.now)

    def test_a_transfers(self, computer, world, moved):
        """$64.12 over $50.00, saved from checking's side."""
        computer.open_popup(_transfer(world))
        computer.page.fill('#txn-popover [name="amount"]', "64.12")
        computer.in_the_popup("Only change the plan")

        assert not computer.popup_is_open()
        assert computer.was_loaded_again() is moved
        assert "$64" in computer.says(_transfer(world, moved))
        computer.every_request_said(world.now)

    def test_a_purchase_in_it_draws_the_cell_again(self, computer, world, moved):
        """$30.00 bought with the popup open: its cell follows at once, and is still one cell.

        The popup stays for the next purchase, so a page to be loaded again waits for the X.  Of
        an envelope that was moved, the $30.00 is in the paycheck it was bought in (ruling#8016)
        and the $170.00 left of its $200.00 in the other.
        """
        computer.open_popup(_groceries(world))
        computer.buy(f"#buy-{world.groceries.id}", "30.00")

        assert computer.popup_is_open() and not computer.was_loaded_again()
        assert moved or "$30 / $200" in computer.says(_groceries(world))
        computer.every_request_said(world.now)

        computer.shut_the_popup()
        assert computer.was_loaded_again() is moved
        if moved:
            assert computer.says(_groceries(world)).startswith("$30 ")
            assert computer.says(_groceries(world, moved)).startswith("$170 ")
        else:
            assert "$30 / $200" in computer.says(_groceries(world))
        computer.said.clear()
        computer.open_popup(_groceries(world, moved))
        computer.every_request_said(world.after if moved else world.now)


class TestAPressInTheCell:
    """Its check, the keyboard's Space and C, and the palette's three acts."""

    @pytest.mark.parametrize("by", ("check", "Space", "palette"))
    def test_paid(self, computer, world, by):
        """Its cell says Paid, where it was moved too: it is paid today (ruling#8017)."""
        if by == "check":
            computer.tick(_water(world))
        elif by == "Space":
            computer.put_the_cursor_on(_water(world))
            computer.key("Space")
        else:
            computer.palette("pay water")

        assert not computer.was_loaded_again()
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


class TestAPhonesRow:
    """The window a tap on it opens, and each press in that.

    An item moved out of the paycheck in another tab still has its row on the page.  One paid or
    bought from today is in today's paycheck all the same (ruling#8016, ruling#8017), so its row
    stays.  The read that follows a press draws no row of the other two, so the page is loaded
    again and theirs are gone.
    """

    @staticmethod
    def _row(phone: Grid, item: Transaction) -> Locator:
        """*item*'s row on This Period."""
        return phone.page.locator(f'.mobile-txn-card[data-txn-id="{item.id}"]')

    def _open(self, phone: Grid, item: Transaction) -> None:
        """Tap *item*'s row."""
        self._row(phone, item).tap()
        phone.wait_for_the_popup()

    def test_paid_and_then_put_right(self, phone, world, moved):
        """The row drawn again says the same paycheck, so the window it opens then saves.

        $61.00 paid, then corrected to $64.12.
        """
        self._open(phone, world.water)
        phone.in_the_popup("Paid")
        assert not phone.popup_is_open()
        assert phone.was_loaded_again() is moved
        assert self._row(phone, world.groceries).count() == (0 if moved else 1)
        self._open(phone, world.water)
        phone.in_the_popup("Edit")
        phone.page.fill('#txn-popover [name="settled_amount"]', "64.12")
        phone.in_the_popup("Save")
        assert not phone.popup_is_open()

        assert recorded(world.water.id)[1] == Decimal("64.12")
        assert [asked for asked, _said in phone.said] == [
            f"GET /transactions/{world.water.id}/full-edit",
            f"PATCH /transactions/{world.water.id}",
        ] * 2
        phone.every_request_said(world.now)

    def test_a_purchase_in_it(self, phone, world, moved):
        """Its list says it with a purchase added, and the row follows; moved, at the X."""
        self._open(phone, world.groceries)
        phone.buy(f"#buy-{world.groceries.id}", "30.00")

        assert phone.said[-1][0] == f"POST /transactions/{world.groceries.id}/entries"
        assert "$30.00" in phone.page.locator(f"#entry-list-{world.groceries.id}").inner_text()
        assert moved or "$30 / $200" in self._row(phone, world.groceries).inner_text()
        assert not phone.was_loaded_again()
        phone.every_request_said(world.now)

        phone.shut_the_popup()
        assert phone.was_loaded_again() is moved
        row = " ".join(self._row(phone, world.groceries).inner_text().split())
        assert "$30" in row and ("/ $200" in row) is not moved

    def test_a_save(self, phone, world):
        """The window is told the row's paycheck, and says it with a save."""
        self._open(phone, world.water)
        phone.page.fill('#txn-popover [name="estimated_amount"]', "64.12")
        phone.in_the_popup("Only change the plan")

        assert [asked for asked, _said in phone.said] == [
            f"GET /transactions/{world.water.id}/full-edit",
            f"PATCH /transactions/{world.water.id}",
        ]
        phone.every_request_said(world.now)
