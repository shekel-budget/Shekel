"""Press the grid's windows in a real browser, opened from a phone's row and from the table.

step#6598, step#7758.  ``/grid`` draws one item in up to three places: the table's cell, which a
phone hides, the This Period row and the Plan tab's line.  A window opened from a row leaves
every one of them saying what is stored: by a read of the phone's figures, or by the page read
again as it closes, where its door asks for that and where a press did not go through.  It says
a refusal at its own top, and cannot be closed while a press is unanswered.  A second tap in the
place of the first, made as it comes up, does nothing.  One opened from the table redraws its
cell and the totals in place, closed before its answer or after (finding#7145).

``tests/test_routes/test_a_phones_popup_says_why.py`` grades what each door answers.  Only a
browser shows what this grades: which presses the script marks, a cell that is drawn and
hidden, a page read again, and an answer that arrives once its popup is closed.

**The browser talks to the app in-process**, as ``verify_raise_refusal_redraw.py`` says:
every request is answered by the Flask test client of the suite's own fixtures, on the
private cluster ``./scripts/test.sh`` gives the run.  A press can be HELD here, its answer
given when the test says, so "before the answer" is a state and never a race.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_popup_over_a_card.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from flask.testing import FlaskClient
from playwright.sync_api import Locator, Page, Route, sync_playwright

from app.extensions import db
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.utils.dates import display_today
from tests.manual._app_window import COMPUTER, ORIGIN, SETTLED_MS, answer, ask
from tests._cards import add_card, add_savings
from tests._events import bought, paid
from tests._form_controls import press
from tests._popups import bills_popup
from tests._test_helpers import add_txn, create_envelope_txn, create_transfer

#: The header ``item_window.js`` sends on a press in a window a row opened, as a browser names it.
OVER_A_CARD = "shekel-said-in-the-window"

#: What a press says when the row was changed elsewhere since its popup opened.
CHANGED_ELSEWHERE = (
    "This was changed somewhere else after you opened it, so nothing was saved. "
    "Close this and open it again."
)

#: A phone upright and on its side.
PHONE, PHONE_ON_ITS_SIDE = {"width": 390, "height": 844}, {"width": 844, "height": 390}

#: How long after a phone's window comes up a tap on it does nothing (``item_window.js``).
TOO_SOON_MS = 500

#: This paycheck in ``seed_periods_today``.
_NOW = 4

#: What each place says of the money, and of the popup.  ``""`` where it is not drawn.
#: A reason is seen when it and the popup's X are what a tap at their middle would touch.
_READ = """() => {
    const says = (all) => Array.from(document.querySelectorAll(all))
        .map((e) => e.textContent.replace(/\\s+/g, ' ').trim()).join(' | ');
    const popup = document.getElementById('txn-popover');
    const reason = popup.querySelector('#popup-refusal .alert');
    const seen = (part) => {
        const at = part && part.getBoundingClientRect();
        return Boolean(at) && part.contains(
            document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2));
    };
    return {
        cells: says('.grid-table .txn-cell, .grid-table [id^="txn-cell-"]'),
        cards: says('#mobile-this-period .mobile-txn-card'),
        plan: says('#plan-accordion .accordion-item'),
        summary: says('[id^="mobile-tp-summary-"]'),
        foot: says('tfoot'),
        open: !popup.classList.contains('d-none'),
        slid: popup.style.transform,
        reason: reason ? reason.textContent.trim() : '',
        reasonSeen: seen(reason) && seen(popup.querySelector('[data-action="close-popover"]')),
        warned: document.querySelectorAll(
            '.grid-table .bi-exclamation-octagon, .grid-table .bi-exclamation-triangle').length,
        left: document.querySelectorAll('body > .d-none:not([id])').length,
    };
}"""

#: Where the money is said, which a page read again would say the same; and the table's of those.
_MONEY = ("cells", "cards", "plan", "summary", "foot")
_THE_TABLES = ("cells", "foot")


class Grid:
    """The grid in one browser window, and what its presses sent.

    Attributes:
        page: The Playwright page.
        marked: For each press sent, whether it said a card opened its popup.
        reads: How many times ``/grid`` itself has been read since it was opened.
        holding: Whether a press is held rather than answered.
    """

    def __init__(self, page: Page, client: FlaskClient) -> None:
        """Answer every request *page* makes with *client*, from now on."""
        self.page = page
        self.marked: list[bool] = []
        self.reads = 0
        self.holding = False
        self._client = client
        self._held: list[Route] = []
        page.route(f"{ORIGIN}/**", self._receive)

    def _receive(self, route: Route) -> None:
        """Answer a request, count a read of the page, or hold a press."""
        request = route.request
        if request.is_navigation_request():
            self.reads += 1
        if request.method != "GET":
            self.marked.append(OVER_A_CARD in request.headers)
            if self.holding:
                self._held.append(route)
                return
        self._answer(route)

    def _answer(self, route: Route) -> None:
        """Give *route* the app's answer."""
        answer(route, ask(self._client, route.request))

    def answer_the_held(self) -> None:
        """Answer every held press in turn, letting what follows each happen."""
        self.holding = False
        while self._held:
            self._answer(self._held.pop(0))
            self.settle()

    def answer_the_last_held(self) -> None:
        """Answer the newest held press alone."""
        self._answer(self._held.pop())
        self.settle()

    def lose_the_held(self, *, stored: bool) -> None:
        """Drop the connection of every held press, after the app has taken it if *stored*."""
        self.holding = False
        while self._held:
            route = self._held.pop(0)
            if stored:
                ask(self._client, route.request)
            route.abort()
        self.settle()

    def settle(self) -> None:
        """Wait past a swap and whatever it sets off."""
        self.page.wait_for_timeout(SETTLED_MS)

    def visit(self) -> None:
        """Open the page, its reads counted from here."""
        self.page.goto(f"{ORIGIN}/grid")
        self.settle()
        self.reads = 0

    def says(self) -> dict:
        """What the page says now."""
        return self.page.evaluate(_READ)

    def says_what_is_stored(self, places: tuple[str, ...] = _MONEY) -> None:
        """Assert that each of *places* says what the page read afresh says."""
        now = self.says()
        self.page.reload()
        self.settle()
        fresh = self.says()
        assert {place: now[place] for place in places} == {
            place: fresh[place] for place in places
        }

    def open_from_card(self, item: Transaction | Transfer) -> None:
        """Tap *item*'s row on This Period, and wait until its window takes a press."""
        self.card(item).tap()
        self._wait_for_the_popup()

    def card(self, item: Transaction | Transfer) -> Locator:
        """*item*'s row on This Period."""
        kind = "txn" if isinstance(item, Transaction) else "xfer"
        return self.page.locator(f'.mobile-txn-card[data-{kind}-id="{item.id}"]')

    def open_from_cell(self, item: Transaction | Transfer) -> None:
        """Click *item*'s amount in the table."""
        kind = "txn" if isinstance(item, Transaction) else "xfer"
        self.page.locator(f'.grid-table [data-{kind}-id="{item.id}"]:visible').first.click()
        self._wait_for_the_popup()

    def _wait_for_the_popup(self) -> None:
        """Wait for the window, and for what draws it to end."""
        self.page.wait_for_selector("#txn-popover [data-item-name]")
        self.page.wait_for_timeout(TOO_SOON_MS + 100)

    def type(self, box: str, value: str) -> None:
        """Type *value* over what the popup's *box* holds."""
        self.page.fill(f'#txn-popover [name="{box}"]', value)

    def press(self, says: str) -> None:
        """Press the popup's button that says *says*."""
        self.page.locator("#txn-popover button:visible", has_text=says).first.click()
        self.settle()

    def press_in_the_menu(self, says: str) -> None:
        """Open the three dots and press the one that says *says*."""
        self.press("More")
        self.press(says)

    def confirm(self) -> None:
        """Say yes to the page's own question, whose first button says no."""
        self.page.locator(".modal.show .modal-footer button:visible").last.click()
        self.settle()

    def close(self) -> None:
        """Press the popup's X."""
        self.page.locator('#txn-popover [data-action="close-popover"]').first.click()
        self.settle()

    def drag(self, down: int) -> None:
        """Take the popup by its handle, move it *down* so many pixels and let go."""
        self.page.evaluate("""(down) => {
            const handle = document.querySelector('.bottom-sheet-handle');
            const at = (y) => ({ bubbles: true, touches: y === null ? [] : [
                new Touch({ identifier: 1, target: handle, clientX: 195, clientY: y })] });
            handle.dispatchEvent(new TouchEvent('touchstart', at(200)));
            handle.dispatchEvent(new TouchEvent('touchmove', at(200 + down)));
            handle.dispatchEvent(new TouchEvent('touchend', at(null)));
        }""", down)

    def buy(self, item: Transaction, amount: str) -> None:
        """Add a purchase of *amount* in the open window's own form."""
        form = f"#txn-popover #buy-{item.id}"
        self.page.fill(f'{form} [name="amount"]', amount)
        self.page.fill(f'{form} [name="description"]', "Store")
        self.page.locator(f"{form} button[type=submit]").click()
        self.settle()

    def remove_every_purchase(self) -> None:
        """Open each purchase in the window, Delete it and say yes, waiting for no answer."""
        lines = self.page.locator("#txn-popover .item-window__purchase")
        for one in range(lines.count()):
            lines.nth(one).click()
            self.settle()
            self.page.locator("#txn-popover [hx-delete*='/entries/']").click()
            self.settle()
            self.confirm()

    def bought(self) -> list[str]:
        """Each purchase the open window lists, ``"Store Dec 30 $12.00"``."""
        lines = self.page.locator("#txn-popover .item-window__purchase").all_inner_texts()
        return [" ".join(line.split()) for line in lines]


def _window(client: FlaskClient, size: dict, *, touch: bool) -> Iterator[Grid]:
    """A browser window of *size* on the owner's grid; no script error is let by."""
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_context(
            viewport=size, has_touch=touch, is_mobile=touch,
        ).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        yield Grid(page, client)
        browser.close()
        assert not errors, errors


@pytest.fixture(name="phone")
def _phone(auth_client) -> Iterator[Grid]:
    """The grid on a phone held upright."""
    yield from _window(auth_client, PHONE, touch=True)


@pytest.fixture(name="computer")
def _computer(auth_client) -> Iterator[Grid]:
    """The grid on a computer."""
    yield from _window(auth_client, COMPUTER, touch=False)


@pytest.fixture(name="bill")
def _bill(seed_user, seed_periods_today) -> Transaction:
    """A ``$50.00`` one-time bill on checking's ``$1,000.00`` this paycheck."""
    row = add_txn(db.session, seed_user, seed_periods_today[_NOW], "Water", "50.00")
    db.session.commit()
    return row


@pytest.fixture(name="rent")
def _rent(seed_user, seed_periods_today) -> Transaction:
    """A second bill this paycheck, ``$200.00``."""
    row = add_txn(db.session, seed_user, seed_periods_today[_NOW], "Rent", "200.00")
    db.session.commit()
    return row


@pytest.fixture(name="xfer")
def _xfer(seed_user, seed_periods_today) -> Transfer:
    """A ``$50.00`` one-time transfer from checking to savings this paycheck."""
    row = create_transfer(
        seed_user, seed_user["account"], add_savings(seed_user),
        seed_periods_today[_NOW], Decimal("50.00"),
    )
    db.session.commit()
    return row


@pytest.fixture(name="groceries")
def _groceries(seed_user, seed_periods_today) -> Transaction:
    """A ``$200.00`` envelope this paycheck."""
    row = create_envelope_txn(
        seed_user, db.session, seed_periods_today[_NOW], "Groceries", "200.00",
    )
    db.session.commit()
    return row


def _change_it_elsewhere(client: FlaskClient, bill: Transaction) -> None:
    """Save the bill's notes from another popup, so one already open is out of date."""
    other = press(bills_popup(client, bill), "Save", notes="Meter read")
    assert other.send(client).status_code == 200


class TestOpenedFromACard:
    """A phone's window: every place follows a press in it, and its refusals are said in it."""

    @pytest.mark.parametrize("button", ["Only change the plan", "Paid"])
    def test_a_change_is_shown_everywhere(self, phone, bill, button):
        """``$64.12`` over ``$50.00``: the row, the Plan tab and the totals, with no page read."""
        phone.visit()
        phone.open_from_card(bill)
        phone.type("estimated_amount", "64.12")
        phone.press(button)

        now = phone.says()
        assert (phone.reads, now["open"], phone.marked) == (0, False, [True])
        assert "$64" in now["cards"] and "$50" not in now["cards"]
        assert "$64" in now["plan"] and "$935.88" in now["plan"]
        assert "$935.88" in now["summary"]
        phone.says_what_is_stored()

    @pytest.mark.parametrize(("button", "reads"), [("Only change the plan", 0), ("Paid", 1)])
    def test_a_transfers_change_is_shown_everywhere(self, phone, xfer, button, reads):
        """The same of a transfer, whose Paid reads the page for its other side's sake."""
        phone.visit()
        phone.open_from_card(xfer)
        phone.type("amount", "64.12")
        phone.press(button)

        now = phone.says()
        assert (phone.reads, now["open"], phone.marked) == (reads, False, [True])
        assert "$64" in now["cards"] and "$935.88" in now["plan"]
        phone.says_what_is_stored()

    @pytest.mark.parametrize("button, card_says", [
        ("Put on credit card", "Water CC $50"), ("Skip it", "Water Cancelled"), ("Delete it", ""),
    ])
    def test_a_press_whose_door_asks_for_the_page_reads_it_once(
        self, phone, bill, seed_user, button, card_says,
    ):
        """The credit card, Skip and Delete change more than the row, or take it off the page."""
        add_card(seed_user)
        db.session.commit()
        phone.visit()
        phone.open_from_card(bill)
        if button == "Put on credit card":
            phone.press(button)
        else:
            phone.press_in_the_menu(button)
        if button == "Delete it":
            phone.confirm()

        now = phone.says()
        assert (phone.reads, now["open"], phone.marked) == (1, False, [True])
        assert card_says in now["cards"] and bool(card_says) == ("Water" in now["cards"])
        phone.says_what_is_stored()

    def test_an_undone_payment_is_planned_again(self, phone, bill):
        """Undo on a paid bill: its card is a planned one again, on one read."""
        paid(bill)
        db.session.commit()
        phone.visit()
        phone.open_from_card(bill)
        phone.press("Undo")
        phone.confirm()
        assert (phone.reads, phone.says()["open"], phone.marked) == (1, False, [True])
        phone.says_what_is_stored()

    def test_two_purchases_then_close(self, phone, groceries):
        """``$30.00`` and ``$12.00``: the window stays for both, and its X reads no page."""
        phone.visit()
        phone.open_from_card(groceries)
        phone.buy(groceries, "30.00")
        phone.buy(groceries, "12.00")
        assert (phone.reads, phone.says()["open"]) == (0, True)

        phone.close()
        now = phone.says()
        assert (phone.reads, now["open"], phone.marked) == (0, False, [True, True])
        assert "$42 / $200" in now["cards"]
        phone.says_what_is_stored()

    def test_closed_with_nothing_pressed_reads_nothing(self, phone, bill):
        """Opened, typed in and closed: nothing was asked of the server."""
        phone.visit()
        phone.open_from_card(bill)
        phone.type("estimated_amount", "64.12")
        phone.close()
        assert (phone.reads, phone.says()["open"], phone.marked) == (0, False, [])

    def test_dragged_down_it_closes_and_a_short_drag_puts_it_back(self, phone, bill):
        """It closes past 30% of its own height (``grid_edit.js``), and at a tenth it stays."""
        phone.visit()
        phone.open_from_card(bill)
        height = phone.page.locator("#txn-popover").bounding_box()["height"]

        phone.drag(round(height * 0.1))
        now = phone.says()
        assert (now["open"], now["slid"]) == (True, "translateY(0px)")

        phone.drag(round(height * 0.4))
        now = phone.says()
        assert (now["open"], now["slid"], phone.reads) == (False, "", 0)

    def test_a_bill_changed_elsewhere_is_said_and_the_typing_kept(
        self, phone, bill, auth_client,
    ):
        """Paid at ``$64.12`` in a popup out of date: refused in words he can see, then closed."""
        phone.visit()
        phone.open_from_card(bill)
        _change_it_elsewhere(auth_client, bill)
        phone.type("estimated_amount", "64.12")
        phone.press("Paid")

        now = phone.says()
        assert now["open"] and now["reason"] == CHANGED_ELSEWHERE and now["reasonSeen"]
        assert phone.page.input_value('#txn-popover [name="estimated_amount"]') == "64.12"
        assert phone.reads == 0

        phone.close()
        assert (phone.reads, phone.says()["open"]) == (1, False)
        phone.says_what_is_stored()

    def test_a_transfer_changed_elsewhere_is_said(self, phone, xfer, auth_client):
        """The transfer's popup, out of date: refused at its top, its amount kept."""
        phone.visit()
        phone.open_from_card(xfer)
        other = auth_client.patch(f"/transfers/instance/{xfer.id}", data={"notes": "Rent"})
        assert other.status_code == 200
        phone.type("amount", "64.12")
        phone.press("Paid")

        now = phone.says()
        assert now["open"] and now["reason"] == CHANGED_ELSEWHERE and now["reasonSeen"]
        assert phone.page.input_value('#txn-popover [name="amount"]') == "64.12"
        assert phone.reads == 0

    def test_a_skip_that_must_wait_says_why_and_sends_nothing(self, phone, groceries):
        """An envelope holding a purchase: the reason opens under the act that was pressed."""
        bought(groceries, Decimal("40.00"), display_today())
        db.session.commit()
        phone.visit()
        phone.open_from_card(groceries)
        phone.press_in_the_menu("Skip it")

        assert phone.page.get_by_text("Groceries holds 1 purchase ($40.00)").is_visible()
        assert (phone.says()["open"], phone.marked) == (True, [])

    def test_a_refused_skip_is_said(self, phone, groceries):
        """The purchase made elsewhere since the window opened: refused, at the window's top.

        The menu stands at its foot, scrolled to, so the answer brings the top into view.
        """
        phone.visit()
        phone.open_from_card(groceries)
        bought(groceries, Decimal("40.00"), display_today())
        db.session.commit()
        phone.press_in_the_menu("Skip it")

        now = phone.says()
        assert now["open"] and now["reasonSeen"]
        assert "Groceries holds 1 purchase ($40.00)" in now["reason"]

    def test_it_stays_until_it_is_answered(self, phone, bill):
        """The X, a tap beside it and a drag down do nothing while Paid is unanswered."""
        phone.visit()
        phone.open_from_card(bill)
        phone.type("estimated_amount", "64.12")
        phone.holding = True
        phone.press("Paid")

        phone.close()
        assert phone.says()["open"]
        phone.page.touchscreen.tap(195, 20)
        assert phone.says()["open"]
        phone.drag(600)
        now = phone.says()
        assert (now["open"], now["slid"], phone.reads) == (True, "", 0)

        phone.answer_the_held()
        assert (phone.reads, phone.says()["open"]) == (0, False)
        phone.says_what_is_stored()

    def test_a_lost_answer_is_read_from_the_page(self, phone, bill):
        """Paid at ``$64.12`` is stored and its answer lost: closed, the page says what is stored.

        The popup says nothing of it, so he closes a popup whose bill reads unpaid; the
        page cannot know whether the press arrived, and only a read says.
        """
        phone.visit()
        phone.open_from_card(bill)
        phone.type("estimated_amount", "64.12")
        phone.holding = True
        phone.press("Paid")
        phone.lose_the_held(stored=True)
        assert phone.says()["open"]

        phone.close()
        now = phone.says()
        assert (phone.reads, now["open"]) == (1, False)
        assert "$64" in now["cards"] and "$935.88" in now["plan"]
        phone.says_what_is_stored()

    def test_a_purchase_removed_and_one_added_at_once_let_go_of_it(self, phone, groceries):
        """The first answer draws the window again, and the second's lands in that one.

        ``$200.00`` with ``$30.00`` bought: that one removed, and ``$12.00`` bought.  Both are
        said in the window, and the form that added the second is empty: left as typed, it
        would be added twice.
        """
        bought(groceries, Decimal("30.00"), display_today())
        db.session.commit()
        phone.visit()
        phone.open_from_card(groceries)
        phone.page.locator("#txn-popover [hx-get*='editing=']").first.click()
        phone.settle()
        phone.holding = True
        phone.page.locator("#txn-popover [hx-delete*='/entries/']").click()
        phone.settle()
        phone.confirm()
        phone.buy(groceries, "12.00")
        phone.answer_the_held()
        assert [line.split()[-1] for line in phone.bought()] == ["$12.00"]
        assert phone.page.input_value(f'#buy-{groceries.id} [name="amount"]') == ""

        phone.close()
        now = phone.says()
        assert (phone.reads, now["open"]) == (0, False)
        assert "Groceries $12 / $200" in now["cards"]
        phone.says_what_is_stored()

    def test_no_answer_at_all_holds_it_for_twenty_seconds(self, phone, bill):
        """A phone with no signal hears neither an answer nor a failure: then it may close."""
        phone.visit()
        phone.open_from_card(bill)
        phone.holding = True
        phone.press("Paid")
        phone.page.wait_for_timeout(15000)
        phone.close()
        assert phone.says()["open"]

        phone.page.wait_for_timeout(5000)
        phone.close()
        assert (phone.reads, phone.says()["open"]) == (1, False)

    def test_a_save_and_a_cancel_at_once_read_once(self, phone, bill):
        """Skip answers "read the page again" with the Save unanswered: the read waits.

        The Save reaches a bill skipped since, so it is refused, and the popup stays to
        say so; the one read follows its X.
        """
        phone.visit()
        phone.open_from_card(bill)
        phone.type("estimated_amount", "64.12")
        phone.holding = True
        phone.press("Only change the plan")
        phone.press_in_the_menu("Skip it")
        phone.answer_the_last_held()
        assert (phone.reads, phone.says()["open"]) == (0, True)

        phone.answer_the_held()
        now = phone.says()
        assert (phone.reads, now["open"], now["reason"]) == (0, True, CHANGED_ELSEWHERE)
        phone.close()
        assert (phone.reads, phone.says()["open"]) == (1, False)
        assert "Cancelled" in phone.says()["cards"]
        phone.says_what_is_stored()

    def test_a_purchase_opened_is_no_press(self, phone, groceries):
        """A press on a purchase draws its boxes and stores nothing: closed, nothing is read."""
        bought(groceries, Decimal("30.00"), display_today())
        db.session.commit()
        phone.visit()
        phone.open_from_card(groceries)
        phone.page.locator("#txn-popover [hx-get*='editing=']").first.click()
        phone.settle()
        phone.close()
        assert (phone.reads, phone.says()["open"], phone.marked) == (0, False, [])

    def test_a_phone_turned_with_it_open(self, phone, bill):
        """Turned on its side, where the table is drawn: the table says what is stored."""
        phone.visit()
        phone.open_from_card(bill)
        phone.type("estimated_amount", "64.12")
        phone.page.set_viewport_size(PHONE_ON_ITS_SIDE)
        phone.press("Only change the plan")
        now = phone.says()
        assert (phone.reads, now["open"], phone.marked) == (0, False, [True])
        assert "$64" in now["cells"] and "$936" in now["foot"]
        phone.says_what_is_stored(_THE_TABLES)


#: What a second tap in a row's place can land on, once the window has come up over it.
_UNDER_THE_FINGER = {
    "the act": lambda page: page.locator("#txn-popover button:visible", has_text="Paid").first,
    "the amount": lambda page: page.locator('#txn-popover [name="estimated_amount"]'),
    "the X": lambda page: page.locator('#txn-popover [data-action="close-popover"]').first,
}


class TestTwoQuickPresses:
    """The second of two quick presses in one place, which was meant for what was there before."""

    @pytest.mark.parametrize("on", _UNDER_THE_FINGER)
    def test_a_second_tap_on_what_came_up_does_nothing(self, phone, bill, on):
        """Nothing is sent, typed into or shut; the same tap a moment later is taken."""
        phone.visit()
        phone.card(bill).tap()
        under = _UNDER_THE_FINGER[on](phone.page)
        under.tap()
        phone.settle()
        assert (phone.marked, phone.says()["open"]) == ([], True)
        assert not under.evaluate("(e) => e === document.activeElement")

        under.tap()
        phone.settle()
        assert {
            "the act": phone.marked == [True],
            "the amount": under.count() and under.evaluate("(e) => e === document.activeElement"),
            "the X": not phone.says()["open"],
        }[on]

    def test_a_second_tap_on_the_shade_does_not_shut_it(self, phone, bill):
        """The window is still being fetched, and the shade over the row takes the tap."""
        phone.visit()
        at = phone.card(bill).bounding_box()
        for _tap in range(2):
            phone.page.touchscreen.tap(at["x"] + 20, at["y"] + at["height"] / 2)
        phone.settle()
        assert (phone.marked, phone.says()["open"]) == ([], True)

        phone.page.touchscreen.tap(195, 20)
        phone.settle()
        assert not phone.says()["open"]

    def test_a_double_click_on_a_computers_amount_leaves_it_open(self, computer, bill):
        """The window stands beside the amount, so the second click lands on that again."""
        computer.visit()
        computer.page.locator(f'.grid-table [data-txn-id="{bill.id}"]:visible').first.dblclick()
        computer.settle()
        assert (computer.marked, computer.says()["open"]) == ([], True)


class TestOpenedFromTheTable:
    """A computer's popup: its cell and the totals redrawn in place, as before."""

    def test_a_save_redraws_its_cell_and_the_totals(self, computer, bill):
        """``$64.12`` over ``$50.00``: no page read, and the press says nothing of a card."""
        computer.visit()
        computer.open_from_cell(bill)
        computer.type("estimated_amount", "64.12")
        computer.press("Only change the plan")

        now = computer.says()
        assert (computer.reads, now["open"], computer.marked) == (0, False, [False])
        assert "$64" in now["cells"] and "$936" in now["foot"]

    def test_a_refusal_marks_its_cell(self, computer, bill, auth_client):
        """Out of date: the popup closes and the cell carries its warning mark."""
        computer.visit()
        computer.open_from_cell(bill)
        _change_it_elsewhere(auth_client, bill)
        computer.press("Paid")

        now = computer.says()
        assert (computer.reads, now["open"], now["warned"]) == (0, False, 1)
        assert computer.marked == [False]

    def test_closed_before_its_answer_the_totals_still_move(self, computer, bill, rent):
        """``$64.12`` saved, the popup closed and the next bill's opened, then the answer.

        The first closes at once and the second opens, as they did; the button put back
        for its answer is gone again.
        """
        computer.visit()
        computer.open_from_cell(bill)
        computer.type("estimated_amount", "64.12")
        computer.holding = True
        computer.press("Only change the plan")
        computer.page.mouse.click(5, 300)
        assert not computer.says()["open"]
        computer.open_from_cell(rent)

        computer.answer_the_held()
        now = computer.says()
        assert (computer.reads, now["open"], now["left"]) == (0, True, 0)
        assert "$64" in now["cells"] and "$736" in now["foot"]
        assert computer.page.input_value(
            '#txn-popover [name="estimated_amount"]',
        ) == "200.00"

    def test_a_read_waits_for_the_popup_opened_since(self, computer, xfer, rent):
        """A transfer's Paid, answered once the next bill is open and typed in.

        Its answer is "read the page again", which would throw the typing away: the page
        is read when that bill's popup closes.
        """
        computer.visit()
        computer.open_from_cell(xfer)
        computer.holding = True
        computer.press("Paid")
        computer.page.mouse.click(5, 300)
        computer.open_from_cell(rent)
        computer.type("estimated_amount", "210.00")

        computer.answer_the_held()
        assert (computer.reads, computer.says()["open"]) == (0, True)
        assert computer.page.input_value('#txn-popover [name="estimated_amount"]') == "210.00"

        computer.press("Only change the plan")
        assert (computer.reads, computer.says()["open"]) == (1, False)
        assert "$740" in computer.says()["foot"]
        computer.says_what_is_stored()

    def test_two_purchases_removed_at_once(self, computer, groceries):
        """The second answer finds its button redrawn away: the totals are right all the same.

        ``$200.00`` with ``$250.00`` bought twice: one removed plans ``$250.00``, both
        ``$200.00``.
        """
        for _ in range(2):
            bought(groceries, Decimal("250.00"), display_today())
        db.session.commit()
        computer.visit()
        computer.open_from_cell(groceries)
        computer.holding = True
        computer.remove_every_purchase()
        computer.answer_the_held()
        assert not computer.bought()
        computer.close()

        now = computer.says()
        assert (computer.reads, now["open"], now["left"]) == (0, False, 0)
        assert "$800" in now["foot"] and "$200" in now["cells"]
        assert "$250" not in now["cells"]
