"""Tick and search quickly to match one bank line, in a real browser, and see all of it counted.

step#7148.  Under *On my grid already* on the Reconcile page a tick asks for the list again,
priced, and the answer replaces the list.  An item ticked while that read was on its way came back
unticked, and the list priced the first alone: here a deposit of $2,573.42 matched to $2,473.38 and
$100.00 said the two differed by $100.04 and offered to write $2,573.42 to the first.  Letters
typed in the search during a read were lost the same way.

Only a browser shows it: every answer is right for the request that asked for it.  The browser
talks to the app in-process, and a read can be held (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_two_quick_ticks.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Iterator

import pytest
from playwright.sync_api import sync_playwright

from app.extensions import db
from tests._empty import EMPTY_LIST
from tests.manual._app_window import COMPUTER, AppWindow
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import add_txn

#: Longer than a press takes to be sent.
PRESSED_MS = 300
#: The search, the items it lists, and the two the deposit is of.
_SEARCH = ".bank-items input[type=search]"
_BOXES = ".bank-items input[type=checkbox][data-reprices]"
_PAY, _ALLOWANCE = "Data Manager", "Health Insurance Allowance"
#: Longer than the search waits after a letter before it asks.
_PAUSED_MS = 600
#: Where Chromium draws the x that clears a search, from the box's right edge.
_X_FROM_THE_RIGHT = 20


class ItemList(AppWindow):
    """His items one bank line could be, open."""

    def open(self, account_id: int) -> None:
        """Open the one line's list on the account's Reconcile page."""
        self.visit(f"/accounts/{account_id}/statements/reconcile")
        self.page.locator(".bank-line label", has_text="It's one of these").click()
        self.settle()
        assert self.page.locator(_BOXES).count() == 2
        self.sent.clear()

    def tick(self, name: str) -> None:
        """Tick the item called *name*."""
        self.page.locator(".bank-item", has_text=name).locator("input").first.click()
        self.page.wait_for_timeout(PRESSED_MS)

    def type(self, letters: str) -> None:
        """Type *letters* where the search's caret is."""
        self.page.keyboard.type(letters, delay=40)

    def searched(self) -> str:
        """What the search box holds."""
        return self.page.locator(_SEARCH).input_value()

    def names(self) -> list[str]:
        """The items it lists."""
        return self.page.locator(".bank-item-name").all_inner_texts()

    def ticked(self) -> set[str]:
        """The names of the items that are ticked."""
        return {
            item.locator(".bank-item-name").inner_text()
            for item in self.page.locator(".bank-item").all()
            if item.locator("input").first.is_checked()
        }

    def sums(self) -> list[str]:
        """The bank's figure, the ticked items' and the difference, each with a + as money in."""
        return self.page.locator(".bank-items > .bank-note b.font-mono").all_inner_texts()


@pytest.fixture(name="pane")
def _pane(auth_client, seed_user) -> Iterator[ItemList]:
    """A deposit of $2,573.42 on Checking, beside a $2,473.38 paycheck and $100.00 of it."""
    a_bank_line(
        seed_user, an_import(seed_user), amount="2573.42",
        posted_on=seed_user["bootstrap_period"].start_date, description="ACH DEPOSIT PAYROLL",
    )
    for name, amount in ((_PAY, "2473.38"), (_ALLOWANCE, "100.00")):
        add_txn(
            db.session, seed_user, seed_user["bootstrap_period"], name, amount, is_income=True,
        )
    db.session.commit()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        pane = ItemList(browser.new_context(viewport=COMPUTER).new_page(), auth_client)
        pane.open(seed_user["account"].id)
        yield pane
        browser.close()


def test_the_second_ticked_while_the_first_is_read(pane):
    """Both stay ticked and both are priced: 2,473.38 + 100.00 = 2,573.38, $0.04 short."""
    pane.holding = ("/match",)
    pane.tick(_PAY)
    pane.tick(_ALLOWANCE)
    assert pane.deliver_the_held() == 2

    assert pane.ticked() == {_PAY, _ALLOWANCE}
    assert pane.sums() == ["+$2,573.42", "+$2,573.38", "+$0.04"]


def test_a_tick_taken_back_while_it_is_read(pane):
    """Nothing is ticked, so nothing is compared and nothing may be pressed."""
    pane.holding = ("/match",)
    pane.tick(_PAY)
    pane.tick(_PAY)
    assert pane.deliver_the_held() == 2

    assert pane.ticked() == set()
    assert pane.sums() == EMPTY_LIST
    assert pane.page.get_by_role("button", name="Match").count() == 0


def test_a_tick_made_as_the_answer_is_drawn(pane):
    """The list an answer brings listens at once: a tick in the next moment is priced too.

    The next moment is the browser's next task, the soonest a press can reach the page.
    """
    pane.page.evaluate("""(boxes) => {
        const second = () => document.querySelectorAll(boxes)[1].click();
        document.body.addEventListener('htmx:afterSwap', () => setTimeout(second), {once: true});
    }""", _BOXES)
    pane.tick(_PAY)
    pane.settle()

    assert pane.ticked() == {_PAY, _ALLOWANCE}
    assert pane.sums() == ["+$2,573.42", "+$2,573.38", "+$0.04"]


class TestASearchChangedDuringARead:
    """The search goes on from what the box holds, whatever read was on its way."""

    def test_the_searchs_own(self, pane):
        """"Data" is asked for, and " Man" is typed before its answer: one item is of both."""
        pane.page.locator(_SEARCH).click()
        pane.holding = ("/match",)
        pane.type("Data")
        pane.page.wait_for_timeout(_PAUSED_MS)
        pane.type(" Man")
        assert pane.deliver_the_held() == 1

        assert pane.searched() == "Data Man"
        assert pane.names() == [_PAY]
        assert len(pane.sent) == 2

    def test_a_ticks(self, pane):
        """The allowance is ticked and "Data" typed: both items are listed, and it is priced."""
        pane.holding = ("/match",)
        pane.tick(_ALLOWANCE)
        pane.page.locator(_SEARCH).click()
        pane.type("Data")
        assert pane.deliver_the_held() == 1

        assert pane.searched() == "Data"
        assert sorted(pane.names()) == [_PAY, _ALLOWANCE]
        assert pane.ticked() == {_ALLOWANCE}
        assert pane.sums() == ["+$2,573.42", "+$100.00", "+$2,473.42"]

    def test_with_no_key_pressed(self, pane):
        """"Data" is put in the box whole, as a paste by the mouse does: the same is asked for."""
        pane.holding = ("/match",)
        pane.tick(_ALLOWANCE)
        pane.page.locator(_SEARCH).focus()
        pane.page.keyboard.insert_text("Data")
        assert pane.deliver_the_held() == 1

        assert pane.searched() == "Data"
        assert sorted(pane.names()) == [_PAY, _ALLOWANCE]
        assert pane.sums() == ["+$2,573.42", "+$100.00", "+$2,473.42"]

    def test_cleared_by_the_boxs_own_x(self, pane):
        """"Data" is searched, its item ticked and the x pressed: both items, and it is priced."""
        pane.page.locator(_SEARCH).click()
        pane.type("Data")
        pane.settle()
        assert pane.names() == [_PAY]
        pane.holding = ("/match",)
        pane.tick(_PAY)
        box = pane.page.locator(_SEARCH)
        size = box.bounding_box()
        box.click(position={"x": size["width"] - _X_FROM_THE_RIGHT, "y": size["height"] / 2})
        assert pane.searched() == ""
        assert pane.deliver_the_held() == 1

        assert sorted(pane.names()) == [_PAY, _ALLOWANCE]
        assert pane.ticked() == {_PAY}
        assert pane.sums() == ["+$2,573.42", "+$2,473.38", "+$100.04"]
