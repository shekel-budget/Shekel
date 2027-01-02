"""Add Transaction in a real browser: by the pointer, a thumb and the keyboard alone.

step#6532.  The name is typed, the rows he has appear under it, and one is picked or a new one
made (ruling#8002).  ``tests/test_routes/test_add_transaction`` holds what each answer says.  Only
a browser shows what this grades: where the keyboard goes as the window is redrawn, that nothing
typed is lost by it, that one press adds once, and what a small box of an empty cell does on
Escape, F2 and a press of its dots.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_the_add_window.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable
from decimal import Decimal

import pytest
from flask.testing import FlaskClient
from playwright.sync_api import Locator, Page

from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transaction import Transaction
from tests._empty import EMPTY_LIST
from tests._events import purchases_of
from tests._test_helpers import add_txn
from tests.manual._app_window import AppWindow, in_view, pressed, too_small

SIZES = pytest.mark.parametrize("size", ["computer", 390, 360])


class AddsToIt(AppWindow):
    """The grid in one browser window, with what its Add Transaction holds.

    Attributes:
        errors: What htmx complained of.
    """

    def __init__(self, page: Page, client: FlaskClient) -> None:
        """Answer *page* by *client*, and open the grid."""
        super().__init__(page, client)
        self.errors: list[str] = []
        page.on("console", lambda line: (
            self.errors.append(line.text) if "htmx:" in line.text else None
        ))
        self.visit("/grid")

    def open(self) -> None:
        """Open the window from the page's Add."""
        self.page.locator('button[aria-label="Add"]:visible').click()
        self.page.locator('.dropdown-item[hx-get*="/transactions/add"]:visible').click()
        self.settle()

    def types(self, words: str) -> None:
        """Type *words* where the keyboard is."""
        self.page.keyboard.type(words, delay=20)
        self.settle()

    def keys(self, *names: str) -> None:
        """Press each key in turn."""
        for name in names:
            self.page.keyboard.press(name)
            self.settle()

    @property
    def window(self) -> Locator:
        """The window on the screen."""
        return self.page.locator("#addTransactionModal.show")

    @property
    def rows(self) -> Locator:
        """The rows under the name, a new one last."""
        return self.window.locator("#add-rows button")

    def amount(self) -> str:
        """What the amount holds."""
        return self.window.locator("#add_txn_amount").input_value()

    def says(self) -> str:
        """What the window says, in words."""
        return " ".join(self.window.inner_text().split())

    def keyboard_is_in(self) -> str:
        """The id of the box the keyboard is in, or what the button there says."""
        return self.page.evaluate("""() => {
            const at = document.activeElement;
            return at.id || at.textContent.trim().split("\\n")[0];
        }""")

    def adds(self) -> None:
        """Press Add."""
        self.window.get_by_role("button", name="Add", exact=True).click()
        self.settle()

    def saves(self) -> int:
        """How many times an add was sent."""
        return self.sent.count("POST /transactions")

    @property
    def cell(self) -> Locator:
        """The first empty cell of the page's one row that has any."""
        return self.page.locator(".txn-empty-cell").first


@pytest.fixture(name="plan")
def _plan(seed_user) -> Callable[..., Transaction]:
    """Return what plans an amount of a name in a paycheck, and saves it."""
    def made(period: PayPeriod, name: str, amount: str, **said: object) -> Transaction:
        row = add_txn(db.session, seed_user, period, name, amount, **said)
        db.session.commit()
        return row
    return made


@pytest.fixture(name="groceries")
def _groceries(plan, seed_periods_today) -> Transaction:
    """$600.00 set aside in the paycheck holding today, with an empty cell in the next."""
    return plan(
        seed_periods_today[4], "Groceries", "600.00", is_envelope=True, category_key="Groceries",
    )


def _bought(envelope: Transaction) -> list[Decimal]:
    """The amount of each purchase from *envelope*, as the database has them now."""
    db.session.expire_all()
    return [purchase.amount for purchase in purchases_of(envelope)]


def _plans(name: str) -> list[Decimal]:
    """The amount of each plan called *name*, in paycheck order, as the database has them now."""
    db.session.expire_all()
    return [
        row.estimated_amount for row in
        db.session.query(Transaction).filter_by(name=name).order_by(
            Transaction.pay_period_id, Transaction.id,
        )
    ]


@SIZES
def test_a_row_is_picked_and_added_to(a_page, auth_client, groceries, size):
    """The list follows what is typed, and the keyboard is in the amount once one is pressed."""
    adds = AddsToIt(a_page(size), auth_client)
    adds.open()
    assert adds.keyboard_is_in() == "add_txn_name"

    adds.types("groc")
    assert adds.rows.count() == 2
    adds.rows.first.click()
    adds.settle()
    assert adds.keyboard_is_in() == "add_txn_amount"
    assert "Comes out of the $600.00 set aside for it. $600.00 is left." in adds.says()

    adds.types("40")
    adds.adds()

    assert adds.saves() == 1
    assert _bought(groceries) == [Decimal("40.00")]
    assert not adds.window.count()
    assert adds.errors == EMPTY_LIST


def test_two_quick_presses_add_once(a_page, auth_client, groceries):
    """A double click on Add is one purchase."""
    adds = AddsToIt(a_page("computer"), auth_client)
    adds.open()
    adds.types("groceries")
    adds.keys("Tab")
    adds.types("40")

    adds.window.get_by_role("button", name="Add", exact=True).dblclick()
    adds.settle()

    assert adds.saves() == 1
    assert _bought(groceries) == [Decimal("40.00")]


def test_a_new_row_by_the_keyboard_alone(a_page, auth_client, groceries):
    """Enter in the name settles it and saves nothing; Enter again saves once all is answered."""
    assert groceries
    adds = AddsToIt(a_page("computer"), auth_client)
    adds.open()
    adds.types("Snow Boots")
    adds.keys("Enter")
    assert "A new row" in adds.says()
    assert adds.keyboard_is_in() == "add_txn_amount"

    adds.types("80")
    adds.keys("Enter")
    assert adds.saves() == 0
    assert adds.keyboard_is_in() == "add_txn_leftover"

    adds.types("U")
    adds.keys("Tab", "Enter")

    assert adds.saves() == 1
    assert _plans("Snow Boots") == [Decimal("80.00")]
    assert adds.errors == EMPTY_LIST


def test_the_arrow_keys_reach_the_rows(a_page, auth_client, groceries):
    """Down into the list and up out of it, and Enter picks."""
    assert groceries
    adds = AddsToIt(a_page("computer"), auth_client)
    adds.open()
    adds.types("groc")

    adds.keys("ArrowDown", "ArrowDown", "ArrowUp")
    assert adds.keyboard_is_in() == "Groceries"
    adds.keys("Enter")

    assert "Adds to the row you have." in adds.says()
    assert adds.keyboard_is_in() == "add_txn_amount"


def test_two_rows_of_one_name_are_asked_about(a_page, auth_client, plan, seed_periods_today):
    """Of two categories: the keyboard is put on the first of them, and Enter picks it."""
    for category in ("Groceries", "Rent"):
        plan(seed_periods_today[4], "Snow Boots", "30.00", category_key=category)
    adds = AddsToIt(a_page("computer"), auth_client)
    adds.open()
    adds.types("snow boots")

    adds.keys("Tab")
    assert "You have 2 rows with this name." in adds.says()
    assert adds.keyboard_is_in() == "Snow Boots"
    adds.keys("Enter")

    assert "Adds to the row you have." in adds.says()
    assert adds.keyboard_is_in() == "add_txn_amount"


@SIZES
def test_a_new_row_is_in_view_under_a_long_list(
    a_page, auth_client, plan, seed_periods_today, size,
):
    """Twelve rows that begin with what is typed: a tap reaches New row with nothing scrolled."""
    for number in range(12):
        plan(seed_periods_today[4], f"Claude {number}", "10.00")
    adds = AddsToIt(a_page(size), auth_client)
    adds.open()
    adds.types("claude")

    assert adds.rows.count() == 13
    assert adds.rows.last.inner_text().startswith("New row: claude")
    assert in_view(adds.rows.last)


@SIZES
def test_a_new_row_that_is_his_turns_to_it(a_page, auth_client, groceries, size):
    """By its category, with the amount kept, and it says so where it is seen."""
    adds = AddsToIt(a_page(size), auth_client)
    adds.open()
    adds.types("Groceries")
    adds.rows.last.click()
    adds.settle()
    adds.types("33")

    adds.window.locator("#add_txn_category").select_option(
        label=groceries.category.display_name,
    )
    adds.settle()

    said = adds.window.locator("#add-name [role=alert]")
    assert said.inner_text() == "You have this row already, so this adds to it."
    assert adds.amount() == "33"
    assert adds.window.locator("#add_txn_category").count() == 0
    adds.adds()
    assert _bought(groceries) == [Decimal("33.00")]


@SIZES
def test_a_paycheck_that_changed_is_said_and_adds_nothing(a_page, auth_client, groceries, size):
    """Its money closed in another tab: the window says so, the amount kept, and adds then."""
    adds = AddsToIt(a_page(size), auth_client)
    adds.open()
    adds.types("groceries")
    adds.rows.first.click()
    adds.settle()
    adds.types("40")
    assert auth_client.post(f"/transactions/{groceries.id}/cancel").status_code == 200

    adds.adds()

    said = adds.window.locator("#add-name [role=alert]")
    assert said.inner_text() == (
        "That paycheck changed after you opened this, so nothing was added. Here is what adding "
        "does now."
    )
    assert in_view(said)
    assert _plans("Groceries") == [Decimal("600.00")]
    assert adds.amount() == "40"

    adds.adds()
    assert adds.saves() == 2
    assert _plans("Groceries") == [Decimal("600.00"), Decimal("40.00")]
    assert adds.errors == EMPTY_LIST


@SIZES
def test_an_ended_paycheck_asks_for_the_day(a_page, auth_client, plan, seed_periods_today, size):
    """Its Day comes up blank, and Add sends nothing and puts the keyboard there until it is said.

    The $40.00 typed before the paycheck was changed stays.
    """
    ended, now = seed_periods_today[3:5]
    earlier, groceries = (
        plan(paycheck, "Groceries", amount, is_envelope=True, category_key="Groceries")
        for paycheck, amount in ((ended, "500.00"), (now, "600.00"))
    )
    adds = AddsToIt(a_page(size), auth_client)
    adds.open()
    adds.types("groceries")
    adds.rows.first.click()
    adds.settle()
    adds.types("40")
    day = adds.window.locator("#add_txn_day")
    assert day.input_value()

    adds.window.locator("#add_txn_period").select_option(str(ended.id))
    adds.settle()
    assert "Comes out of the $500.00 set aside for it." in adds.says()
    assert day.input_value() == ""
    adds.adds()
    assert (adds.saves(), adds.keyboard_is_in(), adds.amount()) == (0, "add_txn_day", "40")

    day.fill(ended.start_date.isoformat())
    adds.adds()
    assert (_bought(earlier), _bought(groceries)) == ([Decimal("40.00")], EMPTY_LIST)
    assert adds.errors == EMPTY_LIST


@pytest.mark.parametrize("size", [390, 360])
def test_a_thumb_reaches_each(a_page, auth_client, groceries, size):
    """Every control is 44 pixels or more each way: the list, a row he has, and a new one."""
    assert groceries
    adds = AddsToIt(a_page(size), auth_client)
    adds.open()
    adds.types("groc")
    assert too_small(pressed(adds.window)) == EMPTY_LIST

    adds.rows.first.click()
    adds.settle()
    assert too_small(pressed(adds.window)) == EMPTY_LIST

    adds.window.get_by_role("button", name="Change the name").click()
    adds.settle()
    adds.rows.last.click()
    adds.settle()
    assert too_small(pressed(adds.window)) == EMPTY_LIST


@pytest.mark.usefixtures("groceries")
class TestTheSmallBox:
    """An empty cell of a row he has."""

    def test_enter_adds_what_is_typed(self, a_page, auth_client):
        """The box takes the keyboard as it opens, and the cell then holds the amount."""
        adds = AddsToIt(a_page("computer"), auth_client)
        cell = adds.page.locator("td:has(> .txn-empty-cell)").first.element_handle()
        adds.cell.click()
        adds.settle()

        adds.types("75")
        adds.keys("Enter")

        assert adds.saves() == 1
        assert _plans("Groceries") == [Decimal("600.00"), Decimal("75.00")]
        assert "$75" in cell.inner_text()
        assert adds.errors == EMPTY_LIST

    @pytest.mark.parametrize("leaves", ["Escape", "a press elsewhere"])
    def test_left_it_is_blank_again(self, a_page, auth_client, leaves):
        """And can be opened again."""
        adds = AddsToIt(a_page("computer"), auth_client)
        blank = adds.page.locator(".txn-empty-cell").count()
        adds.cell.click()
        adds.settle()
        adds.types("75")
        assert adds.page.locator(".txn-empty-cell").count() == blank - 1

        if leaves == "Escape":
            adds.keys("Escape")
        else:
            adds.page.mouse.click(640, 890)
            adds.settle()

        assert adds.page.locator(".txn-empty-cell").count() == blank
        assert adds.saves() == 0
        adds.cell.click()
        adds.settle()
        assert adds.page.locator(".txn-quick-input").input_value() == ""

    @pytest.mark.parametrize("opens", ["F2", "its dots"])
    def test_the_whole_window_takes_what_was_typed(self, a_page, auth_client, opens):
        """On the cell's own row and paycheck; shut, the cell is blank again."""
        adds = AddsToIt(a_page("computer"), auth_client)
        blank = adds.page.locator(".txn-empty-cell").count()
        adds.cell.click()
        adds.settle()
        adds.types("75")

        if opens == "F2":
            adds.keys("F2")
        else:
            adds.page.locator(".txn-expand-btn").click()
            adds.settle()

        assert adds.amount() == "75"
        assert "Nothing is set aside for it in this paycheck" in adds.says()
        assert adds.keyboard_is_in() == "add_txn_amount"
        adds.keys("Escape")
        assert not adds.window.count()
        assert adds.page.locator(".txn-empty-cell").count() == blank
        assert adds.errors == EMPTY_LIST

    def test_where_something_came_since_it_says_so(
        self, a_page, auth_client, plan, seed_periods_today,
    ):
        """Filled in another tab: a message on the page, nothing added, and the box still there."""
        adds = AddsToIt(a_page("computer"), auth_client)
        adds.cell.click()
        adds.settle()
        plan(
            seed_periods_today[5], "Groceries", "50.00", is_envelope=True,
            category_key="Groceries",
        )

        adds.types("75")
        adds.keys("Enter")

        assert "Groceries changed in that paycheck" in adds.page.locator(
            "#anchor-ack-mount",
        ).inner_text()
        assert _plans("Groceries") == [Decimal("600.00"), Decimal("50.00")]
        assert adds.page.locator(".txn-quick-input").input_value() == "75"
