"""
Shekel Budget App -- "no payment explains this" is kept with the balance it is about

step#7183, task#7213.  A card's balance typed lower than its records come to is asked about, one
automatic payment at a time.  A No says that payment is not in the balance, and is kept on the
payment.  With no other left to ask about, something else brought the card down, and that is kept
beside the balance (:class:`~app.models.unexplained_drop_answer.UnexplainedDropAnswer`).

**The example.**  $200.00 owed, typed for Jan 17; $400.00 bought Jan 20 and $250.00 on Jan 27;
$250.00 typed for Jan 28, and both purchases ticked after it.  The records come to $850.00, so
$600.00 is unexplained, and Jan 30's payment, set to pay $850.00, is asked about.

**The failing control**, measured at 9f48390ef, where the one was read off the other: $300.00
typed over that payment after a No brought the $600.00 back, on a page with nothing to answer.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.transfer import Transfer
from app.models.unexplained_drop_answer import UnexplainedDropAnswer
from app.services import cash_ledger, transfer_service
from app.services.balance_at import BalanceContext
from app.services.cash_anchor_service import answer_for_the_last_balance
from app.services.transfer_service import (
    BalanceAnswer,
    PaymentAnswer,
    still_asked,
    went_down,
)
from tests._card_charges import groceries_envelope, swipe_card
from tests._card_payments import one_off_payment, payday_payoff
from tests._card_terms import a_visa
from tests._cards import tick_the_purchases
from tests._empty import EMPTY_LIST
from tests._events import transferred
from tests._held_clock import held_at
from tests._recurring_items import row_answering
from tests._typed_balances import true_up_card

_JAN_5 = date(2026, 1, 5)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_20 = date(2026, 1, 20)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)


@pytest.fixture(name="on_jan_29", autouse=True)
def _on_jan_29():
    """Today is Jan 29."""
    with held_at(_JAN_29):
        yield


@pytest.fixture(name="card")
def _the_card(seed_user):
    """A card owing nothing."""
    return a_visa(seed_user)


@pytest.fixture(name="payoff")
def _the_payoff(seed_user, seed_periods, card):
    """The payoff of everything owed, one each payday of the schedule."""
    assert seed_periods[1].start_date == _JAN_16, "the example's paydays"
    return payday_payoff(seed_user, card)


@pytest.fixture(name="lower")
def _lower(seed_user, seed_periods, card, payoff):
    """The example, its $600.00 unexplained and nobody asked; Jan 30's payment."""
    true_up_card(card, "200.00", _JAN_17)
    envelope = groceries_envelope(seed_user, seed_periods[1], "650.00")
    swipe_card(seed_user, envelope, card, "400.00", _JAN_20)
    swipe_card(seed_user, envelope, card, "250.00", _JAN_27)
    true_up_card(card, "250.00", _JAN_28)
    tick_the_purchases(card)
    return row_answering(payoff, _JAN_30)


@pytest.fixture(name="lower_by_two")
def _lower_by_two(seed_user, seed_periods, card, payoff):
    """$500.00 bought Jan 5 and $800.00 Jan 20, then $0.00 typed for Jan 28; the two payments.

    The records come to $1,300.00.  Jan 16's payment was set to pay the $500.00 owed by then,
    and Jan 30's the 1,300 - 500 = $800.00 bought since.
    """
    for period, amount, day in ((0, "500.00", _JAN_5), (1, "800.00", _JAN_20)):
        swipe_card(
            seed_user, groceries_envelope(seed_user, seed_periods[period], amount), card, amount,
            day,
        )
    true_up_card(card, "0.00", _JAN_28)
    tick_the_purchases(card)
    return row_answering(payoff, _JAN_16), row_answering(payoff, _JAN_30)


def _open(card):
    """What the card's last balance still leaves to ask, read afresh, or ``None``."""
    db.session.expire_all()
    return still_asked(card, BalanceContext.build(card.user_id))


def _kept(card):
    """The balances of *card* he has said no payment explains, by their figure owed."""
    figures = {
        fact.anchor_id: -fact.anchor_balance for fact in cash_ledger.cash_anchor_facts(card.id)
    }
    return [
        figures[row.anchor_id]
        for row in db.session.query(UnexplainedDropAnswer).filter_by(account_id=card.id)
    ]


def _answer(card, *said):
    """Answer the question on *card*'s page about each payment asked about, in turn.

    *said* is what was sent on Jan 27, or ``None`` for a No.
    """
    answers, asked = {}, _open(card)
    for sent in said:
        payment = asked.asks(answers)[-1]
        assert payment.transfer_id not in answers, "one payment after another"
        answers[payment.transfer_id] = PaymentAnswer(payment.shown, False) if sent is None else (
            PaymentAnswer(payment.shown, True, _JAN_27, amount=Decimal(sent))
        )
    last = cash_ledger.cash_anchor_facts(card.id)[-1]
    answer_for_the_last_balance(card, last.anchor_id, answers)


def _type_over(payment):
    """Type $300.00 over *payment*, as its popup saves it."""
    transfer_service.update_transfer(
        payment.id, payment.user_id,
        amount_ownership=AmountOwnership.own(Decimal("300.00")), is_override=True,
    )
    db.session.commit()


def _cancel(payment):
    """Cancel *payment*."""
    transfer_service.update_transfer(
        payment.id, payment.user_id, status_id=ref_cache.status_id(StatusEnum.CANCELLED),
    )
    db.session.commit()


def _delete(payment):
    """Take *payment* off the grid."""
    transfer_service.hide_transfer(payment.id, payment.user_id)
    db.session.commit()


class TestWhateverBecomesOfThePayment:
    """He said No about the $600.00: a refund.  Nothing done to the payment asks again."""

    @pytest.mark.parametrize("acts", [
        pytest.param((), id="nothing"),
        pytest.param((_type_over,), id="typed_over"),
        pytest.param((_type_over, transferred), id="typed_over_and_paid"),
        pytest.param((transferred,), id="paid"),
        pytest.param((_cancel,), id="cancelled"),
        pytest.param((_delete,), id="deleted"),
    ])
    def test_it_is_not_asked_again(self, card, lower, acts):
        """The one answer is kept with the $250.00 typed, and the page has nothing to say."""
        assert _open(card).lower_by == Decimal("600.00")
        _answer(card, None)
        assert _open(card) is None

        for act in acts:
            act(db.session.get_one(Transfer, lower.id))

        assert _open(card) is None
        assert _kept(card) == [Decimal("250.00")]


@pytest.mark.usefixtures("lower_by_two")
class TestTwoPaymentsItCouldBe:
    """$1,300.00 unexplained, $500.00 and $800.00 planned."""

    @pytest.mark.parametrize(("said", "kept"), [
        pytest.param((None, None), True, id="neither_was_sent"),
        # 1,300 - 500 = $800.00 is left, and he says Jan 30's is not it.
        pytest.param(("500.00", None), True, id="only_the_first"),
        # 1,300 - 800 = $500.00 is left, and Jan 16's is not it.
        pytest.param((None, "800.00"), True, id="only_the_second"),
        # Nothing is left for something else to explain.
        pytest.param((None, "1300.00"), False, id="the_second_was_all_of_it"),
        pytest.param(("500.00", "800.00"), False, id="both"),
    ])
    def test_it_is_kept_where_a_no_leaves_something_unexplained(self, card, said, kept):
        """Nothing is asked again either way; it is kept only where something else is left."""
        _answer(card, *said)

        assert _open(card) is None
        assert _kept(card) == ([Decimal("0.00")] if kept else [])


def test_a_yes_takes_it_back(card, lower):
    """No, then the payment is marked Paid for the $250.00 it asks, and he says it was in it.

    Something he sent was in that balance after all, and 600 - 250 = $350.00 is unexplained.
    There is no other payment to ask about, so the card's page says it went down.
    """
    _answer(card, None)
    transferred(lower, on=_JAN_28)
    assert _open(card) is None
    last = cash_ledger.cash_anchor_facts(card.id)[-1]

    transfer_service.update_transfer(
        lower.id, lower.user_id, balance_answer=BalanceAnswer(last.anchor_id, already_in=True),
    )
    db.session.commit()

    assert not _kept(card)
    assert _open(card) is None
    assert went_down(
        card, _JAN_5, BalanceContext.build(card.user_id),
    ).by == Decimal("350.00")


def test_a_no_about_an_extra_payment_leaves_the_rest_unexplained(
    seed_user, seed_periods, card, lower,
):
    """$600.00 lower, Jan 30's payment cancelled unasked, and $50.00 typed for Jan 30 beside it.

    The $50.00 is not in the balance.  That says nothing of the $600.00, which only an answer
    about a payment the card works out does, so no answer is kept.
    """
    _cancel(lower)
    extra = one_off_payment(seed_user, card, seed_periods[2], "50.00", _JAN_30)
    last = cash_ledger.cash_anchor_facts(card.id)[-1]

    transfer_service.update_transfer(
        extra.id, extra.user_id, balance_answer=BalanceAnswer(last.anchor_id, already_in=False),
    )
    db.session.commit()

    assert extra.after_balance_id == last.anchor_id
    assert _kept(card) == EMPTY_LIST


def test_a_no_about_an_extra_payment_keeps_nothing(seed_user, seed_periods, card, payoff):
    """$50.00 planned for Jan 30 beside $100.00 owed, typed as $100.00: it is not in it.

    The balance is no lower than the records, so nothing is said of what lowered it.
    """
    assert row_answering(payoff, _JAN_30) is not None
    swipe_card(
        seed_user, groceries_envelope(seed_user, seed_periods[1], "100.00"), card, "100.00",
        _JAN_20,
    )
    extra = one_off_payment(seed_user, card, seed_periods[2], "50.00", _JAN_30)
    true_up_card(card, "100.00", _JAN_28)
    last = cash_ledger.cash_anchor_facts(card.id)[-1]

    transfer_service.update_transfer(
        extra.id, extra.user_id, balance_answer=BalanceAnswer(last.anchor_id, already_in=False),
    )
    db.session.commit()

    assert extra.after_balance_id == last.anchor_id
    assert not _kept(card)
