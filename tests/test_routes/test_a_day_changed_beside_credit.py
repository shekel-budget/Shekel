"""
Shekel Budget App -- a day changed in a bill's window is the payment's, whichever button pays

step#5160's two Decisions of 2026-12-24, kept by step#7758's one day box.  Behind "Another
day or account" stands the day a payment moved, drawn with today.  Every button posts it.

* A CHANGED day beside the button that pays the bill is the day recorded.
* Beside a Save or a Move, which leave the bill unpaid, the window holds the press, open and
  as typed (``static/js/popup_form.js``); one sent all the same is refused and nothing saved.
* An untouched day says nothing to either, and "Which card" is the card press's alone.

What the card press does with the two is ``test_the_credit_press_says_its_day_and_card``'s, and an
untouched day beside Paid is ``test_a_popups_buttons_save_what_it_holds``'s too.
"""

import re
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext, cash_balance_at
from app.utils.dates import display_today
from tests._cards import add_card, add_savings
from tests._form_controls import press
from tests._popups import bills_popup, recorded
from tests._test_helpers import add_anchor_history, add_txn, left_unexplained


#: This paycheck in ``seed_periods_today``.
_NOW = 4

_PAID = "Paid from Checking"

_REFUSED = (
    "Water is not being marked paid, so the new day has nothing to record. Mark it paid to "
    "record the payment on that day, or put the day back as it was."
)
_NO_ACCOUNT = (
    "Water is not being marked paid, so the new account has nothing to record. Mark it paid "
    "to record the payment there, or put the account back as it was."
)


def _days_ago(count):
    """The owner's day *count* days before today."""
    return display_today() - timedelta(days=count)


def _id(member):
    """The status id of *member*."""
    return ref_cache.status_id(member)


@pytest.fixture(name="savings")
def _savings(seed_user):
    """A second account that holds cash, so the window offers another to pay from."""
    return add_savings(seed_user, observed_on=_days_ago(10))


@pytest.fixture(name="bill")
def _bill(request, seed_user, seed_periods_today):
    """A ``$50.00`` one-time bill on checking due five days ago, with two cards to pick from.

    *savings* is there so the window offers another account.
    """
    request.getfixturevalue("savings")
    add_card(seed_user)
    add_card(seed_user, name="Amex")
    row = add_txn(
        db.session, seed_user, seed_periods_today[_NOW], "Water", "50.00",
        due_date=_days_ago(5),
    )
    db.session.commit()
    return row


class TestBesideThePressThatPaysIt:
    """"Paid from Checking"."""

    def test_a_changed_day_is_the_day_recorded(self, auth_client, seed_user, bill):
        """Two days ago typed in the empty box: ``$50.00`` from checking that day.

        It is empty because the bill is late and there is a card: the card would take its
        due day and checking today (step#7758).
        """
        html = bills_popup(auth_client, bill)
        assert press(html, _PAID).posted["moved_on"] == [""]

        response = press(html, _PAID, moved_on=_days_ago(2).isoformat()).send(auth_client)

        assert response.status_code == 200
        assert recorded(bill.id) == (
            _id(StatusEnum.DONE), Decimal("50.00"), seed_user["account"].id, _days_ago(2),
        )

    def test_it_is_the_day_of_the_other_account_picked(
        self, auth_client, bill, savings,
    ):
        """Savings picked and the day changed, then paid: from savings on that day."""
        press(
            bills_popup(auth_client, bill), _PAID,
            tender_account_id=str(savings.id), moved_on=_days_ago(2).isoformat(),
        ).send(auth_client)

        assert recorded(bill.id)[2:] == (savings.id, _days_ago(2))

    @pytest.mark.parametrize("typed, unexplained", [
        ({"moved_on": 4}, "50.00"), ({}, "0.00"),
    ])
    def test_a_balance_typed_since_already_holds_the_payment(
        self, auth_client, seed_user, bill, typed, unexplained,
    ):
        """The Decision's example: ``$50.00`` paid four days ago, ``$1,000.00`` typed since.

        Checking opened with ``$1,000.00`` and holds ``1,000 - 50 = $950.00`` whichever day
        the payment takes, a balance typed for it being a check (step#1226, ruling#5020).
        Dated four days ago the payment is inside the ``$1,000.00`` typed two days ago, which
        is then ``$50.00`` more than the records hold.  Dated today, as the untouched press
        is, it comes out after it, and nothing is unexplained.
        """
        checking = seed_user["account"]
        add_anchor_history(db.session, checking, Decimal("1000.00"), days_ago=2)
        db.session.commit()

        press(
            bills_popup(auth_client, bill), _PAID,
            **{box: _days_ago(count).isoformat() for box, count in typed.items()},
        ).send(auth_client)

        db.session.expire_all()
        assert cash_balance_at(
            checking, BalanceContext.build(seed_user["user"].id), display_today(),
        ) == Decimal("950.00")
        assert left_unexplained(checking) == Decimal(unexplained)

    def test_a_card_picked_is_not_read(self, auth_client, seed_user, bill):
        """The Amex picked, then paid: from checking today, as with none picked."""
        amex = db.session.query(Account).filter_by(name="Amex").one()

        press(
            bills_popup(auth_client, bill), _PAID, credit_card_account_id=str(amex.id),
        ).send(auth_client)

        assert recorded(bill.id)[2:] == (seed_user["account"].id, display_today())

    def test_a_box_emptied_says_nothing(self, auth_client, bill):
        """The day cleared, then paid: today."""
        press(bills_popup(auth_client, bill), _PAID, moved_on="").send(auth_client)

        assert recorded(bill.id)[3] == display_today()

    def test_a_popup_open_past_midnight_is_not_a_changed_day(self, auth_client, bill):
        """Drawn yesterday showing yesterday, pressed today untouched: dated today.

        By morning the box and the day the window would show now differ, with nobody having
        typed.  A bill not yet late is drawn so; the days are put in by hand here.
        """
        asked = press(bills_popup(auth_client, bill), _PAID)
        yesterday = [_days_ago(1).isoformat()]
        asked.posted.update(moved_on=yesterday, moved_on_as_rendered=yesterday)

        assert asked.send(auth_client).status_code == 200
        assert recorded(bill.id)[3] == display_today()


def test_each_box_carries_the_doors_own_sentence(auth_client, bill):
    """The words the browser points at the day or the account with are the refusal's."""
    html = bills_popup(auth_client, bill)

    assert [
        re.search(rf'name="{box}"[^>]*data-unpaid-says="([^"]*)"', html).group(1)
        for box in ("moved_on", "tender_account_id")
    ] == [_REFUSED, _NO_ACCOUNT]


class TestBesideAPressThatLeavesItUnpaid:
    """Save, Enter and a paycheck under Move, sent by a page with no script."""

    @pytest.mark.parametrize("which", ["Save", None, "Move"])
    def test_a_changed_day_is_refused_and_nothing_saved(self, auth_client, bill, which):
        """It says what the day is for, and the note typed beside it is not saved either."""
        html = bills_popup(auth_client, bill)
        says = which if which != "Move" else re.search(
            r'name="move_to"[^>]*>([^<]*)<', html,
        ).group(1).strip()
        paycheck = bill.pay_period_id

        response = press(
            html, says, moved_on=_days_ago(2).isoformat(), notes="by phone",
        ).send(auth_client)

        assert response.status_code == 400
        assert _REFUSED in response.get_data(as_text=True)
        assert recorded(bill.id) == (_id(StatusEnum.PROJECTED), None, None, None)
        row = db.session.get(Transaction, bill.id)
        assert (row.notes, row.pay_period_id) == (None, paycheck)

    @pytest.mark.parametrize("says", ["Save", "Only change the plan"])
    def test_another_account_is_refused_and_nothing_saved(
        self, auth_client, bill, savings, says,
    ):
        """Savings picked: it says what the account is for, and the amount typed is not saved."""
        response = press(
            bills_popup(auth_client, bill), says, tender_account_id=str(savings.id),
            estimated_amount="64.12",
        ).send(auth_client)

        assert response.status_code == 400
        assert _NO_ACCOUNT in response.get_data(as_text=True)
        assert recorded(bill.id) == (_id(StatusEnum.PROJECTED), None, None, None)
        assert press(
            bills_popup(auth_client, bill), "Save",
        ).posted["estimated_amount"] == ["50.00"]

    @pytest.mark.parametrize("typed", [{}, {"moved_on": ""}])
    def test_a_day_nobody_typed_does_not_stop_it(self, auth_client, bill, typed):
        """Untouched, or emptied: the note is saved and the bill stays unpaid."""
        response = press(
            bills_popup(auth_client, bill), "Save", notes="by phone", **typed,
        ).send(auth_client)

        assert response.status_code == 200
        assert recorded(bill.id) == (_id(StatusEnum.PROJECTED), None, None, None)
        assert db.session.get(Transaction, bill.id).notes == "by phone"


def test_it_is_refused(auth_client, bill):
    """No popup sends one: it cannot be told from a day nobody touched."""
    asked = press(
        bills_popup(auth_client, bill), _PAID, moved_on=_days_ago(2).isoformat(),
    )
    del asked.posted["moved_on_as_rendered"]

    response = asked.send(auth_client)

    assert response.status_code == 422
    assert "This form is out of date. Reload the page and try again." in (
        response.get_data(as_text=True)
    )
    assert recorded(bill.id)[0] == _id(StatusEnum.PROJECTED)
