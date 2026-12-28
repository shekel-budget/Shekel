"""
Shekel Budget App -- "Does your bank agree?" names the money already in the opening balance

step#7251, task#7435, **ruling#7411**: "Leaves out $200.00 you said was already in the opening."

The card compares the last balance typed with "$1,000.00 opening, plus everything you have
recorded up to that day".  A transfer he said was in the $1,000.00 is recorded and not added, so
the sum he can do by hand is off by it unless the card says so.

**The example**, made up.  Savings is opened with $1,000.00 on Jan 16, and today is Jan 19.

**The failing control** is the card before the piece: $1,000.00 and $1,000.00, with a $200.00
transfer on the page and not a word about it.
"""

import re
from dataclasses import replace
from datetime import date
from decimal import Decimal
from html import unescape

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.services.cash_ledger import account_opening_fact
from app.services.transfer_service import BalanceAnswer
from tests._test_helpers import create_account_via_service, create_transfer
from tests.test_routes.test_card_row_with_no_date import _held_at

_JAN_16, _JAN_19 = date(2026, 1, 16), date(2026, 1, 19)


@pytest.fixture(name="today", autouse=True)
def _on_jan_19():
    """Today is Jan 19, from before the client signs in."""
    with _held_at(_JAN_19):
        yield


class _Card:
    """An account opened on Jan 16, and what its card says."""

    def __init__(self, client, seed_user, paychecks):
        """No account but checking."""
        self.client, self.seed_user, self.paycheck = client, seed_user, paychecks[1]
        self.checking, self.account = seed_user["account"], None

    def open(self, kind="Savings", figure="1000.00"):
        """Add the account as the app adds one."""
        self.account = create_account_via_service(
            self.seed_user, db.session, kind, kind, Decimal(figure), _JAN_16,
        )
        db.session.commit()

    def said(self, had):
        """His answer about what the account was opened with."""
        return BalanceAnswer(account_opening_fact(self.account.id).balance_id, had)

    def paid(self, amount, *, out=False, **answers):
        """Pay a transfer into it, or out of it, with what he says."""
        ends = (self.account, self.checking) if out else (self.checking, self.account)
        transfer = create_transfer(
            self.seed_user, *ends, self.paycheck, amount=Decimal(amount), due_date=_JAN_16,
        )
        db.session.commit()
        transfer_service.update_transfer(
            transfer.id, transfer.user_id,
            status_id=ref_cache.status_id(StatusEnum.DONE), **answers,
        )
        db.session.commit()

    def says(self):
        """Its words, as a browser shows them."""
        response = self.client.get(f"/accounts/{self.account.id}/outstanding-difference")
        assert response.status_code == 200
        page = response.get_data(as_text=True)
        return " ".join(unescape(re.sub(r"<[^>]+>", " ", page)).split())


@pytest.fixture(name="card")
def _card(auth_client, seed_user, seed_periods):
    """An owner whose account is about to be opened."""
    return _Card(auth_client, seed_user, seed_periods)


@pytest.fixture(name="savings")
def _savings(card):
    """Savings, opened with $1,000.00."""
    card.open()
    return card


def test_money_that_came_in(savings):
    """$200.00 and $50.00 of it: one line for both, and the two figures match."""
    savings.paid("200.00", opening_answers=(savings.said(True),))
    savings.paid("50.00", opening_answers=(savings.said(True),))

    says = savings.says()

    assert "Your records $1,000.00 opening, plus everything you have recorded" in says
    assert "Leaves out $250.00 you said was already in the opening." in says
    assert "already out of the opening" not in says
    assert "Difference $0.00 Your bank and your records match." in says


def test_money_that_left(savings):
    """$30.00 already gone from the $1,000.00."""
    savings.paid("30.00", out=True, opening_answers=(savings.said(True),))

    says = savings.says()

    assert "Leaves out $30.00 you said was already out of the opening." in says
    assert "already in the opening" not in says
    assert "Difference $0.00" in says


def test_both_and_never_one_less_the_other(savings):
    """$200.00 in and $30.00 out are two amounts, not $170.00."""
    savings.paid("200.00", opening_answers=(savings.said(True),))
    savings.paid("30.00", out=True, opening_answers=(savings.said(True),))

    says = savings.says()

    assert "Leaves out $200.00 you said was already in the opening." in says
    assert "Leaves out $30.00 you said was already out of the opening." in says


@pytest.mark.parametrize("pays", [True, False])
def test_nothing_is_said_where_nothing_is_left_out(savings, pays):
    """No transfer, or one not in it, which counts from today and the $1,000.00 is Jan 16's."""
    if pays:
        savings.paid("200.00", opening_answers=(savings.said(False),))

    says = savings.says()

    assert "the opening." not in says
    assert "Difference $0.00" in says


def test_a_credit_cards_own_card(card):
    """Opened owing $800.00, a payment of $300.00 already off it: owes $800.00, as he typed."""
    card.open("Credit Card", "-800.00")
    card.paid("300.00", balance_answer=replace(card.said(True), sent_on=_JAN_16))

    says = card.says()

    assert "$800.00 owed at opening" in says
    assert "Leaves out $300.00 you said was already in the opening." in says
    assert "Outstanding difference $0.00" in says
