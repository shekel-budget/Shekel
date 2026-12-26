"""Change an item on the grid in a real browser, and see every place it is drawn follow.

step#4866, on a phone; the table's totals and balances, on a computer, are step#7148's.  A phone
draws one item in several places: its card, its paycheck's totals, its line
and every later balance on the Plan tab, and the header's "your bank should show".  After each
change a card can make, each of them must say what loading the page again says, with an open card
left open and what was half typed still there; after two changes, the second made while the first
is being read; and once the phone is turned, which shows the table instead.

``tests/test_routes/test_grid/test_phone_figures.py`` holds the read's answer to the page's.  Only
a browser shows what this grades: that the read is sent, that its pieces land, what the owner had
open and typed, and which of two answers is left on the screen.

**The browser talks to the app in-process**, as ``verify_raise_refusal_redraw.py`` says: every
request is answered by the Flask test client of the suite's own fixtures, on the private cluster
``./scripts/test.sh`` gives the run.  A read can be HELD here: it is answered as of the moment it
was sent and delivered when the test says, so "while the first is being read" is a state and never
a race.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_phone_follows_a_change.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import NamedTuple
from urllib.parse import urlsplit

import pytest
from flask.testing import FlaskClient
from playwright.sync_api import Browser, Page, Route, sync_playwright
from werkzeug.test import TestResponse

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.utils.dates import display_today
from tests._cards import add_savings, payoffs_around_a_charge
from tests._events import bought
from tests._test_helpers import (
    add_txn,
    create_envelope_txn,
    create_transfer,
    current_pay_period,
    generate_row_of,
    make_expense_template,
)
from tests._two_factor_sign_in import sign_in_seed_companion

#: The origin the page is served from; every request to it is intercepted.
ORIGIN = "http://shekel.test"

#: A phone upright and on its side, and a computer's window.
PHONE, PHONE_ON_ITS_SIDE = {"width": 390, "height": 844}, {"width": 844, "height": 390}
COMPUTER = {"width": 1280, "height": 900}

#: Longer than an answer's swap, the reads it sets off and a page read take here.
SETTLED_MS = 1200
#: Longer than a card, a Plan paycheck or a tab takes to open.
OPENED_MS = 500

#: What each place says of the money.  A progress bar says its width too, and a table's cell
#: what a screen reader is told it is, "Paid" or "Projected": the button of an unpaid one draws
#: a tick, as a paid one's words do.
_READ = """() => {
    const says = (all) => Array.from(document.querySelectorAll(all)).map((e) => [
        e.textContent.replace(/\\s+/g, ' ').trim(),
        ...Array.from(e.querySelectorAll('.progress-bar'), (bar) => bar.style.width),
        ...Array.from(e.querySelectorAll('.txn-open'), (cell) => cell.ariaLabel),
    ].join(' '));
    return {
        header: says('#anchor-cell'),
        cards: says('#mobile-this-period .mobile-txn-card'),
        details: says('[id^="card-detail-tp-"]'),
        totals: says('[id^="mobile-tp-income-total-"], [id^="mobile-tp-expense-total-"]'),
        summary: says('[id^="mobile-tp-summary-"]'),
        plan: says('#plan-accordion .accordion-item'),
        cells: says('.grid-table td.cell'),
        subtotals: says('.grid-table tbody[id]'),
        foot: says('.grid-table tfoot'),
    };
}"""

#: The places each layout shows; the other's are hidden, and read again once it is turned.
_ON_A_PHONE = ("header", "cards", "details", "totals", "summary", "plan")
_ON_THE_TABLE = ("header", "cells", "subtotals", "foot")


class Grid:
    """The app's page in one browser window, and what it sent.

    Attributes:
        page: The Playwright page.
        sent: Each request since the page was opened, ``"GET /grid/phone"``.
        holding: The ends of the paths whose reads are held.
    """

    def __init__(self, page: Page, client: FlaskClient) -> None:
        """Answer every request of *page* by *client*."""
        self.page = page
        self.sent: list[str] = []
        self.holding: tuple[str, ...] = ()
        self._client = client
        self._held: list[tuple[Route, TestResponse]] = []
        page.route(f"{ORIGIN}/**", self._receive)

    def _receive(self, route: Route) -> None:
        """Answer a request now, or keep what it is answered with for later."""
        request = route.request
        parts = urlsplit(request.url)
        if not parts.path.startswith("/static"):
            self.sent.append(f"{request.method} {parts.path}")
        headers = {
            name: value for name, value in request.headers.items()
            if name.lower().startswith(("hx-", "shekel-"))
        }
        if "content-type" in request.headers:
            headers["Content-Type"] = request.headers["content-type"]
        response = self._client.open(
            parts.path + (f"?{parts.query}" if parts.query else ""),
            method=request.method, headers=headers,
            data=request.post_data_buffer, follow_redirects=True,
        )
        if self.holding and parts.path.endswith(self.holding):
            self._held.append((route, response))
        else:
            self._deliver(route, response)

    @staticmethod
    def _deliver(route: Route, response: TestResponse) -> None:
        """Give the browser *response*; one it has stopped waiting for goes nowhere."""
        route.fulfill(
            status=response.status_code, headers=dict(response.headers),
            body=response.get_data(),
        )

    def deliver_the_held(self) -> int:
        """Deliver every held answer in the order they were asked for, and say how many."""
        self.holding = ()
        held, self._held = self._held, []
        for route, response in held:
            self._deliver(route, response)
        self.settle()
        return len(held)

    def settle(self) -> None:
        """Wait past a swap and whatever it sets off."""
        self.page.wait_for_timeout(SETTLED_MS)

    def visit(self, path: str = "/grid") -> None:
        """Open the page, what it sends counted from here."""
        self.page.goto(f"{ORIGIN}{path}")
        self.settle()
        self.sent.clear()

    def says(self, places: tuple[str, ...]) -> dict[str, list[str]]:
        """What *places* say now."""
        said = self.page.evaluate(_READ)
        return {place: said[place] for place in places}

    def says_what_a_reload_says(self, places: tuple[str, ...]) -> None:
        """Assert that each of *places* is drawn, and says what the page read again says."""
        now = self.says(places)
        self.page.reload()
        self.settle()
        assert all(now.values()), {place for place, said in now.items() if not said}
        assert now == self.says(places)

    def tap(self, selector: str) -> None:
        """Tap what *selector* shows, and wait for what it opens."""
        self.page.locator(f"{selector}:visible").first.tap()
        self.page.wait_for_timeout(OPENED_MS)


class World(NamedTuple):
    """What a case changes: an envelope, a bill and a transfer of this paycheck."""

    groceries: Transaction
    water: Transaction
    transfer: Transfer
    next_paycheck: int


@pytest.fixture(name="world")
def _world(auth_client, seed_user, seed_periods_today) -> World:
    """Groceries at $200, Water at $61 and $50 to savings, beside a card owed $75."""
    _card, payoffs = payoffs_around_a_charge(auth_client, seed_user, seed_periods_today)
    now = current_pay_period(seed_user["user"].id)
    made = World(
        groceries=create_envelope_txn(seed_user, db.session, now, "Groceries", "200.00"),
        water=add_txn(db.session, seed_user, now, "Water", "61.00"),
        transfer=create_transfer(
            seed_user, seed_user["account"], add_savings(seed_user), now, Decimal("50.00"),
        ),
        next_paycheck=payoffs[1].pay_period_id,
    )
    db.session.commit()
    return made


@pytest.fixture(name="browser", scope="module")
def _browser() -> Iterator[Browser]:
    """One Chromium for the module, each case in a window of its own."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture(name="phone")
def _phone(browser, auth_client, world) -> Iterator[Grid]:
    """The owner's grid on a phone held upright."""
    # Pylint: ``unused-argument`` -- the items must be there before the page is opened.
    # pylint: disable=unused-argument
    window = browser.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    grid = Grid(window.new_page(), auth_client)
    grid.visit()
    yield grid
    window.close()


@pytest.fixture(name="computer")
def _computer(browser, auth_client, world) -> Iterator[Grid]:
    """The owner's grid in a computer's window."""
    # Pylint: ``unused-argument`` -- the items must be there before the page is opened.
    # pylint: disable=unused-argument
    window = browser.new_context(viewport=COMPUTER)
    grid = Grid(window.new_page(), auth_client)
    grid.visit()
    yield grid
    window.close()


# ── What a finger does ──────────────────────────────────────────────


def _open(grid: Grid, item: Transaction | Transfer) -> None:
    """Open *item*'s card."""
    grid.tap(
        f'[data-mobile-txn-id="{item.id}"]' if isinstance(item, Transaction)
        else f'[data-mobile-leg^="{item.id}-"]'
    )


def _announced(grid: Grid, item: Transaction) -> str | None:
    """Whether *item*'s card says to a screen reader that it is open: ``"true"`` or ``"false"``."""
    return grid.page.locator(
        f'[data-mobile-txn-id="{item.id}"]').first.get_attribute("aria-expanded")


def _mark_paid(grid: Grid, item: Transaction | Transfer) -> None:
    """Open *item*'s card and press its Mark Paid."""
    _open(grid, item)
    grid.tap('.mobile-card-expansion.show button[aria-label^="Mark "]')
    grid.settle()


def _buy(grid: Grid, envelope: Transaction, amount: str, *, on_the_card: bool = False) -> None:
    """Add a purchase of *amount* in the list of *envelope*'s card, which must be open."""
    form = f"#entry-list-tp-{envelope.id} form[hx-post]"
    grid.page.fill(f'{form} [name="amount"]', amount)
    grid.page.fill(f'{form} [name="description"]', "Store")
    if on_the_card:
        grid.page.check(f'{form} [name="is_credit"]')
    grid.tap(f"{form} button[type=submit]")
    grid.settle()


def _press_paid(grid: Grid, item: Transaction) -> None:
    """Press Paid in *item*'s cell of the table."""
    cell = f"#txn-cell-{item.id}"
    grid.page.locator(f"{cell} .txn-open").hover()
    grid.page.locator(f"{cell} .paybtn").click()
    grid.page.wait_for_timeout(OPENED_MS)


# ── The header's balance ────────────────────────────────────────────


class TestTheHeadersBalance:
    """"Your bank should show" is read again after a change, and its answer replaces it."""

    def test_a_change_made_while_it_is_read_is_not_lost(self, computer, world):
        """$61.00 and then $200.00 leave a bank that showed $1,000.00: it should show $739.00.

        The first read was answered between the two, $939.00, and lands after the second is sent.
        """
        computer.holding = ("/anchor-display",)
        _press_paid(computer, world.water)
        _press_paid(computer, world.groceries)
        assert computer.deliver_the_held() == 2

        assert "$739.00" in computer.says(("header",))["header"][0]
        computer.says_what_a_reload_says(("header",))

    def test_a_change_does_not_stop_the_editor_a_tap_asked_for(self, computer, world):
        """The figure is tapped, and a change lands before the editor does."""
        computer.holding = ("/anchor-form",)
        computer.page.locator("#anchor-display").click()
        _press_paid(computer, world.water)
        assert computer.deliver_the_held() == 1

        assert computer.page.locator('[name="anchor_balance"]:visible').count() == 1


# ── The table's totals and balances ─────────────────────────────────


@pytest.fixture(name="envelopes")
def _envelopes(seed_user, world) -> list[Transaction]:
    """Groceries, Fuel and Gifts, each with some of its budget spent, in this paycheck.

    Paying one drops what it had left: 200 - 30, 100 - 10 and 80 - 20.  A bill paid at its price
    would leave every total where it was.
    """
    now = current_pay_period(seed_user["user"].id)
    made = [
        world.groceries,
        create_envelope_txn(seed_user, db.session, now, "Fuel", "100.00"),
        create_envelope_txn(seed_user, db.session, now, "Gifts", "80.00"),
    ]
    db.session.commit()
    for envelope, spent in zip(made, ("30.00", "10.00", "20.00"), strict=True):
        bought(envelope, Decimal(spent), display_today())
    db.session.commit()
    return made


def _expenses(grid: Grid) -> str:
    """This paycheck's Total Expenses as the table says it, the first figure of its row."""
    row = grid.page.locator("#grid-subtotals-expense tr", has_text="Total Expenses")
    return row.locator("td").first.inner_text().strip()


class TestTheTablesTotals:
    """They count every change, however quickly one follows another."""

    @pytest.mark.parametrize(("presses", "says"), [(2, "$231"), (3, "$171")])
    def test_presses_made_while_the_totals_are_read(self, computer, envelopes, presses, says):
        """The last read asked for stands, and it was answered after every press.

        The paycheck plans 200 + 100 + 80, the $61.00 of Water and the $50.00 to savings: $491.
        (The $75.00 on the card is paid from the next one.)  Groceries drops 170 of it, Fuel 90
        and Gifts 60: 491 - 170 - 90 = $231, and 231 - 60 = $171.
        """
        computer.visit()
        assert _expenses(computer) == "$491"
        computer.holding = ("/grid/table", "/anchor-display")
        for envelope in envelopes[:presses]:
            _press_paid(computer, envelope)
        assert computer.deliver_the_held() == 2 * presses

        assert _expenses(computer) == says
        computer.says_what_a_reload_says(_ON_THE_TABLE)

    def test_a_change_after_a_read_that_failed(self, computer, envelopes):
        """The next change's read counts both: what asks is still there, whatever was answered."""
        computer.visit()
        computer.page.route("**/grid/table?*", lambda route: route.abort(), times=1)
        _press_paid(computer, envelopes[0])
        computer.settle()
        assert _expenses(computer) == "$491"

        _press_paid(computer, envelopes[1])
        computer.settle()
        assert _expenses(computer) == "$231"
        computer.says_what_a_reload_says(_ON_THE_TABLE)


# ── The phone's own places ──────────────────────────────────────────


def _edit_the_purchase(grid: Grid, world: World) -> None:
    """Change the one purchase of Groceries to $80.00, in the card's own list."""
    entries = f"#entry-list-tp-{world.groceries.id}"
    grid.tap(f'{entries} button[hx-get*="editing="]')
    grid.page.fill(f'{entries} form[hx-patch] [name="amount"]', "80.00")
    grid.tap(f"{entries} form[hx-patch] button[type=submit]")
    grid.settle()


def _delete_the_purchase(grid: Grid, world: World) -> None:
    """Press the X beside the one purchase of Groceries, and Confirm in the app's own window."""
    grid.tap(f"#entry-list-tp-{world.groceries.id} button[hx-delete]")
    grid.tap("#confirmModalYes")
    grid.settle()


class TestEveryPlaceFollowsAChange:
    """After each change a card can make, every place says what a reload says."""

    @pytest.mark.parametrize("item", ["groceries", "water", "transfer"])
    def test_mark_paid(self, phone, world, item):
        """An envelope, a bill and a transfer: one press, one read of what a phone shows."""
        before = phone.says(_ON_A_PHONE)
        _mark_paid(phone, getattr(world, item))

        assert phone.says(_ON_A_PHONE) != before
        assert phone.sent.count("GET /grid/phone") == 1
        phone.says_what_a_reload_says(_ON_A_PHONE)

    @pytest.mark.parametrize(("change", "sent", "says"), [
        (lambda grid, world: _buy(grid, world.groceries, "230.00"),
         "POST", "Groceries $230 / $200"),
        (lambda grid, world: _buy(grid, world.groceries, "20.00", on_the_card=True),
         "POST", "Groceries $50 / $200"),
        (_edit_the_purchase, "PATCH", "Groceries $80 / $200"),
        (_delete_the_purchase, "DELETE", "Groceries $200"),
    ], ids=["past the budget", "on the card", "edited", "deleted"])
    def test_a_purchase_in_an_open_card(
        self, phone, world, change: Callable[[Grid, World], None], sent: str, says: str,
    ):
        """Its card stays open, and is announced as open, whatever the read put back.

        Groceries holds $30.00 of its $200.00 before each but the first.
        """
        if says != "Groceries $230 / $200":
            bought(world.groceries, Decimal("30.00"), display_today())
            db.session.commit()
            phone.visit()
        _open(phone, world.groceries)

        change(phone, world)

        card = phone.page.locator(f'[data-mobile-txn-id="{world.groceries.id}"]')
        assert [press.split()[0] for press in phone.sent if not press.startswith("GET")] == [sent]
        assert " ".join(card.inner_text().split()) == says
        assert _announced(phone, world.groceries) == "true"
        assert phone.page.locator(f"#card-expansion-tp-{world.groceries.id}").is_visible()
        phone.says_what_a_reload_says(_ON_A_PHONE)

    def test_two_changes_the_second_while_the_first_is_read(self, phone, world):
        """Water and then the transfer are paid, each read held: the last one asked for stands."""
        phone.holding = ("/grid/phone", "/anchor-display")
        _mark_paid(phone, world.water)
        _mark_paid(phone, world.transfer)
        assert phone.deliver_the_held() == 4

        phone.says_what_a_reload_says(_ON_A_PHONE)


class TestWhatTheOwnerHadOpenStays:
    """The read lands while the owner is doing something else on the page."""

    def test_what_is_half_typed_in_an_open_card(self, phone, world):
        """Water is paid, and while the read is on its way a purchase is begun in Groceries."""
        phone.holding = ("/grid/phone",)
        _mark_paid(phone, world.water)
        _open(phone, world.groceries)
        amount = phone.page.locator(
            f'#entry-list-tp-{world.groceries.id} form[hx-post] [name="amount"]')
        amount.tap()
        phone.page.keyboard.type("12.3")
        assert phone.deliver_the_held() == 1
        phone.page.keyboard.type("4")

        assert amount.input_value() == "12.34"
        assert _announced(phone, world.groceries) == "true"

    def test_an_open_paycheck_on_the_plan_tab(self, phone, world):
        """The next paycheck is open there when a purchase is added, and still is, read again."""
        toggle = f"#plan-toggle-{world.next_paycheck}"
        phone.tap("#mobile-tab-plan")
        phone.tap(toggle)
        phone.tap("#mobile-tab-this-period")
        _open(phone, world.groceries)
        _buy(phone, world.groceries, "230.00")
        phone.tap("#mobile-tab-plan")

        body = phone.page.locator(f"#plan-period-{world.next_paycheck}")
        assert body.is_visible()
        assert phone.page.locator(toggle).get_attribute("aria-expanded") == "true"
        assert "collapsed" not in (phone.page.locator(toggle).get_attribute("class") or "")
        # And it closes by a tap, as one the owner had just opened does.
        phone.tap(toggle)
        assert not body.is_visible()
        phone.says_what_a_reload_says(_ON_A_PHONE)

    def test_a_paycheck_tapped_open_as_the_read_lands(self, phone, world):
        """The Plan tab is read again under a paycheck that is still opening."""
        phone.holding = ("/grid/phone",)
        _mark_paid(phone, world.water)
        phone.tap("#mobile-tab-plan")
        phone.page.locator(f"#plan-toggle-{world.next_paycheck}").tap()
        assert phone.deliver_the_held() == 1

        assert phone.page.locator(f"#plan-period-{world.next_paycheck}").is_visible()


class TestThePhoneIsTurned:
    """On its side a phone is wide enough for the table, which the cards' read does not draw."""

    @pytest.mark.parametrize("back", [False, True], ids=["once", "and back"])
    def test_after_a_change_the_page_is_loaded_again(self, phone, world, back):
        """The table says what a reload says, and so do the cards once it is turned back."""
        _open(phone, world.groceries)
        _buy(phone, world.groceries, "230.00")
        phone.sent.clear()

        phone.page.set_viewport_size(PHONE_ON_ITS_SIDE)
        phone.settle()
        assert phone.sent == ["GET /grid"]
        if back:
            phone.page.set_viewport_size(PHONE)
            phone.settle()
            assert phone.sent == ["GET /grid"]
        phone.says_what_a_reload_says(_ON_A_PHONE if back else _ON_THE_TABLE)

    def test_a_change_made_on_its_side(self, phone, world):
        """Paid is pressed in the table, and the phone is turned upright: the cards follow."""
        phone.page.set_viewport_size(PHONE_ON_ITS_SIDE)
        phone.settle()
        assert not phone.sent
        phone.page.locator(f"#txn-cell-{world.water.id} .paybtn").evaluate("(b) => b.click()")
        phone.settle()
        assert "GET /grid/phone" not in phone.sent

        phone.page.set_viewport_size(PHONE)
        phone.settle()
        phone.says_what_a_reload_says(_ON_A_PHONE)

    def test_with_nothing_changed_nothing_happens(self, phone, world):
        """What is half typed in an open card is there when it is turned and turned back."""
        _open(phone, world.groceries)
        amount = f'#entry-list-tp-{world.groceries.id} form[hx-post] [name="amount"]'
        phone.page.fill(amount, "12.34")
        for size in (PHONE_ON_ITS_SIDE, PHONE):
            phone.page.set_viewport_size(size)
            phone.settle()

        assert not phone.sent
        assert phone.page.locator(amount).input_value() == "12.34"


# ── Elsewhere, as it was ────────────────────────────────────────────


def test_paid_on_a_computer_asks_for_no_phones_figures(computer, world):
    """The table's own reads, and the header's; its cell and totals say what a reload says."""
    _press_paid(computer, world.water)
    computer.settle()

    assert "GET /grid/phone" not in computer.sent
    assert f"POST /transactions/{world.water.id}/mark-done" in computer.sent
    computer.says_what_a_reload_says(_ON_THE_TABLE)


@pytest.mark.usefixtures("seed_periods_today", "seed_companion")
def test_mark_paid_on_a_companions_page(app, browser, seed_user):
    """Their card is drawn paid in its place: one request, and the page is not loaded again."""
    template = make_expense_template(
        db.session, seed_user, amount="42.00", name="Haircut", companion_visible=True,
    )
    row = generate_row_of(template, current_pay_period(seed_user["user"].id))
    db.session.commit()
    window = browser.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    companion = Grid(window.new_page(), sign_in_seed_companion(app))
    companion.visit("/companion")

    _mark_paid(companion, row)

    assert companion.sent == [f"POST /transactions/{row.id}/mark-done"]
    card = companion.page.locator(f'[data-mobile-txn-id="{row.id}"]')
    now = card.inner_text()
    assert "\u2713" in now
    companion.page.reload()
    companion.settle()
    assert card.inner_text() == now
    window.close()
