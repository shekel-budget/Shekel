"""Save ticks in the window over the grid in a real browser, and see every item say so.

step#7156.  "Has your bank taken these yet?" opens over ``/grid`` after a balance is typed, and
its save settles many items at once while its answer draws none of them.  On a computer the table
is read again behind the open window, and where that has not landed when the window closes the
page is loaded; on a phone the page is loaded as the window closes (``static/js/items_read.js``).
After each, everything in both layouts must say what loading the page again says, and on a
computer the owner's place in the table and the message about their bank must still be there.

The window over a card's balance form saves the balance and its ticks together and closes
(step#7183), so the page is loaded then on both.

``tests/test_routes/test_grid/test_items_read.py`` holds what the read answers.  Only a browser
shows what this grades: when it is sent, which answer is left on the screen, and what is lost.

It drives the page as ``verify_a_phone_follows_a_change.py`` does, whose ``Grid`` it uses: a read
can be HELD, so "before the answer" is a state and never a race.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_save_in_the_window.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

import pytest
import time_machine
from playwright.sync_api import Browser, Locator, Route

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import transfer_service
from app.utils.dates import display_today
from tests._events import bought
from tests._test_helpers import add_txn, current_pay_period, derived_span
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.manual.verify_a_phone_follows_a_change import (  # pylint: disable=unused-import
    COMPUTER,
    OPENED_MS,
    Grid,
    World,
    _browser,
    _computer,
    _open,
    _phone,
    _press_paid,
    _world,
)

#: The window that follows a typed balance.
WINDOW = "#reconcileModal"

#: Everything a layout says and offers: each element's own words, what a screen reader is told,
#: and each button, in page order.  Read whether or not it is on the screen.
_READ = """(layout) => Array.from(document.querySelectorAll(layout + ' *'), (e) => [
    e.tagName, e.id, e.getAttribute('aria-label') || '',
    Array.from(e.childNodes).filter((n) => n.nodeType === Node.TEXT_NODE)
        .map((n) => n.textContent.replace(/\\s+/g, ' ').trim()).join(' ').trim(),
].join('|')).filter((said) => !/^(DIV|SPAN|I|TR|TBODY|COL)\\|\\|\\|$/.test(said))"""

_PLACE = """() => {
    const table = document.querySelector('.grid-scroll-wrapper');
    return [table.scrollLeft, table.scrollTop];
}"""

TABLE, CARDS = ".grid-table", "#mobile-grid"


@pytest.fixture(name="bought_at_the_store")
def _bought_at_the_store(world: World) -> int:
    """A $30.00 purchase in Groceries nobody has seen the bank take, and its id."""
    made = bought(world.groceries, Decimal("30.00"), display_today())
    db.session.commit()
    return made.ref


# ── What the owner does ─────────────────────────────────────────────


def _type_the_balance(
    grid: Grid, balance: str = "800.00", opens: str = WINDOW,
) -> Locator:
    """Type what the bank shows in the page's header; return the window that *opens*."""
    grid.page.locator("#anchor-display").click()
    grid.settle()
    grid.page.fill('[name="anchor_balance"]', balance)
    grid.page.locator('form[id^="anchor-editor-"] button[type=submit]').click()
    grid.settle()
    window = grid.page.locator(opens)
    assert window.is_visible()
    _mark_the_page(grid)
    grid.sent.clear()
    return window


def _tick(window: Locator, *boxes: tuple[str, int]) -> None:
    """Tick each of *boxes*, a field's name and an id, in the open window."""
    for field, item in boxes:
        window.locator(f'input[name="{field}"][value="{item}"]').check()


def _save(grid: Grid, window: Locator) -> None:
    """Press the window's save and wait for what it sets off."""
    window.locator("form button[type=submit]").click()
    grid.settle()


def _save_and_read(grid: Grid, window: Locator) -> None:
    """Press the window's save and wait for the table's read, however busy the machine is."""
    with grid.page.expect_response(lambda answer: urlsplit(answer.url).path == "/grid"):
        window.locator("form button[type=submit]").click()
    grid.settle()


def _close(grid: Grid, window: Locator) -> None:
    """Close the window by its Not now, and wait for what that sets off."""
    window.locator(".modal-footer button").click()
    grid.settle()


def _click_the_cell(grid: Grid, item_id: int) -> None:
    """Click a row's cell in the table and close its popup, so the keyboard's cell is that one."""
    grid.page.locator(f'[id^="txn-cell-{item_id}-"] .txn-open').click()
    grid.page.wait_for_timeout(OPENED_MS)
    grid.page.keyboard.press("Escape")
    grid.settle()


# ── What the page did ───────────────────────────────────────────────


def _mark_the_page(grid: Grid) -> None:
    """Leave a mark on the page that loading it again takes away."""
    grid.page.evaluate("window.opened = true")


def _was_loaded_again(grid: Grid) -> bool:
    """Whether the page was loaded since it was marked."""
    return not grid.page.evaluate("Boolean(window.opened)")


def _is_loaded_again(grid: Grid) -> None:
    """Wait for the page to be loaded since it was marked, however busy the machine is."""
    grid.page.wait_for_function("!window.opened")
    grid.settle()


def _totals_reads(grid: Grid) -> list[str]:
    """The addresses the table's totals are asked for at after a change, by the page's own word."""
    return grid.page.evaluate("""() => Array.from(
        document.querySelectorAll('.d-md-block [hx-trigger*="balanceChanged"]'),
        (read) => new URL(read.getAttribute('hx-get'), location).pathname)""")


def _reads(grid: Grid) -> int:
    """How often ``/grid`` was asked for, by the table's read or by a load."""
    return grid.sent.count("GET /grid")


def _says_what_a_reload_says(grid: Grid, layout: str) -> None:
    """Assert that everything *layout* says and offers is what the page loaded again does."""
    now = grid.page.evaluate(_READ, layout)
    grid.page.reload()
    grid.settle()
    assert now
    assert now == grid.page.evaluate(_READ, layout)


def _cell(grid: Grid, item_id: int) -> str | None:
    """What a screen reader is told of a row's cell in the table."""
    return grid.page.locator(f'[id^="txn-cell-{item_id}-"] .txn-open').get_attribute("aria-label")


#: What can be ticked on checking's list: the fields and ids of each kind.
_KINDS: "dict[str, Callable[[World, int], list[tuple[str, int]]]]" = {
    "a bill": lambda world, bought_id: [("transaction_ids", world.water.id)],
    "an envelope": lambda world, bought_id: [("transaction_ids", world.groceries.id)],
    "a transfer": lambda world, bought_id: [("transfer_ids", world.transfer.id)],
    "a purchase": lambda world, bought_id: [("entry_ids", bought_id)],
    "all of them": lambda world, bought_id: [
        ("transaction_ids", world.water.id), ("transaction_ids", world.groceries.id),
        ("transfer_ids", world.transfer.id), ("entry_ids", bought_id),
    ],
}


#: The window over a card's balance form, before its balance is saved.
CARD_WINDOW = "#card-balance-window"

#: What is done in that window's list: the box, and whether it is left ticked.
_ON_THE_CARD: dict[str, tuple[str, bool]] = {
    "a purchase ticked": ('input[name="entry_ids"]', True),
    "a payment unticked": ('input[type="checkbox"][name^="transfer_balance_answer"]', False),
}


def _save_in_the_cards_window(grid: Grid, world: World, act: tuple[str, bool]) -> None:
    """Mark the Visa's next payment paid, type the $75.00 it is owed, do *act*, and save."""
    card = db.session.query(Account).filter_by(name="Visa").one()
    payment = db.session.query(Transfer).filter_by(
        to_account_id=card.id, pay_period_id=world.next_paycheck).one()
    transfer_service.settle_transfer(payment.id, payment.user_id)
    db.session.commit()
    grid.visit(f"/grid?account_id={card.id}")
    window = _type_the_balance(grid, "75.00", CARD_WINDOW)
    box, ticked = act
    assert window.locator(box).first.is_checked() is not ticked
    window.locator(box).first.set_checked(ticked)
    grid.settle()
    window.locator("button[type=submit]").click()
    _is_loaded_again(grid)
    assert not window.is_visible()


# ── On a computer ───────────────────────────────────────────────────


class TestOnAComputer:
    """The table is read again behind the window."""

    @pytest.mark.parametrize("kind", _KINDS)
    def test_each_kind(self, bought_at_the_store, computer, world, kind):
        """One read, no load, and the message, its link and the table's place are kept."""
        computer.page.set_viewport_size({"width": 800, "height": 420})
        computer.page.evaluate(
            "document.querySelector('.grid-scroll-wrapper').scrollTo(120, 90)")
        window = _type_the_balance(computer)
        before = computer.page.evaluate(_READ, TABLE)
        _tick(window, *_KINDS[kind](world, bought_at_the_store))
        _save_and_read(computer, window)
        # The table says nothing of what the bank has taken of an envelope.
        assert (computer.page.evaluate(_READ, TABLE) == before) is (kind == "a purchase")
        _close(computer, window)

        assert _reads(computer) == 1
        assert not _was_loaded_again(computer)
        assert computer.page.evaluate(_PLACE) == [120, 90]
        assert computer.page.locator("#anchor-ack-mount .toast.show a").is_visible()
        _says_what_a_reload_says(computer, TABLE)

    @pytest.mark.parametrize("query", ["?periods=3&offset=1", "?periods=3&offset=-1&show_all=1"])
    def test_the_columns_and_rows_shown_stay(self, computer, world, query):
        """The table asked for is the one on the screen, wherever the owner had moved it."""
        computer.visit(f"/grid{query}")
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.water.id))
        _save_and_read(computer, window)
        _close(computer, window)

        assert _reads(computer) == 1
        assert not _was_loaded_again(computer)
        _says_what_a_reload_says(computer, TABLE)

    @pytest.mark.parametrize("done", _ON_THE_CARD)
    def test_the_window_over_a_cards_balance(self, computer, world, done):
        """The Visa's grid: a purchase put on it is ticked, or a payment it holds is unticked."""
        _save_in_the_cards_window(computer, world, _ON_THE_CARD[done])

        _says_what_a_reload_says(computer, TABLE)

    def test_the_next_press_works(self, computer, world):
        """Paid on Groceries, and its popup, in the cells the read put there."""
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.water.id))
        _save_and_read(computer, window)
        _close(computer, window)
        computer.sent.clear()

        _press_paid(computer, world.groceries)
        computer.settle()
        reads = _totals_reads(computer)
        assert reads
        assert [computer.sent.count(f"GET {read}") for read in reads] == [1] * len(reads)
        computer.page.locator(f'[id^="txn-cell-{world.water.id}-"] .txn-open').click()
        computer.page.wait_for_timeout(OPENED_MS)
        assert "Water" in computer.page.locator("#txn-popover").inner_text()
        computer.page.keyboard.press("Escape")

        assert not _was_loaded_again(computer)
        _says_what_a_reload_says(computer, TABLE)

    def test_two_saves_the_second_while_the_first_is_read(self, computer, world):
        """The older read is dropped, and the newer one says both."""
        window = _type_the_balance(computer)
        computer.holding = ("/grid",)
        for item in (world.water, world.groceries):
            _tick(window, ("transaction_ids", item.id))
            _save(computer, window)
        assert computer.deliver_the_held() == 2
        assert "Paid" in _cell(computer, world.water.id)
        assert "Paid" in _cell(computer, world.groceries.id)
        _close(computer, window)

        assert not _was_loaded_again(computer)
        _says_what_a_reload_says(computer, TABLE)

    def test_the_window_closed_while_the_table_is_read(self, computer, world):
        """The page is loaded, once, and the read that was on its way lands nowhere."""
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.water.id))
        computer.holding = ("/grid",)
        _save(computer, window)
        computer.holding = ()
        _close(computer, window)
        _is_loaded_again(computer)
        assert _reads(computer) == 2
        _mark_the_page(computer)
        _press_paid(computer, world.groceries)
        assert computer.deliver_the_held() == 1

        assert not _was_loaded_again(computer)
        _says_what_a_reload_says(computer, TABLE)

    def test_a_popup_opened_by_a_key_as_the_window_fades(self, computer, world):
        """It holds the load, so the read on its way must not take its cell from under it."""
        _click_the_cell(computer, world.groceries.id)
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.water.id))
        computer.holding = ("/grid",)
        _save(computer, window)
        # A fade long enough for the popup to open in it.
        window.evaluate("(fading) => { fading.style.transitionDuration = '1s'; }")
        window.locator(".modal-footer button").click()
        computer.page.keyboard.press("Enter")
        computer.settle()
        computer.settle()
        assert not _was_loaded_again(computer)
        assert computer.page.locator("#txn-popover").is_visible()
        assert computer.deliver_the_held() == 1

        assert computer.page.evaluate("activePopoverAnchor.isConnected")
        computer.page.keyboard.press("Escape")
        computer.settle()
        _is_loaded_again(computer)
        _says_what_a_reload_says(computer, TABLE)

    def test_space_pays_a_bill_as_the_window_fades(self, computer, world):
        """The read made before that press lands in the fade: the bill it paid still says so."""
        _click_the_cell(computer, world.groceries.id)
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.water.id))
        computer.holding = ("/grid", "/mark-done")
        _save(computer, window)
        window.evaluate("(fading) => { fading.style.transitionDuration = '1s'; }")
        window.locator(".modal-footer button").click(no_wait_after=True)
        paid = f"/transactions/{world.groceries.id}/mark-done"
        with computer.page.expect_request(lambda asked: asked.url.endswith(paid)):
            computer.page.keyboard.press("Space")
        computer.page.wait_for_timeout(100)
        assert computer.deliver_the_held() == 2
        computer.settle()

        assert "Paid" in _cell(computer, world.groceries.id)
        assert "Paid" in _cell(computer, world.water.id)
        _says_what_a_reload_says(computer, TABLE)

    def test_space_after_a_save_pays_no_bill_that_was_not_picked(self, computer, world, seed_user):
        """Zebra's cell is picked, and Aardvark, added elsewhere since, moves every row down.

        The totals land just before the table, and what they set off lands just after it.
        """
        paycheck = current_pay_period(seed_user["user"].id)
        zebra = add_txn(db.session, seed_user, paycheck, "Zebra", "10.00")
        db.session.commit()
        computer.visit()
        _click_the_cell(computer, zebra.id)
        add_txn(db.session, seed_user, paycheck, "Aardvark", "10.00")
        db.session.commit()
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.groceries.id))
        computer.holding = ("/grid", *_totals_reads(computer))
        _save(computer, window)
        assert computer.deliver_the_held() == len(_totals_reads(computer)) + 1
        _close(computer, window)
        assert not _was_loaded_again(computer)
        assert computer.page.locator("td.cell-focused").count() == 0
        computer.sent.clear()
        computer.page.keyboard.press("Space")
        computer.settle()

        assert not computer.sent
        said = db.session.query(Transaction).filter(Transaction.name.in_(["Water", "Zebra"]))
        db.session.expire_all()
        assert {bill.name: bill.status.name for bill in said} == {
            "Water": "Projected", "Zebra": "Projected",
        }

    @pytest.mark.parametrize("saved_before", [False, True], ids=["the first", "a second"])
    def test_the_window_closed_before_its_save_is_answered(self, computer, world, saved_before):
        """The page is loaded as the answer comes, whether or not an earlier save was read."""
        window = _type_the_balance(computer)
        if saved_before:
            _tick(window, ("transaction_ids", world.groceries.id))
            _save(computer, window)
        _tick(window, ("transaction_ids", world.water.id))
        computer.holding = ("/reconcile",)
        _save(computer, window)
        _close(computer, window)
        assert not _was_loaded_again(computer)
        assert computer.deliver_the_held() == 1

        _is_loaded_again(computer)
        assert "Paid" in _cell(computer, world.water.id)
        _says_what_a_reload_says(computer, TABLE)

    def test_a_popup_opened_before_a_late_answer_keeps_what_is_typed(self, computer, world):
        """The load waits for the popup to be closed."""
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.water.id))
        computer.holding = ("/reconcile",)
        _save(computer, window)
        _close(computer, window)
        computer.page.locator(
            f'[id^="txn-cell-{world.groceries.id}-"] .txn-open',
        ).click()
        computer.page.wait_for_timeout(OPENED_MS)
        box = computer.page.locator('#txn-popover input[type="number"]').first
        box.fill("212.34")
        assert computer.deliver_the_held() == 1

        assert not _was_loaded_again(computer)
        assert box.input_value() == "212.34"
        computer.page.keyboard.press("Escape")
        computer.settle()
        _is_loaded_again(computer)
        _says_what_a_reload_says(computer, TABLE)

    def test_paid_pressed_just_after_an_early_close(self, computer, world):
        """The table's own Paid is unanswered as the late answer loads the page: both are kept."""
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.water.id))
        computer.holding = ("/reconcile", "/mark-done")
        _save(computer, window)
        _close(computer, window)
        _press_paid(computer, world.groceries)
        assert computer.deliver_the_held() == 2

        assert "Paid" in _cell(computer, world.water.id)
        assert "Paid" in _cell(computer, world.groceries.id)
        _says_what_a_reload_says(computer, TABLE)

    @pytest.mark.parametrize("failure", [204, 429, 500, "no network", "another page"])
    def test_a_read_that_fails(self, computer, world, failure):
        """The page is loaded as the window closes."""
        def fail(route: Route) -> None:
            """Answer the table's read by *failure*, and leave a load of the page alone."""
            if route.request.is_navigation_request():
                route.fallback()
            elif failure == "no network":
                route.abort()
            elif failure == "another page":
                route.fulfill(status=200, content_type="text/html", body="<h1>Sign in</h1>")
            else:
                route.fulfill(status=failure, body="")

        window = _type_the_balance(computer)
        computer.page.route(lambda url: url.split("?")[0].endswith("/grid"), fail)
        _tick(window, ("transaction_ids", world.water.id))
        _save(computer, window)
        assert not _was_loaded_again(computer)
        _close(computer, window)

        _is_loaded_again(computer)
        assert "Paid" in _cell(computer, world.water.id)
        _says_what_a_reload_says(computer, TABLE)

    def test_a_refusal_and_then_a_good_save(self, computer, world):
        """A figure too large is refused: nothing is read or loaded until a save is good."""
        window = _type_the_balance(computer)
        _tick(window, ("transaction_ids", world.water.id))
        amount = f'input[name="settled_amount-{world.water.id}"]'
        window.locator(amount).fill("10000000000.00")
        _save(computer, window)
        assert window.locator(".alert-danger").is_visible()
        _close(computer, window)
        assert _reads(computer) == 0
        assert not _was_loaded_again(computer)

        window = _type_the_balance(computer, "801.00")
        _tick(window, ("transaction_ids", world.water.id))
        _save(computer, window)
        assert _reads(computer) == 1
        _close(computer, window)
        _says_what_a_reload_says(computer, TABLE)


def test_a_page_left_open_over_a_payday(
    browser: Browser, seed_user, seed_periods_today, request: pytest.FixtureRequest,
):
    """Opened the evening before, saved in the next morning: the page is loaded at the close.

    The grid begins at today's paycheck, so what the read is answered with begins one paycheck
    later than the page, and anything outside the table that names a paycheck names the old one.
    """
    now = derived_span(current_pay_period(seed_user["user"].id))
    this, after = (
        paycheck for paycheck in seed_periods_today
        if derived_span(paycheck).period_index in (now.period_index, now.period_index + 1)
    )
    # 6 or 7 in the evening of the paycheck's last day, the owner's clock.
    evening = datetime.combine(now.end_date, time(23), UTC)
    with time_machine.travel(evening, tick=True):
        client = request.getfixturevalue("auth_client")
        old = add_txn(db.session, seed_user, this, "Water", "61.00")
        new = add_txn(db.session, seed_user, after, "Power", "100.00")
        db.session.commit()
        context = browser.new_context(viewport=COMPUTER)
        grid = Grid(context.new_page(), client)
        grid.visit()
        first = grid.page.locator(".period-header").first.inner_text()
    with time_machine.travel(evening + timedelta(hours=12), tick=True):
        window = _type_the_balance(grid, "900.00")
        _tick(window, ("transaction_ids", old.id))
        _save(grid, window)
        assert not _was_loaded_again(grid)
        _close(grid, window)
        _is_loaded_again(grid)
        assert grid.page.locator(".period-header").first.inner_text() != first

        _press_paid(grid, new)
        grid.settle()
        _says_what_a_reload_says(grid, TABLE)
    context.close()


# ── On a phone ──────────────────────────────────────────────────────


class TestOnAPhone:
    """The page is loaded as the window closes."""

    @pytest.mark.parametrize("kind", _KINDS)
    def test_each_kind(self, bought_at_the_store, phone, world, kind):
        """An opened card's buttons and its purchases say what was ticked."""
        _open(phone, world.groceries)
        window = _type_the_balance(phone)
        _tick(window, *_KINDS[kind](world, bought_at_the_store))
        _save(phone, window)
        assert not _was_loaded_again(phone)
        assert _reads(phone) == 0
        _close(phone, window)

        _is_loaded_again(phone)
        assert _reads(phone) == 1
        _says_what_a_reload_says(phone, CARDS)

    @pytest.mark.parametrize("done", _ON_THE_CARD)
    def test_the_window_over_a_cards_balance(self, phone, world, done):
        """The Visa's grid: a purchase put on it is ticked, or a payment it holds is unticked."""
        _save_in_the_cards_window(phone, world, _ON_THE_CARD[done])

        assert _reads(phone) == 1
        _says_what_a_reload_says(phone, CARDS)


# ── What must not be read or loaded ─────────────────────────────────


@pytest.mark.usefixtures("world")
def test_another_window_closed_loads_nothing(computer):
    """Add Transaction opened and closed, and the typed balance's window closed unsaved.

    Add Transaction asks for its line about the money set aside each time it opens (ruling#7574).
    """
    window = _type_the_balance(computer)
    _close(computer, window)
    computer.page.locator('[data-bs-target="#addTransactionModal"]').click()
    computer.page.wait_for_timeout(OPENED_MS)
    computer.page.locator("#addTransactionModal .btn-close").click()
    computer.settle()

    assert not _was_loaded_again(computer)
    assert computer.sent == ["GET /transactions/new/unplanned"]


def test_the_same_save_from_the_dashboard(computer, world):
    """That page redraws its own figures: it is not loaded, and the grid is not asked for."""
    said = []
    computer.page.on("pageerror", lambda error: said.append(str(error)))
    computer.visit("/dashboard")
    computer.page.locator('[hx-get*="anchor-form"]').first.click()
    computer.settle()
    computer.page.fill('[name="anchor_balance"]', "800.00")
    computer.page.locator('form[id^="anchor-editor-"] button[type=submit]').click()
    computer.settle()
    _mark_the_page(computer)
    computer.sent.clear()
    window = computer.page.locator(WINDOW)
    _tick(window, ("transaction_ids", world.water.id))
    _save(computer, window)
    _close(computer, window)

    assert not _was_loaded_again(computer)
    assert _reads(computer) == 0
    assert not said


def test_two_saves_over_the_accounts_own_page(computer, world, seed_user):
    """The second save's answer lands in the window, not in the same list on the page behind."""
    computer.visit(f"/accounts/{seed_user['account'].id}/details")
    computer.page.locator('[hx-get*="anchor-form"]').first.click()
    computer.settle()
    computer.page.fill('[name="anchor_balance"]', "800.00")
    computer.page.locator('form[id^="anchor-editor-"] button[type=submit]').click()
    computer.settle()
    window = computer.page.locator(WINDOW)
    for item in (world.water, world.groceries):
        box = f'input[name="transaction_ids"][value="{item.id}"]'
        _tick(window, ("transaction_ids", item.id))
        _save(computer, window)
        assert window.locator(box).count() == 0
        assert computer.page.locator(f"main {box}").count() == 0
