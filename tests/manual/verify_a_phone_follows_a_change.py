"""Change an item on the grid in a real browser, and see every place it is drawn follow.

step#4866, on a phone; the table's totals and balances, on a computer, are step#7148's.  A phone
draws one item in several places: its row, its paycheck's totals, its line
and every later balance on the Plan tab, and the header's "your bank should show".  After each
change made on the row or in the window it opens (step#7758), each of them must say what loading
the page again says, with an open window left open and what was half typed still there; after two
changes, the second made while the first is being read; and once the phone is turned, which shows
the table instead.

``tests/test_routes/test_grid/test_phone_figures.py`` holds the read's answer to the page's.  Only
a browser shows what this grades: that the read is sent, that its pieces land, what the owner had
open and typed, and which of two answers is left on the screen.

The browser talks to the app in-process, and a read can be held (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_phone_follows_a_change.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.utils.dates import display_today
from tests._cards import payoffs_around_a_charge
from tests._events import bought
from tests._hand_paid_bills import monthly_bill
from tests._test_helpers import (
    create_envelope_txn,
    current_pay_period,
    generate_row_of,
    make_expense_template,
)
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.manual._app_window import COMPUTER, AppWindow
from tests.manual._grid_items import three_items

#: A phone upright and on its side.
PHONE, PHONE_ON_ITS_SIDE = {"width": 390, "height": 844}, {"width": 844, "height": 390}

#: Longer than a row, a Plan paycheck or a tab takes to open.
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
        rows: says('#mobile-this-period .mobile-txn-card'),
        totals: says('[id^="mobile-tp-income-total-"], [id^="mobile-tp-expense-total-"]'),
        summary: says('[id^="mobile-tp-summary-"]'),
        plan: says('#plan-accordion .accordion-item'),
        cells: says('.grid-table td.cell'),
        subtotals: says('.grid-table tbody[id]'),
        foot: says('.grid-table tfoot'),
    };
}"""

#: The places each layout shows; the other's are hidden, and read again once it is turned.
_ON_A_PHONE = ("header", "rows", "totals", "summary", "plan")
_ON_THE_TABLE = ("header", "cells", "subtotals", "foot")

#: What one load of the page asks: the page, and then the count of bills to pay in its top bar.
_A_LOAD = ["GET /grid", "GET /grid/to-pay"]


class Grid(AppWindow):
    """The grid in one browser window, and what each place of it says of the money."""

    def visit(self, path: str = "/grid") -> None:
        """Open the grid, or the page at *path*."""
        super().visit(path)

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
        *three_items(seed_user, now),
        next_paycheck=payoffs[1].pay_period_id,
    )
    db.session.commit()
    return made


@pytest.fixture(name="phone")
def _phone(request, browser, auth_client) -> Iterator[Grid]:
    """The owner's grid on a phone held upright, its items there before it is opened."""
    request.getfixturevalue("world")
    window = browser.new_context(viewport=PHONE, has_touch=True, is_mobile=True)
    grid = Grid(window.new_page(), auth_client)
    grid.visit()
    yield grid
    window.close()


@pytest.fixture(name="computer")
def _computer(request, browser, auth_client) -> Iterator[Grid]:
    """The owner's grid in a computer's window, its items there before it is opened."""
    request.getfixturevalue("world")
    window = browser.new_context(viewport=COMPUTER)
    grid = Grid(window.new_page(), auth_client)
    grid.visit()
    yield grid
    window.close()


# ── What a finger does ──────────────────────────────────────────────


def _row(item: Transaction | Transfer) -> str:
    """The selector of *item*'s row on This Period."""
    kind = "txn" if isinstance(item, Transaction) else "xfer"
    return f'.mobile-txn-card[data-{kind}-id="{item.id}"]'


def _open(grid: Grid, item: Transaction | Transfer) -> None:
    """Tap *item*'s row, and wait for the window it opens to take a press."""
    grid.tap(_row(item))
    grid.page.wait_for_selector("#txn-popover [data-item-name]")
    grid.page.wait_for_timeout(OPENED_MS)


def _shut(grid: Grid) -> None:
    """Press the window's X."""
    grid.tap('#txn-popover [data-action="close-popover"]')


def _pay(grid: Grid, item: Transaction | Transfer) -> None:
    """Open *item*'s window and press Paid, or the two presses that close an envelope."""
    _open(grid, item)
    closes = isinstance(item, Transaction) and item.tracks_purchases
    for says in ("Close envelope", "All spent") if closes else ("Paid",):
        grid.tap(f'#txn-popover button:has-text("{says}")')
    grid.settle()


def _buy(grid: Grid, envelope: Transaction, amount: str, *, on_the_card: bool = False) -> None:
    """Add a purchase of *amount* in *envelope*'s window, which must be open."""
    form = f"#buy-{envelope.id}"
    grid.page.fill(f'{form} [name="amount"]', amount)
    grid.page.fill(f'{form} [name="description"]', "Store")
    if on_the_card:
        grid.tap(f'{form} label:has-text("Credit card")')
    grid.tap(f"{form} button[type=submit]")
    grid.settle()


def _press_paid(grid: Grid, item: Transaction) -> None:
    """Press Paid in *item*'s cell of the table."""
    cell = f'[id^="txn-cell-"]:has([data-txn-id="{item.id}"])'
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


def _edit_the_purchase(grid: Grid, _world: World) -> None:
    """Open the one purchase of Groceries, and change it to $80.00."""
    grid.tap("#txn-popover .item-window__purchase")
    opened = "#txn-popover .item-window__opened"
    grid.page.fill(f'{opened} [name="amount"]', "80.00")
    grid.tap(f"{opened} button[type=submit]")
    grid.settle()


def _delete_the_purchase(grid: Grid, _world: World) -> None:
    """Open the one purchase of Groceries, press its Delete, and Confirm in the app's window."""
    grid.tap("#txn-popover .item-window__purchase")
    grid.tap("#txn-popover .item-window__opened button[hx-delete]")
    grid.tap("#confirmModalYes")
    grid.settle()


class TestEveryPlaceFollowsAChange:
    """After each change a row can make, every place says what a reload says."""

    @pytest.mark.parametrize("item", ["groceries", "water"])
    def test_paid_in_its_window(self, phone, world, item):
        """An envelope and a bill: one save, one read of what a phone shows, no page load."""
        before = phone.says(_ON_A_PHONE)
        _pay(phone, getattr(world, item))

        assert phone.says(_ON_A_PHONE) != before
        assert phone.sent.count("GET /grid/phone") == 1
        assert "GET /grid" not in phone.sent
        phone.says_what_a_reload_says(_ON_A_PHONE)

    def test_a_transfer_paid_in_its_window(self, phone, world):
        """Its door asks for the page, for the other side's sake: loaded once."""
        _pay(phone, world.transfer)

        assert [read for read in phone.sent if read in _A_LOAD] == _A_LOAD
        phone.says_what_a_reload_says(_ON_A_PHONE)

    def test_a_bill_paid_by_hand_is_paid_on_its_row(self, phone, seed_user):
        """One press of the row's own Paid: no window opens, and the page is not loaded."""
        now = current_pay_period(seed_user["user"].id)
        gas = monthly_bill(seed_user, now, now.start_date.day)
        db.session.commit()
        phone.visit()
        before = phone.says(_ON_A_PHONE)

        phone.tap(f"{_row(gas)} [data-pays-now]")
        phone.settle()

        assert phone.says(_ON_A_PHONE) != before
        assert phone.sent[0] == f"POST /transactions/{gas.id}/mark-done"
        assert phone.sent.count("GET /grid/phone") == 1
        assert "GET /grid" not in phone.sent
        assert not phone.page.locator("#txn-popover:not(.d-none)").count()
        phone.says_what_a_reload_says(_ON_A_PHONE)

    @pytest.mark.parametrize(("change", "sent", "says"), [
        (lambda grid, world: _buy(grid, world.groceries, "230.00"),
         "POST", "Groceries $230 / $200"),
        (lambda grid, world: _buy(grid, world.groceries, "20.00", on_the_card=True),
         "POST", "Groceries $50 / $200"),
        (_edit_the_purchase, "PATCH", "Groceries $80 / $200"),
        (_delete_the_purchase, "DELETE", "Groceries $200"),
    ], ids=["past the budget", "on the card", "edited", "deleted"])
    def test_a_purchase_in_its_window(
        self, phone, world, change: Callable[[Grid, World], None], sent: str, says: str,
    ):
        """The window stays, the row behind it follows, and shutting it loads nothing.

        Groceries holds $30.00 of its $200.00 before each but the first.
        """
        if says != "Groceries $230 / $200":
            bought(world.groceries, Decimal("30.00"), display_today())
            db.session.commit()
            phone.visit()
        _open(phone, world.groceries)

        change(phone, world)

        row = phone.page.locator(_row(world.groceries))
        assert [press.split()[0] for press in phone.sent if not press.startswith("GET")] == [sent]
        assert " ".join(row.inner_text().split()) == says
        assert phone.page.locator("#txn-popover .item-window").is_visible()
        _shut(phone)
        phone.settle()
        assert "GET /grid" not in phone.sent
        phone.says_what_a_reload_says(_ON_A_PHONE)

    def test_two_changes_the_second_while_the_first_is_read(self, phone, world):
        """Water and then Groceries are paid, each read held: the last one asked for stands."""
        phone.holding = ("/grid/phone", "/anchor-display")
        _pay(phone, world.water)
        _pay(phone, world.groceries)
        assert phone.deliver_the_held() == 4

        phone.says_what_a_reload_says(_ON_A_PHONE)


class TestWhatTheOwnerHadOpenStays:
    """The read lands while the owner is doing something else on the page."""

    def test_what_is_half_typed_in_an_open_window(self, phone, world):
        """Water is paid, and while the read is on its way a purchase is begun in Groceries."""
        phone.holding = ("/grid/phone",)
        _pay(phone, world.water)
        _open(phone, world.groceries)
        amount = phone.page.locator(f'#buy-{world.groceries.id} [name="amount"]')
        amount.tap()
        phone.page.keyboard.type("12.3")
        assert phone.deliver_the_held() == 1
        phone.page.keyboard.type("4")

        assert amount.input_value() == "12.34"

    def test_an_open_paycheck_on_the_plan_tab(self, phone, world):
        """The next paycheck is open there when a purchase is added, and still is, read again."""
        toggle = f"#plan-toggle-{world.next_paycheck}"
        phone.tap("#mobile-tab-plan")
        phone.tap(toggle)
        phone.tap("#mobile-tab-this-period")
        _open(phone, world.groceries)
        _buy(phone, world.groceries, "230.00")
        _shut(phone)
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
        _pay(phone, world.water)
        phone.tap("#mobile-tab-plan")
        phone.page.locator(f"#plan-toggle-{world.next_paycheck}").tap()
        assert phone.deliver_the_held() == 1

        assert phone.page.locator(f"#plan-period-{world.next_paycheck}").is_visible()


class TestThePhoneIsTurned:
    """On its side a phone is wide enough for the table, which the rows' read does not draw."""

    @pytest.mark.parametrize("back", [False, True], ids=["once", "and back"])
    def test_after_a_change_the_page_is_loaded_again(self, phone, world, back):
        """The table says what a reload says, and so do the rows once it is turned back."""
        _open(phone, world.groceries)
        _buy(phone, world.groceries, "230.00")
        _shut(phone)
        phone.sent.clear()

        phone.page.set_viewport_size(PHONE_ON_ITS_SIDE)
        phone.settle()
        assert phone.sent == _A_LOAD
        if back:
            phone.page.set_viewport_size(PHONE)
            phone.settle()
            assert phone.sent == _A_LOAD
        phone.says_what_a_reload_says(_ON_A_PHONE if back else _ON_THE_TABLE)

    def test_a_change_made_on_its_side(self, phone, world):
        """Paid is pressed in the table, and the phone is turned upright: the rows follow."""
        phone.page.set_viewport_size(PHONE_ON_ITS_SIDE)
        phone.settle()
        assert not phone.sent
        phone.page.locator(
            f'[id^="txn-cell-"]:has([data-txn-id="{world.water.id}"]) .paybtn',
        ).evaluate("(b) => b.click()")
        phone.settle()
        assert "GET /grid/phone" not in phone.sent

        phone.page.set_viewport_size(PHONE)
        phone.settle()
        phone.says_what_a_reload_says(_ON_A_PHONE)

    def test_with_nothing_changed_nothing_happens(self, phone, world):
        """What is half typed in an open window is there when it is turned and turned back."""
        _open(phone, world.groceries)
        phone.sent.clear()
        amount = f'#buy-{world.groceries.id} [name="amount"]'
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

    card = companion.page.locator(f'[data-mobile-txn-id="{row.id}"]')
    card.tap()
    companion.page.wait_for_timeout(OPENED_MS)
    companion.tap('.mobile-card-expansion.show button[aria-label^="Mark "]')
    companion.settle()

    assert companion.sent == [f"POST /transactions/{row.id}/mark-done"]
    now = card.inner_text()
    assert "\u2713" in now
    companion.page.reload()
    companion.settle()
    assert card.inner_text() == now
    window.close()
