"""Open a companion's row of several purchases in a real browser, and press what is in it.

step#6532, ruling#8074.  Two pairs of Snow Boots in one paycheck are one row on a companion's page
with their total and a small 2, and a tap opens it in place onto a line for each.
``tests/test_routes/test_companion_routes/test_a_row_of_several.py`` holds what each answer says.
Only a browser shows what this grades: that a line opens inside its row without shutting it, that
an answer lands on the whole row and nowhere else, and that a thumb and the keyboard reach it.

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_companions_row_of_several.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable
from decimal import Decimal

import pytest
from playwright.sync_api import Locator

from app.extensions import db
from app.models.transaction import Transaction
from tests._empty import EMPTY_LIST
from tests._events import purchases_of
from tests._test_helpers import add_txn, cancelled_by_hand, current_pay_period
from tests._two_factor_sign_in import sign_in_seed_companion
from tests.manual._app_window import AppWindow, pressed, too_small

SIZES = pytest.mark.parametrize("size", ["computer", 390, 360])


class TheirPage(AppWindow):
    """A companion's page of today's paycheck in one browser window."""

    def row(self, name: str) -> Locator:
        """*name*'s row, which a tap opens."""
        return self.page.locator(".mobile-txn-card", has_text=name)

    def line(self, amount: str) -> Locator:
        """The line of *amount* in the open row."""
        return self.page.locator(".box-line", has_text=amount)

    def press(self, target: Locator) -> None:
        """Press *target* and wait for what follows."""
        target.click()
        self.settle()

    def shown(self) -> list[str]:
        """What is open on the page, by the id of each, the outer one first."""
        return self.page.locator(".mobile-card-expansion.show").evaluate_all(
            "(all) => all.map((one) => one.id)",
        )

    def says_what_is_open(self) -> bool:
        """Whether each row and line says it is open where it is, and shut where it is not."""
        return self.page.locator("[data-mobile-txn-id]").evaluate_all(
            """(all) => all.every((one) => {
                const opens = document.getElementById(one.getAttribute('aria-controls'));
                return one.ariaExpanded === String(opens.classList.contains('show'));
            })""",
        )


def _opens(row: Transaction) -> str:
    """The id of what *row*'s line opens."""
    return f"card-expansion-tp-{row.id}"


@pytest.fixture(name="plan")
def _plan(request, seed_user) -> Callable[..., Transaction]:
    """Return what plans a visible amount of a name in today's paycheck."""
    request.getfixturevalue("seed_periods_today")
    request.getfixturevalue("seed_companion")

    def made(name: str, amount: str, **said) -> Transaction:
        row = add_txn(
            db.session, seed_user, current_pay_period(seed_user["user"].id), name, amount,
            category_key="Groceries", **said,
        )
        row.template.companion_visible = True
        db.session.commit()
        return row

    return made


@pytest.fixture(name="page_at")
def _page_at(a_page, app, plan) -> Callable[..., TheirPage]:
    """Open their page with Snow Boots, $30.00 and $12.50, and a $9.00 Parking under it."""
    boots = [plan("Snow Boots", amount) for amount in ("30.00", "12.50")]
    plan("Parking", "9.00")

    def open_it(size: "str | int") -> tuple[TheirPage, list[Transaction]]:
        theirs = TheirPage(a_page(size), sign_in_seed_companion(app))
        theirs.visit("/companion/")
        return theirs, boots

    return open_it


@SIZES
def test_a_line_opens_inside_its_row(page_at, size):
    """One line at a time, its row open round it, and another row shuts both."""
    theirs, (first, second) = page_at(size)

    theirs.press(theirs.row("Snow Boots"))
    (row_opens,) = theirs.shown()
    theirs.press(theirs.line("$30.00"))
    assert theirs.shown() == [row_opens, _opens(first)]
    assert theirs.says_what_is_open()

    theirs.press(theirs.line("$12.50"))
    assert theirs.shown() == [row_opens, _opens(second)]
    theirs.press(theirs.line("$12.50"))
    assert theirs.shown() == [row_opens]

    theirs.press(theirs.line("$12.50"))
    theirs.press(theirs.row("Parking"))
    assert row_opens not in theirs.shown() and _opens(second) not in theirs.shown()
    assert len(theirs.shown()) == 1
    assert theirs.says_what_is_open()
    assert not theirs.sent


@SIZES
def test_a_press_is_answered_with_the_whole_row(page_at, size):
    """Mark Paid under one line: the row says 1/2, that line stays open, and nothing is doubled."""
    theirs, (_first, second) = page_at(size)
    theirs.press(theirs.row("Snow Boots"))
    theirs.press(theirs.line("$12.50"))

    theirs.press(theirs.page.get_by_role("button", name="Mark Snow Boots as paid").locator(
        "visible=true",
    ))

    assert theirs.sent == [f"POST /transactions/{second.id}/mark-done"]
    assert "1/2" in theirs.row("Snow Boots").inner_text()
    assert theirs.page.locator(".mobile-card-wrapper").count() == 2
    assert theirs.page.locator(".box-line").count() == 2
    assert theirs.shown()[1:] == [_opens(second)]
    assert theirs.says_what_is_open()
    # The row an answer drew shuts and opens as the page's own did, its lines with it.
    theirs.press(theirs.row("Snow Boots"))
    assert theirs.shown() == EMPTY_LIST
    theirs.press(theirs.row("Snow Boots"))
    assert len(theirs.shown()) == 1
    assert theirs.says_what_is_open()


@SIZES
def test_a_purchase_added_moves_the_rows_total(a_page, app, plan, size):
    """$45.00 under a $40.00 envelope beside a $10.00 one: $50 becomes $55."""
    envelope = plan("Camping", "40.00", is_envelope=True)
    plan("Camping", "10.00", is_envelope=True)
    theirs = TheirPage(a_page(size), sign_in_seed_companion(app))
    theirs.visit("/companion/")
    assert "$50" in theirs.row("Camping").inner_text()
    theirs.press(theirs.row("Camping"))
    theirs.press(theirs.line("$40.00"))

    form = theirs.page.locator(f"#entry-list-tp-{envelope.id} .purchase-form")
    form.locator('[name="amount"]').fill("45.00")
    form.locator('[name="description"]').fill("Trail Shop")
    theirs.press(form.get_by_role("button", name="Add purchase"))

    assert "$55" in theirs.row("Camping").inner_text()
    assert theirs.page.locator(".mobile-card-wrapper").count() == 1
    assert theirs.shown()[1:] == [_opens(envelope)]
    db.session.expire_all()
    assert [one.amount for one in purchases_of(envelope)] == [Decimal("45.00")]


def test_a_refusal_lands_on_the_row_too(page_at):
    """Cancelled by its owner since: the reason over the row, which is the other pair's now."""
    theirs, (_first, second) = page_at(390)
    theirs.press(theirs.row("Snow Boots"))
    theirs.press(theirs.line("$12.50"))
    cancelled_by_hand(db.session, second)

    theirs.press(theirs.page.locator(f"#card-tp-{second.id} [type=submit]"))

    assert theirs.page.locator(".mobile-card-wrapper [role=alert]").count() == 1
    assert theirs.page.locator(".mobile-card-wrapper").count() == 2
    assert "$30" in theirs.row("Snow Boots").inner_text()
    assert theirs.page.locator(".box-line").count() == 0


def test_one_that_is_gone_is_said_at_its_line(page_at, auth_client):
    """Deleted by its owner since: said in that line's place, and the other line stays."""
    theirs, (first, second) = page_at(390)
    gone = f"#card-tp-{second.id}"
    theirs.press(theirs.row("Snow Boots"))
    theirs.press(theirs.line("$12.50"))
    assert auth_client.delete(f"/transactions/{second.id}").status_code == 200

    theirs.press(theirs.page.locator(f"{gone} [type=submit]"))

    assert theirs.page.locator(f"{gone} [role=alert]").count() == 1
    assert theirs.page.locator(f"#card-tp-{first.id} .box-line").is_visible()


@pytest.mark.parametrize("size", [390, 360])
def test_a_thumb_reaches_each_line(page_at, size):
    """Each line is a thumb high, from edge to edge of the row."""
    theirs, _ = page_at(size)
    theirs.press(theirs.row("Snow Boots"))

    controls = pressed(theirs.page.locator(".box-list"))

    assert len(controls) == 2
    assert not too_small(controls), controls


def test_by_the_keyboard(page_at):
    """Enter opens a row of one thing, then the row of two in its place, and a line in it."""
    theirs, (first, _second) = page_at("computer")
    theirs.row("Parking").focus()
    theirs.page.keyboard.press("Enter")
    theirs.settle()
    assert len(theirs.shown()) == 1
    theirs.row("Snow Boots").focus()
    theirs.page.keyboard.press("Enter")
    theirs.settle()
    theirs.line("$30.00").focus()
    theirs.page.keyboard.press("Enter")
    theirs.settle()

    assert theirs.shown()[1:] == [_opens(first)]
