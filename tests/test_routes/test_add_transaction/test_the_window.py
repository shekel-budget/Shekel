"""The Add Transaction window finds his row as its name is typed, and says what adding does.

step#6532.  "You type the name, and rows you have appear as you type. Pick one, or keep typing
for a new row" (ruling#8002).  What each read answers is graded here, what the save does in
``test_the_save.py``, and what a browser does between them in
``tests/manual/verify_the_add_window.py``.
"""

from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.utils.dates import display_today
from tests._cards import add_card_by_its_door, add_savings
from tests._empty import EMPTY_LIST
from tests._events import bought, paid
from tests._grid_reads import by_id
from tests._salary_profiles import job_and_its_paycheck
from tests._test_helpers import add_txn, generate_row_of
from tests._the_only import the_only
from tests.figures.page import parsed
from tests.test_routes._add_window import AddWindow

_ROWS, _ROW = "/transactions/add/rows", "/transactions/add/row"


@pytest.fixture(name="window")
def _window(auth_client, now):
    """The window as the page's Add opens it, on today's paycheck."""
    window = AddWindow(auth_client)
    assert dict(window.sends())["pay_period_id"] == str(now.id)
    return window


def _pieces(html):
    """``{id: element}`` of what a read draws."""
    return dict(by_id(parsed(html)))


def _listed(answer):
    """Each row under the name, in words, in order."""
    html = answer.get_data(as_text=True)
    assert answer.status_code == 200, html[:400]
    listed = _pieces(html)["add-rows"]
    return [
        line.text() for child in listed.children if child.tag == "ul" for line in child.children
    ]


def _does(window):
    """What the window says adding does."""
    return _pieces(window.html)["add-does"].text()


def _day(window):
    """What the window's Day box holds."""
    return _pieces(window.html)["add_txn_day"].attributes["value"]


def _settled(window):
    """The row the window is on, in words, without its Change."""
    (row,) = list(parsed(window.html).inside("row-picked"))
    return row.children[0].text()


class TestTheRowsUnderTheName:
    """The list, as he types."""

    def test_those_he_has_and_a_new_one_always(self, window, plan):
        """Typed "chr": the two that begin with it, the one that holds it, and a new row."""
        for name in ("Knox's Christmas", "Christmas", "Christmas Lights", "Water"):
            plan(name, "10.00")
        filed = plan("Christmas", "10.00").template.category.display_name

        assert _listed(window.ask(_ROWS, name="chr")) == [
            f"Christmas {filed}", f"Christmas Lights {filed}", f"Knox's Christmas {filed}",
            "New row: chr",
        ]

    def test_what_tells_two_of_one_name_apart(self, window, plan):
        """Income says so, and so does one he archived."""
        spent = plan("Walmart", "10.00", category_key=None).template
        plan("Walmart", "10.00", category_key=None, is_income=True)
        spent.archived_on = display_today()
        db.session.commit()

        assert _listed(window.ask(_ROWS, name="walmart")) == [
            "Walmart Uncategorized, archived", "Walmart Uncategorized, income",
            "New row: walmart",
        ]

    def test_the_account_is_said_where_the_page_shows_several(
        self, auth_client, seed_user, plan,
    ):
        """His checking and the card it pays; on a page of one account it says nothing new."""
        plan("Water", "10.00")
        alone = _listed(AddWindow(auth_client).ask(_ROWS, name="water"))[0]
        assert seed_user["account"].name not in alone

        add_card_by_its_door(auth_client, seed_user, owed_on=display_today())

        beside = _listed(AddWindow(auth_client).ask(_ROWS, name="water"))[0]
        assert beside == f"{alone}, {seed_user['account'].name}"

    def test_nothing_typed_lists_nothing(self, window, plan):
        """Not every row he has."""
        plan("Water", "10.00")

        assert _listed(window.ask(_ROWS, name="  ")) == EMPTY_LIST


class TestTheRowHeIsOn:
    """Going on from the name, or pressing one of the rows, settles which it is."""

    def test_a_whole_name_is_his_row(self, window, plan):
        """In whatever letters he typed it."""
        filed = plan("Water", "10.00").template.category.display_name

        assert _settled(window.go_on_from(" water ")) == (
            f"Water Adds to the row you have. {filed}, Checking"
        )

    def test_any_other_is_a_new_one(self, window, plan):
        """A part of a name is not that row's."""
        plan("Water", "10.00")

        assert _settled(window.go_on_from("Wat")) == "Wat A new row"

    def test_he_can_say_it_is_a_new_one(self, window, plan):
        """With a row of that whole name in the list: his is under another category."""
        plan("Water", "10.00")

        assert _settled(window.new_row("Water")) == "Water A new row"

    def test_of_several_he_is_asked_which(self, window, plan):
        """The list, with a sentence, and the keyboard on the first of them."""
        plan("Amazon", "10.00")
        plan("Amazon", "10.00", category_key="Rent")

        window.go_on_from("amazon")

        pieces = _pieces(window.html)
        assert pieces["add-rows"].text().startswith(
            "You have 2 rows with this name. Pick one, or New row."
        )
        assert pieces["add_txn_name"].attributes["value"] == "amazon"
        assert "autofocus" not in pieces["add_txn_name"].attributes
        rows = [
            line.children[0] for child in pieces["add-rows"].children if child.tag == "ul"
            for line in child.children
        ]
        assert ["autofocus" in row.attributes for row in rows] == [True, False, False]

    def test_a_blank_name_settles_nothing(self, window):
        """Nothing is drawn."""
        assert window.ask(_ROW, name="  ").status_code == 204

    def test_going_back_to_the_name_keeps_what_was_typed_after_it(self, window, plan):
        """Change puts the name back in its box, and the amount and the picks stay."""
        plan("Water", "10.00")
        window.go_on_from("Snow Tires")

        window.ask(_ROWS, name="Snow Tires")

        pieces = _pieces(window.html)
        assert pieces["add_txn_name"].attributes["value"] == "Snow Tires"
        assert pieces["add_txn_category"].tag == "select"

    def test_one_shekel_runs_is_refused(
        self, auth_client, seed_user, now, window,
    ):
        """Its own window named by hand: the reason is said where the window says refusals."""
        _job, paycheck = job_and_its_paycheck(seed_user)
        generate_row_of(paycheck, now)
        db.session.commit()

        refused = window.ask(f"{_ROW}?item_id={paycheck.id}")

        assert refused.status_code == 400
        assert "Paycheck is your paycheck" in refused.get_data(as_text=True)
        assert refused.headers["HX-Retarget"] == "#add-refusal"
        assert auth_client.get(
            f"/transactions/add?item_id={paycheck.id}",
        ).status_code == 400


class TestWhatAddingDoes:
    """Said before Add is pressed, from what stands in that paycheck."""

    def test_to_money_set_aside(self, window, groceries):
        """$264.00 of $600.00 spent leaves $336.00."""
        assert _does(window.pick(groceries.template)) == (
            "Comes out of the $600.00 set aside for it. $336.00 is left."
        )

    def test_to_money_that_is_over(self, window, groceries):
        """$356.00 more: $620.00 of $600.00 spent."""
        bought(groceries, Decimal("356.00"), display_today())
        db.session.commit()

        assert _does(window.pick(groceries.template)) == (
            "Comes out of the $600.00 set aside for it. That is $20.00 over already."
        )

    def test_to_money_already_closed(self, window, groceries):
        """Closed on its $264.00 of purchases."""
        paid(groceries)
        db.session.commit()

        assert _does(window.pick(groceries.template)) == (
            "It's closed in this paycheck, with $264.00 spent. This adds to what was spent."
        )

    def test_to_money_closed_at_a_typed_amount(self, window, plan):
        """$69.27 typed, and no purchase listed."""
        boots = plan("Snow Boots", "69.27", is_envelope=True)
        paid(boots)
        db.session.commit()

        assert _does(window.pick(boots.template)) == (
            "It's closed in this paycheck at $69.27. This sets aside another amount beside it."
        )

    def test_where_only_another_paychecks_money_is_spent(self, window, plan, now, ahead):
        """$40.00 of the next paycheck's $600.00 was bought in this one (step#6537)."""
        boots = plan("Snow Boots", "600.00", period=ahead, is_envelope=True)
        bought(boots, Decimal("40.00"), now.start_date)
        db.session.commit()

        assert _does(window.pick(boots.template)) == (
            "$40.00 is spent in this paycheck, out of another paycheck's money. "
            "This sets aside another amount beside it."
        )

    def test_to_a_bill(self, window, plan):
        """$80.00 is there."""
        assert _does(window.pick(plan("Oil change", "80.00").template)) == (
            "Goes beside the $80.00 already in this paycheck."
        )

    def test_in_another_paycheck(self, window, plan, groceries, ahead):
        """The paycheck changed once the row is settled: what adding does is asked again."""
        bill = plan("Oil change", "80.00")

        window.pick(bill.template).ask(_ROW, pay_period_id=ahead.id)
        assert _does(window) == "Nothing else of it is in this paycheck."

        window.pick(groceries.template).ask(_ROW, pay_period_id=ahead.id)
        assert _does(window) == (
            "Nothing is set aside for it in this paycheck, so this sets the amount aside."
        )


class TestWhatItAsks:
    """The boxes under the paycheck are the row's."""

    _OF_A_PURCHASE = {"add_txn_day", "add_txn_store"}
    _OF_A_NEW_ROW = {"add_txn_type", "add_txn_category", "add_txn_leftover"}

    def _asked(self, window):
        """Which of the boxes of either kind it draws."""
        return set(_pieces(window.html)) & (self._OF_A_PURCHASE | self._OF_A_NEW_ROW)

    def test_a_purchase_says_its_day_and_its_store(self, window, groceries):
        """Today's, and no later."""
        window.pick(groceries.template)

        assert self._asked(window) == self._OF_A_PURCHASE
        day = _pieces(window.html)["add_txn_day"].attributes
        assert (day["value"], day["max"]) == (display_today().isoformat(),) * 2
        assert _pieces(window.html)["add-day-help"].text() == (
            "It shows in the paycheck of this day."
        )

    def test_its_day_is_his_to_say_in_a_paycheck_that_has_ended(
        self, window, plan, before, now,
    ):
        """Blank there, since today's would show in today's paycheck, and today's again in this.

        A day he typed stays through both, being his.
        """
        plan("Groceries", "500.00", period=before, is_envelope=True)
        window.pick(plan("Groceries", "600.00", is_envelope=True).template)
        assert _day(window) == display_today().isoformat()

        window.ask(_ROW, pay_period_id=before.id)
        assert _day(window) == ""
        window.ask(_ROW, pay_period_id=now.id)
        assert _day(window) == display_today().isoformat()

        typed = (before.start_date + timedelta(days=2)).isoformat()
        for paycheck in (before, now, before):
            window.ask(_ROW, pay_period_id=paycheck.id, purchased_on=typed)
            assert _day(window) == typed

    def test_who_paid_is_asked_where_there_are_several(self, window, groceries, seed_user):
        """A to Z, the row's own account picked; an owner with one is asked nothing."""
        assert "add_txn_paid_with" not in _pieces(window.pick(groceries.template).html)

        add_savings(seed_user, "Ally savings")
        db.session.commit()

        choices = _pieces(window.pick(groceries.template).html)["add_txn_paid_with"].children
        assert [(choice.text(), "selected" in choice.attributes) for choice in choices] == [
            ("Ally savings", False), ("Checking", True),
        ]

    def test_a_bill_is_asked_nothing_its_row_says(self, window, plan):
        """Neither kind's: the amount and the paycheck are all."""
        assert not self._asked(window.pick(plan("Oil change", "80.00").template))

    def test_a_new_row_is_asked_what_it_is(self, window):
        """Its type, its category and what happens to money left over."""
        assert self._asked(window.go_on_from("Snow Tires")) == self._OF_A_NEW_ROW

    def test_what_he_picked_stays_as_the_name_is_changed(self, window, seed_user):
        """A new row called something else keeps its category and his wife's tick."""
        window.go_on_from("Snow Tires")
        rent = seed_user["categories"]["Rent"]

        window.ask(_ROW, name="Snow Boots", category_id=rent.id, companion_visible="true")

        pieces = _pieces(window.html)
        assert the_only([
            choice.text() for choice in pieces["add_txn_category"].children
            if "selected" in choice.attributes
        ]) == rent.display_name
        assert "checked" in pieces["add_companion_visible"].attributes


class TestANewOneThatNamesHis:
    """One name in one category, account and type is one row (ruling#6571)."""

    def test_the_window_turns_to_it(self, window, plan, seed_user):
        """A new "Water" filed where his Water is: the window says so, and is on it."""
        plan("Water", "60.00")
        window.new_row("Water")

        turned = window.ask(
            "/transactions/add/match", category_id=seed_user["categories"]["Groceries"].id,
        )

        assert turned.status_code == 200
        assert "You have this row already, so this adds to it." in window.html
        assert _settled(window).startswith("Water Adds to the row you have.")
        assert _does(window) == "Goes beside the $60.00 already in this paycheck."

    @pytest.mark.parametrize("other", ["category", "type"])
    def test_another_category_or_the_other_way_is_not_his(self, window, plan, seed_user, other):
        """Nothing is drawn."""
        plan("Water", "60.00")
        window.new_row("Water")
        groceries = seed_user["categories"]["Groceries"].id

        assert window.ask("/transactions/add/match", **{
            "category": {"category_id": seed_user["categories"]["Rent"].id},
            "type": {
                "category_id": groceries,
                "transaction_type_id": ref_cache.txn_type_id(TxnTypeEnum.INCOME),
            },
        }[other]).status_code == 204


@pytest.fixture(name="theirs")
def _theirs(seed_second_user, seed_second_periods):
    """Another owner's plan."""
    row = add_txn(
        db.session, seed_second_user, seed_second_periods[0], "Theirs", "9.00",
        account=seed_second_user["account"], scenario=seed_second_user["scenario"],
    )
    db.session.commit()
    return row


@pytest.mark.parametrize("says", ["item_id", "pay_period_id", "grid_account_id"])
@pytest.mark.parametrize("read", ["/transactions/add", _ROW])
def test_what_is_not_his_is_not_found(auth_client, now, theirs, read, says):
    """Another owner's row, paycheck or account answers as one that is not there."""
    asked = {"name": "Theirs", "pay_period_id": now.id}
    assert auth_client.get(read, query_string=asked).status_code == 200

    assert auth_client.get(read, query_string={**asked, says: {
        "item_id": theirs.template_id, "pay_period_id": theirs.pay_period_id,
        "grid_account_id": theirs.account_id,
    }[says]}).status_code == 404
