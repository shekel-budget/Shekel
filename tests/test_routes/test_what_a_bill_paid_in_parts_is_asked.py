"""
Shekel Budget App -- what the pages ask and say before money paid toward a bill would go

step#6239.  An open bill can hold money, so a page that takes the bill away says so first: the
delete's question names each payment, as it names each purchase (comment 6987 on the card), and
the archive keeps the bill and says what it holds.  Undoing the match that finished one says what
is left of it.

**The example**: Electric, ``$120.00``, with ``$70.00`` of it paid the day after the paycheck
began and the ``$50.00`` left four days later.  Every day is in the owner's first paycheck, which
is past.
"""

import html as html_lib
import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transaction import Transaction
from tests._cards import add_savings
from tests._events import bought, matched, paid, paid_in_part, payments_of
from tests._form_controls import press
from tests._plans import a_plan, day_of
from tests._popup_presses import delete_values, refused
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import generate_row_of, make_expense_template
from tests._the_only import the_only
from tests.figures.page import parsed
from tests.test_routes._undo_a_match import UNPAID, ask_to_undo
from tests.test_routes._undo_button import undo_button, why_not
from tests.test_routes.test_cc5_4a3_captions import _popover

_FIFTY = Decimal("50.00")
_SEVENTY = Decimal("70.00")


@pytest.fixture(name="electric")
def _electric(seed_user):
    """$70.00 of the $120.00 bill paid, and $50.00 to come."""
    bill = a_plan(seed_user, "Electric", "120.00", due_date=day_of(seed_user))
    paid_in_part(bill, _SEVENTY, on=day_of(seed_user, 1))
    db.session.commit()
    return bill


def _question(page, row_id):
    """What the Delete button of *row_id*'s popup asks, its lines apart."""
    asked = re.search(
        rf'hx-delete="/transactions/{row_id}"[^>]*?hx-confirm="([^"]*)"', page, re.S,
    )
    assert asked is not None, "the popup draws no Delete"
    return html_lib.unescape(asked[1]).splitlines()


def _day(day):
    """*day* as the question says it: "Jan 6"."""
    return f"{day:%b} {day.day}"


def test_a_note_is_saved_beside_its_payment(auth_client, seed_user, electric):
    """The owner could pay it from Savings too, so its window posts a "From" box with the note.

    The box is where the $50.00 left will come from, and says nothing of the $70.00.
    """
    add_savings(seed_user)
    db.session.commit()
    [(ref, account)] = [(one.ref, one.side.account_id) for one in payments_of(electric)]

    answer = press(_popover(auth_client, electric.id), None, notes="Called them").send(auth_client)

    assert answer.status_code == 200, answer.get_data(as_text=True)[:300]
    db.session.expire_all()
    assert electric.notes == "Called them"
    assert [
        (one.ref, one.amount, one.side.account_id) for one in payments_of(electric)
    ] == [(ref, _SEVENTY, account)]


class TestTheDeletesQuestion:
    """Each payment is named where nothing else on the question says it."""

    def test_an_open_bills_payment_is_named_and_goes_with_it(
        self, auth_client, seed_user, electric,
    ):
        """$70.00 paid, and the $50.00 left is what the balance still expects."""
        row_id = electric.id
        page = _popover(auth_client, row_id)

        assert _question(page, row_id)[:3] == [
            'Delete "Electric"?',
            f"The $70.00 paid on {_day(day_of(seed_user, 1))} goes with it.",
            "Your balance still expects $50.00 to leave for it.",
        ]
        sent = delete_values(page, row_id)
        assert sent == {"shown_money": str(payments_of(electric)[0].ref)}

        assert auth_client.delete(
            f"/transactions/{row_id}", query_string=sent,
        ).status_code == 200
        db.session.expire_all()
        assert db.session.get(Transaction, row_id) is None

    def test_two_payments_of_a_paid_bill_are_each_named(self, auth_client, seed_user, electric):
        """The books' $120.00 left on two days, which one sum does not say."""
        paid(electric, on=day_of(seed_user, 5))
        db.session.commit()

        assert _question(_popover(auth_client, electric.id), electric.id)[:3] == [
            'Delete "Electric"?',
            f"The $70.00 paid on {_day(day_of(seed_user, 1))} and the $50.00 paid on "
            f"{_day(day_of(seed_user, 5))} go with it.",
            "Your books record $120.00 as having left your account for it.",
        ]

    def test_one_paid_since_the_page_was_drawn_is_refused(
        self, auth_client, seed_user, electric,
    ):
        """The page named the $70.00; another tab has since paid the $50.00."""
        stale = delete_values(_popover(auth_client, electric.id), electric.id)
        day = day_of(seed_user, 5)
        paid(electric, on=day)
        db.session.commit()

        refused(
            auth_client.delete(f"/transactions/{electric.id}", query_string=stale),
            "Nothing was saved: this page was out of date. Electric now holds 1 payment the "
            f"page did not name ({day.month}/{day.day}).",
        )
        assert [abs(one.amount) for one in payments_of(electric)] == [_SEVENTY, _FIFTY]

    def test_an_open_envelope_expects_what_is_left_of_it(self, auth_client, seed_user):
        """$100.00 with $40.00 bought: $60.00 is to come, and the question said $100.00."""
        food = a_plan(seed_user, "Groceries", "100.00", is_envelope=True)
        bought(food, Decimal("40.00"), day_of(seed_user, 1))
        db.session.commit()

        assert _question(_popover(auth_client, food.id), food.id)[:2] == [
            'Delete "Groceries" and the 1 purchase under it?',
            "Your balance still expects $60.00 to leave for it.",
        ]


class TestItsWindow:
    """Whose words are the window's own: Skip, and Undo or Reopen (step#7758)."""

    def test_it_is_not_skipped_and_says_what_to_do(self, auth_client, electric):
        """$70.00 of it left the bank, so the press that would skip it opens why it may not."""
        assert why_not(_popover(auth_client, electric.id), "Skip it this time") == (
            "Electric has $70.00 paid toward it, so it cannot be skipped. If that did not "
            "happen, take it back, then skip it. If it did and nothing more is to come, change "
            "its amount to $70.00 and mark it paid."
        )

    def test_closed_with_nothing_left_it_is_reopened_and_keeps_its_payments(
        self, auth_client, seed_user, electric,
    ):
        """$70.00 and $50.00 paid, then marked Paid, which records nothing and says the day."""
        paid_in_part(electric, _FIFTY, on=day_of(seed_user, 5))
        assert paid(electric, on=day_of(seed_user, 6)) is None
        db.session.commit()

        page = _popover(auth_client, electric.id)
        state = the_only(list(parsed(page).inside("item-window__said")))
        assert state.text() == f"Closed {_day(day_of(seed_user, 6))}"
        button = undo_button(page)
        assert button.words == "Reopen"

        assert button.press(auth_client).status_code == 200
        db.session.expire_all()
        assert electric.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert [abs(one.amount) for one in payments_of(electric)] == [_SEVENTY, _FIFTY]


class TestTheItemsPage:
    """Archive and permanent delete keep a bill that money was paid toward, and say so."""

    @pytest.fixture(name="internet")
    def _internet(self, seed_user, seed_periods_today):
        """A bill of $120.00 every paycheck, with $70.00 of a coming one paid already."""
        row = generate_row_of(
            make_expense_template(db.session, seed_user, amount="120.00", name="Internet"),
            seed_periods_today[5],
        )
        paid_in_part(row, _SEVENTY, on=seed_periods_today[3].start_date)
        db.session.commit()
        return row

    @staticmethod
    def _said(client):
        """What the last press left to be said."""
        with client.session_transaction() as kept:
            return [words for _category, words in kept.get("_flashes", [])]

    def test_archived_it_stays_on_the_budget(self, auth_client, internet):
        """The $70.00 left the bank, so its bill is not hidden with the rest."""
        auth_client.post(f"/templates/{internet.template_id}/archive")

        [said] = self._said(auth_client)
        assert "the row holding a recorded payment stays on your budget" in said
        db.session.expire_all()
        assert not internet.is_deleted

    def test_deleted_for_good_it_is_archived_instead(self, auth_client, internet):
        """The permanent delete would take the $70.00 with it."""
        auth_client.post(f"/templates/{internet.template_id}/hard-delete")

        assert self._said(auth_client) == [
            "'Internet' holds a recorded payment and cannot be permanently deleted. It has "
            "been archived instead; the row holding it stays on your budget.",
        ]


def test_undoing_the_match_that_finished_it_says_what_is_left(auth_client, seed_user, electric):
    """The bank's $50.00 finished it: without that line, $50.00 of $120.00 waits again."""
    line = a_bank_line(
        seed_user, an_import(seed_user), amount="-50.00", posted_on=day_of(seed_user, 5),
        description="CITY ELECTRIC",
    )
    asked = ask_to_undo(auth_client, matched(line, electric))

    assert asked.groups[UNPAID] == [
        ("Electric", "$50.00 left of $120.00", "Only this match said it was paid."),
    ]
