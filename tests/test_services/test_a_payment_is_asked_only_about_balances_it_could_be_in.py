"""
Shekel Budget App -- a payment is asked only about the balances it could have been in

step#7183.  A card's balances can be lower than its records come to for two reasons at once: a
payment sent early, and a refund nobody entered.  A Yes explains the payment and leaves the
refund's share.  The next payment is planned too far on to have been in that balance
(**ruling#7165**), so its question leaves that share out.

**The example.**  Checking holds $1,000.00.  $200.00 is owed, typed for Jan 17.  $400.00 is bought
Jan 20 and $250.00 on Jan 27, a $30.00 refund is never entered, and all $600.00 is sent that day.
$220.00 is typed for Jan 28 with both purchases ticked: the records come to $850.00, so it is
$630.00 lower, and he says $600.00 was sent.  On Feb 10 he sends the $220.00 and types $0.00.
Checking ends at 1,000 - 600 - 220 = $180.00.

**The failing control**, measured at 8c1f10f72: Feb 13's payment was filled in with 220 + 30 =
$250.00, which ends checking at $150.00, and it was asked about with nothing sent.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.services import transfer_service
from app.services.balance_at import BalanceContext
from app.services.transfer_service import (
    AnswerRefused,
    BalanceAnswer,
    MayBeSent,
    PaymentAnswer,
    balance_question,
    may_be_sent_from,
    still_asked,
    went_down,
)
from tests._cards import tick_the_purchases
from tests._events import all_events, event, event_of, shown
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at
# Pylint: ``unused-import`` -- a fixture is used by its name, which pylint does not follow.
from tests.test_services.test_a_cards_balance_is_saved_with_its_ticks import (  # pylint: disable=unused-import
    _bought,
    _buy,
    _last_balance,
    _refusal,
    _save,
    _the_card,
    _the_payoff,
    _ticked,
)
from tests.test_services.test_card_bill_counts_from_its_date import (
    _envelope,
    _swipe,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _true_up,
)
from tests.test_services.test_card_payment_price import _one_off

_JAN_5 = date(2026, 1, 5)
_JAN_21 = date(2026, 1, 21)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_FEB_5 = date(2026, 2, 5)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)
_FEB_27 = date(2026, 2, 27)


@pytest.fixture(name="on_feb_10", autouse=True)
def _on_feb_10():
    """Today is Feb 10."""
    with _held_at(_FEB_10):
        yield


@pytest.fixture(name="ends_at")
def _ends_at(seed_user, card):
    """What checking holds once the card is paid off."""
    def read():
        db.session.expire_all()
        checking, held = _balances(seed_user, card, _FEB_10, _FEB_27)
        assert held == Decimal("0.00"), "the card is paid off"
        return checking
    return read


def _yes(payment, sent, on):
    """Yes to *payment*, *sent* on *on*."""
    return {payment.transfer_id: PaymentAnswer(
        payment.shown, True, on, amount=Decimal(sent),
    )}


def _asked(payment):
    """``(the day it is planned for, set to pay, filled in with)``."""
    return payment.dated, payment.amount, payment.yes.sent


@pytest.fixture(name="refunded")
def _refunded(card, bought):
    """$220.00 typed for Jan 28 and $600.00 said to be in it, which leaves the refund's $30.00."""
    with _held_at(_JAN_29):
        ticked = _ticked(*bought)
        refused = _refusal(card, "220.00", ticked=ticked)
        assert refused.asked.lower_by == Decimal("630.00")
        (payment,) = refused.payments
        _save(card, "220.00", ticked=ticked, answers=_yes(payment, "600.00", _JAN_27))


@pytest.mark.usefixtures("refunded")
class TestTheNextPayment:
    """Jan 28's balance is $30.00 lower than the records, which Feb 13's payment cannot be."""

    def test_it_is_filled_in_with_what_was_sent(self, card, payoff, ends_at):
        """$220.00 owed since Jan 28 and $0.00 typed: $220.00, all it was set to pay."""
        refused = _refusal(card, "0.00", _FEB_10)

        assert (refused.asked.lower_by, refused.asked.carried) == (Decimal("220.00"), False)
        (payment,) = refused.payments
        assert _asked(payment) == (_FEB_13, Decimal("220.00"), Decimal("220.00"))
        _save(card, "0.00", _FEB_10, answers=_yes(payment, payment.yes.sent, _FEB_10))
        assert event_of(_row_of(payoff, _FEB_13)).amount == Decimal("220.00")
        assert ends_at() == Decimal("180.00")

    def test_beside_a_purchase_since(self, seed_user, seed_periods, card, ends_at):
        """$100.00 bought Feb 5 and $100.00 typed: still $220.00, of the $320.00 it was to pay.

        1,000 - 600 - 220 - 100 = $80.00.
        """
        _swipe(
            seed_user, _envelope(seed_user, seed_periods[2], "100.00"), card, "100.00", _FEB_5,
        )
        bought = max(event.ref for event in all_events() if event.ref is not None)
        ticked = _ticked(bought)
        refused = _refusal(card, "100.00", _FEB_10, ticked=ticked)

        assert refused.asked.lower_by == Decimal("220.00")
        (payment,) = refused.payments
        assert _asked(payment) == (_FEB_13, Decimal("320.00"), Decimal("220.00"))
        _save(
            card, "100.00", _FEB_10, ticked=ticked,
            answers=_yes(payment, payment.yes.sent, _FEB_10),
        )
        assert ends_at() == Decimal("80.00")

    def test_a_balance_the_records_explain_asks_nothing(self, card, payoff, ends_at):
        """$220.00 typed again and nothing sent: 1,000 - 600 - 220 = $180.00."""
        _save(card, "220.00", _FEB_10)

        assert ends_at() == Decimal("180.00")
        assert not self._asked_in_the_popup(card, payoff).decides, "Paid is one click"

    def test_marking_it_paid_asks_the_same(self, card, payoff):
        """The payment's popup: $220.00 lower, all it was set to pay; and again after his No."""
        _true_up(card, "0.00", _FEB_10)
        first = self._asked_in_the_popup(card, payoff)
        assert (first.already_in, first.drop.lower_by, first.drop.set_to_pay) == (
            None, Decimal("220.00"), Decimal("220.00"),
        )

        payment = _row_of(payoff, _FEB_13)
        transfer_service.update_transfer(
            payment.id, payment.user_id, balance_answer=first.answer(False),
        )
        db.session.commit()

        assert _open(card) is None
        again = self._asked_in_the_popup(card, payoff)
        assert (again.already_in, again.drop) == (False, first.drop)

    @staticmethod
    def _asked_in_the_popup(card, payoff):
        """What Feb 13's payment asks in its popup, read afresh."""
        db.session.expire_all()
        return balance_question(
            _row_of(payoff, _FEB_13), BalanceContext.build(card.user_id),
        )


def test_a_payment_moved_to_where_a_balance_could_hold_it_asks_first(card, payoff, bought):
    """Feb 13's could not be in Jan 28's balance; dated Feb 10 as it is marked Paid, it could.

    Jan 28's $250.00 is $600.00 lower, so the new date is saved first and the question asked.
    """
    _true_up(card, "250.00", _JAN_28)
    tick_the_purchases(card)
    payment = _row_of(payoff, _FEB_13)
    assert len(bought) == 2
    assert balance_question(payment, BalanceContext.build(card.user_id)) is None

    with pytest.raises(AnswerRefused, match="Save the change by itself, then press Paid"):
        transfer_service.update_transfer(
            payment.id, payment.user_id, due_date=_FEB_10, balance_answer=None,
            status_id=ref_cache.status_id(StatusEnum.DONE),
        )


def _open(card):
    """What *card*'s page asks, read afresh, or ``None``."""
    db.session.expire_all()
    return still_asked(card, BalanceContext.build(card.user_id))


def _went_down(card, closed_on):
    """``(how much, the day)`` *card*'s balances since *closed_on* are lower by, or ``None``."""
    db.session.expire_all()
    down = went_down(card, closed_on, BalanceContext.build(card.user_id))
    return None if down is None else (down.by, down.on)


@pytest.fixture(name="both_sent")
def _both_sent(seed_user, seed_periods, card, bought):
    """Neither payment asked about: an import then shows what was bought by each balance.

    Jan 28's $220.00 is 850 - 220 = $630.00 lower.  $300.00 is bought Feb 5, and Feb 10's
    $300.00 is 220 + 300 - 300 = $220.00 lower.
    """
    _true_up(card, "220.00", _JAN_28)
    _swipe(
        seed_user, _envelope(seed_user, seed_periods[2], "300.00"), card, "300.00", _FEB_5,
    )
    _true_up(card, "300.00", _FEB_10)
    since = max(event.ref for event in all_events() if event.ref is not None)
    for purchase, day in zip((*bought, since), (_JAN_21, _JAN_28, _FEB_5), strict=True):
        what = event(purchase)
        shown(what, -what.amount, day, account=card)
    db.session.commit()


@pytest.mark.usefixtures("both_sent")
class TestTwoSentBeforeEitherIsAsked:
    """$850.00 unexplained in all: Jan 30's $600.00, the refund's $30.00 and Feb 13's $220.00."""

    @pytest.mark.parametrize(("said", "left"), [
        # 850 - 600 = $250.00 is left, and Feb 13's can be the $220.00 since Jan 28.
        pytest.param("600.00", "220.00", id="its_own"),
        # 850 - 700 = $150.00 is left, less than that.
        pytest.param("700.00", "150.00", id="no_more_than_is_left"),
    ])
    def test_what_the_second_is_filled_in_with(self, card, said, left):
        """Jan 30's was set to pay the $850.00 of January, and Feb 13's the $300.00 since."""
        asked = _open(card)
        assert (asked.lower_by, asked.carried) == (Decimal("850.00"), True)
        (first,) = asked.asks({})
        assert _asked(first) == (_JAN_30, Decimal("850.00"), Decimal("850.00"))

        _first, second = asked.asks(_yes(first, said, _JAN_27))

        assert _asked(second) == (_FEB_13, Decimal("300.00"), Decimal(left))

    @pytest.mark.parametrize(("sent_on", "lower_by"), [
        # In Jan 28's balance, which leaves the refund's $30.00 there: Feb 13's is $220.00.
        pytest.param(_JAN_27, "220.00", id="in_the_balance_it_lowered"),
        # After Jan 28's balance, which it lowered: 850 - 600 is one difference again.
        pytest.param(_JAN_30, "250.00", id="recorded_after_it"),
    ])
    def test_the_second_still_asks_once_the_first_is_paid(
        self, card, payoff, sent_on, lower_by,
    ):
        """The first answered by itself in its popup: what is left is asked about, never lost."""
        first = _row_of(payoff, _JAN_30)

        transfer_service.update_transfer(
            first.id, first.user_id, balance_answer=BalanceAnswer(
                _last_balance(card), True, filled_in=Decimal("850.00"), sent_on=sent_on,
                amount=Decimal("600.00"),
            ),
        )
        db.session.commit()

        asked = _open(card)
        assert asked.lower_by == Decimal(lower_by)
        (second,) = asked.asks({})
        assert (second.dated, second.yes.sent) == (_FEB_13, Decimal(lower_by))


def test_one_he_said_no_about_is_asked_about_later_balances_alone(
    seed_user, seed_periods, card, payoff, bought,
):
    """Jan 28's $600.00 was not this payment, by his No; Feb 10's 250 - 100 = $150.00 can be.

    A $50.00 payment planned for Feb 5 has no answer yet, so the No closes nothing.  It comes
    off what Jan 30's was set to pay since: 250 - 50 = $200.00.  Under checking, the grid
    says 150 + 50 = $200.00 may be sent.
    """
    extra = _one_off(seed_user, card, seed_periods[2], "50.00", _FEB_5)
    _true_up(card, "250.00", _JAN_28)
    tick_the_purchases(card)
    first = _row_of(payoff, _JAN_30)
    said_no = next(
        payment for payment in _open(card).in_turn if payment.transfer_id == first.id
    )
    transfer_service.update_transfer(
        first.id, first.user_id, balance_answer=BalanceAnswer(
            _last_balance(card), False, filled_in=said_no.yes.sent,
        ),
    )
    db.session.commit()
    assert len(bought) == 2
    _true_up(card, "100.00", _FEB_10)

    asked = {payment.transfer_id: _asked(payment) for payment in _open(card).in_turn}

    assert asked[first.id] == (_JAN_30, Decimal("200.00"), Decimal("150.00"))
    assert asked[extra.id] == (_FEB_5, Decimal("50.00"), None)
    assert may_be_sent_from(
        seed_user["account"], BalanceContext.build(card.user_id),
    ) == (MayBeSent(card.id, card.name, Decimal("200.00")),)


class TestWhatThePageSaysWentDown:
    """With no payment to ask about, the page says what the balances since a close lack."""

    @pytest.mark.usefixtures("refunded")
    def test_what_a_yes_leaves(self, card):
        """The refund's $30.00, on Jan 28, until the statement of Feb 5 closes."""
        assert _open(card) is None
        assert _went_down(card, _JAN_5) == (Decimal("30.00"), _JAN_28)
        assert _went_down(card, _FEB_5) is None

    @pytest.mark.usefixtures("refunded")
    def test_a_balance_since_the_close_is_counted_by_itself(self, card):
        """$210.00 typed for Feb 10 after another $10.00 back: $10.00, not $40.00."""
        _true_up(card, "210.00", _FEB_10)

        assert _went_down(card, _FEB_5) == (Decimal("10.00"), _FEB_10)
        assert _went_down(card, _JAN_5) == (Decimal("40.00"), _FEB_10)

    @pytest.mark.usefixtures("refunded")
    def test_a_balance_dated_on_the_close_is_in_that_statement(self, card):
        """Jan 28's own statement holds it, as ruling#4159 counts one."""
        assert _went_down(card, _JAN_28) is None
        assert _went_down(card, _JAN_27) == (Decimal("30.00"), _JAN_28)

    def test_nothing_once_he_said_no(self, card, bought):
        """$630.00 lower, and not that payment: recording one is not what is missing."""
        ticked = _ticked(*bought)
        refused = _refusal(card, "220.00", ticked=ticked)
        (payment,) = refused.payments
        _save(card, "220.00", ticked=ticked, answers={
            payment.transfer_id: PaymentAnswer(payment.shown, False),
        })

        assert _open(card) is None
        assert _went_down(card, _JAN_5) is None
