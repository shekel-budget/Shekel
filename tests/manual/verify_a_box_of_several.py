"""Open a box of several purchases in a real browser, and press what is in its list.

step#6532.  Two pairs of Snow Boots in one paycheck are one box with their total and a small 2, and
a press on it lists them (ruling#7985, ruling#8002).
``tests/test_routes/test_grid/test_a_box_of_several.py`` holds what each answer says.  Only a
browser shows what this grades: that each answer lands where it should with the window left open,
that a second quick press pays nothing twice, and that the keyboard and a thumb reach it all.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_box_of_several.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from decimal import Decimal

import pytest
from flask.testing import FlaskClient
from playwright.sync_api import Locator, Page

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from tests._empty import EMPTY_LIST
from tests._grid_reads import cell_id
from tests._popups import recorded
from tests._test_helpers import add_txn, current_pay_period
from tests.manual._app_window import AppWindow, in_view, pressed, too_small

SIZES = pytest.mark.parametrize("size", ["computer", 390, 360])


class BoxWindow(AppWindow):
    """The grid in one browser window, with a box's list open over it.

    Attributes:
        errors: What the page's scripts raised, and what htmx complained of.
    """

    def __init__(self, page: Page, client: FlaskClient) -> None:
        """Answer *page* by *client*, letting no script error by."""
        super().__init__(page, client)
        self.errors: list[str] = []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.on("console", lambda line: (
            self.errors.append(line.text) if "htmx:" in line.text else None
        ))

    @property
    def box(self) -> Locator:
        """The box on the page: the cell's amount, or a phone's row."""
        return self.page.locator("[data-box]:visible").first

    @property
    def window(self) -> Locator:
        """The window on the screen."""
        return self.page.locator("#txn-popover:not(.d-none) .item-window")

    def show(self, by_keyboard: bool = False) -> None:
        """Open the grid, and the box's list by a press, or by Enter on the box's cell."""
        self.visit("/grid")
        if by_keyboard:
            self.box.evaluate(
                "(e) => e.closest('td').dispatchEvent(new MouseEvent('click', {bubbles: true}))",
            )
            self.page.keyboard.press("Enter")
        else:
            self.box.click()
        self.settle()

    @property
    def pays(self) -> Locator:
        """Each line's Paid, from the top."""
        return self.window.locator(".box-list .btn")

    def says(self) -> str:
        """What the list says of its total, in words."""
        return " ".join(
            self.window.locator(".item-window__amount, .item-window__said").all_inner_texts(),
        )


@pytest.fixture(name="boots")
def _boots(seed_user, seed_periods_today) -> list[Transaction]:
    """$30.00 and $12.50, in the paycheck holding today."""
    assert seed_periods_today
    now = current_pay_period(seed_user["user"].id)
    rows = [
        add_txn(db.session, seed_user, now, "Snow Boots", amount, category_key="Groceries")
        for amount in ("30.00", "12.50")
    ]
    db.session.commit()
    return rows


@SIZES
def test_each_is_paid_from_the_list(a_page, auth_client, boots, size):
    """The list stays open through both, and the box behind it follows each."""
    shows = BoxWindow(a_page(size), auth_client)
    shows.show()
    assert "$42.50 still to pay" in shows.says()
    assert "2" in shows.box.inner_text()

    shows.pays.first.click()
    shows.settle()
    assert "$30.00 paid, $12.50 still to pay" in shows.says()
    assert "1/2" in shows.box.inner_text()

    shows.pays.first.click()
    shows.settle()
    assert "All paid" in shows.says()
    assert "1/2" not in shows.box.inner_text()
    assert [recorded(row.id)[:2] for row in boots] == [
        (ref_cache.status_id(StatusEnum.DONE), Decimal(amount)) for amount in ("30.00", "12.50")
    ]
    assert shows.errors == EMPTY_LIST


def test_one_paid_goes_to_todays_paycheck_once_the_list_is_shut(
    a_page, auth_client, seed_user, seed_periods_today,
):
    """Both pairs are the next paycheck's, and the first is paid today.

    What is paid counts in the paycheck of its day (ruling#8017), so the $30.00 leaves the list,
    which stays open on the $12.50.  Another cell changed than the one it was opened from, so the
    page is loaded again, and no sooner than the X.
    """
    after = seed_periods_today[5]
    first, second = (
        add_txn(db.session, seed_user, after, "Snow Boots", amount, category_key="Groceries")
        for amount in ("30.00", "12.50")
    )
    db.session.commit()
    shows = BoxWindow(a_page("computer"), auth_client)
    shows.show()
    shows.sent.clear()

    shows.pays.first.click()
    shows.settle()
    assert "$12.50 still to pay" in shows.says()
    assert shows.window.locator(".box-line").count() == 1
    assert "GET /grid" not in shows.sent

    shows.window.locator('[data-action="close-popover"]').click()
    shows.settle()
    assert "GET /grid" in shows.sent
    cells = [
        shows.page.locator(f"#{cell_id(row, period_id)}").inner_text()
        for row, period_id in ((first, seed_periods_today[4].id), (second, after.id))
    ]
    assert cells[0].startswith("$30") and cells[1].startswith("$12"), cells
    assert shows.errors == EMPTY_LIST


def test_an_undo_over_the_list_reads_the_page_again(a_page, auth_client, boots):
    """The first pair paid in the list and taken back: the box says both are to pay, at once.

    The list goes with the page it stood on, as after any other Undo, and opened again it has
    two to pay.  A phone's sheet stands over the message, so there it is pressed once the list
    is shut.
    """
    shows = BoxWindow(a_page("computer"), auth_client)
    shows.show()
    shows.pays.first.click()
    shows.settle()
    assert "1/2" in shows.box.inner_text()
    shows.sent.clear()

    shows.page.locator("#act-said .act-said__undo").click()
    shows.settle()

    assert "GET /grid" in shows.sent
    assert shows.window.count() == 0
    assert "1/2" not in shows.box.inner_text()
    assert recorded(boots[0].id)[0] == ref_cache.status_id(StatusEnum.PROJECTED)
    shows.box.click()
    shows.settle()
    assert "$42.50 still to pay" in shows.says()
    assert shows.errors == EMPTY_LIST


def test_an_undo_beside_what_is_typed_waits_for_it(a_page, auth_client, boots):
    """The first pair paid, the second's window opened from the list, and 11.00 typed there.

    Undo takes the payment back and the 11.00 stays; the page is read once the window is shut.
    """
    shows = BoxWindow(a_page("computer"), auth_client)
    shows.show()
    shows.pays.first.click()
    shows.settle()
    shows.page.locator(f"#box-line-{boots[1].id}").click()
    shows.settle()
    shows.window.locator("[data-amount]").fill("11.00")
    shows.sent.clear()

    shows.page.locator("#act-said .act-said__undo").click()
    shows.settle()

    assert recorded(boots[0].id)[0] == ref_cache.status_id(StatusEnum.PROJECTED)
    assert shows.window.locator("[data-amount]").input_value() == "11.00"
    assert "GET /grid" not in shows.sent

    shows.window.locator('[data-action="close-popover"]').click()
    shows.settle()
    assert "GET /grid" in shows.sent
    assert "1/2" not in shows.box.inner_text()
    assert shows.errors == EMPTY_LIST


@SIZES
def test_one_is_opened_and_the_list_come_back_to(a_page, auth_client, boots, size):
    """The second's own window in the list's place, its amount put right, and the list again."""
    shows = BoxWindow(a_page(size), auth_client)
    shows.show()

    shows.page.locator(f"#box-line-{boots[1].id}").click()
    shows.settle()
    assert shows.window.count() == 1
    assert shows.window.locator("[data-amount]").input_value() == "12.50"

    shows.window.locator(".box-back").click()
    shows.settle()
    assert shows.window.count() == 1
    assert "$42.50 still to pay" in shows.says()
    assert shows.errors == EMPTY_LIST


def test_two_quick_presses_pay_one(a_page, auth_client, boots):
    """A double click on Paid sends one press: the second pair is not paid by the other click."""
    shows = BoxWindow(a_page("computer"), auth_client)
    shows.show()

    shows.pays.first.dblclick()
    shows.settle()

    assert shows.sent.count(f"POST /transactions/{boots[0].id}/mark-done") == 1
    assert shows.sent.count(f"POST /transactions/{boots[1].id}/mark-done") == 0
    assert "$30.00 paid, $12.50 still to pay" in shows.says()


@SIZES
def test_a_refused_one_says_why_at_the_top(a_page, auth_client, boots, size):
    """Cancelled in another tab: the reason is on the screen, and the list is still there."""
    shows = BoxWindow(a_page(size), auth_client)
    shows.show()
    assert auth_client.post(f"/transactions/{boots[1].id}/cancel").status_code == 200

    shows.pays.nth(1).click()
    shows.settle()

    said = shows.window.locator("#popup-refusal")
    assert said.inner_text().strip()
    assert in_view(said)
    assert shows.window.locator(".box-line").count() == 2


def test_the_keyboard_opens_it(a_page, auth_client, boots):
    """As it opens an item's own window, and Escape shuts it."""
    assert boots
    shows = BoxWindow(a_page("computer"), auth_client)
    shows.show(by_keyboard=True)
    assert "$42.50 still to pay" in shows.says()

    shows.page.keyboard.press("Escape")
    shows.settle()
    assert not shows.window.count()


@pytest.mark.parametrize("size", [390, 360])
def test_a_thumb_reaches_each(a_page, auth_client, boots, size):
    """Every control of the list is 44 pixels or more each way."""
    assert boots
    shows = BoxWindow(a_page(size), auth_client)
    shows.show()

    assert too_small(pressed(shows.window)) == EMPTY_LIST
