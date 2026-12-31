"""Press answers on the Reconcile page in a real browser, and see where each line goes and when.

step#7759 (ruling#7756).  A press is an answer saved.  The page's script moves its line to Done as
it is pressed, sends one press at a time in the order they were made, puts a line back that was
refused or got no answer, and reads the page again once he pauses, leaving alone each line he is in
the middle of.  Only a browser shows any of that.
``tests/test_routes/test_the_reconcile_page/`` holds what each press saves and what is drawn.

The browser talks to the app in-process (``_app_window.py``).

Usage (a module pytest collects only when named)::

    ./scripts/test.sh tests/manual/verify_a_reconcile_press.py

Preconditions: Playwright's Chromium for the pinned version (``playwright install chromium``).
"""

from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Locator, Route

from app.extensions import db
from app.models.merchant_rule import MerchantRule
from tests._empty import EMPTY_LIST
from tests._events import match_on, matches, payment_of, purchases_of
from tests._filed_lines import an_envelope
from tests._ledger_rows import a_purchase
from tests._plans import a_plan
from tests._statement_rows import a_bank_line, an_import
from tests.manual._app_window import AppWindow, ask, in_view

#: The end of the page's own address, which its presses go to as well.
_HERE = "/reconcile"

#: Longer than a press is ignored for once the lines have moved, and than a panel takes to open.
_STILL_MS = 450


class Bank(AppWindow):
    """The Reconcile page, whose requests can be lost on their way there or back.

    Attributes:
        loses: The method of the requests to the page's own address that get no answer, or none.
        arrives: Whether the app does what a lost one asks.
    """

    loses = ""
    arrives = False

    def _receive(self, route: Route) -> None:
        """Answer a request, or lose it."""
        request = route.request
        here = urlsplit(request.url).path
        if request.method != self.loses or not here.endswith(_HERE):
            super()._receive(route)
            return
        self.sent.append(f"{request.method} {here}")
        if self.arrives:
            ask(self._client, request)
        route.abort()

    def line(self, line) -> Locator:
        """One bank line, wherever it is."""
        return self.page.locator(f"#line-{line.id}")

    def says(self, line) -> str:
        """What one line shows."""
        return " ".join(self.line(line).inner_text().split())

    def lists(self) -> dict[str, list[int]]:
        """The lines of each list that has any, those still saving under a name of their own."""
        found = {}
        for name, line_id in self.page.evaluate("""() => Array.from(
            document.querySelectorAll('.bank-line'), (line) => [
                line.classList.contains('bank-saving') ? 'saving' : line.parentElement.dataset.list,
                Number(line.id.slice(5)),
            ],
        )"""):
            found.setdefault(name, []).append(line_id)
        return found

    def shows(self, css: str) -> list[str]:
        """The words of everything *css* names that is on show."""
        return [
            " ".join(one.inner_text().split())
            for one in self.page.locator(css).all() if one.is_visible()
        ]

    def still(self) -> None:
        """Wait until a press counts again."""
        self.page.wait_for_timeout(_STILL_MS)

    def turns_down(self, line) -> None:
        """Press the No of one line."""
        self.line(line).locator(".bank-quiet", has_text="No").click()

    def presses(self, line, words: str) -> None:
        """Press the button of one line that says *words*."""
        self.line(line).get_by_role("button", name=words).first.click()

    def posts(self) -> int:
        """How many presses the app has been sent."""
        return sum(one.startswith("POST") for one in self.sent)


@pytest.fixture(name="books")
def _books(seed_user):
    """Three bills a line matches, two stores nothing matches, and the envelope they go in.

    Newest bank day first, the page lists them: Rent, Water, Power; Publix, La Cocina.
    """
    statement = an_import(seed_user)
    lines = {}
    for name, merchant, amount, day in (
        ("Power", "Duke Energy", "180.00", 7), ("Water", "City Water", "61.00", 8),
        ("Rent", "Landlord", "950.00", 9), (None, "La Cocina", "31.34", 7),
        (None, "Publix", "12.00", 8),
    ):
        lines[name or merchant] = a_bank_line(
            seed_user, statement, amount=f"-{amount}", merchant=merchant,
            description=merchant.upper(), posted_on=date(2024, 1, day),
        )
    bills = {
        name: a_plan(seed_user, name, str(-lines[name].amount))
        for name in ("Power", "Water", "Rent")
    }
    dining = an_envelope(seed_user, name="Dining")
    db.session.commit()
    return {**lines, "bills": bills, "Dining": dining}


@pytest.fixture(name="bank")
def _bank(request, a_page, auth_client, seed_user):
    """The page, open on a computer, or on a phone 390 pixels wide where the case asks."""
    request.getfixturevalue("books")
    bank = Bank(a_page(getattr(request, "param", "computer")), auth_client)
    bank.visit(f"/accounts/{seed_user['account'].id}/statements{_HERE}")
    return bank


class TestAPress:
    """Where the line goes, and what is counted."""

    def test_moves_the_line_at_once_and_counts_it_once_saved(self, bank, books):
        """The answer is held: the line says it is saving, and the figure on top is dimmed."""
        publix, cocina = books["Publix"], books["La Cocina"]
        bank.holding = (_HERE,)

        bank.presses(publix, "Dining")

        assert bank.lists()["saving"] == [publix.id]
        assert bank.lists()["unanswered"] == [cocina.id]
        assert bank.says(publix) == "Jan 8, 2024 Publix $12.00 Saving..."
        assert bank.shows(".bank-head h2") == ["Are these right?", "What was this?", "Done"]
        assert bank.page.locator("#bank-sums.bank-stale").count() == 1
        assert bank.shows("h1") == ["5 lines need you"]

        bank.deliver_the_held()

        assert bank.lists()["done"] == [publix.id]
        # An arrow, which has no words, stands between the two names.
        assert bank.says(publix) == (
            "Jan 8, 2024 PublixDining $12.00 Undo Always put Publix there? Yes, always No"
        )
        assert bank.shows(".bank-head h2")[-1] == "Done 1"
        assert bank.shows("h1") == ["4 lines need you"]
        assert bank.page.locator("#bank-sums.bank-stale").count() == 0
        assert [one.amount for one in purchases_of(books["Dining"])] == [Decimal("12.00")]

    def test_waits_for_the_one_before_it(self, bank, books):
        """Two presses, the first unanswered: the second is sent once the first is answered."""
        bank.holding = (_HERE,)
        bank.presses(books["Publix"], "Dining")
        bank.still()
        bank.presses(books["La Cocina"], "Skip")
        bank.still()
        assert bank.posts() == 1
        assert sorted(bank.lists()["saving"]) == [books["La Cocina"].id, books["Publix"].id]

        bank.deliver_the_held()

        assert bank.posts() == 2
        assert bank.lists()["done"] == [books["La Cocina"].id, books["Publix"].id]

    def test_twice_in_one_place_answers_one_line(self, bank, books):
        """A double click on Dining: La Cocina, which came up under it, is not touched."""
        bank.line(books["Publix"]).get_by_role("button", name="Dining").dblclick()
        bank.settle()

        assert bank.lists()["unanswered"] == [books["La Cocina"].id]
        assert match_on(books["La Cocina"].id) is None

    def test_of_the_shared_yes_sends_what_is_ticked(self, bank, books):
        """No on Water: the button counts what is left, and Water stays to be answered."""
        assert bank.shows(".bank-yes-all") == ["Yes, all 3"]
        bank.turns_down(books["Water"])
        assert bank.shows(".bank-yes-all") == ["Yes, the other 2"]

        bank.page.locator(".bank-yes-all").click()
        assert bank.shows(".bank-yes-all") == EMPTY_LIST
        bank.settle()

        assert bank.lists()["together"] == [books["Water"].id]
        assert bank.lists()["done"] == [books["Rent"].id, books["Power"].id]
        assert payment_of(books["bills"]["Water"]) is None
        bank.line(books["Water"]).locator(".bank-quiet").click()
        assert bank.shows(".bank-yes-all") == ["Yes"]

    def test_of_the_shared_yes_sends_no_line_still_saving(self, bank, books):
        """The two others are unanswered yet when he says Yes to the third."""
        acts = []
        bank.page.on("request", lambda request: acts.append(
            [name for name in parse_qs(request.post_data) if name.startswith("act-")],
        ) if request.method == "POST" else None)
        bank.turns_down(books["Water"])
        bank.holding = (_HERE,)
        bank.page.locator(".bank-yes-all").click()
        bank.still()
        bank.line(books["Water"]).locator(".bank-quiet").click()
        bank.page.locator(".bank-yes-all").click()
        bank.deliver_the_held()

        assert sorted(acts[0]) == [f"act-{books[name].id}" for name in ("Power", "Rent")]
        assert acts[1:] == [[f"act-{books['Water'].id}"]]
        assert len(matches()) == 3


    def test_of_yes_always_stays_where_it_is(self, bank, books):
        """The line has its answer: the question gives way to what was done with it."""
        publix = books["Publix"]
        bank.presses(publix, "Dining")
        bank.settle()
        bank.presses(books["La Cocina"], "Dining")
        bank.settle()

        bank.holding = (_HERE + "/merchants",)
        bank.presses(publix, "Yes, always")
        assert bank.lists()["saving"] == [publix.id]
        assert bank.says(publix) == "Jan 8, 2024 PublixDining $12.00 Saving..."
        bank.deliver_the_held()

        assert bank.lists()["done"] == [books["La Cocina"].id, publix.id]
        assert db.session.query(MerchantRule).one().template_id == books["Dining"].template_id
        assert bank.shows(f"#line-{publix.id} .bank-note") == [
            "Publix goes in Dining.",
        ]


class TestAPressThatIsNotSaved:
    """It goes back where it was, and says why."""

    def test_is_open_with_the_reason(self, bank, books, seed_user):
        """A $12.50 lunch was typed into Dining since: he is asked whether it is this one."""
        a_purchase(seed_user, books["Dining"], amount="12.50", description="Lunch")
        db.session.commit()

        bank.presses(books["Publix"], "Dining")
        bank.settle()

        assert bank.lists()["unanswered"] == [books["Publix"].id, books["La Cocina"].id]
        assert "Could it be this one?" in bank.says(books["Publix"])
        assert len(bank.shows(".bank-refusal")) == 1

    def test_says_when_no_answer_came_and_then_that_it_was_not(self, bank, books):
        """The connection fails: the line is back in its place, and pressed again it is saved."""
        bank.loses = "POST"
        bank.presses(books["Publix"], "Dining")
        bank.still()
        assert bank.lists()["unanswered"] == [books["Publix"].id, books["La Cocina"].id]
        assert bank.shows(".bank-refusal") == [
            "No answer came back, so this may not be saved.",
        ]

        bank.settle()
        assert bank.shows(".bank-refusal") == ["That wasn't saved. Press it again."]
        bank.loses = ""
        bank.presses(books["Publix"], "Dining")
        bank.settle()
        assert bank.lists()["done"] == [books["Publix"].id]

    def test_is_done_after_all_where_only_the_answer_was_lost(self, bank, books):
        """The app saved it: the next read shows it so, once."""
        bank.loses, bank.arrives = "POST", True
        bank.presses(books["Publix"], "Dining")
        bank.settle()

        assert bank.lists()["done"] == [books["Publix"].id]
        assert bank.shows(".bank-refusal") == EMPTY_LIST
        assert len(purchases_of(books["Dining"])) == 1

    def test_leaves_the_top_dimmed_when_the_page_cannot_be_read(self, bank, books):
        """It says so, and the way out is a link; the next press that is answered clears it."""
        bank.loses = "GET"
        bank.presses(books["Publix"], "Dining")
        bank.settle()
        assert bank.shows(".bank-old") == ["This may be out of date. Load the page again"]
        assert bank.page.locator("#bank-sums.bank-stale").count() == 1

        bank.loses = ""
        bank.presses(books["La Cocina"], "Dining")
        bank.settle()
        assert bank.shows(".bank-old") == EMPTY_LIST
        assert bank.shows("h1") == ["3 lines need you"]


def test_a_line_he_is_in_is_left_alone_and_the_others_are_drawn_again(bank, books):
    """He types a name for La Cocina, answers Publix, and goes on where he was.

    Rent has not been touched, so what another window changed of it shows.
    """
    cocina = bank.line(books["La Cocina"])
    cocina.locator("summary", has_text="New envelope").click()
    cocina.locator("input[type=text]").fill("Tacos")
    books["bills"]["Rent"].name = "The rent"
    db.session.commit()

    bank.presses(books["Publix"], "Dining")
    bank.settle()

    assert cocina.locator("input[type=text]").input_value() == "Tacos"
    assert cocina.locator("details[open]").count() == 1
    assert "your The rent" in bank.says(books["Rent"])


def test_leaving_with_a_press_unsent_asks_first(bank, books):
    """One press is on its way and one has not gone: the browser asks, and he stays."""
    asked = []
    bank.page.on("dialog", lambda dialog: (asked.append(dialog.type), dialog.dismiss()))
    bank.holding = (_HERE,)
    bank.presses(books["Publix"], "Dining")
    bank.still()
    bank.presses(books["La Cocina"], "Dining")
    bank.page.locator(".bank-back").click()
    bank.still()
    assert asked == ["beforeunload"]

    bank.deliver_the_held()
    bank.page.locator(".bank-back").click()
    bank.settle()

    assert asked == ["beforeunload"]
    assert not bank.page.url.endswith(_HERE)


class TestTheKeys:
    """j and k move, o opens, and Enter does what a click there does."""

    def test_move_from_line_to_line_and_open_one(self, bank, books):
        """The second line of the page is Water: o opens it, and Tab goes on inside it."""
        keys = bank.page.keyboard
        for key in ("j", "j", "j", "k"):
            keys.press(key)
        water = bank.line(books["Water"])
        assert water.evaluate("(line) => line === document.activeElement")
        assert water.evaluate("(line) => getComputedStyle(line).outlineStyle") == "solid"

        keys.press("o")

        assert bank.shows(f"#line-{books['Water'].id} .bank-lead") == ["Not that. It is:"]
        assert water.evaluate("(line) => line.contains(document.activeElement)")

    def test_enter_on_no_says_no(self, bank, books):
        """The browser would press the shared Yes, whose form the tick is in."""
        bank.line(books["Water"]).locator(".bank-tick").focus()
        bank.page.keyboard.press("Enter")
        bank.settle()

        assert bank.posts() == 0
        assert bank.shows(".bank-yes-all") == ["Yes, the other 2"]

    def test_enter_goes_on_to_the_next_line(self, bank, books):
        """Pressed by key, Publix leaves, and the key is on La Cocina."""
        bank.line(books["Publix"]).get_by_role("button", name="Dining").focus()
        bank.page.keyboard.press("Enter")
        bank.settle()

        assert bank.lists()["done"] == [books["Publix"].id]
        assert bank.line(books["La Cocina"]).evaluate("(line) => line === document.activeElement")


class TestTheListOfHisItems:
    """On my grid already."""

    @pytest.mark.parametrize("bank", ["computer", 390], indirect=True)
    def test_is_brought_into_view_and_fetched(self, bank, books):
        """Opened at the foot of the screen, it would show nothing and ask for nothing."""
        opener = bank.line(books["La Cocina"]).locator("summary", has_text="On my grid already")
        opener.evaluate("(one) => window.scrollTo(0, one.getBoundingClientRect().bottom"
                        " + window.scrollY - window.innerHeight + 2)")
        opener.click()
        bank.settle()

        shown = bank.line(books["La Cocina"]).locator(".bank-item").first
        assert shown.count() == 1
        assert in_view(shown)

    def test_keeps_what_is_typed_while_an_older_answer_is_on_its_way(self, bank, books):
        """A tick is being worked out as he searches: its answer would draw the box empty."""
        cocina = bank.line(books["La Cocina"])
        cocina.locator("summary", has_text="On my grid already").click()
        bank.settle()
        bank.holding = ("/match",)
        cocina.locator(".bank-item input").first.click()
        cocina.locator("input[type=search]").press_sequentially("Wat")
        bank.deliver_the_held()

        assert cocina.locator("input[type=search]").input_value() == "Wat"

    def test_enter_in_the_search_sends_no_press(self, bank, books):
        """Its form's button is Match."""
        cocina = bank.line(books["La Cocina"])
        cocina.locator("summary", has_text="On my grid already").click()
        bank.settle()
        cocina.locator("input[type=search]").press_sequentially("Water")
        bank.page.keyboard.press("Enter")
        bank.settle()

        assert not [one for one in bank.sent if one == f"POST {urlsplit(bank.page.url).path}"]
        assert bank.lists()["unanswered"] == [books["Publix"].id, books["La Cocina"].id]


def test_a_new_envelope_with_no_category_is_pointed_at(bank, books):
    """The browser holds the press at the empty list, and says so."""
    cocina = bank.line(books["La Cocina"])
    cocina.locator("summary", has_text="New envelope").click()
    cocina.get_by_role("button", name="Make it").click()

    assert bank.posts() == 0
    assert cocina.locator("select[name^=category_id]").evaluate(
        "(list) => list === document.activeElement",
    )
