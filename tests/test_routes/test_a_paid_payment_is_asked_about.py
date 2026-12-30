"""
Shekel Budget App -- a balance typed for a day before he pressed Paid asks about the payment

**ruling#7331** ("Ask me"), step#7250, finding#6793.  A payment he said was not in the card's last
balance is marked Paid, and then a balance is typed for a day before he pressed it.  No day says
whether that figure had the payment, so the save asks, and stores nothing until he says.

**The one example.**  Checking opens at $1,000.00.  $800.00 is bought on the card on Jan 3 and its
payoff repeats each payday, $300.00 typed over Jan 16's.  $800.00 is typed for Jan 17, that payment
not in it.  Paid is pressed on Jan 20, and then a balance is typed for Jan 19:

* **$500.00**, the website having dropped: Yes.  800 - 300 = $500.00 owed.
* **$800.00**, the website not having dropped: No.  It comes off after, 800 - 300 = $500.00.

Either way Jan 30's payoff asks $500.00 and checking ends at 1,000 - 300 - 500 = $200.00.

**The failing control** is dev at e70e9226c, which asked nothing: the $500.00 read $200.00 owed.
"""

import re
from datetime import date
from decimal import Decimal
from typing import NamedTuple

import pytest

from app.extensions import db
from app.models.account import Account
from app.services import cash_ledger, transfer_service
from app.services.transfer_service import PaymentAnswer, SideDay
from tests._card_charges import plan_charge
from tests._card_payments import checking_and_card, payday_payoff
from tests._card_terms import a_visa
from tests._events import BankDay, HowKnown, event_of, shown, side_on
from tests._held_clock import held_at
from tests._recurring_items import price_read_at, row_answering
from tests._test_helpers import an_entered_day
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import (
    _answered,
    _enter,
    _question,
    _refused,
    _says,
    _stored,
    _window,
)
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import _said
from tests.test_routes.test_card_repeating_row_moved import _save

_JAN_3 = date(2026, 1, 3)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_30 = date(2026, 1, 30)
_FEB_27 = date(2026, 2, 27)

#: ``(checking on Jan 30, what the card owes, what Jan 30's payoff asks)`` in the example.
_RIGHT = (Decimal("200.00"), Decimal("500.00"), Decimal("500.00"))


class _Typed(NamedTuple):
    """A figure typed for Jan 19, and whether it has the payment."""

    figure: str
    already_in: bool


#: Each figure typed for Jan 19, and the answer that is true of it.
_BOTH = pytest.mark.parametrize(
    "typed", [_Typed("500.00", True), _Typed("800.00", False)], ids=["Yes", "No"],
)


class _Books(NamedTuple):
    """Checking and the card, read on Jan 21."""

    seed_user: dict
    card: Account

    @property
    def checking(self):
        """The account the payment leaves."""
        return self.seed_user["account"]

    def owed(self, on=_JAN_21):
        """What the card owes at the end of *on*."""
        return -checking_and_card(self.seed_user, self.card, _JAN_21, on)[1]

    def end(self, row):
        """``(checking on Jan 30, what the card owes today, what Jan 30's payoff asks)``."""
        db.session.expire_all()
        checking, _ = checking_and_card(self.seed_user, self.card, _JAN_21, _JAN_30)
        return checking, self.owed(), price_read_at(row_answering(row.template, _JAN_30), _JAN_21)


@pytest.fixture(name="on_jan_21", autouse=True)
def _on_jan_21():
    """Today is Jan 21, from before the client signs in."""
    with held_at(_JAN_21):
        yield


@pytest.fixture(name="client")
def _client(request):
    """The signed-in client."""
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """$800.00 bought on it on Jan 3."""
    card = a_visa(seed_user)
    plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
    return card


@pytest.fixture(name="books")
def _the_books(seed_user, card):
    """Checking and the card, as the app reads them on Jan 21."""
    return _Books(seed_user, card)


@pytest.fixture(name="payoff")
def _the_payoff(client, seed_user, card):
    """Jan 16's payment, at what the card works out, and $800.00 typed for Jan 17 over it."""
    row = row_answering(payday_payoff(seed_user, card), _JAN_16)
    window = _window(client, card, "800.00", _JAN_17)
    ((_box, bought),) = re.findall(r'name="(transaction_ids)" value="(\d+)"', window)
    assert _answered(client, window, transaction_ids=bought).status_code == 200
    return row


@pytest.fixture(name="payment")
def _not_in_the_first(client, card, payoff):
    """Jan 16's at $300.00, unpaid, which he said is not in the $800.00 typed for Jan 17."""
    response = _save(
        client, payoff, amount="300.00", balance_answer=_said(_last(card), False),
    )
    assert response.status_code == 200, response.data[:400]
    db.session.refresh(payoff)
    return payoff


def _last(card):
    """The id of the last balance typed for *card*."""
    return cash_ledger.governing_anchor(card.id).anchor_id


def _balance_for(card, on):
    """The id of the balance that stands for *card* on *on*."""
    return cash_ledger.governing_anchor_on(card.id, on).anchor_id


def _paid_on(day, row):
    """Press Paid on *row* on *day*."""
    with held_at(day):
        transfer_service.settle_transfer(row.id, row.user_id)
        db.session.commit()
        db.session.refresh(row)


def _asks_nothing_of_it(client, card, figure, on):
    """Type *figure* for *card* for *on* and save, where no payment is asked about.

    A window still opens where the card's list has a payment to show, ticked.
    """
    response = _enter(client, card, figure, on)
    if response.status_code == 400:
        window = response.get_data(as_text=True)
        assert "payment_answer-" not in window
        response = _answered(client, window)
    assert response.status_code == 200
    assert _stored(card)[-1] == (on, -Decimal(figure))


def _says_of(row, already_in, amount="300.00"):
    """What choosing Yes or No of *row* posts, and no day or amount beside it."""
    return {f"payment_answer-{row.id}": PaymentAnswer(
        f"{row.version_id}-{amount}", already_in,
    ).posted}


def _moved(row):
    """*row*'s amount and the two days it is recorded on."""
    event = event_of(row)
    return event.amount, tuple(side.bank_day for side in event.sides)


class TestHeIsAsked:
    """Paid on Jan 20, and a balance typed for Jan 19."""

    @_BOTH
    def test_both_figures_end_the_same(
        self, client, books, payment, typed,
    ):
        """The example, typed into the form and answered in the window.

        Nobody gave a day, so each account's is worked out.  Pressed Jan 20, it moved then;
        but Jan 19's balance having it says it had moved by Jan 19 (Decision on step#7254: a
        day worked out is never later than a typed balance that had the money).
        """
        _paid_on(_JAN_20, payment)
        moved_on = BankDay(_JAN_19 if typed.already_in else _JAN_20, HowKnown.WORKED_OUT)

        window = _window(client, books.card, typed.figure, _JAN_19)
        response = _answered(client, window, **_says_of(payment, typed.already_in))

        assert response.status_code == 200
        assert _stored(books.card)[-1] == (_JAN_19, -Decimal(typed.figure))
        assert books.end(payment) == _RIGHT
        assert books.owed(_JAN_19) == Decimal(typed.figure)
        assert _moved(payment) == (Decimal("300.00"), (moved_on, moved_on))

    @pytest.mark.parametrize("typed", [
        _Typed("0.00", True), _Typed("800.00", False),
    ], ids=["Yes", "No"])
    def test_a_payoff_the_card_works_out(
        self, client, books, payoff, typed,
    ):
        """All $800.00 sent, as the card asked: nothing owed, and Jan 30 asks nothing.

        Nobody was asked of Jan 17's $800.00, which the payment was worked out from, so the
        app put it after that balance itself (ruling#4906).  Checking: 1,000 - 800 = $200.00.
        """
        _paid_on(_JAN_20, payoff)
        window = _window(client, books.card, typed.figure, _JAN_19)
        assert ("$800.00 less than your records come to." in _says(window)) is typed.already_in
        assert _answered(
            client, window, **_says_of(payoff, typed.already_in, "800.00"),
        ).status_code == 200

        assert books.end(payoff) == (
            Decimal("200.00"), Decimal("0.00"), Decimal("0.00"),
        )

    @_BOTH
    def test_typed_before_he_presses_paid_they_end_there_too(
        self, client, books, payment, typed,
    ):
        """The same three facts, the balance second: asked of an unpaid payment, as before."""
        window = _window(client, books.card, typed.figure, _JAN_19)
        said = _says_of(payment, typed.already_in)
        if typed.already_in:
            said[f"payment_sent_on-{payment.id}"] = _JAN_19.isoformat()
        assert _answered(client, window, **said).status_code == 200
        if not typed.already_in:
            _paid_on(_JAN_20, payment)

        assert books.end(payment) == _RIGHT

    def test_the_window_asks_only_that(self, client, card, payment):
        """No day, no amount and nothing of checking: those are recorded.  Neither chosen."""
        _paid_on(_JAN_20, payment)
        window = _window(client, card, "500.00", _JAN_19)
        asked = _question(window, payment)

        assert (
            f"Is the $300.00 payment “{payment.name}” (Jan 16) already in this balance?"
        ) in _says(asked)
        assert (
            "Yes, it is already in it No, not in it It comes off what you owe after this balance."
        ) in _says(asked)
        assert re.findall(r'name="([^"]+)"', asked) == [f"payment_answer-{payment.id}"] * 2
        assert " checked" not in asked and "autofocus" in asked
        # $300.00 less than the $800.00 the records come to with the payment in no balance.
        assert "This balance is $300.00 less than your records come to." in _says(window)

    def test_nothing_is_saved_until_he_says(self, client, card, payment):
        """Saved with neither chosen: the question again, and no balance stored."""
        _paid_on(_JAN_20, payment)
        window = _refused(client, card, _window(client, card, "500.00", _JAN_19))

        assert (
            "Nothing was saved. Say whether each payment is already in this balance."
        ) in _says(window)
        assert " checked" not in _question(window, payment)

    @_BOTH
    def test_the_same_save_sent_twice(self, client, card, payment, typed):
        """The second finds what the first stored, and writes nothing."""
        _paid_on(_JAN_20, payment)
        window = _window(client, card, typed.figure, _JAN_19)
        said = _says_of(payment, typed.already_in)
        assert _answered(client, window, **said).status_code == 200
        after = payment.version_id, _stored(card), _moved(payment)

        assert _answered(client, window, **said).status_code == 200

        assert (payment.version_id, _stored(card), _moved(payment)) == after

    def test_undone_and_paid_since_the_page_was_drawn(self, client, card, payment):
        """An answer about the payment as it was is none about it as it is."""
        _paid_on(_JAN_20, payment)
        window = _window(client, card, "500.00", _JAN_19)
        said = _says_of(payment, True)
        transfer_service.undo_transfer(payment.id, payment.user_id)
        db.session.commit()
        _paid_on(_JAN_20, payment)

        assert (
            "Nothing was saved: this page was out of date. A payment it asked about has "
            "changed since."
        ) in _says(_refused(client, card, window, **said))

    def test_put_off_and_then_paid(self, client, books, payment):
        """Moved to Feb 27 while unpaid, then paid on Jan 20: it has gone, so it is asked about."""
        transfer_service.update_transfer(payment.id, payment.user_id, due_date=_FEB_27)
        db.session.commit()
        _paid_on(_JAN_20, payment)

        window = _window(client, books.card, "500.00", _JAN_19)
        assert "This balance is $300.00 less than your records come to." in _says(window)
        assert _answered(client, window, **_says_of(payment, True)).status_code == 200

        assert books.end(payment) == _RIGHT


class TestWhatTheAnswerDoes:
    """Read off the card's list, the payment's popup and a line its bank shows later."""

    @pytest.mark.parametrize("line_on", [_JAN_20, _JAN_21])
    @_BOTH
    def test_the_line_on_checking_comes_after(
        self, client, books, payment, typed, line_on,
    ):
        """Checking's bank shows it on Jan 20 or Jan 21: what he said of the card stands."""
        _paid_on(_JAN_20, payment)
        window = _window(client, books.card, typed.figure, _JAN_19)
        assert _answered(client, window, **_says_of(payment, typed.already_in)).status_code == 200

        shown(payment, Decimal("-300.00"), line_on, account=books.checking)
        db.session.commit()

        assert books.end(payment) == _RIGHT

    @_BOTH
    def test_its_popup_shows_what_he_said(self, client, card, payment, typed):
        """The answer about the card's last balance, chosen."""
        _paid_on(_JAN_20, payment)
        window = _window(client, card, typed.figure, _JAN_19)
        assert _answered(client, window, **_says_of(payment, typed.already_in)).status_code == 200

        popup = client.get(f"/transfers/{payment.id}/full-edit").get_data(as_text=True)
        chosen = re.findall(r'name="balance_answer"[^>]*value="([^"]+)"[^>]* checked', popup)
        assert chosen == [_said(_last(card), typed.already_in)]

    def test_the_cards_list_after_a_no(self, client, card, payment):
        """Drawn with the next balance's window: left out of this one, so not on its list."""
        _paid_on(_JAN_20, payment)
        window = _window(client, card, "800.00", _JAN_19)
        assert _answered(client, window, **_says_of(payment, False)).status_code == 200

        page = client.get(f"/accounts/{card.id}/reconcile").get_data(as_text=True)
        assert "leaves out $300.00 you marked paid" in _says(page)


class TestADayBeforeTheLastBalance:
    """$500.00 stands for Jan 20, the day he pressed Paid, and one is typed for Jan 19."""

    @pytest.fixture(name="since")
    def _a_later_balance(self, client, card, payment):
        """Jan 20's, which has the payment and asks nothing."""
        _paid_on(_JAN_20, payment)
        _asks_nothing_of_it(client, card, "500.00", _JAN_20)
        return _last(card)

    @_BOTH
    def test_it_is_asked_of_that_day(
        self, client, books, payment, since, typed,
    ):
        """Jan 19 reads what he typed, and Jan 20 and after are as they were."""
        window = _window(client, books.card, typed.figure, _JAN_19)
        assert _answered(client, window, **_says_of(payment, typed.already_in)).status_code == 200

        asked_of = _balance_for(books.card, _JAN_19)
        assert asked_of != since == _last(books.card)
        db.session.expire_all()
        side = side_on(event_of(payment), books.card)
        assert (side.in_balance_id == asked_of, side.after_balance_id == asked_of) == (
            typed.already_in, not typed.already_in,
        )
        assert books.owed(_JAN_19) == Decimal(typed.figure)
        assert books.end(payment) == _RIGHT


class TestTheAppKnows:
    """What says when it moved, so nothing is asked."""

    @pytest.mark.parametrize("line_first", [True, False])
    def test_paid_by_the_balances_day(self, client, books, payment, line_first):
        """Paid on Jan 18, so the $500.00 for Jan 19 has it, and checking's bank shows it Jan 21.

        Counted from that line it came off the $500.00 a second time: $200.00 owed.
        """
        _paid_on(_JAN_18, payment)
        acts = [
            lambda: shown(
                payment, Decimal("-300.00"), _JAN_21, account=books.checking,
            ),
            lambda: _asks_nothing_of_it(client, books.card, "500.00", _JAN_19),
        ]
        for act in acts if line_first else reversed(acts):
            act()
            db.session.commit()

        assert books.end(payment) == _RIGHT

    def test_the_bank_took_it_from_checking_by_then(self, client, books, payment):
        """Paid pressed Jan 20, and checking's bank shows it Jan 18: the $500.00 has it."""
        _paid_on(_JAN_20, payment)
        shown(payment, Decimal("-300.00"), _JAN_18, account=books.checking)
        db.session.commit()

        _asks_nothing_of_it(client, books.card, "500.00", _JAN_19)
        assert books.end(payment) == _RIGHT

    @pytest.mark.parametrize("typed_on", ["checking", "card"])
    def test_he_typed_the_day_it_was_sent(self, client, books, payment, typed_on):
        """Jan 20 typed for either account, so the $800.00 for Jan 19 has not got it."""
        _paid_on(_JAN_20, payment)
        account = books.card if typed_on == "card" else books.checking
        transfer_service.update_transfer(payment.id, payment.user_id, side_days=(
            SideDay(account.id, an_entered_day(_JAN_20)),
        ))
        db.session.commit()

        _asks_nothing_of_it(client, books.card, "800.00", _JAN_19)
        assert books.end(payment) == _RIGHT

    def test_the_day_he_typed_is_not_taken_back_by_the_press(
        self, client, books, payment,
    ):
        """Paid pressed Jan 18, sent Jan 20 by his word, and checking's bank shows Jan 20 too.

        Not in the $800.00 for Jan 19, though he pressed Paid before that day.
        """
        checking = books.checking
        _paid_on(_JAN_18, payment)
        transfer_service.update_transfer(payment.id, payment.user_id, side_days=(
            SideDay(checking.id, an_entered_day(_JAN_20)),
        ))
        db.session.commit()
        _asks_nothing_of_it(client, books.card, "800.00", _JAN_19)
        assert books.end(payment) == _RIGHT

        shown(payment, Decimal("-300.00"), _JAN_20, account=checking)
        db.session.commit()

        assert books.end(payment) == _RIGHT

    def test_the_cards_own_line_shows_it(self, client, books, payment):
        """Sent and posted Jan 20 by the card's bank: not in the $800.00 for Jan 19."""
        _paid_on(_JAN_20, payment)
        shown(payment, Decimal("300.00"), _JAN_20, account=books.card)
        db.session.commit()

        _asks_nothing_of_it(client, books.card, "800.00", _JAN_19)
        assert books.end(payment) == _RIGHT

    def test_he_said_it_was_in_an_earlier_one(self, client, books, payment):
        """In Jan 18's $500.00 by his Yes, so in Jan 19's $500.00 too."""
        _paid_on(_JAN_20, payment)
        window = _window(client, books.card, "500.00", _JAN_18)
        assert _answered(client, window, **_says_of(payment, True)).status_code == 200

        _asks_nothing_of_it(client, books.card, "500.00", _JAN_19)
        assert books.end(payment) == _RIGHT
