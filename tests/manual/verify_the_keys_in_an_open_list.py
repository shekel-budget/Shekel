"""Move through the lists at the head of the grid by the keyboard, in a real browser.

step#7761.  The grid hears the arrow keys and Enter wherever the focus is, to move its cursor
and to open the bill under it.  The lists at the page's head, how much to show and Add, move by
the same keys, so while one is open they are the list's alone (``static/js/grid_keyboard.js``).
Only a browser shows which of the two a key reached.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_the_keys_in_an_open_list.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

import pytest

from app.extensions import db
from tests._test_helpers import add_txn, current_pay_period
from tests.manual._app_window import AppWindow

#: Which cell the grid's cursor is on, by its row and its place in it.
_CURSOR = """() => Array.from(document.querySelectorAll('.grid-table td.cell-focused'),
    (cell) => [cell.parentElement.rowIndex, cell.cellIndex])"""


@pytest.fixture(name="grid")
def _grid(a_page, auth_client, seed_user, seed_periods_today) -> AppWindow:
    """The grid on a computer, one bill in it and the cursor on a blank cell."""
    assert seed_periods_today
    add_txn(db.session, seed_user, current_pay_period(seed_user["user"].id), "Water", "61.00")
    db.session.commit()
    grid = AppWindow(a_page("computer"), auth_client)
    grid.visit("/grid?periods=6")
    grid.page.keyboard.press("ArrowDown")
    assert len(grid.page.evaluate(_CURSOR)) == 1
    return grid


def _in_the_list(grid: AppWindow, opens: str) -> str:
    """Open the list of the button *opens*, go down to its second line, and say which it is.

    Down opens the list on its first line; the grid's cursor must not have moved for either key.
    """
    cursor = grid.page.evaluate(_CURSOR)
    grid.page.locator(opens).focus()
    grid.page.keyboard.press("ArrowDown")
    grid.page.keyboard.press("ArrowDown")
    assert grid.page.evaluate(_CURSOR) == cursor
    return grid.page.evaluate("document.activeElement.textContent.trim()")


def test_a_range_is_picked_by_the_keys(grid):
    """Down twice and Enter ask for 6 paychecks, and open no bill."""
    assert _in_the_list(grid, '[title="How much to show"]') == "6 paychecks"

    grid.sent.clear()
    with grid.page.expect_navigation(url="**/grid?periods=6&offset=0"):
        grid.page.keyboard.press("Enter")
    grid.settle()

    assert "GET /grid" in grid.sent
    assert not [asked for asked in grid.sent if asked.startswith("GET /transactions")]


def test_a_way_to_add_is_picked_by_the_keys(grid):
    """Down twice and Enter go to the transfer form, and open no bill."""
    assert _in_the_list(grid, 'button[aria-label="Add"]') == "Transfer"

    with grid.page.expect_navigation(url="**/transfers/**"):
        grid.page.keyboard.press("Enter")

    assert not [asked for asked in grid.sent if asked.startswith("GET /transactions")]
