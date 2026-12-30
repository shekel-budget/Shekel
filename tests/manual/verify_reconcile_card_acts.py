"""Edit, press and leave out cards of the bank page, in a real browser, and see what Apply does.

step#1928 (ruling#7666).  An edit inside a card is what Apply does with it, looking at another tab
is not, and what the card shows is the act it would send.  The act is one control of the card's;
the script presses it for an edit, for "OK all" and for the keys, and the stylesheet draws every
sign of it, so only a browser shows any of that.
``tests/test_routes/test_statement_reconcile/test_a_cards_act.py`` holds what is drawn and what
each press sends.

The browser talks to the app in-process (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_reconcile_card_acts.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal

import pytest
from playwright.sync_api import Locator

from app.extensions import db
from tests._events import all_events, matches, share_for
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_transaction
from tests._made_transfers import a_savings
from tests._statement_rows import a_bank_line, a_rule, an_import
from tests.manual._app_window import COMPUTER, AppWindow, chromium

#: A phone upright, the narrowest the app is drawn for.
PHONE = {"width": 360, "height": 740}

#: Longer than a press takes to be drawn.
_DRAWN_MS = 150

#: The charge a rule files, twice, and the one no rule does.
_RULED, _RULED_TOO, _UNRULED = "Lowe's", "Food Lion", "Corner Shop"


class Cards(AppWindow):
    """The bank page, one card a bank line."""

    def card(self, merchant: str) -> Locator:
        """The card of *merchant*'s line."""
        return self.page.locator(".rec-card", has=self.page.locator(
            ".rec-merchant", has_text=merchant,
        ))

    def open(self, merchant: str) -> Locator:
        """Open the card of *merchant*'s line, and return it."""
        card = self.card(merchant)
        card.locator(".rec-merchant").click()
        self.page.wait_for_timeout(_DRAWN_MS)
        return card

    def shows(self, merchant: str, tab: str) -> None:
        """Press one of the open card's four tabs."""
        self.card(merchant).locator(f'.rec-verb-tab[data-verb="{tab}"]').click()
        self.settle()

    def presses(self, merchant: str, words: str) -> None:
        """Press the control of *merchant*'s card that is showing *words*."""
        self.card(merchant).locator("label.btn:visible", has_text=words).last.click()
        self.page.wait_for_timeout(_DRAWN_MS)

    def picks(self, merchant: str, envelope: str) -> None:
        """Pick where *merchant*'s line goes, as its owner reads the list."""
        select = self.card(merchant).locator("select[data-destination]")
        value = select.locator("option", has_text=envelope).first.get_attribute("value")
        select.select_option(value)
        self.settle()

    def act(self, merchant: str) -> str:
        """What the card would send for its act."""
        return self.card(merchant).locator("[data-rec-act]:checked").get_attribute("value")

    def says(self, merchant: str) -> dict[str, object]:
        """What the card shows of its act: on its summary, on its tabs and in its panel."""
        return self.card(merchant).evaluate("""(card) => {
            const shown = (all) => [...card.querySelectorAll(all)]
                .filter((one) => getComputedStyle(one).display !== 'none')
                .map((one) => one.textContent.trim().replace(/\\s+/g, ' '));
            const marked = (all, at) => [...card.querySelectorAll(all)]
                .filter((one) => getComputedStyle(one, at).content.includes('\\u2713'))
                .map((one) => one.dataset.verb);
            return {
                slot: shown('.rec-ok > label'),
                tabs: marked('.rec-verb-tab', '::after'),
                buttons: marked('.rec-cta', '::before'),
                band: shown('.rec-will, .rec-untold'),
                out: shown('.rec-leave').length,
            };
        }""")

    def apply_says(self) -> str:
        """The Apply button's own words."""
        return self.page.locator("[data-rec-apply]").inner_text()

    def applies(self) -> None:
        """Press Apply and wait for the page that answers."""
        self.page.locator("[data-rec-apply]").click()
        self.settle()
        db.session.expire_all()


def _told(verb: str, word: str) -> dict[str, object]:
    """What a card whose act is *verb* shows, everywhere it shows one."""
    return {
        "slot": [word], "tabs": [verb], "buttons": [verb],
        "band": [f"Apply will {verb} this line."], "out": 1,
    }


#: What a card with no act and no suggestion shows.
_UNTOLD = {
    "slot": [], "tabs": [], "buttons": [],
    "band": ["Nothing is written until you press Apply."], "out": 0,
}


@pytest.fixture(name="household")
def _household(seed_user):
    """An envelope no rule names."""
    return an_envelope(seed_user, name="Household")


@pytest.fixture(name="books")
def _books(request, seed_user):
    """Three charges, two of them a rule files in Groceries; a bill, and another account."""
    request.getfixturevalue("household")
    groceries = an_envelope(seed_user)
    statement = an_import(seed_user)
    start = seed_user["bootstrap_period"].start_date
    for day, (merchant, amount) in enumerate(
        ((_RULED, "-35.72"), (_RULED_TOO, "-54.12"), (_UNRULED, "-9.99")),
    ):
        a_bank_line(
            seed_user, statement, amount=amount, merchant=merchant,
            description=merchant.upper(), posted_on=start + timedelta(days=day),
        )
    for merchant in (_RULED, _RULED_TOO):
        a_rule(seed_user, merchant, template_id=groceries.template_id)
    a_transaction(seed_user, name="Water bill", amount="80.00")
    a_savings(seed_user)
    db.session.commit()
    return groceries


@pytest.fixture(name="cards", params=[COMPUTER, PHONE], ids=["computer", "phone"])
def _cards(request, auth_client, seed_user) -> Iterator[Cards]:
    """The page, open in a window of each size."""
    request.getfixturevalue("books")
    with chromium() as browser:
        cards = Cards(browser.new_context(viewport=request.param).new_page(), auth_client)
        cards.visit(f"/accounts/{seed_user['account'].id}/statements/reconcile")
        yield cards


class TestAnEditIsTheAct:
    """Josh: "It should default to add if a user clicks in the row to edit it.\""""

    def test_a_picked_envelope_adds_the_line_with_no_button_pressed(self, cards, household):
        """Household picked, Apply pressed: $9.99 is in Household, and nothing else moved."""
        cards.open(_UNRULED)
        assert cards.says(_UNRULED) == _UNTOLD

        cards.picks(_UNRULED, "Household")
        assert cards.says(_UNRULED) == _told("add", "Add")
        assert cards.apply_says() == "Apply 1 card"
        cards.applies()

        [bought] = all_events()
        assert share_for(bought, household).amount == Decimal("9.99")
        assert cards.card(_UNRULED).count() == 0

    def test_another_envelope_than_the_rules(self, cards, household):
        """The rule says Groceries and the owner Household: one edit, no press."""
        cards.open(_RULED)
        cards.picks(_RULED, "Household")
        cards.applies()

        [bought] = all_events()
        assert share_for(bought, household).amount == Decimal("35.72")

    def test_the_pick_put_back_to_nothing_takes_the_act_back(self, cards):
        """Nothing is picked, so there is nothing for Apply to do."""
        cards.open(_UNRULED)
        cards.picks(_UNRULED, "Household")
        cards.card(_UNRULED).locator("select[data-destination]").select_option("")
        cards.settle()

        assert cards.says(_UNRULED) == _UNTOLD
        assert cards.apply_says() == "Apply the cards you OK'd"

    def test_a_ticked_row_is_a_match_and_unticked_is_none(self, cards):
        """MATCH's own edit, over a pane the server draws again at each tick."""
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "match")
        row = cards.card(_UNRULED).locator(".rec-row-pick", has_text="Water bill").locator("input")
        row.first.click()
        cards.settle()
        assert cards.says(_UNRULED) == _told("match", "Match")
        row.first.click()
        cards.settle()
        assert cards.says(_UNRULED) == _UNTOLD

    def test_an_emptied_match_leaves_an_add_already_stated(self, cards):
        """The row was a look: the ADD the owner picked before it stands."""
        cards.open(_UNRULED)
        cards.picks(_UNRULED, "Household")
        cards.shows(_UNRULED, "match")
        search = cards.card(_UNRULED).locator("input[type=search]")
        search.fill("Water")
        cards.settle()

        assert cards.act(_UNRULED) == "add"

    def test_a_named_account_is_a_transfer(self, cards):
        """TRANSFER's own edit."""
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "transfer")
        cards.card(_UNRULED).locator('select[name^="other_account"]').select_option(index=1)
        cards.settle()

        assert cards.says(_UNRULED) == _told("transfer", "Transfer")


class TestALookIsNotAnEdit:
    """A tab says which pane is shown and nothing else."""

    def test_no_tab_states_an_act(self, cards):
        """All four looked at on a card with none."""
        cards.open(_UNRULED)
        for tab in ("match", "transfer", "skip", "add"):
            cards.shows(_UNRULED, tab)
            assert cards.act(_UNRULED) == ""

    def test_the_act_stands_whatever_is_shown(self, cards):
        """An ADD, looked at on SKIP: the mark stays on ADD and Skip is not pressed."""
        cards.open(_UNRULED)
        cards.picks(_UNRULED, "Household")
        cards.shows(_UNRULED, "skip")

        assert cards.says(_UNRULED) == _told("add", "Add")
        assert cards.card(_UNRULED).locator(".rec-cta:visible").all_inner_texts() == ["Skip"]


class TestTheButtons:
    """What each press does, and what a second one does."""

    def test_add_pressed_after_the_edit_keeps_the_card_in(self, cards):
        """It took the card back out, before ruling#7666."""
        cards.open(_UNRULED)
        cards.picks(_UNRULED, "Household")
        for _ in range(2):
            cards.presses(_UNRULED, "Add")
            assert cards.act(_UNRULED) == "add"

    def test_leave_out_keeps_what_was_picked(self, cards):
        """The card is out, its envelope still in the list, and Add puts it back in."""
        cards.open(_UNRULED)
        cards.picks(_UNRULED, "Household")
        picked = cards.card(_UNRULED).locator("select[data-destination]").input_value()
        cards.presses(_UNRULED, "Leave out")
        assert cards.says(_UNRULED) == _UNTOLD
        assert cards.card(_UNRULED).locator("select[data-destination]").input_value() == picked

        cards.presses(_UNRULED, "Add")
        assert cards.says(_UNRULED) == _told("add", "Add")

    def test_the_ok_and_what_stands_in_its_place(self, cards):
        """On a shut card: OK, then its act, then OK again, and it never opens."""
        card = cards.card(_RULED)
        assert cards.says(_RULED)["slot"] == ["OK"]
        card.locator(".rec-ok-btn").click()
        assert cards.says(_RULED) == _told("add", "Add")
        card.locator(".rec-told:visible").click()
        assert cards.says(_RULED)["slot"] == ["OK"]
        assert cards.act(_RULED) == ""
        assert card.get_attribute("open") is None


class TestTheNewEnvelopesName:
    """The one box of text, and the one place a key once applied the page."""

    @staticmethod
    def _named(cards) -> Locator:
        """Ask for a new envelope on the card no rule files, and return its name box."""
        cards.open(_UNRULED)
        cards.card(_UNRULED).locator("select[data-destination]").select_option("new")
        cards.settle()
        return cards.card(_UNRULED).locator('input[name^="envelope_name"]')

    def test_enter_in_it_applies_nothing(self, cards):
        """The whole page went at that key, before ruling#7666."""
        name = self._named(cards)
        name.fill("Snacks")
        cards.sent.clear()
        name.press("Enter")
        cards.settle()

        assert cards.sent == []
        assert not matches()
        assert (cards.act(_UNRULED), name.input_value()) == ("add", "Snacks")

    def test_a_letter_typed_states_the_act_before_the_box_is_left(self, cards):
        """Typed, left out from the box, typed again: the card shows each as it happens."""
        name = self._named(cards)
        name.click()
        name.press_sequentially("Snack")
        cards.presses(_UNRULED, "Leave out")
        assert cards.act(_UNRULED) == ""

        name.click()
        name.press_sequentially("s")
        assert cards.act(_UNRULED) == "add"


class TestOKAll:
    """It adds to what the owner said and never changes it."""

    def test_it_keeps_an_edited_cards_pick_and_takes_back_only_its_own(self, cards):
        """Household stays the edited card's, and unticking clears the other card alone."""
        cards.open(_RULED)
        cards.picks(_RULED, "Household")
        picked = cards.card(_RULED).locator("select[data-destination]").input_value()
        sweep = cards.page.locator("[data-rec-sweep]").first
        sweep.click()
        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("add", "add")
        assert cards.card(_RULED).locator("select[data-destination]").input_value() == picked
        assert cards.apply_says() == "Apply 2 cards"
        sweep.click()
        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("add", "")

    def test_it_leaves_out_a_card_left_out_by_hand(self, cards):
        """Edited and then left out: the owner decided it."""
        cards.open(_RULED)
        cards.picks(_RULED, "Household")
        cards.presses(_RULED, "Leave out")
        cards.page.locator("[data-rec-sweep]").first.click()

        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("", "add")


class TestTheKeys:
    """j to a card, o to open it, and Enter for the control the card is showing."""

    @staticmethod
    def _to(cards, merchant) -> None:
        """Press j until *merchant*'s card is the marked one."""
        for _ in range(3):
            cards.page.keyboard.press("j")
            if "rec-current" in cards.card(merchant).get_attribute("class"):
                return
        raise AssertionError(f"j never reached {merchant}")

    def test_on_a_shut_card_it_is_the_ok_then_what_stands_there(self, cards):
        """In, then out, and the card stays shut."""
        self._to(cards, _RULED)
        for act in ("add", ""):
            cards.page.keyboard.press("Enter")
            assert cards.act(_RULED) == act
        assert cards.card(_RULED).get_attribute("open") is None

    def test_a_shut_card_with_no_ok_is_opened(self, cards):
        """What it still needs is in there."""
        self._to(cards, _UNRULED)
        cards.page.keyboard.press("Enter")
        assert cards.card(_UNRULED).get_attribute("open") is not None
        assert cards.act(_UNRULED) == ""

    def test_on_an_open_card_it_is_the_shown_tabs_button(self, cards):
        """Pressed twice it is still that: a button never takes a card out."""
        self._to(cards, _RULED)
        cards.page.keyboard.press("o")
        cards.shows(_RULED, "skip")
        for _ in range(2):
            cards.page.keyboard.press("Enter")
            assert cards.act(_RULED) == "skip"


def test_nothing_moves_and_nothing_overflows(cards):
    """The amounts stay in one column whatever each card's last one holds, and the page fits."""
    cards.card(_RULED).locator(".rec-ok-btn").click()
    cards.open(_UNRULED)
    cards.picks(_UNRULED, "Household")
    rights = {
        round(box["x"] + box["width"]) for box in (
            one.bounding_box() for one in cards.page.locator(".rec-summary .rec-amount").all()
        )
    }
    wide = cards.page.evaluate("document.documentElement.scrollWidth - window.innerWidth")

    assert len(rights) == 1
    assert wide <= 0


def test_apply_is_off_while_its_answer_is_awaited(cards):
    """And on again after it: the form's first button is another, and stays off."""
    cards.card(_RULED).locator(".rec-ok-btn").click()
    cards.holding = ("/reconcile",)
    cards.page.locator("[data-rec-apply]").click()
    cards.page.wait_for_timeout(_DRAWN_MS)
    assert cards.page.locator("[data-rec-apply]").is_disabled()

    assert cards.deliver_the_held() == 1
    assert cards.page.locator("[data-rec-apply]").is_enabled()
