"""Press a grid item's act in a real browser, and see the short message say it and take it back.

step#7758.  After Paid, Skip, Move and the rest the window shuts and a short message at the
screen's foot says what was done, for six seconds, with an Undo where one press takes it back.
Most acts load the page again, so there the message comes with the next page.

``tests/test_routes/test_grid/test_what_a_press_says.py`` holds what it says and that its Undo
leaves every stored fact as it was.  Only a browser shows what this grades: that it is seen after
the page's own load, where it stands, how long, one at a time, that it gives way to an open
window, that its Undo is heard whatever the six seconds do, and that both themes can be read.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_what_a_press_says.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable
from decimal import Decimal
from typing import NamedTuple

import pytest
from playwright.sync_api import Locator

from app.extensions import db
from app.models.transaction import Transaction
from tests._cards import add_savings
from tests._test_helpers import add_txn, create_transfer, current_pay_period
from tests.manual._app_window import AppWindow, pressed, too_small

#: Longer than a window takes to come up and take a press.
OPENED_MS = 600

#: How long the message stands (``data-bs-delay``), and how long to wait for it to have gone.
STANDS_MS, GONE_MS = 6000, 6800

#: The least two colours may differ to be read as text (WCAG 1.4.3).
AA_TEXT = 4.5

SIZES = ("computer", 390, 360)

#: How far the message's words and its Undo stand out from what is behind them.
_CONTRASTS = """(message) => {
    const light = (says) => {
        const [r, g, b] = says.match(/[\\d.]+/g).slice(0, 3).map((part) => {
            const c = part / 255;
            return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
        });
        return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const behind = light(getComputedStyle(message).backgroundColor);
    return Array.from(message.querySelectorAll('span, button'), (part) => {
        const ink = light(getComputedStyle(part).color);
        return (Math.max(ink, behind) + 0.05) / (Math.min(ink, behind) + 0.05);
    });
}"""

#: What stands on the screen at the message's middle.
_OVER_IT = """(message) => {
    const box = message.getBoundingClientRect();
    const seen = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
    return seen.closest('#act-said, #txn-popover, #bottom-sheet-backdrop')?.id;
}"""


class Items(NamedTuple):
    """Two bills of this paycheck, and money to savings, which a computer draws in two cells."""

    water: Transaction
    phone: Transaction


class Grid(AppWindow):
    """The grid in one browser window, and the message at its foot."""

    @property
    def message(self) -> Locator:
        """The short message on the screen."""
        return self.page.locator("#act-said .act-said:visible")

    def says(self) -> str:
        """The one message's words, without its Undo's."""
        assert self.message.count() == 1
        return self.message.locator("span").inner_text()

    def undo(self) -> None:
        """Press the message's Undo, and wait for what it sets off."""
        self.message.locator("button").click()
        self.settle()

    @property
    def is_a_phone(self) -> bool:
        """Whether the page is held in a hand."""
        return self.page.viewport_size["width"] < 768

    def open(self, item: Transaction) -> None:
        """Press *item*'s amount or its row, and wait for its window to take a press."""
        self.page.locator(
            f'.mobile-txn-card[data-txn-id="{item.id}"]:visible' if self.is_a_phone
            else f'.txn-open[data-txn-id="{item.id}"]'
        ).first.click()
        self.page.wait_for_selector("#txn-popover [data-item-name]")
        self.page.wait_for_timeout(OPENED_MS)

    def press(self, says: str) -> None:
        """Press the button of the open window that *says* so, and wait for its answer."""
        self.page.locator(f'#txn-popover button:visible:has-text("{says}")').first.click()
        self.settle()

    def skip(self, item: Transaction) -> None:
        """Leave *item* out this once, by its window's menu."""
        self.open(item)
        self.page.locator("#txn-popover button:has(.bi-three-dots)").click()
        self.press("Skip")

    def check(self, item: Transaction) -> None:
        """Press the check beside *item*'s amount, on a computer."""
        cell = f'[id^="txn-cell-"]:has([data-txn-id="{item.id}"])'
        self.page.locator(f"{cell} .txn-open").hover()
        self.page.locator(f"{cell} .paybtn").click()
        self.settle()


@pytest.fixture(name="items")
def _items(seed_user, seed_periods_today) -> Items:
    """Water at $61.00 and Phone at $45.00, not paid, in the paycheck holding today."""
    assert seed_periods_today
    now = current_pay_period(seed_user["user"].id)
    made = Items(
        add_txn(db.session, seed_user, now, "Water", "61.00"),
        add_txn(db.session, seed_user, now, "Phone", "45.00"),
    )
    create_transfer(
        seed_user, seed_user["account"], add_savings(seed_user), now, Decimal("50.00"),
    )
    db.session.commit()
    return made


@pytest.fixture(name="grid_on")
def _grid_on(items, a_page, auth_client) -> Callable[["str | int"], Grid]:
    """Open the owner's grid on a computer or a phone, its items there before it."""
    assert items

    def grid_on(size: "str | int") -> Grid:
        grid = Grid(a_page(size), auth_client)
        grid.visit("/grid")
        assert grid.message.count() == 0
        return grid

    return grid_on


def _read(item: Transaction) -> Transaction:
    """*item* as the database has it now."""
    db.session.expire_all()
    return db.session.get(Transaction, item.id)


def _state_of(item: Transaction) -> str:
    """What *item* is: "Projected", "Paid" or "Cancelled"."""
    return _read(item).status.name


@pytest.mark.parametrize("size", SIZES)
class TestItIsSeen:
    """Whether the page stays or loads again, and on a phone too."""

    def test_where_the_page_stays(self, grid_on, items, size):
        """Paid in the window: the window shuts, the page stays, and Undo opens the bill again."""
        grid = grid_on(size)
        grid.open(items.water)
        grid.press("Paid")

        assert grid.page.locator("#txn-popover").is_hidden()
        assert "GET /grid" not in grid.sent
        assert grid.says() == "Water paid, $61.00."

        grid.undo()
        assert grid.sent.count("GET /grid") == 1
        assert grid.says() == "Water is open again."
        assert _state_of(items.water) == "Projected"

    def test_after_the_page_has_loaded_again(self, grid_on, items, size):
        """Skipped by the window's menu, which loads the page: said on the page that comes."""
        grid = grid_on(size)
        grid.skip(items.water)

        assert grid.sent.count("GET /grid") == 1
        assert grid.says() == "Water skipped this time."
        assert _state_of(items.water) == "Cancelled"

        grid.undo()
        assert grid.says() == "Water is planned again."
        assert _state_of(items.water) == "Projected"
        assert not grid.message.locator("button").count()

    def test_it_stands_at_the_foot_and_goes_by_itself(self, grid_on, items, size):
        """All of it on the screen, in the middle, its Undo wide enough for a thumb; then gone."""
        grid = grid_on(size)
        grid.open(items.water)
        grid.press("Paid")

        box, window = grid.message.bounding_box(), grid.page.viewport_size
        assert box["x"] >= 0 and box["x"] + box["width"] <= window["width"]
        assert window["height"] - 40 <= box["y"] + box["height"] <= window["height"]
        assert abs(box["x"] + box["width"] / 2 - window["width"] / 2) < 1
        assert not too_small(pressed(grid.message))
        assert grid.page.evaluate("document.documentElement.scrollWidth <= innerWidth")

        grid.page.mouse.move(5, 5)
        grid.page.wait_for_timeout(GONE_MS)
        assert grid.message.count() == 0

    @pytest.mark.parametrize("theme", ("light", "dark"))
    def test_it_can_be_read(self, grid_on, items, size, theme):
        """Its words and its Undo in each theme."""
        grid = grid_on(size)
        grid.page.evaluate(
            "(theme) => { document.documentElement.dataset.bsTheme = theme; }", theme,
        )
        grid.open(items.water)
        grid.press("Paid")

        contrasts = grid.message.evaluate(_CONTRASTS)
        assert len(contrasts) == 2
        assert min(contrasts) >= AA_TEXT, contrasts


class TestOneAtATime:
    """The newest takes the place of the one before."""

    def test_two_checks_one_after_the_other(self, grid_on, items):
        """The second press's message, and its Undo is the second bill's."""
        grid = grid_on("computer")
        grid.check(items.water)
        assert grid.says() == "Water paid, $61.00."
        grid.check(items.phone)
        assert grid.says() == "Phone paid, $45.00."

        grid.undo()
        assert (_state_of(items.water), _state_of(items.phone)) == ("Paid", "Projected")

    def test_the_seconds_are_its_own(self, grid_on, items):
        """The first one's six seconds end, and the second still stands."""
        grid = grid_on("computer")
        grid.check(items.water)
        grid.page.wait_for_timeout(STANDS_MS - 2500)
        grid.check(items.phone)
        grid.page.mouse.move(5, 5)
        grid.page.wait_for_timeout(2500)
        assert grid.says() == "Phone paid, $45.00."


class TestBesideAnOpenWindow:
    """What is pressed next comes first."""

    @pytest.mark.parametrize("size", (390, 360))
    def test_a_phones_sheet_covers_it(self, grid_on, items, size):
        """A finger on the sheet's foot presses the sheet's own buttons."""
        grid = grid_on(size)
        grid.open(items.water)
        grid.press("Paid")
        grid.open(items.phone)

        assert grid.message.count() == 1
        assert grid.message.evaluate(_OVER_IT) in ("txn-popover", "bottom-sheet-backdrop")

    def test_its_undo_leaves_the_window_and_what_is_typed(self, grid_on, items):
        """Phone's window stays open with its note; the page waits for it to shut."""
        grid = grid_on("computer")
        # Wide enough that the window, which would cover the message, stands clear of it.
        grid.page.set_viewport_size({"width": 1800, "height": 1000})
        grid.check(items.water)
        grid.open(items.phone)
        grid.page.locator("#txn-popover").get_by_role("button", name="Edit", exact=True).click()
        note = grid.page.locator('#txn-popover [name="notes"]')
        note.fill("half typed")

        grid.undo()

        assert _state_of(items.water) == "Projected"
        assert note.input_value() == "half typed"
        assert "GET /grid" not in grid.sent
        grid.page.locator('#txn-popover [data-action="close-popover"]').click()
        grid.settle()
        assert grid.sent.count("GET /grid") == 1
        assert grid.says() == "Water is open again."


class TestItsUndoIsHeard:
    """An answer has somewhere to land, whatever the six seconds did."""

    def test_an_answer_that_comes_after_the_message_has_gone(self, grid_on, items):
        """A slow line: the bill is open again in the database, and the page says so."""
        grid = grid_on("computer")
        grid.check(items.water)
        grid.holding = (f"/transactions/{items.water.id}",)
        grid.undo()
        grid.page.mouse.move(5, 5)
        grid.page.evaluate("document.activeElement.blur()")
        grid.page.wait_for_timeout(GONE_MS)
        assert grid.message.count() == 0
        assert "GET /grid" not in grid.sent

        assert grid.deliver_the_held() == 1

        assert grid.sent.count("GET /grid") == 1
        assert grid.says() == "Water is open again."

    @pytest.mark.parametrize("size", SIZES)
    def test_one_refused(self, grid_on, items, size, auth_client):
        """Changed on another screen since: said among the page's messages, and nothing undone."""
        grid = grid_on(size)
        grid.open(items.water)
        grid.press("Paid")
        moved_on = auth_client.patch(
            f"/transactions/{items.water.id}", data={
                "notes": "from the other screen", "version_id": _read(items.water).version_id,
            },
        )
        assert moved_on.status_code == 200

        grid.undo()

        assert grid.page.locator("#anchor-ack-mount .toast:visible").inner_text().strip() == (
            "This was changed again since, so nothing was undone. Reload the page to see it."
        )
        assert _state_of(items.water) == "Paid"
