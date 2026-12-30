"""Edit, press and leave out cards of the bank page, in a real browser, and see what Apply does.

step#1928 (ruling#7666).  An edit inside a card is what Apply does with it, looking at another tab
is not, and what the card shows is the act it would send, its sentence among it (task#7668).  The
act is one control of the card's; the script presses it for an edit, for "OK all" and for the keys,
picks the sentence that says it, and the stylesheet draws every other sign of it, so only a browser
shows any of that.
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

    def ticks(self, merchant: str, row: str) -> None:
        """Tick, or untick, a row of the open card's MATCH list, and wait for its answer."""
        self.card(merchant).locator(".rec-row-pick", has_text=row).locator("input").first.click()
        self.settle()

    def marks(self, merchant: str) -> None:
        """Press j until *merchant*'s card is the marked one."""
        for _ in range(self.page.locator(".rec-card").count()):
            self.page.keyboard.press("j")
            if "rec-current" in self.card(merchant).get_attribute("class"):
                return
        raise AssertionError(f"j never reached {merchant}")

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

    def faint(self, merchant: str) -> list[str]:
        """The words of the card's act and sentence that stand under 4.5:1 on what is behind them.

        The design language's floor (``docs/design/fable5-design-language.md``, Accessibility),
        read off the colours the browser drew, each tint laid over what is under it.
        """
        return self.card(merchant).evaluate("""(card) => {
            const parts = (colour) => {
                const n = colour.match(/[\\d.]+/g).map(Number);
                const one = colour.startsWith('color(') ? 1 : 255;
                return [n[0] / one, n[1] / one, n[2] / one, n.length > 3 ? n[3] : 1];
            };
            const behind = (one) => {
                const tints = [];
                for (let at = one; at; at = at.parentElement) {
                    const tint = parts(getComputedStyle(at).backgroundColor);
                    tints.push(tint);
                    if (tint[3] === 1) break;
                }
                return tints.reverse().reduce((under, over) => under.map(
                    (part, i) => i === 3 ? 1 : over[i] * over[3] + part * (1 - over[3]),
                ), [0, 0, 0, 1]);
            };
            const light = (colour) => {
                const [r, g, b] = colour.map((part) => part <= 0.03928
                    ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4);
                return 0.2126 * r + 0.7152 * g + 0.0722 * b;
            };
            const ratio = (one, at) => {
                const both = [
                    light(parts(getComputedStyle(one, at).color)), light(behind(one)),
                ].sort((a, b) => b - a);
                return (both[0] + 0.05) / (both[1] + 0.05);
            };
            const words = [
                ...card.querySelectorAll('.rec-ok > label, .rec-cta, .rec-will, .rec-sentence span'),
            ].filter((one) => one.checkVisibility() && one.textContent.trim())
                .map((one) => [one.textContent.trim(), ratio(one)]);
            const marks = [...card.querySelectorAll('.rec-verb-tab')]
                .filter((one) => getComputedStyle(one, '::after').content.includes('\\u2713'))
                .map((one) => [`${one.dataset.verb} mark`, ratio(one, '::after')]);
            if (!marks.length || words.length < 4) return ['the card shows no act'];
            return [...words, ...marks].filter(([, over]) => over < 4.5)
                .map(([word, over]) => `${word}: ${over.toFixed(2)}`);
        }""")

    def sentence(self, merchant: str) -> str:
        """The one sentence the card shows, whether it is open or shut."""
        shown = self.card(merchant).locator(".rec-sentence > span:visible")
        assert shown.count() == 1
        return " ".join(shown.inner_text().split())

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

    def test_a_search_changes_no_act(self, cards):
        """It asks which rows to list: the ADD the owner picked before it stands."""
        cards.open(_UNRULED)
        cards.picks(_UNRULED, "Household")
        cards.shows(_UNRULED, "match")
        search = cards.card(_UNRULED).locator("input[type=search]")
        search.fill("Water")
        cards.settle()

        assert cards.act(_UNRULED) == "add"

    def test_an_emptied_match_leaves_an_add_stated_since(self, cards):
        """A row ticked, an envelope picked after it, the row unticked: the ADD stands."""
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "match")
        cards.ticks(_UNRULED, "Water bill")
        assert cards.act(_UNRULED) == "match"
        cards.shows(_UNRULED, "add")
        cards.picks(_UNRULED, "Household")
        cards.shows(_UNRULED, "match")
        cards.ticks(_UNRULED, "Water bill")

        assert cards.act(_UNRULED) == "add"

    def test_a_named_account_is_a_transfer(self, cards):
        """TRANSFER's own edit."""
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "transfer")
        cards.card(_UNRULED).locator('select[name^="other_account"]').select_option(index=1)
        cards.settle()

        assert cards.says(_UNRULED) == _told("transfer", "Transfer")


class TestTheSentence:
    """Ruling#7666: the shut card says what was picked."""

    @staticmethod
    def _dates(seed_user) -> str:
        """The paycheck every envelope here is in, as a card prints it: 14 days, both ends in."""
        start = seed_user["bootstrap_period"].start_date
        return f"({start} - {start + timedelta(days=13)})"

    def test_it_names_the_envelope_picked_and_stays_when_the_card_is_shut(self, cards, seed_user):
        """And is the card's first one again once nothing is picked."""
        assert cards.sentence(_UNRULED) == "Choose what this is"
        cards.open(_UNRULED)
        cards.picks(_UNRULED, "Household")
        cards.open(_UNRULED)
        assert cards.card(_UNRULED).get_attribute("open") is None
        assert cards.sentence(_UNRULED) == f"Add to Household {self._dates(seed_user)}"

        cards.open(_UNRULED)
        cards.card(_UNRULED).locator("select[data-destination]").select_option("")
        assert cards.sentence(_UNRULED) == "Choose what this is"

    def test_on_a_card_with_an_ok_it_is_what_the_ok_would_do(self, cards, seed_user):
        """The rule's Groceries, then the owner's Household, in the page or left out of it."""
        assert cards.sentence(_RULED) == f"Add to Groceries {self._dates(seed_user)}"
        cards.card(_RULED).locator(".rec-ok-btn").click()
        assert cards.sentence(_RULED) == f"Add to Groceries {self._dates(seed_user)}"

        cards.open(_RULED)
        cards.picks(_RULED, "Household")
        assert cards.sentence(_RULED) == f"Add to Household {self._dates(seed_user)}"
        cards.presses(_RULED, "Leave out")
        assert cards.says(_RULED)["slot"] == ["OK"]
        assert cards.sentence(_RULED) == f"Add to Household {self._dates(seed_user)}"

    def test_a_new_envelope_by_the_name_in_its_box_and_what_it_lacks(self, cards):
        """The box opens on the bank's name for the shop, and the category on none."""
        cards.open(_UNRULED)
        card = cards.card(_UNRULED)
        card.locator("select[data-destination]").select_option("new")
        said = "Add to a new envelope"
        assert cards.sentence(_UNRULED) == f"{said} {_UNRULED} with no category yet"
        card.locator('select[name^="category_id"]').select_option(index=1)
        assert cards.sentence(_UNRULED) == f"{said} {_UNRULED}"

        name = card.locator('input[name^="envelope_name"]')
        name.fill("")
        assert cards.sentence(_UNRULED) == f"{said} with no name yet"
        name.press_sequentially("Snacks")
        assert cards.sentence(_UNRULED) == f"{said} Snacks"

    def test_a_match_by_the_rows_ticked(self, cards):
        """The bank took $9.99 and the bill is $80.00: -9.99 less -80.00 is 70.01."""
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "match")
        cards.presses(_UNRULED, "Match")
        assert cards.sentence(_UNRULED) == "Match with no row ticked yet"

        row = cards.card(_UNRULED).locator(".rec-row-pick", has_text="Water bill").locator("input")
        row.first.click()
        cards.settle()
        assert cards.sentence(_UNRULED) == "Match Water bill off by $70.01"
        row.first.click()
        cards.settle()
        assert cards.sentence(_UNRULED) == "Choose what this is"

    def test_a_match_whose_rows_are_not_answered_yet(self, cards):
        """A first row, then a second: -9.99 less -500.00 and -80.00 is 570.01."""
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "match")
        for row, said in (
            ("Water bill", "Match Water bill off by $70.01"),
            ("Household", "Match 2 rows Household + Water bill off by $570.01"),
        ):
            cards.holding = ("/match",)
            cards.ticks(_UNRULED, row)
            assert cards.act(_UNRULED) == "match"
            assert cards.sentence(_UNRULED) == "Match the rows you ticked"

            assert cards.deliver_the_held() == 1
            assert cards.sentence(_UNRULED) == said

    def test_a_transfer_by_the_account_picked(self, cards):
        """The money left, so it is to that account."""
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "transfer")
        cards.presses(_UNRULED, "Transfer")
        assert cards.sentence(_UNRULED) == "Transfer with no account picked yet"
        cards.card(_UNRULED).locator('select[name^="other_account"]').select_option(index=1)
        cards.settle()
        assert cards.sentence(_UNRULED) == "Transfer to Rainy Day"

    def test_add_pressed_with_nothing_picked(self, cards):
        """The card says why Apply will do nothing with it."""
        cards.open(_UNRULED)
        cards.presses(_UNRULED, "Add")
        assert cards.sentence(_UNRULED) == "Add with no envelope picked yet"

    def test_a_skip_and_the_suggestion_back_when_it_is_taken_back(self, cards, seed_user):
        """Another act than the one suggested, with nothing edited."""
        cards.open(_RULED)
        cards.shows(_RULED, "skip")
        cards.presses(_RULED, "Skip")
        assert cards.sentence(_RULED) == "Skip this line"
        cards.presses(_RULED, "Leave out")
        assert cards.sentence(_RULED) == f"Add to Groceries {self._dates(seed_user)}"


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


class TestTheArrowKeys:
    """They scroll after a press by mouse, and pick for someone who came by Tab."""

    @staticmethod
    def _scrolls(cards) -> bool:
        """Press Down, and return whether the page moved."""
        before = cards.page.evaluate("window.scrollY")
        cards.page.keyboard.press("ArrowDown")
        cards.page.wait_for_timeout(_DRAWN_MS)
        return cards.page.evaluate("window.scrollY") > before

    def test_after_a_press_of_each_control_that_says_the_act(self, cards):
        """OK, then the button, then Leave out: Down leaves each as it was pressed."""
        cards.page.evaluate("document.body.style.paddingBottom = '3000px'")
        cards.card(_RULED).locator(".rec-ok-btn").click()
        assert self._scrolls(cards)
        assert cards.act(_RULED) == "add"

        cards.open(_UNRULED)
        for words, act in (("Add", "add"), ("Leave out", "")):
            cards.presses(_UNRULED, words)
            assert self._scrolls(cards)
            assert cards.act(_UNRULED) == act

    def test_after_a_press_of_a_tab_it_stays_shown(self, cards):
        """Its act is none, and the pane under it is the one pressed."""
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "transfer")
        cards.page.keyboard.press("ArrowDown")

        assert cards.card(_UNRULED).locator(".rec-pane:visible").get_attribute(
            "data-verb",
        ) == "transfer"

    def test_after_an_answer_it_stays_given(self, cards, seed_user):
        """$9.99 for a $3.00 and a $2.00 row: Down does not give the $4.99 another home."""
        for name, amount in (("Soda", "3.00"), ("Gum", "2.00")):
            a_transaction(seed_user, name=name, amount=amount)
        db.session.commit()
        cards.open(_UNRULED)
        cards.shows(_UNRULED, "match")
        cards.ticks(_UNRULED, "Soda")
        cards.ticks(_UNRULED, "Gum")
        answers = cards.card(_UNRULED).locator('input[type="radio"][name^="consent-"]:enabled')
        assert answers.count() == 3
        answers.first.click()
        cards.page.keyboard.press("ArrowDown")

        assert answers.first.is_checked()

    def test_the_act_reached_by_tab_is_picked_by_them(self, cards):
        """No mouse: Tab from the card to its act, and Down for the first there is."""
        cards.card(_RULED).locator("summary").focus()
        cards.page.keyboard.press("Tab")
        cards.page.keyboard.press("ArrowDown")
        assert cards.act(_RULED) == "match"
        cards.page.keyboard.press("ArrowDown")
        assert cards.act(_RULED) == "add"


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

    def test_nor_one_only_pressed_and_taken_out(self, cards):
        """No pick was changed: OK, then the control that stands in its place."""
        cards.card(_RULED).locator(".rec-ok-btn").click()
        cards.card(_RULED).locator(".rec-told:visible").click()
        cards.page.locator("[data-rec-sweep]").first.click()

        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("", "add")
        assert cards.apply_says() == "Apply 1 card"

    def test_nor_one_taken_out_of_its_own(self, cards):
        """Swept in, taken out by hand, and the box ticked again."""
        sweep = cards.page.locator("[data-rec-sweep]").first
        sweep.click()
        cards.card(_RULED).locator(".rec-told:visible").click()
        sweep.click()
        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("", "")
        sweep.click()
        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("", "add")

    def test_unticked_it_keeps_a_card_pressed_since(self, cards):
        """Its Add was pressed by hand over the box's, which is an answer of its own."""
        sweep = cards.page.locator("[data-rec-sweep]").first
        sweep.click()
        cards.open(_RULED)
        cards.presses(_RULED, "Add")
        sweep.click()

        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("add", "")

    def test_nor_one_taken_out_by_a_key(self, cards):
        """Enter in, Enter out: the same answer as the mouse's."""
        cards.marks(_RULED)
        cards.page.keyboard.press("Enter")
        cards.page.keyboard.press("Enter")
        cards.page.locator("[data-rec-sweep]").first.click()

        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("", "add")


class TestTheKeys:
    """j to a card, o to open it, and Enter for the control the card is showing."""

    def test_on_a_shut_card_it_is_the_ok_then_what_stands_there(self, cards):
        """In, then out, and the card stays shut."""
        cards.marks(_RULED)
        for act in ("add", ""):
            cards.page.keyboard.press("Enter")
            assert cards.act(_RULED) == act
        assert cards.card(_RULED).get_attribute("open") is None

    def test_a_shut_card_with_no_ok_is_opened(self, cards):
        """What it still needs is in there."""
        cards.marks(_UNRULED)
        cards.page.keyboard.press("Enter")
        assert cards.card(_UNRULED).get_attribute("open") is not None
        assert cards.act(_UNRULED) == ""

    def test_on_an_open_card_it_is_the_shown_tabs_button(self, cards):
        """Pressed twice it is still that: a button never takes a card out."""
        cards.marks(_RULED)
        cards.page.keyboard.press("o")
        cards.shows(_RULED, "skip")
        for _ in range(2):
            cards.page.keyboard.press("Enter")
            assert cards.act(_RULED) == "skip"
            assert cards.sentence(_RULED) == "Skip this line"

    def test_with_no_mouse_at_all(self, cards):
        """Opened, its tab picked by the arrows, and Enter from that tab for its button."""
        cards.marks(_RULED)
        cards.page.keyboard.press("o")
        cards.card(_RULED).locator(".rec-verb:checked").focus()
        cards.page.keyboard.press("ArrowRight")
        cards.page.keyboard.press("ArrowRight")
        assert cards.act(_RULED) == ""
        cards.page.keyboard.press("Enter")

        assert cards.act(_RULED) == "skip"

    def test_enter_is_for_the_card_last_worked_in(self, cards):
        """Marked by the keys, then another worked in by mouse: the mark goes with its owner."""
        cards.marks(_RULED)
        cards.open(_RULED_TOO)
        cards.shows(_RULED_TOO, "skip")
        cards.page.keyboard.press("Enter")

        assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("", "skip")
        assert cards.page.locator(".rec-current").count() == 1

    def test_a_mouse_alone_marks_nothing(self, cards):
        """The mark is the keys'."""
        cards.card(_RULED).locator(".rec-ok-btn").click()
        cards.open(_UNRULED)

        assert cards.page.locator(".rec-current").count() == 0

    def test_enter_on_close_closes(self, cards):
        """A button's Enter is its own: the card is shut, and says nothing new."""
        cards.marks(_RULED)
        cards.page.keyboard.press("o")
        cards.card(_RULED).locator("[data-rec-close]").focus()
        cards.page.keyboard.press("Enter")

        assert cards.card(_RULED).get_attribute("open") is None
        assert cards.act(_RULED) == ""


def test_a_match_refused_for_its_difference_comes_back_to_be_finished(cards):
    """task#7669: rows ticked and left are sent, and the card that comes back holds them.

    The $80.00 bill for the $35.72 charge a rule files: -35.72 less -80.00 is 44.28.
    """
    cards.open(_RULED)
    cards.shows(_RULED, "match")
    bill = cards.card(_RULED).locator(".rec-row-pick", has_text="Water bill").locator("input")
    bill.first.click()
    cards.settle()
    cards.applies()

    # Open, on MATCH, the bill still ticked, and nothing Apply would do with it yet.
    assert not matches()
    assert cards.card(_RULED).get_attribute("open") is not None
    assert bill.first.is_visible() and bill.first.is_checked()
    assert cards.says(_RULED) == _UNTOLD
    # "OK all" is for what the rules suggest, so it reaches the other card alone.
    cards.page.locator("[data-rec-sweep]").first.click()
    assert (cards.act(_RULED), cards.act(_RULED_TOO)) == ("", "add")
    cards.page.locator("[data-rec-sweep]").first.click()

    cards.card(_RULED).locator('input[name^="consent-"]').first.click()
    cards.settle()
    assert cards.says(_RULED) == _told("match", "Match")
    assert cards.sentence(_RULED) == "Match Water bill off by $44.28"
    assert cards.apply_says() == "Apply 1 card"
    cards.applies()

    assert len(matches()) == 1
    assert cards.card(_RULED).count() == 0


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


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_what_it_will_do_is_readable_in_both_themes(cards, theme):
    """The control, the button, the tab's mark and the sentence, with the card open."""
    cards.page.evaluate("(t) => document.documentElement.setAttribute('data-bs-theme', t)", theme)
    cards.open(_UNRULED)
    cards.picks(_UNRULED, "Household")
    cards.page.mouse.move(0, 0)
    cards.page.wait_for_timeout(_DRAWN_MS * 2)

    assert cards.says(_UNRULED) == _told("add", "Add")
    assert cards.faint(_UNRULED) == []


def test_apply_is_off_while_its_answer_is_awaited(cards):
    """And on again after it: the form's first button is another, and stays off."""
    cards.card(_RULED).locator(".rec-ok-btn").click()
    cards.holding = ("/reconcile",)
    cards.page.locator("[data-rec-apply]").click()
    cards.page.wait_for_timeout(_DRAWN_MS)
    assert cards.page.locator("[data-rec-apply]").is_disabled()

    assert cards.deliver_the_held() == 1
    assert cards.page.locator("[data-rec-apply]").is_enabled()
