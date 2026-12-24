"""
Shekel Budget App -- a day changed beside Credit is the payment's, whichever button is pressed

step#5160's two Decisions of 2026-12-24.  A bill's popup shows "Money moved on" beside
Credit, prefilled.  Every button posts it, and until then every button but Credit dropped it:
a day typed there, then Paid, recorded today with no word.

* A CHANGED day beside Paid, or beside a Save that marks the bill Paid, is the day recorded.
* Beside a Save that leaves the bill unpaid the popup holds the press, open and as typed
  (``static/js/grid_edit.js``); one sent all the same is refused and nothing is saved.
* An untouched day says nothing to either, and "Which card" is Credit's alone.

What Credit does with the two is ``test_the_credit_press_says_its_day_and_card``'s, and an
untouched day beside Paid is ``test_a_popups_buttons_save_what_it_holds``'s too.
"""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
# Pylint: ``shekel-private-module-import`` -- what each act leaves for the rest of the save
# to read has no other surface: the door answers the same either way.
# pylint: disable-next=shekel-private-module-import
from app.routes.transactions._press import CreditPress, take_credit
from app.schemas.validation import PopupAct
from app.services import status_seam
from app.services.balance_at import BalanceContext, cash_balance_at
from app.services.row_valuation import settled_figure
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._form_controls import press
from tests._test_helpers import add_anchor_history, add_txn


#: This paycheck in ``seed_periods_today``.
_NOW = 4

_REFUSED = (
    "Water is not being marked paid, so the new day under &#34;Money moved on&#34; has "
    "nothing to record. Press Paid or Credit to record the payment on that day, or put the "
    "day back as it was and press Save."
)


def _days_ago(count):
    """The owner's day *count* days before today."""
    return display_today() - timedelta(days=count)


def _popup(client, row):
    """*row*'s popup, as the page draws it."""
    drawn = client.get(f"/transactions/{row.id}/full-edit")
    assert drawn.status_code == 200
    return drawn.get_data(as_text=True)


def _recorded(row_id):
    """``(status, figure recorded, account it moved through, day it moved)`` of a bill."""
    db.session.expire_all()
    row = db.session.get(Transaction, row_id)
    movement = status_seam.covering_movement_of(row)
    if movement is None:
        return row.status_id, None, None, None
    return row.status_id, settled_figure(row), movement.account_id, movement.settled_on


def _id(member):
    """The status id of *member*."""
    return ref_cache.status_id(member)


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A second account that holds cash, so "Paid from" is drawn."""
    return add_savings(seed_user, observed_on=_days_ago(10))


@pytest.fixture(name="bill")
def _bill(seed_user, seed_periods_today, savings):  # pylint: disable=unused-argument
    """A ``$50.00`` one-time bill on checking due five days ago, with two cards to pick from.

    Pylint: ``unused-argument`` -- *savings* is there so the popup draws "Paid from".
    """
    add_card(seed_user)
    add_card(seed_user, name="Amex")
    row = add_txn(
        db.session, seed_user, seed_periods_today[_NOW], "Water", "50.00",
        due_date=_days_ago(5),
    )
    db.session.commit()
    return row


#: The two ways the popup marks a bill Paid: the button, and Save with Status set to Paid.
_MARKS_IT_PAID = pytest.mark.parametrize("says, status", [
    ("Paid", None), ("Save", StatusEnum.DONE),
])


def _with_status(status):
    """*status* picked in the Status box, or nothing typed there."""
    return {} if status is None else {"status_id": str(_id(status))}


class TestBesideAPress:
    """Paid, and Save with Status set to Paid."""

    @_MARKS_IT_PAID
    def test_a_changed_day_is_the_day_recorded(self, auth_client, seed_user, bill, says, status):
        """Drawn five days ago, changed to two: ``$50.00`` from checking two days ago."""
        html = _popup(auth_client, bill)
        assert press(html, says).posted["credit_on"] == [_days_ago(5).isoformat()]

        response = press(
            html, says, credit_on=_days_ago(2).isoformat(), **_with_status(status),
        ).send(auth_client)

        assert response.status_code == 200
        assert _recorded(bill.id) == (
            _id(StatusEnum.DONE), Decimal("50.00"), seed_user["account"].id, _days_ago(2),
        )

    def test_it_is_the_day_of_the_account_picked_in_paid_from(
        self, auth_client, bill, savings,
    ):
        """Savings picked and the day changed, then Paid: from savings on that day."""
        press(
            _popup(auth_client, bill), "Paid",
            tender_account_id=str(savings.id), credit_on=_days_ago(2).isoformat(),
        ).send(auth_client)

        assert _recorded(bill.id)[2:] == (savings.id, _days_ago(2))

    @pytest.mark.parametrize("typed, reads", [
        ({"credit_on": 4}, "1000.00"), ({}, "950.00"),
    ])
    def test_a_balance_typed_since_already_holds_the_payment(
        self, auth_client, seed_user, bill, typed, reads,
    ):
        """The Decision's example: ``$50.00`` paid four days ago, ``$1,000.00`` typed since.

        Dated four days ago the payment is inside the ``$1,000.00`` typed two days ago, which
        stays what checking holds.  Dated today, as the untouched press is, it comes out after
        it: ``$1,000.00 - $50.00 = $950.00``.
        """
        checking = seed_user["account"]
        add_anchor_history(db.session, checking, Decimal("1000.00"), days_ago=2)
        db.session.commit()

        press(
            _popup(auth_client, bill), "Paid",
            **{box: _days_ago(count).isoformat() for box, count in typed.items()},
        ).send(auth_client)

        db.session.expire_all()
        assert cash_balance_at(
            checking, BalanceContext.build(seed_user["user"].id), display_today(),
        ) == Decimal(reads)

    @_MARKS_IT_PAID
    def test_a_card_picked_is_not_read(self, auth_client, seed_user, bill, says, status):
        """The Amex picked, then Paid: from checking today, as with none picked."""
        amex = db.session.query(Account).filter_by(name="Amex").one()

        press(
            _popup(auth_client, bill), says,
            credit_card_account_id=str(amex.id), **_with_status(status),
        ).send(auth_client)

        assert _recorded(bill.id)[2:] == (seed_user["account"].id, display_today())

    @_MARKS_IT_PAID
    def test_a_box_emptied_says_nothing(self, auth_client, bill, says, status):
        """The day cleared, then Paid: today."""
        press(
            _popup(auth_client, bill), says, credit_on="", **_with_status(status),
        ).send(auth_client)

        assert _recorded(bill.id)[3] == display_today()

    def test_a_popup_open_past_midnight_is_not_a_changed_day(self, auth_client, bill):
        """Drawn yesterday showing yesterday, pressed today untouched: dated today.

        A bill not yet due is drawn showing the day it is opened on, so by morning the box
        and the day the bill would show now differ with nobody having typed.
        """
        asked = press(_popup(auth_client, bill), "Paid")
        yesterday = [_days_ago(1).isoformat()]
        asked.posted.update(credit_on=yesterday, credit_on_as_rendered=yesterday)

        assert asked.send(auth_client).status_code == 200
        assert _recorded(bill.id)[3] == display_today()


class TestWhatThePopupHoldsASaveWith:
    """What ``grid_edit.js`` reads off the page to hold a Save, by the names it reads."""

    def test_the_day_box_carries_the_doors_own_sentence(self, auth_client, bill):
        """The words the browser points at the day with are the refusal's, to the letter."""
        assert f'data-unpaid-says="{_REFUSED}"' in _popup(auth_client, bill)

    def test_paid_is_the_one_status_that_takes_a_day(self, auth_client, bill):
        """Of the lines a planned bill can pick, Paid alone lets the press through."""
        status = _popup(auth_client, bill).split('name="status_id"')[1].split("</select>")[0]
        offered = {
            word: "data-settles" in marks
            for marks, word in re.findall(r"<option([^>]*)>\s*(\w+)\s*</option>", status)
            if "disabled" not in marks
        }

        assert offered == {"Projected": False, "Paid": True, "Cancelled": False}


class TestBesideASaveThatLeavesItUnpaid:
    """Save, Enter and Save with Status set to Cancelled, sent by a page with no script."""

    @pytest.mark.parametrize("says, status", [
        ("Save", None), (None, None), ("Save", StatusEnum.CANCELLED),
    ])
    def test_a_changed_day_is_refused_and_nothing_saved(self, auth_client, bill, says, status):
        """It says what to press, and the note typed beside it is not saved either."""
        response = press(
            _popup(auth_client, bill), says,
            credit_on=_days_ago(2).isoformat(), notes="by phone", **_with_status(status),
        ).send(auth_client)

        assert response.status_code == 400
        assert _REFUSED in response.get_data(as_text=True)
        assert _recorded(bill.id) == (_id(StatusEnum.PROJECTED), None, None, None)
        assert db.session.get(Transaction, bill.id).notes is None

    @pytest.mark.parametrize("typed", [{}, {"credit_on": ""}])
    def test_a_day_nobody_typed_does_not_stop_it(self, auth_client, bill, typed):
        """Untouched, or emptied: the note is saved and the bill stays unpaid."""
        response = press(
            _popup(auth_client, bill), "Save", notes="by phone", **typed,
        ).send(auth_client)

        assert response.status_code == 200
        assert _recorded(bill.id) == (_id(StatusEnum.PROJECTED), None, None, None)
        assert db.session.get(Transaction, bill.id).notes == "by phone"

    def test_a_paid_bills_own_day_beside_a_revert_is_still_dropped(self, auth_client, bill):
        """Ruling R-EG: Status set back to Projected, its own day retyped: set back, no word."""
        press(_popup(auth_client, bill), "Paid").send(auth_client)

        response = press(
            _popup(auth_client, bill), "Save",
            settled_on=_days_ago(2).isoformat(), **_with_status(StatusEnum.PROJECTED),
        ).send(auth_client)

        assert response.status_code == 200
        assert _recorded(bill.id)[0] == _id(StatusEnum.PROJECTED)


class TestWhoReadsTheTwoBoxes:
    """Every press posts the day and the card, and what is left for the rest of the save."""

    _DRAWN = date(2026, 1, 3)
    _POSTED = {
        "notes": "by phone", "status_id": 1, "tender_account_id": 2,
        "credit_on": _DRAWN, "credit_on_as_rendered": _DRAWN, "credit_card_account_id": 3,
    }

    @pytest.mark.parametrize("act", [None, PopupAct.PAID, PopupAct.UNDO_CREDIT])
    def test_another_button_drops_an_untouched_day_and_the_card(self, act):
        """Any other: neither box is left to be read, and Status and "Paid from" are."""
        data = dict(self._POSTED)

        assert take_credit(data, act) is None
        assert data == {"notes": "by phone", "status_id": 1, "tender_account_id": 2}

    @pytest.mark.parametrize("act", [None, PopupAct.PAID])
    def test_another_button_leaves_a_changed_day_to_be_read(self, act):
        """Jan 5 over Jan 3: still there, for the gate that knows whether anything is paid."""
        data = self._POSTED | {"credit_on": date(2026, 1, 5)}

        assert take_credit(data, act) is None
        assert data == {
            "notes": "by phone", "status_id": 1, "tender_account_id": 2,
            "credit_on": date(2026, 1, 5),
        }

    def test_credit_reads_them_and_drops_status_and_paid_from(self):
        """Credit: its card and its day, and the two boxes it outranks are gone."""
        data = dict(self._POSTED)

        assert take_credit(data, PopupAct.CREDIT) == CreditPress(
            card_account_id=3, day=self._DRAWN,
        )
        assert data == {"notes": "by phone"}

    def test_a_day_that_does_not_say_what_was_drawn_is_refused(self, auth_client, bill):
        """No popup sends one: it cannot be told from a day nobody touched."""
        asked = press(_popup(auth_client, bill), "Paid")
        del asked.posted["credit_on_as_rendered"]

        response = asked.send(auth_client)

        assert response.status_code == 422
        assert "This form is out of date. Reload the page and try again." in (
            response.get_data(as_text=True)
        )
        assert _recorded(bill.id)[0] == _id(StatusEnum.PROJECTED)
