"""
Shekel Budget App -- a card's payment switched to due dates leaves no old one, and back again

Step#4601, its task#7093: three findings of the card's adversarial review, and the two
Decisions of 2026-12-25 on them.  ``test_card_switched_to_paydays.py`` pins a switch to
paydays, which removes each old payment with no amount typed on it, or cancels one to keep
its note.  This is the other way, and there and back:

* a payment an earlier switch left cancelled is planned again where the schedule now has its
  date, and the page names it.  It stayed cancelled, so nothing was planned for that due date
  and the page showed the $800.00 still in checking after it;
* a payday's payment a switch to due dates leaves behind goes as a due date's does.  Left
  unpaid, it asked for what the card owed ahead of the due date;
* one paid and then undone is left cancelled, and one cancelled is not set back to unpaid,
  whichever schedule wrote it.

**The money.**  The card closes on the 5th and falls due on the 27th.  Paydays are Jan 2,
Jan 16, Jan 30, Feb 13 and Feb 27.  Checking opens at $1,000.00 and $800.00 goes on the card
Jan 3.  **Today is Jan 22**, inside Jan 16's paycheck, unless a case says otherwise.
"""

from datetime import date
from decimal import Decimal
from html import unescape

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services.old_card_payment import is_an_old_payment
from tests._card_charges import plan_charge
from tests._card_payments import checking_and_card, due_date_payment, payday_payoff
from tests._card_terms import a_visa
from tests._empty import EMPTY_TUPLE
from tests._events import events_of
from tests._held_clock import held_at
from tests._test_helpers import restate_account_opening
from tests.test_routes._undo_button import undo_button, why_not
from tests.test_routes.test_a_line_re_dated import _pay
from tests.test_routes.test_a_terms_change_moves_the_payments import (
    _figure,
    _row_on,
    _typed_over,
)
from tests.test_routes.test_card_payment_doors import _flashes
from tests.test_routes.test_card_repeating_row_moved import _save
from tests.test_routes.test_card_switched_to_paydays import (
    _is_there,
    _live,
    _moved_to_feb_20,
    _status,
)
from tests.test_routes.test_the_card_payment_door import (
    _apply,
    _read_chooser,
    _switch,
)

_ZERO = Decimal("0.00")
_EIGHT_HUNDRED = Decimal("800.00")
_JAN_2 = date(2026, 1, 2)
_JAN_16 = date(2026, 1, 16)
_JAN_22 = date(2026, 1, 22)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_FEB_26 = date(2026, 2, 26)
_FEB_27 = date(2026, 2, 27)

_SAVED = "Visa's payment is saved."
_ON_DUE_DATES = "The card is now paid on each statement's due date."
_ASKS_NOW = "Each payday's payment asks for what the card owes now."
_FROM_EARLIER = "This payment is from an earlier payment schedule"
#: Jan 16's payday has gone by with its payment unpaid, so a switch away from it names it.
_JAN_16_GONE = "The unpaid Jan 16 payment was removed."


@pytest.fixture(name="today")
def _today():
    """The day a case is read on; a case may name another."""
    return _JAN_22


@pytest.fixture(name="clock", autouse=True)
def _clock(today):
    """Hold both clocks on *today*, ahead of the login."""
    with held_at(today):
        yield


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card, holding the $800.00."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "800.00", date(2026, 1, 3))
    return card


@pytest.fixture(name="due")
def _on_due_dates(card, seed_user):
    """The card and its payment, the statement balance on each due date."""
    return card, due_date_payment(seed_user, card)


@pytest.fixture(name="paydays")
def _on_paydays(card, seed_user):
    """The card and its payment, everything on the card each payday."""
    return card, payday_payoff(seed_user, card)


def _switched(client, card, choice):
    """Switch *card*'s payment to *choice*, nothing to ask; what this switch then says."""
    said_before = len(_flashes(client))
    response = _switch(client, card, choice)
    assert response.status_code == 302, response.data[:400]
    return _flashes(client)[said_before:]


def _noted(client, row):
    """Write a note on *row*, as its page saves it; its id."""
    assert _save(client, row, notes="call them").status_code == 200
    return row.id


def _cancel(client, row):
    """Cancel *row*, as its page's button does."""
    assert client.post(f"/transfers/instance/{row.id}/cancel").status_code == 200


class TestOneTheFirstSwitchLeftCancelled:
    """Back on due dates, it is planned on its date as it was before."""

    @pytest.mark.parametrize("moved, named", [(False, "Jan 27"), (True, "Feb 20")])
    def test_a_noted_one_is_planned_again_with_its_note(
        self, due, auth_client, seed_user, seed_periods, moved, named,
    ):
        """There and back: Jan 27's asks the $800.00 again, on the day it was moved to too.

        Paid, checking holds 1,000 - 800 = $200.00 and the card nothing.  Left cancelled,
        they read $1,000.00 and $800.00 owed past the due date.
        """
        card, payment = due
        row = (
            _moved_to_feb_20(auth_client, payment, seed_periods) if moved
            else _row_on(payment, _JAN_27)
        )
        kept = _noted(auth_client, row)
        _switched(auth_client, card, "payoff")
        assert _status(row) is StatusEnum.CANCELLED

        assert _switched(auth_client, card, "statement") == [
            f"{_JAN_16_GONE} The {named} payment was cancelled, and is planned again. "
            f"{_ON_DUE_DATES}",
            _SAVED,
        ]

        row = _row_on(payment, _JAN_27)
        assert (row.id, _status(row), row.notes) == (
            kept, StatusEnum.PROJECTED, "call them",
        )
        assert _figure(kept, seed_user) == _EIGHT_HUNDRED
        paid_by = _FEB_26 if moved else _JAN_29
        assert checking_and_card(seed_user, card, _JAN_22, paid_by) == (Decimal("200.00"), _ZERO)

    def test_one_paid_and_undone_in_between_is_planned_again(
        self, due, auth_client, seed_user,
    ):
        """Paid, switched, undone and switched back: Jan 27's asks the $800.00 it did."""
        card, payment = due
        row = _row_on(payment, _JAN_27)
        _pay(auth_client, row)
        _switched(auth_client, card, "payoff")
        button = undo_button(
            auth_client.get(f"/transfers/{row.id}/full-edit").get_data(as_text=True),
        )
        assert button.press(auth_client).status_code == 200
        assert _status(row) is StatusEnum.CANCELLED

        assert _switched(auth_client, card, "statement") == [
            f"{_JAN_16_GONE} The Jan 27 payment was cancelled, and is planned again. "
            f"{_ON_DUE_DATES}",
            _SAVED,
        ]

        assert _status(row) is StatusEnum.PROJECTED
        assert _figure(row.id, seed_user) == _EIGHT_HUNDRED
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_29) == (Decimal("200.00"), _ZERO)

    def test_a_paydays_own_comes_back_the_same_way(self, paydays, auth_client, seed_user):
        """Jan 30's noted, to due dates and back: one payment that payday, its note on it."""
        card, payment = paydays
        kept = _noted(auth_client, _row_on(payment, _JAN_30))
        _switched(auth_client, card, "statement")

        assert _switched(auth_client, card, "payoff") == [
            f"The Jan 30 payment was cancelled, and is planned again. {_ASKS_NOW}",
            _SAVED,
        ]

        row = _row_on(payment, _JAN_30)
        assert (row.id, _status(row), row.notes) == (
            kept, StatusEnum.PROJECTED, "call them",
        )
        assert _figure(_row_on(payment, _JAN_16).id, seed_user) == _EIGHT_HUNDRED

    def test_one_cancelled_under_the_schedule_just_left_stays_cancelled(
        self, due, auth_client,
    ):
        """Feb 27 is a due date and a payday: cancelled on the one, it is not on the other."""
        card, payment = due
        row = _row_on(payment, _FEB_27)
        _cancel(auth_client, row)

        assert _switched(auth_client, card, "payoff") == [_SAVED]

        assert _row_on(payment, _FEB_27).id == row.id
        assert _status(row) is StatusEnum.CANCELLED

    def test_one_with_an_amount_typed_on_it_stays_cancelled(
        self, due, auth_client, seed_user,
    ):
        """The app cancels none its owner typed on, so $300.00 cancelled is their word."""
        card, payment = due
        row = db.session.get(Transfer, _typed_over(seed_user, payment, _JAN_27))
        _cancel(auth_client, row)
        _switched(auth_client, card, "payoff")

        assert _switched(auth_client, card, "statement") == [
            f"{_JAN_16_GONE} {_ON_DUE_DATES}", _SAVED,
        ]

        assert _row_on(payment, _JAN_27).id == row.id
        assert _status(row) is StatusEnum.CANCELLED

    @pytest.mark.parametrize("today", [_JAN_28])
    def test_one_the_paying_accounts_opening_holds_stays_cancelled(
        self, due, auth_client, seed_user, today,
    ):
        """Checking opened again on Jan 28 already left Jan 27's out: none is planned then."""
        card, payment = due
        row = _row_on(payment, _JAN_27)
        _noted(auth_client, row)
        _switched(auth_client, card, "payoff")
        restate_account_opening(db.session, seed_user["account"], today)
        db.session.commit()

        assert _switched(auth_client, card, "statement") == [
            f"{_JAN_16_GONE} {_ON_DUE_DATES}", _SAVED,
        ]

        assert _status(row) is StatusEnum.CANCELLED


class TestAPaydaysPaymentLeftBehind:
    """An unpaid one with no amount typed goes, as a due date's does the other way."""

    def test_one_with_a_note_does_not_pay_ahead_of_the_due_date(
        self, paydays, auth_client, seed_user, seed_periods,
    ):
        """$50.00 bought Jan 28 waits for Feb 27, the first due date after it.

        Jan 27's pays the $800.00, so checking holds 1,000 - 800 = $200.00 until Feb 27
        takes the $50.00.  Jan 30's, left unpaid beside them, paid it four weeks early.
        """
        card, payment = paydays
        plan_charge(seed_user, card, seed_periods[1], "50.00", _JAN_28)
        row = _row_on(payment, _JAN_30)
        _noted(auth_client, row)

        assert _switched(auth_client, card, "everything") == [
            "The unpaid Jan 2 and Jan 16 payments were removed. The unpaid Jan 30 "
            f"payment was cancelled, to keep its note. {_ON_DUE_DATES}",
            _SAVED,
        ]

        assert (_status(row), row.notes) == (StatusEnum.CANCELLED, "call them")
        assert events_of(row) == EMPTY_TUPLE
        assert _figure(_row_on(payment, _FEB_27).id, seed_user) == Decimal("50.00")
        assert checking_and_card(seed_user, card, _JAN_22, _FEB_26) == (
            Decimal("200.00"), Decimal("-50.00"),
        )
        assert checking_and_card(seed_user, card, _JAN_22, _FEB_27) == (Decimal("150.00"), _ZERO)

    def test_one_from_an_ended_paycheck_goes_too(self, paydays, auth_client):
        """Jan 2's and Jan 16's, never marked Paid, are removed, and both are named."""
        card, payment = paydays

        assert _switched(auth_client, card, "statement") == [
            f"The unpaid Jan 2 and Jan 16 payments were removed. {_ON_DUE_DATES}", _SAVED,
        ]

        assert {row.due_date.day for row in _live(payment)} == {27}

    def test_one_typed_over_is_still_asked_about(self, paydays, auth_client, seed_user):
        """$300.00 typed on Jan 30's is money of its own, and kept it stays unpaid."""
        card, payment = paydays
        typed = _typed_over(seed_user, payment, _JAN_30)

        page = _read_chooser(_switch(auth_client, card, "statement"))
        _apply(auth_client, page, {f"conflict_decision_{typed}": "keep"})

        assert page.radio_names == {f"conflict_decision_{typed}"}
        assert _is_there(typed)
        assert _status(db.session.get(Transfer, typed)) is StatusEnum.PROJECTED
        assert _figure(typed, seed_user) == Decimal("300.00")

    def test_a_paid_one_undone_is_left_cancelled(self, paydays, auth_client, seed_user):
        """Jan 16's $800.00 goes back to both accounts, and Jan 27's asks for it.

        Undone to unpaid it asked for the $800.00 itself, and Jan 27's for nothing.
        """
        card, payment = paydays
        row = _row_on(payment, _JAN_16)
        _pay(auth_client, row)
        _switched(auth_client, card, "statement")
        assert is_an_old_payment(row)

        button = undo_button(
            auth_client.get(f"/transfers/{row.id}/full-edit").get_data(as_text=True),
        )
        assert button.question.endswith(
            f"is removed from both accounts. {_FROM_EARLIER}, so it will be cancelled. "
            "The Jan 27 payment takes its place."
        )
        assert button.press(auth_client).status_code == 200

        assert _status(row) is StatusEnum.CANCELLED
        assert events_of(row) == EMPTY_TUPLE
        assert _figure(_row_on(payment, _JAN_27).id, seed_user) == _EIGHT_HUNDRED
        assert checking_and_card(seed_user, card, _JAN_22, _JAN_29) == (Decimal("200.00"), _ZERO)

    def test_a_cancelled_one_is_refused_when_set_back(self, paydays, auth_client):
        """Its page says why and offers no way back; a save made by hand meets the same."""
        card, payment = paydays
        row = _row_on(payment, _JAN_30)
        _cancel(auth_client, row)
        _switched(auth_client, card, "statement")
        reason = (
            f"{_FROM_EARLIER}, so it can't be set back to unpaid. "
            "The Jan 27 payment takes its place."
        )

        page = auth_client.get(f"/transfers/{row.id}/full-edit").get_data(as_text=True)
        db.session.refresh(row)
        refused = _save(
            auth_client, row, status_id=str(ref_cache.status_id(StatusEnum.PROJECTED)),
        )

        assert why_not(page, "Put it back") == reason
        assert 'name="status_id"' not in page
        assert refused.status_code == 400
        assert reason in unescape(refused.get_data(as_text=True))
        assert _status(row) is StatusEnum.CANCELLED
