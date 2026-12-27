"""
Shekel Budget App -- Paid beside a changed date records the payment by the new one

step#6885, its task#7007.  A transfer's save wrote its dates after it had asked about the
card's typed balance and recorded the payment, so both read the date being replaced.  One
save now does what the same change saved first, and Paid pressed after it, does.

**What the balance could hold** is a payment planned by the end of the paycheck after its own,
Feb 12 (step#6682), so the changes here take one across that day.

**The example.**  Checking opens at $1,000.00, $800.00 is bought on the card Jan 3, and
$200.00 is sent once from checking.  Today is Jan 17 and $800.00 is typed for the card for
that day.  By hand, on Jan 30: in that balance, the card owes $800.00; not in it, it owes
800 - 200 = $600.00.  Checking holds 1,000 - 200 = $800.00 either way.

Every save posts what the page rendered, with what a person typed over it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import template_amount_service
from app.services.row_valuation import settled_figure
from app.utils.balance_predicates import is_projected
from tests._test_helpers import create_transfer
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _answer,
    _said,
    _typed,
    _words,
)
from tests.test_routes.test_card_repeating_row_moved import _save
from tests.test_routes.test_card_row_with_no_date import _add_extra_payment, _held_at
from tests.test_services.test_card_payment_follows_what_is_owed import _balances
from tests.test_services.test_card_payment_price import _card, _spend

_JAN_3 = date(2026, 1, 3)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_20 = date(2026, 1, 20)
_JAN_25 = date(2026, 1, 25)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)
_FEB_16 = date(2026, 2, 16)
_FEB_20 = date(2026, 2, 20)

#: ``(checking, what the card owes)`` on Jan 30, by hand above.
_IN_IT = (Decimal("800.00"), Decimal("800.00"))
_NOT_IN_IT = (Decimal("800.00"), Decimal("600.00"))

_SAVE_IT_FIRST = (
    "Nothing was saved. Dated as you changed it, this payment may already be in the "
    "balance you typed for this card for Jan 17. Save the change by itself, then press "
    "Paid."
)
_ASKS = "Is this payment already in the $800.00 you typed for Jan 17?"


@pytest.fixture(name="on_jan_17", autouse=True)
def _on_jan_17():
    """Today is Jan 17, the day the balance is typed, from before the client signs in."""
    with _held_at(_JAN_17):
        yield


@pytest.fixture(name="client")
def _client(on_jan_17, request):  # pylint: disable=unused-argument
    """The signed-in client.

    Pylint: ``unused-argument`` -- *on_jan_17* orders the clock before the sign-in.
    """
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card: $800.00 bought on it Jan 3."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


def _sent(client, seed_user, card, period, due=None):
    """The module's $200.00, sent once in *period* and given *due*; then the balance typed.

    Returns:
        ``(the transfer, the balance's id)``.
    """
    row = _add_extra_payment(client, seed_user, card, period)
    if due is not None:
        assert _save(client, row, due_date=due.isoformat()).status_code == 200
    balance = _typed(card, "800.00")
    db.session.refresh(row)
    return row, balance


def _paid():
    """Paid, as the Status menu posts it."""
    return {"status_id": str(ref_cache.status_id(StatusEnum.DONE))}


def _ends_at(seed_user, card, on=_JAN_30):
    """``(checking, what the card owes)`` on *on*, read on Jan 17."""
    db.session.expire_all()
    checking, held = _balances(seed_user, card, _JAN_17, on)
    return checking, -held


class TestAChangeTheBalanceCouldHold:
    """Only the new date asks, so the open popup has nowhere to answer."""

    @pytest.mark.parametrize("filed, due, change", [
        (3, _FEB_20, {"due_date": _JAN_16.isoformat()}),
        (3, None, {"pay_period_id": 1}),
        (2, _FEB_20, {"due_date": ""}),
    ], ids=["a new date", "another paycheck", "its date taken back"])
    def test_it_is_saved_first(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, client, seed_user, seed_periods, card, filed, due, change,
    ):
        """Refused whole beside Paid; saved alone the question stands, and No is $600.00.

        With no date, the payment filed in Feb 13's paycheck is due Jan 17 in Jan 16's:
        the day it came onto the card.  One filed in Jan 30's whose Feb 20 is taken back is
        due Jan 30 (step#6885).

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (7/5) -- the
        scenario's fixtures, and the change with what it is made to.
        """
        row, balance = _sent(client, seed_user, card, seed_periods[filed], due)
        if "pay_period_id" in change:
            change = {"pay_period_id": str(seed_periods[change["pay_period_id"]].id)}
        before = (row.stated_due_date, row.pay_period_id)

        response = _save(client, row, **change, **_paid())

        assert response.status_code == 400
        assert _SAVE_IT_FIRST in _words(response)
        assert _ASKS not in _words(response)
        db.session.expire_all()
        assert is_projected(row)
        assert (row.stated_due_date, row.pay_period_id) == before

        response = _save(client, row, **change)
        assert response.status_code == 200, response.data[:400]
        page = client.get(f"/transfers/{row.id}/full-edit")
        assert _ASKS in _words(page)

        response = _save(client, row, **_answer(balance, False), **_paid())
        assert response.status_code == 200, response.data[:400]
        assert _ends_at(seed_user, card) == _NOT_IN_IT


class TestAChangeTheBalanceCannotHold:
    """The new date is past the paycheck after the balance's, whatever the old one was."""

    def test_nobody_is_asked(self, client, seed_user, seed_periods, card):
        """THE CONTROL: Feb 20 made Feb 16 and Paid comes off the $800.00."""
        row, _balance = _sent(client, seed_user, card, seed_periods[3], _FEB_20)

        response = _save(client, row, due_date=_FEB_16.isoformat(), **_paid())

        assert response.status_code == 200, response.data[:400]
        db.session.expire_all()
        assert not is_projected(row)
        assert (row.due_date, row.occurs_on) == (_FEB_16, _FEB_16)
        assert _ends_at(seed_user, card) == _NOT_IN_IT

    def test_a_transfer_with_no_definition_is_judged_by_its_new_paycheck(
        self, client, seed_user, seed_periods, card,
    ):
        """No day of its own, so Feb 13's paycheck dates it: moved there and Paid.

        No page adds one and production holds none (2026-12-25).
        """
        row = create_transfer(
            seed_user, seed_user["account"], card, seed_periods[1], Decimal("200.00"),
        )
        _typed(card, "800.00")
        assert row.due_date is None

        response = _save(client, row, pay_period_id=str(seed_periods[3].id), **_paid())

        assert response.status_code == 200, response.data[:400]
        assert _ends_at(seed_user, card) == _NOT_IN_IT

    @pytest.mark.parametrize("amount, reads", [
        (None, _NOT_IN_IT), ("250.00", (Decimal("750.00"), Decimal("550.00"))),
    ], ids=["its own amount", "$250.00 typed"])
    def test_the_popups_question_needs_no_answer(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, client, seed_user, seed_periods, card, amount, reads,
    ):
        """Due Jan 16, so the popup asks; made Feb 16 and Paid with nothing chosen.

        Past what Jan 17's balance could hold, so there is nothing to ask, as when the date
        is saved first.  At $250.00, 1,000 - 250 = $750.00 and 800 - 250 = $550.00.

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (6/5) -- the
        scenario's fixtures, and the amount with what it leaves.
        """
        row, _balance = _sent(client, seed_user, card, seed_periods[1], _JAN_16)
        typed = {} if amount is None else {"amount": amount}

        response = _save(client, row, due_date=_FEB_16.isoformat(), **typed, **_paid())

        assert response.status_code == 200, response.data[:400]
        assert _ends_at(seed_user, card) == reads

    @pytest.mark.parametrize("already_in, reads", [(True, _IN_IT), (False, _NOT_IN_IT)])
    def test_an_answer_the_page_asked_for_is_heard(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, client, seed_user, seed_periods, card, already_in, reads,
    ):
        """Due Jan 16, so the popup asks: answered, made Jan 20 and Paid in one save.

        He was asked about the $800.00 and said, so the new date takes nothing back.

        Pylint: ``too-many-arguments``, ``too-many-positional-arguments`` (6/5) -- the
        scenario's fixtures, and the answer with what it leaves.
        """
        row, balance = _sent(client, seed_user, card, seed_periods[1], _JAN_16)
        said = {"balance_answer": _said(balance, already_in)}
        if already_in:
            said["balance_sent_on"] = _JAN_15.isoformat()

        response = _save(client, row, due_date=_JAN_20.isoformat(), **said, **_paid())

        assert response.status_code == 200, response.data[:400]
        db.session.expire_all()
        assert not is_projected(row)
        assert row.due_date == _JAN_20
        assert _ends_at(seed_user, card) == reads


class TestACancelledPayment:
    """Paid on one is refused for being cancelled, and never for a date nobody changed."""

    def test_it_is_told_it_is_cancelled(self, client, seed_user, seed_periods, card):
        """Cancelled in another tab, then Paid from a page drawn before that."""
        row, _balance = _sent(client, seed_user, card, seed_periods[1], _JAN_16)
        cancelled = str(ref_cache.status_id(StatusEnum.CANCELLED))
        assert _save(client, row, status_id=cancelled).status_code == 200

        response = client.post(f"/transfers/instance/{row.id}/mark-done")

        assert response.status_code == 400
        assert "Invalid transfer status transition from Cancelled" in _words(response)
        assert "Dated as you changed it" not in _words(response)


class TestThePriceOnTheNewDate:
    """An item whose price changed: what is recorded is the price on the date saved."""

    def test_paid_at_the_new_dates_price(self, client, seed_user, seed_periods, card):
        """$200.00, and $250.00 from Jan 25: made Jan 27 and Paid, $250.00 was sent.

        On Jan 30 checking holds 1,000 - 250 = $750.00 and the card owes 800 - 250 =
        $550.00.  By the old date it recorded $200.00 under a transfer due Jan 27.
        """
        row, balance = _sent(client, seed_user, card, seed_periods[1], _JAN_20)
        template_amount_service.set_amount(
            row.template, Decimal("250.00"), effective_on=_JAN_25,
        )
        db.session.commit()

        response = _save(
            client, row, due_date=_JAN_27.isoformat(), **_answer(balance, False), **_paid(),
        )

        assert response.status_code == 200, response.data[:400]
        db.session.expire_all()
        assert settled_figure(row) == Decimal("250.00")
        assert _ends_at(seed_user, card) == (Decimal("750.00"), Decimal("550.00"))
