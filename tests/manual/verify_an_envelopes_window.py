"""Open an envelope's window and add, change and delete its purchases, in a real browser.

step#7758 (ruling#7757).  Each purchase is one press that opens it under its own line, and the
form that adds one stands above them.  A press on a purchase draws the list alone; a purchase
saved or deleted draws the whole window.  What the owner was typing somewhere else in it is kept
over both, which is the script's (``static/js/popup_form.js``); how large a press area comes out,
what is on the screen once a purchase opens and when a move's note shows are the stylesheet's.  So
only a browser shows them: ``tests/test_routes/test_an_envelopes_window.py`` holds what is drawn
and what each press answers.

Graded at a computer's size, where the window stands beside the amount, and on a phone at 390 and
360 pixels, where it comes from the bottom.

The browser talks to the app in-process (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_an_envelopes_window.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Callable
from decimal import Decimal

import pytest
from playwright.sync_api import Locator

from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.utils.dates import display_today
from tests._cards import add_card
from tests._events import bought, matched, purchases_of
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import create_envelope_txn, current_pay_period
from tests.manual._app_window import (
    PHONES,
    AppWindow,
    in_view,
    pressed,
    too_small,
)

#: A computer's window, and each width of a phone's.
SIZES = ("computer", *PHONES)

#: A store as long as the longest on record, 33 letters: it wraps on a narrow phone.
_LONG_STORE = "Farmers market stand by the river"

#: A change to an open purchase, by each kind of control its form has.
_CHANGES = {
    "typed": lambda form: form.locator('[name="description"]').fill("Kroger Fuel"),
    "picked": lambda form: form.locator("label", has_text="Credit card").click(),
    "ticked": lambda form: form.get_by_text("This is a refund").click(),
}


class EnvelopeWindow(AppWindow):
    """The grid in one browser window, with an envelope's window open over it."""

    def show(self, envelope: Transaction) -> None:
        """Open the grid, and *envelope*'s window by its phone's row or its cell's amount."""
        self.visit("/grid")
        self.press(self.page.locator(f'[data-txn-id="{envelope.id}"]:visible').first)
        self.window.wait_for()

    @property
    def window(self) -> Locator:
        """The window on the screen."""
        return self.page.locator("#txn-popover .item-window")

    @property
    def adds(self) -> Locator:
        """The form that adds a purchase."""
        return self.window.locator(".purchase-form")

    @property
    def opened(self) -> Locator:
        """The purchase that is open, its form and its two buttons."""
        return self.window.locator(".item-window__opened")

    def press(self, target: Locator) -> None:
        """Press *target* and wait for what follows."""
        target.click()
        self.settle()

    def press_the_purchase(self, store: str) -> None:
        """Press *store*'s line, which opens it or shuts it."""
        self.press(self.window.locator(".item-window__purchase", has_text=store))

    def left(self) -> str:
        """What the window says is left, ``"$362.16 left of $500.00"``."""
        return " ".join(self.window.locator(".item-window__amount").inner_text().split())

    def stores(self) -> list[str]:
        """The store on each purchase's line, in the list's order."""
        names = self.window.locator(".item-window__store").all_inner_texts()
        return [name.strip() for name in names]


@pytest.fixture(name="visa")
def _visa(seed_user) -> Account:
    """The owner's one card."""
    return add_card(seed_user)


@pytest.fixture(name="groceries")
def _groceries(request, seed_user, visa) -> Transaction:
    """$500.00 for Groceries: Kroger $12.34, posted; $120.50 on Visa; Aldi $5.00.  $362.16 left."""
    request.getfixturevalue("seed_periods_today")
    row = create_envelope_txn(
        seed_user, db.session, current_pay_period(seed_user["user"].id), "Groceries", "500.00",
    )
    today = display_today()
    bought(row, Decimal("12.34"), today, description="Kroger", bank_day=today)
    bought(row, Decimal("120.50"), today, description=_LONG_STORE, account=visa)
    bought(row, Decimal("5.00"), today, description="Aldi")
    db.session.commit()
    return row


@pytest.fixture(name="shown")
def _shown(a_page, auth_client, groceries) -> Callable[..., EnvelopeWindow]:
    """Show Groceries' window: ``shown("computer")`` or ``shown(360)``."""
    def show(size: "str | int") -> EnvelopeWindow:
        shows = EnvelopeWindow(a_page(size), auth_client)
        shows.show(groceries)
        return shows

    return show


@pytest.fixture(name="one_line")
def _one_line(seed_user, groceries) -> None:
    """Kroger and Aldi share a bank line of $17.34, so neither can be deleted."""
    matched(
        a_bank_line(
            seed_user, an_import(seed_user), amount="-17.34", posted_on=display_today(),
            description="TWO THINGS",
        ),
        *(one for one in purchases_of(groceries) if one.description != _LONG_STORE),
    )
    db.session.commit()


@pytest.mark.usefixtures("one_line")
@pytest.mark.parametrize("size", SIZES)
def test_a_purchase_a_bank_line_holds_leads_to_its_match(shown, size):
    """What its press opens has no Delete, and its link opens the bank's page at the match."""
    shows = shown(size)

    shows.press_the_purchase("Kroger")
    assert not shows.opened.get_by_role("button", name="Delete").count()
    shows.opened.get_by_role("link", name="undo the match").click()

    shows.page.wait_for_url("**#line-*")


def _amounts(envelope: Transaction) -> dict[str, Decimal]:
    """What each purchase of *envelope* cost, by its store, as stored now."""
    db.session.expire_all()
    return {one.description: one.amount for one in purchases_of(envelope)}


@pytest.mark.parametrize("width", PHONES)
@pytest.mark.parametrize("opened", [False, True], ids=["closed", "open"])
def test_a_thumb_reaches_each_control_over_its_width(shown, width, opened):
    """A computer's are a mouse's, and are not graded so."""
    sheet = shown(width)
    if opened:
        sheet.press_the_purchase("Kroger")

    controls = pressed(sheet.window, but=".visually-hidden")

    assert controls
    assert not too_small(controls)
    assert sheet.page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("size", SIZES)
class TestOnePurchase:
    """What a press on a purchase opens, and what Save, Delete and a second press do."""

    @pytest.mark.parametrize("store", ["Kroger", "Aldi"], ids=["last", "first"])
    def test_what_it_opens_is_on_the_screen_whole(self, shown, size, store):
        """The last of the list opens below the window's own foot otherwise."""
        shows = shown(size)

        shows.press_the_purchase(store)

        assert in_view(shows.opened)

    def test_save_saves_it_and_what_is_left_follows(self, shown, groceries, size):
        """$5.00 made $6.00 leaves $361.16; the purchase is shut again."""
        shows = shown(size)
        assert shows.left() == "$362.16 left of $500.00"

        shows.press_the_purchase("Aldi")
        shows.opened.locator('[name="amount"]').fill("6.00")
        shows.press(shows.opened.get_by_role("button", name="Save"))

        assert _amounts(groceries)["Aldi"] == Decimal("6.00")
        assert shows.left() == "$361.16 left of $500.00"
        assert not shows.opened.count()

    def test_unchanged_another_opens_in_its_place(self, shown, size):
        """A press on the wrong one goes on to the right one (ruling#7433)."""
        shows = shown(size)

        shows.press_the_purchase(_LONG_STORE)
        shows.press_the_purchase("Aldi")

        assert shows.opened.count() == 1
        assert shows.opened.locator('[name="description"]').input_value() == "Aldi"

    @pytest.mark.parametrize("change", _CHANGES)
    def test_changed_it_stays_open_and_says_why(self, shown, groceries, size, change):
        """Nothing typed or picked is lost; pressed again it shuts, and nothing was saved."""
        shows = shown(size)
        why = shows.opened.get_by_text("Save this one first, or press it again")

        shows.press_the_purchase("Kroger")
        assert not why.is_visible()
        _CHANGES[change](shows.opened)
        shows.press_the_purchase("Aldi")
        assert shows.opened.locator('[name="description"]').input_value().startswith("Kroger")
        assert in_view(why)

        shows.press_the_purchase("Kroger")
        assert not shows.opened.count()
        assert _amounts(groceries)["Kroger"] == Decimal("12.34")

    def test_a_move_says_what_it_clears_once_it_is_picked(self, shown, size):
        """Kroger posted to checking: put on the card, it loses that day (ruling#7061)."""
        shows = shown(size)
        note = shows.opened.get_by_text("Moving it clears its Posted day")

        shows.press_the_purchase("Kroger")
        assert not note.is_visible()

        shows.press(shows.opened.locator("label", has_text="Credit card"))
        assert note.is_visible()

    def test_delete_names_it_and_then_deletes(self, shown, groceries, size):
        """$12.34 back: $374.50 left."""
        shows = shown(size)

        shows.press_the_purchase("Kroger")
        shows.press(shows.opened.get_by_role("button", name="Delete"))
        asks = shows.page.locator(".modal.show")
        assert "Delete Kroger, $12.34?" in asks.inner_text()
        assert "Kroger" in _amounts(groceries), "it asks first"
        shows.press(shows.page.locator("#confirmModalYes"))

        assert set(_amounts(groceries)) == {_LONG_STORE, "Aldi"}
        assert shows.left() == "$374.50 left of $500.00"
        assert sorted(shows.stores()) == sorted([_LONG_STORE, "Aldi"])


@pytest.mark.parametrize("size", SIZES)
class TestAddingOne:
    """The form above the list, and what is typed in it while something else is pressed."""

    @staticmethod
    def _type(shows: EnvelopeWindow) -> None:
        """Type $40.00 at Publix, on the card, and today in the day box behind the link."""
        shows.adds.locator('[name="amount"]').fill("40.00")
        shows.adds.locator('[name="description"]').fill("Publix")
        shows.press(shows.adds.locator("label", has_text="Credit card"))
        shows.press(shows.adds.get_by_role("button", name="Refund, or another day"))
        shows.adds.locator('[name="purchased_on"]').fill(display_today().isoformat())

    @staticmethod
    def _typed(shows: EnvelopeWindow) -> tuple[str, str, bool, bool]:
        """The amount, the store, whether the card is picked and whether the day is in view."""
        return (
            shows.adds.locator('[name="amount"]').input_value(),
            shows.adds.locator('[name="description"]').input_value(),
            shows.adds.get_by_label("Credit card").is_checked(),
            shows.adds.locator('[name="purchased_on"]').is_visible(),
        )

    def test_one_press_adds_it_and_the_form_is_empty_again(self, shown, groceries, size):
        """$40.00 more: $322.16 left, and the new one is the first of the list."""
        shows = shown(size)
        self._type(shows)

        shows.press(shows.adds.get_by_role("button", name="Add purchase"))

        assert _amounts(groceries)["Publix"] == Decimal("40.00")
        assert shows.left() == "$322.16 left of $500.00"
        assert shows.stores()[0] == "Publix"
        assert self._typed(shows) == ("", "", False, False)

    def test_what_is_typed_stays_while_another_is_opened_and_saved(self, shown, size):
        """The list is drawn alone for the first, and the whole window for the second."""
        shows = shown(size)
        self._type(shows)

        shows.press_the_purchase("Aldi")
        assert self._typed(shows) == ("40.00", "Publix", True, True)

        shows.opened.locator('[name="amount"]').fill("6.00")
        shows.press(shows.opened.get_by_role("button", name="Save"))
        assert shows.left() == "$361.16 left of $500.00"
        assert self._typed(shows) == ("40.00", "Publix", True, True)

    def test_refused_it_says_why_and_keeps_what_was_typed(self, shown, groceries, visa, size):
        """The card was archived in another tab, so the window comes back without it."""
        shows = shown(size)
        self._type(shows)
        visa.is_active = False
        db.session.commit()

        shows.press(shows.adds.get_by_role("button", name="Add purchase"))

        assert in_view(shows.window.locator("#popup-refusal [role=alert]"))
        assert shows.adds.locator('[name="amount"]').input_value() == "40.00"
        assert shows.adds.locator('[name="description"]').input_value() == "Publix"
        assert shows.adds.locator('[name="purchased_on"]').is_visible()
        assert len(_amounts(groceries)) == 3
