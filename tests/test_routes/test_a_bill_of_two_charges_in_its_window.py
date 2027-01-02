"""What a bill's window says where the bank took the bill in two charges (step#8039).

ruling#7985: *"I would like to be able to see that they are separate purchases if I click on the
total."*  So the window lists each charge under the total, with its day, its amount and the way to
its own Undo.  Behind Edit each has the boxes a matched payment has, turned off (ruling#7314).

**The example**: Electric is planned at $120.00.  The bank took $70.00 on Jan 17, which paid it,
and $50.00 on Jan 19, which was added to it on Reconcile.  Read on Jan 20.
"""

import pytest

from app.extensions import db
from tests._another_charge import (
    JAN_19,
    a_line,
    add_charge,
    bank_took,
    electric_and_a_statement,
    repeating_and_paid_in_full,
    taken_short,
)
from tests._cards import add_savings
from tests._electric_in_parts import FIFTY, JAN_16, JAN_17, JAN_20, SEVENTY
from tests._empty import EMPTY_LIST
from tests._events import match_on, matched, paid, payment_of, unmatched
from tests._form_controls import press
from tests._popups import bills_popup
from tests._statement_rows import an_import
from tests._test_helpers import freeze_today
from tests._the_only import the_only
from tests.figures.page import parsed
from tests.test_routes._undo_button import undo_button, why_not
from tests.test_routes.test_a_matched_items_boxes_are_locked import _locked, _ways_to_undo


@pytest.fixture(name="today", autouse=True)
def _today(monkeypatch):
    """Jan 20."""
    freeze_today(monkeypatch, JAN_20)


def _in_two_charges(seed_user, seed_periods, *, on_a_card=False):
    """Electric, which repeats, of $70.00 and $50.00; its books."""
    books = repeating_and_paid_in_full(seed_user, seed_periods[1], on_a_card=on_a_card)
    matched(books.first, payment_of(books.bill), difference=FIFTY)
    add_charge(seed_user, books.second, books.bill, books.account)
    db.session.commit()
    return books


def _said(page):
    """What the window says became of the bill, under its amount."""
    return the_only(parsed(page).inside("item-window__said")).text()


def _parts(page):
    """Each charge the window lists: its words, and where its link leads."""
    return [
        (part.text(), the_only(one for one in part.children if one.tag == "a").attributes["href"])
        for part in parsed(page).inside("item-window__part")
    ]


def _its_match(account, line):
    """Where the match of *line* is undone: the line on *account*'s Reconcile page."""
    return f"/accounts/{account.id}/statements/reconcile?all=1#line-{line.id}"


class TestTheWindowAsItOpens:
    """The total, then each charge."""

    @pytest.mark.parametrize(("on_a_card", "says"), [
        (False, "Paid in 2 parts"), (True, "On your credit card in 2 parts"),
    ], ids=["checking", "card"])
    def test_each_charge_is_listed(self, auth_client, seed_user, seed_periods, on_a_card, says):
        """$70.00 and $50.00 are the $120.00 over them, and each leads to its own match."""
        books = _in_two_charges(seed_user, seed_periods, on_a_card=on_a_card)

        page = bills_popup(auth_client, books.bill)

        assert the_only(parsed(page).inside("item-window__amount")).text() == "$120.00"
        assert _said(page) == says
        assert _parts(page) == [
            ("Jan 17 $70.00 Undo the match", _its_match(books.account, books.first)),
            ("Jan 19 $50.00 Undo the match", _its_match(books.account, books.second)),
        ]

    def test_an_account_not_its_own_is_named(self, auth_client, seed_user, seed_periods):
        """Planned on Checking and paid from Savings, which took both."""
        books = electric_and_a_statement(seed_user, seed_periods)
        savings = add_savings(seed_user, observed_on=JAN_16)
        books.statement = an_import(seed_user, account=savings)
        paid(books.bill, on=JAN_17, amount=SEVENTY, account=savings)
        matched(a_line(books, "-70.00", JAN_17), payment_of(books.bill))
        add_charge(seed_user, a_line(books), books.bill, savings)
        db.session.commit()

        assert [words for words, _ in _parts(bills_popup(auth_client, books.bill))] == [
            "Jan 17 from Savings $70.00 Undo the match",
            "Jan 19 from Savings $50.00 Undo the match",
        ]

    def test_with_the_second_undone_it_says_one_payment(
        self, auth_client, seed_user, seed_periods,
    ):
        """As it read before the charge was added, and there is one match to undo."""
        books = electric_and_a_statement(seed_user, seed_periods)
        bill = taken_short(books)
        before = bills_popup(auth_client, bill)
        line = a_line(books)
        add_charge(seed_user, line, bill)
        db.session.commit()

        unmatched(match_on(line.id))
        db.session.commit()
        page = bills_popup(auth_client, bill)

        assert _said(page) == _said(before) == "Paid Jan 17, matched to your bank"
        assert _parts(page) == EMPTY_LIST
        assert why_not(page, "Undo") == (
            "Your bank's Jan 17 line is matched to this. Undo the match first."
        )


class TestWhatCannotBeChanged:
    """Both payments are the bank's until their matches are undone (ruling#563)."""

    @pytest.mark.parametrize(("first", "second"), [(JAN_17, JAN_19), (JAN_19, JAN_17)])
    def test_undo_and_delete_name_both_and_lead_to_the_added_one_first(
        self, auth_client, seed_user, seed_periods, first, second,
    ):
        """The $70.00's match is undone only once the $50.00 is off the bill, whichever day."""
        books = electric_and_a_statement(seed_user, seed_periods)
        paid(books.bill, on=first, amount=SEVENTY)
        taken = a_line(books, "-70.00", first)
        matched(taken, payment_of(books.bill))
        added = a_line(books, "-50.00", second)
        add_charge(seed_user, added, books.bill)
        db.session.commit()

        page = bills_popup(auth_client, books.bill)

        assert undo_button(page) is None
        assert why_not(page, "Undo") == why_not(page, "Delete it") == (
            "Your bank's Jan 17 and Jan 19 lines are matched to this. Undo both matches first: "
            f"1/{second.day} $50.00, 1/{first.day} $70.00."
        )
        reasons = page[page.index("Jan 17 and Jan 19 lines are matched to this."):]
        assert _ways_to_undo(reasons) == [
            _its_match(books.account, added), _its_match(books.account, taken),
        ]

    def test_edit_has_each_ones_boxes_turned_off(self, auth_client, seed_user, seed_periods):
        """Its amount and its day, under the line that fills them."""
        add_savings(seed_user, observed_on=JAN_16)
        books = _in_two_charges(seed_user, seed_periods)

        page = bills_popup(auth_client, books.bill)

        drawn = list(_inputs(parsed(page)))
        assert [
            (box["name"], box["value"]) for box in drawn
            if box.get("name") in {"settled_amount", "settled_on"}
        ] == [
            ("settled_amount", "70.00"), ("settled_on", "2026-01-17"),
            ("settled_amount", "50.00"), ("settled_on", "2026-01-19"),
        ]
        ids = [box["id"] for box in drawn if "id" in box]
        assert len(ids) == len(set(ids))
        assert _locked(page) == {"settled_amount", "settled_on", "tender_account_id"}
        assert [note.text() for note in parsed(page).inside("item-window__matched")] == [
            f"Matched to the bank's {line} line. To change what is locked here, undo the match "
            "first." for line in ("1/17 $70.00", "1/19 $50.00")
        ]

    def test_a_note_is_saved_and_both_payments_stay(self, auth_client, seed_user, seed_periods):
        """Save posts nothing of either, so it is not asked which one it means."""
        add_savings(seed_user, observed_on=JAN_16)
        books = _in_two_charges(seed_user, seed_periods)

        sent = press(
            bills_popup(auth_client, books.bill), "Save", notes="Came in two charges",
        ).send(auth_client)

        assert sent.status_code == 200
        db.session.expire_all()
        assert books.bill.notes == "Came in two charges"
        assert bank_took(books.bill) == [(JAN_17, SEVENTY), (JAN_19, FIFTY)]


def _inputs(element):
    """The attributes of every box inside *element*, down the page."""
    for child in element.children:
        if child.tag == "input":
            yield child.attributes
        yield from _inputs(child)
