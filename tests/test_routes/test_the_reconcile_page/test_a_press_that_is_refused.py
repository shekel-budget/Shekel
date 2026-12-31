"""A press the books refuse: which line says so, why, and what is saved beside it.

step#7759.  Another window, a second answer or an import between the page and the press can each
make an answer untrue.  A refused line stays where it is, says why, and keeps what its owner had
picked; the others of the same press are saved.
"""

from decimal import Decimal

import pytest
from sqlalchemy.exc import OperationalError

from app.extensions import db
from app.routes.accounts import statement_reconcile
from app.services.statement_import import remove_line
from app.services.statement_match import skip_line
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import all_events, match_on, matches, paid, payment_of, purchases_of
from tests._filed_lines import an_envelope
from tests._form_controls import BrowserHoldsThePress
from tests._ledger_rows import a_purchase
from tests._made_transfers import a_savings_opening_after
from tests._plans import a_plan, day_of
from tests._test_helpers import state_template_price
from tests.test_routes._bank_page import BankPage
from tests.test_routes.test_the_reconcile_page._lines import (
    POSTED,
    a_bill_and_its_line,
    a_line,
    a_purchase_the_bank_has_at,
)


def test_one_of_several_is_refused_and_the_rest_are_saved(auth_client, seed_user):
    """He marks Water paid at $60.00 in another window, then presses the shared Yes."""
    power, power_line = a_bill_and_its_line(seed_user)
    water, water_line = a_bill_and_its_line(seed_user, "Water", "City Water", "61.00")
    page = BankPage.opened(auth_client, seed_user["account"])
    paid(water, on=day_of(seed_user, 1), amount=Decimal("60.00"))
    db.session.commit()

    answer = page.press("Yes, all 2")

    assert answer.status == 200
    assert answer.ids("done") == [power_line.id]
    assert payment_of(power).amount == Decimal("180.00")
    (why,) = answer.refusals(water_line.id)
    assert why == (
        "One of those items is no longer available to match: it may have been marked paid, "
        "deleted, cancelled, or matched to another bank line. Nothing was changed."
    )
    assert (payment_of(water).amount, match_on(water_line.id)) == (Decimal("60.00"), None)


def test_a_store_already_written_down_is_asked_about_first(auth_client, seed_user):
    """The page asked nothing; then his wife typed a $30.00 lunch into the same envelope."""
    dining = an_envelope(seed_user, name="Dining")
    line = a_line(seed_user, "La Cocina", "-31.34")
    page = BankPage.opened(auth_client, seed_user["account"])
    lunch = a_purchase(seed_user, dining, amount="30.00", description="Lunch")
    db.session.commit()

    answer = page.press("Dining", line.id)

    assert answer.ids("unanswered") == [line.id]
    assert len(answer.refusals(line.id)) == 1
    assert "Could it be this one?" in answer.says(line.id)
    assert "Dining: Lunch $30.00" in answer.says(line.id)
    assert [one.ref for one in purchases_of(dining)] == [lunch.ref]


def test_it_is_added_once_he_says_it_is_none_of_them(auth_client, seed_user):
    """The same line, answered from the line that came back: his $30.00 is another lunch."""
    dining = an_envelope(seed_user, name="Dining")
    a_purchase(seed_user, dining, amount="30.00", description="La Cocina")
    line = a_line(seed_user, "La Cocina", "-31.34")
    page = BankPage.opened(auth_client, seed_user["account"])

    answer = page.press("Dining", line.id)

    assert answer.ids("done") == [line.id]
    assert sorted(one.amount for one in purchases_of(dining)) == [
        Decimal("30.00"), Decimal("31.34"),
    ]


class TestAMatchThatDoesNotAddUp:
    """A difference is his to settle before anything is saved."""

    @pytest.fixture(name="storage")
    def _storage(self, seed_user):
        """A $75.00 bill, and a $74.10 line at another store: $0.90 between them."""
        return a_plan(seed_user, "Storage", "75.00"), a_line(seed_user, "Lockers", "-74.10")

    def test_he_is_held_to_saying_what_becomes_of_the_difference(
        self, auth_client, seed_user, storage,
    ):
        """The browser stops the press at the choice, so nothing is sent."""
        _bill, line = storage
        ticked = BankPage.opened(auth_client, seed_user["account"]).look(line.id).tick(
            "Storage", line.id,
        )

        with pytest.raises(BrowserHoldsThePress, match=f"consent-{line.id}"):
            ticked.press("Match", line.id)

    def test_it_is_matched_once_he_says_so(self, auth_client, seed_user, storage):
        """He takes the bank's $74.10 for the bill."""
        bill, line = storage
        ticked = BankPage.opened(auth_client, seed_user["account"]).look(line.id).tick(
            "Storage", line.id,
        )
        consent = f"consent-{line.id}"

        answer = ticked.press(
            "Match", line.id, typed={consent: ticked.boxes(line.id, consent)[:1]},
        )

        assert answer.ids("done") == [line.id]
        assert payment_of(bill).amount == Decimal("74.10")

    def test_one_whose_figures_moved_since_says_which(
        self, auth_client, seed_user, storage,
    ):
        """He agreed to $0.90, and the bill's price became $76.00 before the press."""
        bill, line = storage
        ticked = BankPage.opened(auth_client, seed_user["account"]).look(line.id).tick(
            "Storage", line.id,
        )
        consent = f"consent-{line.id}"
        state_template_price(bill.template, Decimal("76.00"), effective_on=day_of(seed_user))
        db.session.commit()

        answer = ticked.press(
            "Match", line.id, typed={consent: ticked.boxes(line.id, consent)[:1]},
        )

        assert answer.ids("unanswered") == [line.id]
        assert answer.refusals(line.id) == [
            'This match was reviewed against different figures: "Storage" was reviewed at '
            "$75.00 and is now $76.00. Nothing was changed. Look at it as it stands now, then "
            "match it."
        ]
        assert (payment_of(bill), matches()) == (None, EMPTY_TUPLE)


def test_a_transfer_the_other_accounts_books_do_not_reach_keeps_his_pick(
    auth_client, seed_user,
):
    """Rainy Day's books open the day after the line: it says so, and Rainy Day stays picked."""
    savings, _opened = a_savings_opening_after(seed_user, POSTED)
    line = a_line(seed_user, "Online Transfer", "-500.00")
    page = BankPage.opened(auth_client, seed_user["account"])
    account = f"other_account-{line.id}"

    answer = page.press("Transfer", line.id, typed={account: savings.id})

    assert answer.ids("unanswered") == [line.id]
    assert "Rainy Day's books open on" in answer.refusals(line.id)[0]
    assert (account, str(savings.id)) in answer.sent("Transfer", line.id)[1]
    assert all_events() == EMPTY_TUPLE


class TestNothingPicked:
    """*Another envelope* and *Transfer* each need a pick from a list."""

    def test_the_browser_holds_the_press(self, auth_client, seed_user):
        """Nothing is sent."""
        a_savings_opening_after(seed_user, day_of(seed_user))
        line = a_line(seed_user, "Online Transfer", "-500.00")
        page = BankPage.opened(auth_client, seed_user["account"])

        with pytest.raises(BrowserHoldsThePress, match=f"other_account-{line.id}"):
            page.press("Transfer", line.id)

    def test_one_that_gets_past_it_is_told_to_pick(self, auth_client, seed_user):
        """A browser that checks nothing sends the empty pick."""
        savings, _opened = a_savings_opening_after(seed_user, day_of(seed_user))
        line = a_line(seed_user, "Online Transfer", "-500.00")
        page = BankPage.opened(auth_client, seed_user["account"])
        account = f"other_account-{line.id}"
        door, fields = page.sent("Transfer", line.id, typed={account: savings.id})

        answer = BankPage.answering(auth_client, auth_client.post(
            door, data=dict(fields) | {account: ""}, headers={"HX-Request": "true"},
        ))

        assert answer.status == 200
        assert answer.refusals(line.id) == ["Pick one from the list first."]
        assert all_events() == EMPTY_TUPLE


class TestALineAnsweredSinceThePageWasDrawn:
    """In another window, or by his wife."""

    def test_shows_the_answer_it_has(self, auth_client, seed_user):
        """She skipped it; his press adds nothing, and the line says what it is."""
        groceries = an_envelope(seed_user)
        line = a_line(seed_user, "La Cocina", "-31.34")
        page = BankPage.opened(auth_client, seed_user["account"])
        skip_line(line.id, seed_user["user"].id, seed_user["account"].id)
        db.session.commit()

        answer = page.press("Groceries", line.id)

        assert answer.status == 200
        assert answer.ids("done") == [line.id]
        assert "skipped" in answer.row(line.id)
        assert purchases_of(groceries) == EMPTY_TUPLE

    def test_one_that_was_removed_says_it_is_gone(self, auth_client, seed_user):
        """Its line was taken off the statement."""
        groceries = an_envelope(seed_user)
        line_id = a_line(seed_user, "La Cocina", "-31.34").id
        page = BankPage.opened(auth_client, seed_user["account"])
        remove_line(line_id, seed_user["user"].id, seed_user["account"].id)
        db.session.commit()

        answer = page.press("Groceries", line_id)

        assert answer.ids("gone") == [line_id]
        assert answer.says(line_id) == "That line isn't here any more."
        assert purchases_of(groceries) == EMPTY_TUPLE


class TestNothingAtAllWasSaved:
    """The answer is an error, drawn on every line the press was for."""

    def test_a_form_that_cannot_be_read(self, auth_client, seed_user):
        """No page of the app writes one, and it is refused whole."""
        power, power_line = a_bill_and_its_line(seed_user)
        water, water_line = a_bill_and_its_line(seed_user, "Water", "City Water", "61.00")
        page = BankPage.opened(auth_client, seed_user["account"])

        answer = page.press("Yes, all 2", typed={f"consent-{water_line.id}": "lots"})

        assert answer.status == 400
        assert sorted(answer.ids("together") + answer.ids("alone")) == [
            power_line.id, water_line.id,
        ]
        assert answer.refusals(power_line.id) == answer.refusals(water_line.id) != EMPTY_LIST
        assert (payment_of(power), payment_of(water)) == (None, None)

    def test_a_failure_of_the_database(self, auth_client, seed_user, monkeypatch):
        """It fails after the purchase is written and before it is kept."""
        groceries = an_envelope(seed_user)
        line = a_line(seed_user, "La Cocina", "-31.34")
        page = BankPage.opened(auth_client, seed_user["account"])
        saves = statement_reconcile.apply_reviewed

        def _saves_then_fails(batch, scope):
            """Do what the press does, then lose the database."""
            saves(batch, scope)
            raise OperationalError("SELECT 1", {}, Exception("the server went away"))

        monkeypatch.setattr(statement_reconcile, "apply_reviewed", _saves_then_fails)

        answer = page.press("Groceries", line.id)

        assert answer.status == 400
        assert answer.refusals(line.id) == [
            "Something went wrong and nothing was saved. Try it again.",
        ]
        assert purchases_of(groceries) == EMPTY_TUPLE


def test_a_malformed_address_is_refused_before_anything_is_saved(auth_client, seed_user):
    """What the page showed is read before the door runs: a 404 after a save would hide it."""
    bought, line = a_purchase_the_bank_has_at(seed_user, an_envelope(seed_user), "50.13")
    page = BankPage.opened(auth_client, seed_user["account"])
    door, fields = page.sent("Yes", line.id)

    refused = auth_client.post(f"{door}?open=x", data=dict(fields))

    assert refused.status_code == 404
    assert all_events() == (bought,)
    assert page.press("Yes", line.id).ids("done") == [line.id], "the same fields do save"
