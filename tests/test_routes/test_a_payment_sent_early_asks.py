"""
Shekel Budget App -- a payment sent before its planned day is asked about, by every door

**ruling#7037**, **ruling#7164** and **ruling#7165** (developer 2026-12-25 and 2026-12-26),
step#6682.  He may send a card payment early and type the card's new balance before he marks it
Paid, so the day it is planned for does not say it was sent after the balance.  Every door that
could tell asks: the balance's own save, the payment's popup, Paid, a bank line's match and a tick
on checking's list.

**The example**, made up.  Checking opens at $1,000.00 and $800.00 is bought on the card Jan 20.
$300.00 is planned for Jan 30, and the rest is paid off each payday.  By hand, whichever payday
pays what is left, once it is all paid the card owes $0.00 and checking holds
1,000 - 800 = $200.00:

* **Yes**, sent Jan 27, so $500.00 is typed for Jan 28: 1,000 - 300 - 500 = $200.00.
* **No**, not sent, so $800.00 is typed: 800 - 300 = $500.00 is left to pay, and
  1,000 - 300 - 500 = $200.00.

**The failing control**, measured at 3e25cb7fa: nothing asked, the $300.00 came off the $500.00 a
second time, and checking read $500.00.

Every save posts what the page rendered, with what a person typed over it.
"""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import StatementSourceEnum
from app.extensions import db
from app.models.transfer import Transfer
from app.services.anchor_service import AnchorTrueUpOutcome
from app.services.cash_anchor_service import Told, apply_anchor_true_up
from app.services.cash_ledger import cash_anchor_facts
from app.services.transfer_service import PaymentAnswer, PaymentsUnanswered
from app.utils.balance_predicates import is_projected
from tests._events import event_of
from tests._form_controls import BrowserHoldsThePress, press
from tests.test_routes.test_a_cards_balance_asks_before_it_is_saved import (
    _answered,
    _no,
    _question,
    _refused,
    _says,
    _window,
    _yes,
)
from tests.test_routes.test_a_typed_payoff_asks_about_the_balance import (
    _checking_typed,
    _List,
    _popup,
    _said,
    _typed,
    _words,
)
from tests.test_routes.test_an_unpaid_payment_asks_before_paid import _pressed
from tests.test_routes.test_card_repeating_row_moved import _reads, _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_routes.test_statement_reconcile.test_a_match_asks_about_a_payment import (
    _on_card,
    _Reconcile,
)
from tests.test_services.test_card_bill_counts_from_its_date import _envelope, _swipe
from tests.test_services.test_card_payment_follows_what_is_owed import _balances, _payoff
from tests.test_services.test_card_payment_price import _card, _one_off, _spend, _type_over
from tests.test_services.test_card_reconcile_tick_keeps_its_date import _statement, _tick
from tests.test_services.test_statement_match._builders import a_bank_line, an_import

_JAN_3 = date(2026, 1, 3)
_JAN_16 = date(2026, 1, 16)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_JAN_31 = date(2026, 1, 31)
_FEB_12 = date(2026, 2, 12)
_FEB_13 = date(2026, 2, 13)

#: ``(what is typed for the card, whether the $300.00 is already in it)``.
_TOLD = pytest.mark.parametrize(
    ("typed", "already_in"), [("500.00", True), ("800.00", False)],
    ids=["sent early", "not sent"],
)
_KINDS = pytest.mark.parametrize("kind", ["typed over the payoff", "an extra one"])


@pytest.fixture(name="today")
def _today():
    """The day the balance is typed for, unless a class says otherwise."""
    return _JAN_28


@pytest.fixture(name="clock", autouse=True)
def _clock(today):
    """The clock at *today*, from before the client signs in."""
    with _held_at(today):
        yield


@pytest.fixture(name="client")
def _client(clock, request):  # pylint: disable=unused-argument
    """The signed-in client.

    Pylint: ``unused-argument`` -- *clock* is set before the sign-in.
    """
    return request.getfixturevalue("auth_client")


@pytest.fixture(name="card")
def _the_card(seed_user, seed_periods):
    """The module's card: $800.00 bought on it Jan 20."""
    card = _card(seed_user)
    _spend(seed_user, card, seed_periods[1], "800.00", _JAN_20)
    return card


@pytest.fixture(name="payoff")
def _the_payoff(seed_user, card):
    """What is left is paid each payday."""
    return _payoff(seed_user, card)


@pytest.fixture(name="planned")
def _planned(seed_user, seed_periods, card, payoff):
    """Plan the module's $300.00 for Jan 30, as either kind; the payment."""
    def plan(kind="an extra one"):
        if kind == "an extra one":
            return _one_off(seed_user, card, seed_periods[2], "300.00", _JAN_30)
        row = _row_of(payoff, _JAN_30)
        _type_over(row, "300.00")
        return row
    return plan


@pytest.fixture(name="ends_right")
def _ends_right(seed_user, card, today):
    """Assert the module's one right ending, read on *today*."""
    def check():
        db.session.expire_all()
        assert _balances(seed_user, card, today, _FEB_13) == (
            Decimal("200.00"), Decimal("0.00"),
        )
    return check


def _save(card, owes, answers=None):
    """Save *owes* as the card's balance for Jan 28, as its form does, and re-read everything."""
    try:
        return apply_anchor_true_up(
            account=card, new_balance=-Decimal(owes), observed_on=_JAN_28,
            told=Told(answers=answers or {}),
        )
    finally:
        db.session.expire_all()


def _refusal(card, owes, answers=None):
    """Save as :func:`_save`, expecting the refusal, which stored no balance."""
    before = cash_anchor_facts(card.id)
    with pytest.raises(PaymentsUnanswered) as refused:
        _save(card, owes, answers)
    assert cash_anchor_facts(card.id) == before
    return refused.value


def _in_it(asked, amount=None, sent_on=_JAN_27):
    """A Yes about *asked*, sent on Jan 27: what it shows, or *amount* typed over it."""
    return {asked.transfer_id: PaymentAnswer(
        asked.shown, True, sent_on, amount=asked.amount if amount is None else Decimal(amount),
    )}


def _not_in(asked):
    """A No about *asked*."""
    return {asked.transfer_id: PaymentAnswer(asked.shown, False)}


#: What Jan 30's popup says once $500.00 is typed for Jan 28, $300.00 under the $800.00 the
#: records come to (ruling#7208, 4A).
_LOWER = (
    "You typed $500.00 owed for Jan 28 . That is $300.00 less than your records come to, and "
    "no payment is recorded for it. Is the payment “Pay the Visa” (Jan 30) already in this "
    "balance?"
)


def _asks(owes):
    """What a page asks about the balance of Jan 28."""
    return f"Is this payment already in the ${owes} you typed for Jan 28?"


def _is_paid(payment, sent_on=None):
    """Assert the $300.00 is Paid, on *sent_on* on both accounts where the door says the day."""
    db.session.expire_all()
    payment = db.session.get(Transfer, payment.id)
    assert not is_projected(payment)
    event = event_of(payment)
    assert event.amount == Decimal("300.00")
    if sent_on is not None:
        assert {side.bank_day.day for side in event.sides} == {sent_on}


def _is_unpaid(payment):
    """Assert the $300.00 is still to be paid."""
    db.session.expire_all()
    assert is_projected(db.session.get(Transfer, payment.id))


def _is_as_told(payment, already_in):
    """Assert a Yes marked the $300.00 Paid on Jan 27, and a No left it to be paid."""
    if already_in:
        _is_paid(payment, _JAN_27)
    else:
        _is_unpaid(payment)


class TestTheSaveAsks:
    """Typing the card's balance (ruling#7165)."""

    @_KINDS
    @_TOLD
    def test_it_ends_right(  # pylint: disable=too-many-arguments
        self, card, planned, ends_right, kind, typed, already_in,
    ):
        """Asked about the $300.00 alone, its day filled in with the balance's.

        Pylint: ``too-many-arguments`` -- the three fixtures the example stands on, and its
        case.
        """
        payment = planned(kind)
        with pytest.raises(PaymentsUnanswered) as refused:
            _save(card, typed)
        (asked,) = refused.value.payments
        assert (asked.transfer_id, asked.amount, asked.dated, asked.yes.sent_on) == (
            payment.id, Decimal("300.00"), _JAN_30, _JAN_28,
        )

        _save(card, typed, {payment.id: PaymentAnswer(
            asked.shown, already_in, _JAN_27 if already_in else None,
        )})

        _is_as_told(payment, already_in)
        ends_right()

    @pytest.mark.parametrize(("planned_for", "period", "is_asked"), [
        (_FEB_12, 2, True), (_FEB_13, 3, False),
    ], ids=["the next paycheck's last day", "the paycheck after that"])
    def test_how_far_ahead(  # pylint: disable=too-many-arguments
        self, seed_user, seed_periods, card, planned_for, period, is_asked,
    ):
        """This paycheck or the next: Feb 12 closes the one after Jan 28's.

        Pylint: ``too-many-arguments`` -- the three fixtures the example stands on, and its
        case.
        """
        _one_off(seed_user, card, seed_periods[period], "300.00", planned_for)
        if is_asked:
            with pytest.raises(PaymentsUnanswered):
                _save(card, "800.00")
        else:
            _save(card, "800.00")

    def test_the_next_balance_asks_again(self, card, planned):
        """A No is about Jan 28's balance, and the same balance typed twice asks once."""
        payment = planned()
        with pytest.raises(PaymentsUnanswered) as refused:
            _save(card, "800.00")
        _save(card, "800.00", {
            payment.id: PaymentAnswer(refused.value.payments[0].shown, False),
        })
        _save(card, "800.00")

        with pytest.raises(PaymentsUnanswered) as again:
            _save(card, "790.00")
        assert [asked.transfer_id for asked in again.value.payments] == [payment.id]


    def test_more_bought_than_sent(self, seed_user, card, today, planned):
        """$300.00 sent and $350.00 bought since: $850.00 typed is no lower, and he is asked.

        By hand: 1,000 - 300 - 850 = -$150.00.  Asked only when lower, checking ended $300.00
        too high.
        """
        planned("typed over the payoff")
        (asked,) = _refusal(card, "850.00").payments

        _save(card, "850.00", _in_it(asked))

        assert _balances(seed_user, card, today, _FEB_13) == (
            Decimal("-150.00"), Decimal("0.00"),
        )


@pytest.mark.usefixtures("payoff")
class TestTheSaveAsksAboutThePayoff:
    """The payment the card works out, while the balance is lower than the records (ruling#7165).

    Jan 30's payoff asks the whole $800.00, and the records come to it.
    """

    @pytest.fixture(name="owed_since")
    def _owed_since(self, seed_user, seed_periods, card):
        """$500.00 more, bought Jan 3, which Jan 16's payoff asks and nobody has marked paid."""
        _spend(seed_user, card, seed_periods[0], "500.00", _JAN_3)

    @pytest.mark.parametrize(("typed", "amount", "checking"), [
        ("0.00", None, "200.00"), ("500.00", "300.00", "200.00"),
        ("400.00", "400.00", "200.00"), ("540.00", "300.00", "160.00"),
    ], ids=["all of it", "part of it", "half of it", "part, and $40.00 bought since"])
    def test_already_in_it(  # pylint: disable=too-many-arguments
        self, seed_user, card, today, typed, amount, checking,
    ):
        """Named at what it asked before the balance, and recorded at what he says he sent.

        By hand: 1,000 - what he sent - what the balance leaves to pay.  The control saved it
        and asked nothing: $1,000.00 left with $0.00 typed.

        Pylint: ``too-many-arguments`` -- the three fixtures the example stands on, and its
        case.
        """
        refused = _refusal(card, typed)
        (asked,) = refused.payments
        assert (asked.amount, asked.dated, asked.yes.sent_on, asked.yes.asks_amount) == (
            Decimal("800.00"), _JAN_30, _JAN_28, True,
        )
        assert refused.asked.lower_by == Decimal("800.00") - Decimal(typed)

        _save(card, typed, _in_it(asked, amount))

        event = event_of(db.session.get(Transfer, asked.transfer_id))
        assert event.amount == Decimal(amount or "800.00")
        assert {side.bank_day.day for side in event.sides} == {_JAN_27}
        assert _balances(seed_user, card, today, _FEB_13) == (
            Decimal(checking), Decimal("0.00"),
        )

    @pytest.mark.parametrize(("typed", "checking"), [("0.00", "1000.00"), ("500.00", "500.00")])
    def test_not_in_it(self, seed_user, card, today, typed, checking):
        """Not sent: it stays unpaid and asks what the balance leaves, 1,000 - that."""
        (asked,) = _refusal(card, typed).payments

        _save(card, typed, _not_in(asked))

        _is_unpaid(db.session.get(Transfer, asked.transfer_id))
        assert _balances(seed_user, card, today, _FEB_13) == (
            Decimal(checking), Decimal("0.00"),
        )

    @pytest.mark.parametrize("typed", ["800.00", "850.00"])
    def test_no_lower_than_the_records(self, card, typed):
        """Nothing brought it down, so nothing is asked."""
        assert _save(card, typed).outcome is AnchorTrueUpOutcome.COMMITTED

    @pytest.mark.parametrize("answer", [_in_it, _not_in])
    def test_the_same_save_sent_twice(self, card, answer):
        """The second records nothing, and one that says another amount was sent is refused."""
        (asked,) = _refusal(card, "0.00").payments
        assert _save(card, "0.00", answer(asked)).outcome is AnchorTrueUpOutcome.COMMITTED

        assert _save(card, "0.00", answer(asked)).outcome is AnchorTrueUpOutcome.UNCHANGED
        if answer is _in_it:
            assert "has changed since" in _refusal(card, "0.00", _in_it(asked, "799.00")).facts

    def test_a_balance_that_already_stands(self, card):
        """$0.00 stored with nobody asked, typed again: it asks, and once answered no more.

        The decision on step#7183 that a payment nobody was asked about is still asked about.
        The records come to $800.00 and the $800.00 payoff was not in them: 800 - 0 = $800.00.
        """
        _typed(card, "0.00", _JAN_28)

        refused = _refusal(card, "0.00")

        (asked,) = refused.payments
        assert (asked.amount, asked.yes.sent) == (Decimal("800.00"), Decimal("800.00"))
        assert _save(card, "0.00", _not_in(asked)).outcome is AnchorTrueUpOutcome.COMMITTED
        assert _save(card, "0.00").outcome is AnchorTrueUpOutcome.UNCHANGED

    @pytest.mark.parametrize("amount", [None, "0.00", "-5.00"])
    def test_an_amount_that_cannot_be(self, card, amount):
        """Blank or no more than $0.00: refused, naming the payment, with nothing stored."""
        (asked,) = _refusal(card, "0.00").payments
        answer = PaymentAnswer(
            asked.shown, True, _JAN_27, amount=None if amount is None else Decimal(amount),
        )

        refused = _refusal(card, "0.00", {asked.transfer_id: answer})

        assert (refused.facts, refused.about) == (
            "Nothing was saved. Enter the amount you sent. It must be more than $0.00.",
            asked.transfer_id,
        )
        _is_unpaid(db.session.get(Transfer, asked.transfer_id))

    @pytest.mark.usefixtures("owed_since")
    def test_a_yes_that_explains_it_asks_no_more(self, seed_user, card, today):
        """Jan 16's $500.00 sent and $800.00 typed: Jan 30's $800.00 is never asked about.

        By hand, 500 + 800 bought and 1,000 held: 1,000 - 500 - 800 = -$300.00.
        """
        (asked,) = _refusal(card, "800.00").payments
        assert (asked.amount, asked.dated) == (Decimal("500.00"), _JAN_16)

        _save(card, "800.00", _in_it(asked))

        assert _balances(seed_user, card, today, _FEB_13) == (
            Decimal("-300.00"), Decimal("0.00"),
        )

    @pytest.mark.usefixtures("owed_since")
    @pytest.mark.parametrize("answer", ["a no", "less than the difference"])
    def test_what_is_left_asks_about_the_next(self, seed_user, card, today, answer):
        """$500.00 typed, $800.00 under the records: Jan 30's $800.00 was sent, not Jan 16's.

        With $100.00 of Jan 16's sent too, $400.00 is typed.  By hand, whatever pays the rest:
        1,000 - 1,300 bought = -$300.00.
        """
        typed, said = ("500.00", _not_in) if answer == "a no" else (
            "400.00", lambda first: _in_it(first, "100.00"),
        )
        (first,) = _refusal(card, typed).payments
        assert (first.amount, first.dated) == (Decimal("500.00"), _JAN_16)

        refused = _refusal(card, typed, said(first))
        assert [asked.dated for asked in refused.payments] == [_JAN_16, _JAN_30]
        assert refused.about is None
        second = refused.payments[1]
        assert second.amount == Decimal("800.00")

        _save(card, typed, {**said(first), **_in_it(second)})

        assert _balances(seed_user, card, today, _FEB_13) == (
            Decimal("-300.00"), Decimal("0.00"),
        )


class TestTheWindow:
    """What the window says and holds, and what its Save posts, about each kind."""

    _LESS = "less than your records come to"

    @staticmethod
    def _saved_in(client, window, row, of=None):
        """Answer Yes of *row* in *window*, sent Jan 27, *of* the figure filled in; Save."""
        response = _answered(client, window, **_yes(row, _JAN_27.isoformat(), of))
        assert response.status_code == 200, response.data[:400]

    def test_the_whole_payoff(self, client, card, payoff, ends_right):
        """$0.00 typed: filled in at the $800.00 it was set to pay, for Jan 28.

        Its question names no amount: how much was sent is what the box asks (ruling#7208).
        """
        row = _row_of(payoff, _JAN_30)
        window = _window(client, card, "0.00")
        asks = _says(_question(window, row))

        assert (
            "You typed $0.00 owed for Jan 28 . Nothing is saved yet. First tick everything "
            "your statement shows as posted."
        ) in _says(window)
        assert f"Then a payment This balance is $800.00 {self._LESS}." in _says(window)
        assert "Is the payment “" in asks
        assert "(Jan 30) already in this balance?" in asks
        assert "Before you typed this balance, it was set to pay $800.00 ." in asks
        assert "Yes, it is already in it Mark it Paid You sent $ on " in asks
        posted = press(window, "Save balance", **_yes(row)).posted
        assert posted[f"payment_amount-{row.id}"] == ["800.00"]
        assert posted[f"payment_sent_on-{row.id}"] == ["2026-01-28"]
        assert f"payment_amount-{row.id}" not in press(window, "Save balance", **_no(row)).posted

        self._saved_in(client, window, row)

        ends_right()

    def test_part_of_the_payoff(self, client, card, payoff, ends_right):
        """$500.00 typed: filled in with the 800 - 500 = $300.00 it is lower by.

        The decision on step#7183 that it is never more than that; it was the $800.00 the
        payment asked, which is said beside the box.
        """
        row = _row_of(payoff, _JAN_30)
        box = f"payment_amount-{row.id}"
        window = _window(client, card, "500.00")
        assert press(window, "Save balance", **_yes(row, of="300.00")).posted[box] == ["300.00"]
        assert "it was set to pay $800.00 ." in _says(_question(window, row))

        self._saved_in(client, window, row, of="300.00")

        assert event_of(db.session.get(Transfer, row.id)).amount == Decimal("300.00")
        ends_right()

    @pytest.mark.parametrize(("typed", "says_less"), [("500.00", True), ("800.00", False)])
    def test_an_amount_of_its_own(self, client, card, planned, typed, says_less):
        """No box for the amount; how much less is said only where it is less."""
        row = planned("typed over the payoff")

        window = _window(client, card, typed)

        assert (f"This balance is $300.00 {self._LESS}." in _says(window)) is says_less
        assert "Is the $300.00 payment" in _says(_question(window, row))
        assert (self._LESS in _says(window)) is says_less
        assert "Mark it Paid, sent on" in _says(_question(window, row))
        assert "payment_amount" not in window

    @pytest.mark.parametrize(("typed", "drawn"), [("", "800.00"), ("0.00", "0.00")])
    def test_an_amount_that_cannot_be(self, client, card, payoff, typed, drawn):
        """Said beside the payment, the cursor in the box; blank, it is filled in again."""
        row = _row_of(payoff, _JAN_30)
        window = _window(client, card, "0.00")

        again = _refused(client, card, window, **_yes(row), **{f"payment_amount-{row.id}": typed})

        asks = _question(again, row)
        assert "Enter the amount you sent. It must be more than $0.00." in _says(asks)
        (box,) = re.findall(r"<input[^>]*payment_amount[^>]*>", asks)
        assert f'value="{drawn}"' in box
        assert "autofocus" in box
        assert again.count("autofocus") == 1
        _is_unpaid(row)

    def test_typed_higher(self, client, seed_user, card, today, payoff):
        """$840.00: the window asks about no payment.  Jan 30 pays it: 1,000 - 840 = $160.00."""
        window = _window(client, card, "840.00")
        assert "payment_answer-" not in window and self._LESS not in _says(window)
        assert _answered(client, window).status_code == 200

        _is_unpaid(_row_of(payoff, _JAN_30))
        assert _balances(seed_user, card, today, _FEB_13) == (
            Decimal("160.00"), Decimal("0.00"),
        )


class TestThePopupAsks:
    """Another amount typed over the payoff (ruling#7164), and Paid."""

    @_TOLD
    def test_another_amount(  # pylint: disable=too-many-arguments
        self, client, card, payoff, ends_right, typed, already_in,
    ):
        """$300.00 typed over Jan 30's payoff asks before it is saved.

        Pylint: ``too-many-arguments`` -- the four fixtures the example stands on, and its
        case.
        """
        balance = _typed(card, typed, _JAN_28)
        row = _row_of(payoff, _JAN_30)
        asks = _LOWER if already_in else _asks(typed)
        assert asks in _says(_popup(client, row).get_data(as_text=True))
        with pytest.raises(BrowserHoldsThePress):
            _pressed(client, row, "Save", amount="300.00")

        said = {"balance_answer": _said(balance, already_in, "300.00" if already_in else None)}
        if already_in:
            said["balance_sent_on"] = _JAN_27.isoformat()
        assert _pressed(client, row, "Save", amount="300.00", **said).status_code == 200

        _is_as_told(row, already_in)
        ends_right()

    @pytest.fixture(name="bought_since")
    def _bought_since(self, seed_user, seed_periods, card):
        """$850.00 more, bought Jan 27 and entered; returns the tick that says it posted."""
        envelope = _envelope(seed_user, seed_periods[1], "850.00")
        _swipe(seed_user, envelope, card, "850.00", _JAN_27)
        return lambda: _tick(_statement(seed_user, card), purchases={event_of(envelope).ref})

    def test_a_payoff_the_save_could_not_ask_about(
        self, client, seed_user, card, payoff, bought_since,
    ):
        """$800.00 sent and $850.00 bought since, not ticked: the amount typed over it asks.

        $850.00 typed for Jan 28 is no less than the $800.00 the records come to, so the save
        asks nothing.  By hand checking ends at 1,000 - 800 - 850 = -$650.00; until he says so
        it reads 1,000 - 850 = $150.00, the whole payment too high, and only the ticks bring
        up a word of it, on the card's page (ruling#7208).
        """
        assert _save(card, "850.00").outcome is AnchorTrueUpOutcome.COMMITTED
        page = f"/accounts/{card.id}/card"
        unexplained = "That is $800.00 less than your records come to"
        assert unexplained not in _says(client.get(page).get_data(as_text=True))

        assert bought_since() == 1
        assert unexplained in _says(client.get(page).get_data(as_text=True))
        assert _balances(seed_user, card, _JAN_28, _FEB_13) == (
            Decimal("150.00"), Decimal("0.00"),
        )

        balance = cash_anchor_facts(card.id)[-1].anchor_id
        row = _row_of(payoff, _JAN_30)
        with pytest.raises(BrowserHoldsThePress):
            _pressed(client, row, "Save", amount="800.00")
        assert _pressed(
            client, row, "Save", amount="800.00",
            balance_answer=_said(balance, True, "800.00"),
            balance_sent_on=_JAN_27.isoformat(),
        ).status_code == 200

        db.session.expire_all()
        assert _balances(seed_user, card, _JAN_28, _FEB_13) == (
            Decimal("-650.00"), Decimal("0.00"),
        )
        assert unexplained not in _says(client.get(page).get_data(as_text=True))

    def test_one_click_paid(self, client, card, planned, ends_right):
        """Added after the $500.00 was typed: one click asks, and the popup's Yes is Paid."""
        balance = _typed(card, "500.00", _JAN_28)
        payment = planned()

        client.post(f"/transfers/instance/{payment.id}/mark-done", data={})
        _is_unpaid(payment)

        assert _pressed(
            client, payment, "Paid", balance_answer=_said(balance, True),
            balance_sent_on=_JAN_27.isoformat(),
        ).status_code == 200
        _is_paid(payment, _JAN_27)
        ends_right()

    def test_a_payoff_at_what_it_asks_is_paid_with_one_click(self, client, card, payoff):
        """What Jan 30 asks was worked out from the $800.00, so it came after it."""
        _typed(card, "800.00", _JAN_28)
        row = _row_of(payoff, _JAN_30)
        assert _reads(row, _JAN_28) == Decimal("800.00")

        assert client.post(
            f"/transfers/instance/{row.id}/mark-done", data={},
        ).status_code == 200
        db.session.expire_all()
        assert not is_projected(db.session.get(Transfer, row.id))


class TestTheBankShowsIt:
    """A statement's line, and checking's list, once Jan 28's balance is typed."""

    @pytest.fixture(name="today")
    def _today(self):
        """Jan 31, when checking's bank has taken the money."""
        return _JAN_31

    @_TOLD
    @pytest.mark.parametrize("posted", [_JAN_28, _JAN_29], ids=["Jan 28", "Jan 29"])
    def test_a_line_on_checking(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, planned, ends_right, typed, already_in, posted,
    ):
        """The bank took it by the balance's day or after: only he knows when he sent it.

        Pylint: ``too-many-arguments`` -- the five fixtures the example stands on, and its
        case.
        """
        balance = _typed(card, typed, _JAN_28)
        payment = planned()
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-300.00", posted_on=posted,
        )
        db.session.commit()
        page = _Reconcile(client, seed_user["account"]).picks(line, "-300.00")
        assert _asks(typed) in page.pane(line)

        assert "1 applied" in page.applies(line, **_on_card(line, payment, balance, already_in))

        _is_paid(payment)
        ends_right()

    def test_a_line_on_checking_from_before_the_balance(
        self, client, seed_user, card, planned, ends_right,
    ):
        """Taken Jan 27, so the card had it by Jan 28: nothing to ask."""
        _typed(card, "500.00", _JAN_28)
        payment = planned()
        line = a_bank_line(
            seed_user, an_import(seed_user), amount="-300.00", posted_on=_JAN_27,
        )
        db.session.commit()
        page = _Reconcile(client, seed_user["account"]).picks(line, "-300.00")
        assert "Is this payment already in" not in page.pane(line)

        assert "1 applied" in page.applies(line)

        _is_paid(payment)
        ends_right()

    @_TOLD
    def test_a_line_of_the_cards(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, planned, ends_right, typed, already_in,
    ):
        """Sent on the balance's own day, which does not say the hour.

        Pylint: ``too-many-arguments`` -- the five fixtures the example stands on, and its
        case.
        """
        balance = _typed(card, typed, _JAN_28)
        payment = planned()
        line = a_bank_line(
            seed_user,
            an_import(seed_user, card, source=StatementSourceEnum.CAPITAL_ONE_CARD_OFX),
            amount="300.00", posted_on=_JAN_29, transaction_on=_JAN_28,
        )
        db.session.commit()
        page = _Reconcile(client, card).picks(line, "300.00")
        assert _asks(typed) in page.pane(line)

        assert "1 applied" in page.applies(line, **_on_card(line, payment, balance, already_in))

        _is_paid(payment)
        ends_right()

    @_TOLD
    def test_a_tick_on_the_checking_list(  # pylint: disable=too-many-arguments
        self, client, seed_user, card, planned, ends_right, typed, already_in,
    ):
        """Checking is typed for Jan 30 with the $300.00 gone, and the list asks beside it.

        Pylint: ``too-many-arguments`` -- the five fixtures the example stands on, and its
        case.
        """
        balance = _typed(card, typed, _JAN_28)
        payment = planned()
        _checking_typed(seed_user, "700.00", _JAN_30)
        listed = _List(client, seed_user["account"])
        assert _asks(typed) in _words(listed.page)

        assert listed.saved(payment, **{
            f"transfer_balance_answer__{payment.id}": _said(balance, already_in),
        }).status_code == 200

        _is_paid(payment)
        ends_right()
