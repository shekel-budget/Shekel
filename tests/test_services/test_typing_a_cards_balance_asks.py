"""
Shekel Budget App -- typing a card's balance asks about each unpaid payment it could hold

**ruling#6503** and **ruling#6516** (developer 2026-12-23), task#6703.  A card's website drops as
soon as he pays, so a balance typed while a payment is unpaid in the app may count it or not, and
only he knows.  The balance's own save asks, and stores the balance and every answer together or
not at all.

**Worked, extra payment** (ruling#6503).  Checking holds $2,000.00, $200.00 is planned for Jan 5,
and $800.00 is typed for the card on Jan 10.  The payoff is on payday, Jan 16:

* **Yes**, sent: the $800.00 counts it.  The payoff asks $800.00; checking ends at
  2,000 - 200 - 800 = $1,000.00.
* **No**: it comes off after.  The payoff asks 800 - 200 = $600.00; checking ends at
  2,000 - 200 - 600 = $1,200.00.

**Worked, payoff typed over** (ruling#6516).  Checking holds $1,000.00, the card owes $800.00 and
$300.00 is typed over the Jan 16 payoff.  Balance typed on Jan 17, checking ends at $200.00 both
ways: $800.00 and No leaves 800 - 300 = $500.00 for Jan 30; $500.00 and Yes leaves $500.00.

**The failing control** is the save as it was: it asked nobody, and an unpaid payment read as
inside the balance or outside it whichever was true.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transfer import Transfer
from app.services import cash_ledger, reconcile_service, transfer_service
from app.services.anchor_service import AnchorTrueUpOutcome
from app.services.cash_anchor_service import Told, apply_anchor_true_up
from app.services.transfer_service import (
    PaymentAnswer,
    PaymentAsked,
    PaymentsUnanswered,
    PayingQuestion,
    YesAsks,
)
from app.utils.balance_predicates import is_projected
from tests._card_charges import plan_charge
from tests._card_payments import (
    cancel_payment,
    checking_and_card,
    one_off_payment,
    payday_payoff,
    type_over_payment,
)
from tests._card_terms import a_visa
from tests._events import BankDay, HowKnown, Side, event_of, side_on
from tests._reconcile_ticks import panel_of
from tests._test_helpers import create_account_via_service, restate_opening_equity
from tests._typed_balances import balance_it_is_not_in
from tests.test_routes.test_card_repeating_row_moved import _reads, _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at

_JAN_2 = date(2026, 1, 2)
_JAN_3 = date(2026, 1, 3)
_JAN_4 = date(2026, 1, 4)
_JAN_5 = date(2026, 1, 5)
_JAN_6 = date(2026, 1, 6)
_JAN_10 = date(2026, 1, 10)
_JAN_11 = date(2026, 1, 11)
_JAN_14 = date(2026, 1, 14)
_JAN_15 = date(2026, 1, 15)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_30 = date(2026, 1, 30)

_UNANSWERED = "Nothing was saved. Say whether each payment is already in this balance."
_CHANGED = (
    "Nothing was saved: this page was out of date. A payment it asked about has changed since."
)

#: An answer: whether it is in the balance, and the day it was sent.
_NO = (False, None)


def _yes(sent_on):
    """In the balance, sent on *sent_on*."""
    return True, sent_on


@pytest.fixture(name="card")
def _the_card(seed_user):
    """A card owing nothing."""
    return a_visa(seed_user)


@pytest.fixture(name="extra")
def _the_extra_payment(seed_user, seed_periods, card):
    """$200.00 from checking to the card, planned for Jan 5."""
    return one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)


@pytest.fixture(name="on_jan_10")
def _on_jan_10():
    """Today is Jan 10."""
    with _held_at(_JAN_10):
        yield


@pytest.fixture(name="on_jan_17")
def _on_jan_17():
    """Today is Jan 17."""
    with _held_at(_JAN_17):
        yield


def _save(card, owes, on, answers=None):
    """Save *owes* as the card's balance for *on*, as its form does, and re-read everything."""
    try:
        return apply_anchor_true_up(
            account=card, new_balance=-Decimal(owes), observed_on=on,
            told=Told(answers=answers or {}),
        )
    finally:
        db.session.expire_all()


def _refusal(card, owes, on, answers=None):
    """Save as :func:`_save`, expecting the refusal, which stored no balance."""
    before = _stored(card)
    with pytest.raises(PaymentsUnanswered) as refused:
        _save(card, owes, on, answers)
    assert _stored(card) == before
    return refused.value


def _stored(card):
    """Every balance stored for *card*, oldest first: ``(day, what it says is owed)``."""
    return [
        (row.observed_on, -row.anchor_balance)
        for row in db.session.query(AccountAnchorHistory)
        .filter_by(account_id=card.id)
        .order_by(AccountAnchorHistory.observed_on, AccountAnchorHistory.id)
    ]


def _answers(refusal, **said):
    """Answer the payments *refusal* asked about, by name: ``{transfer id: the answer}``."""
    return {
        payment.transfer_id: PaymentAnswer(payment.shown, *said[f"of_{payment.transfer_id}"])
        for payment in refusal.payments
        if f"of_{payment.transfer_id}" in said
    }


def _asked_then(card, owes, on, said):
    """Save, read what is asked, and save again with *said*, ``{payment: its answer}``."""
    asked = _refusal(card, owes, on)
    assert {payment.transfer_id for payment in asked.payments} == {row.id for row in said}
    return _save(card, owes, on, _answers(
        asked, **{f"of_{row.id}": answer for row, answer in said.items()},
    ))


def _balance_for(card, on):
    """The id of the balance that stands for the card on *on*."""
    return cash_ledger.governing_anchor_on(card.id, on).anchor_id


def _ends_at(seed_user, card, as_of, on=_JAN_30):
    """``(checking, what the card owes)`` at the end of *on*, read on *as_of*."""
    checking, held = checking_and_card(seed_user, card, as_of, on)
    return checking, -held


class TestBothExamples:
    """The figures he was shown when he ruled, on the card and on checking."""

    @pytest.mark.usefixtures("on_jan_10")
    @pytest.mark.parametrize("answer, payoff_asks, checking", [
        (_yes(_JAN_5), "800.00", "1000.00"),
        (_NO, "600.00", "1200.00"),
    ])
    def test_an_extra_payment(self, seed_user, card, extra, answer, payoff_asks, checking):
        """ruling#6503: $1,000.00 where it was sent, $1,200.00 where it never was."""
        restate_opening_equity(db.session, seed_user["account"], Decimal("2000.00"))
        payoff = payday_payoff(seed_user, card)

        report = _asked_then(card, "800.00", _JAN_10, {extra: answer})

        assert report.outcome is AnchorTrueUpOutcome.COMMITTED
        assert report.governing_after.balance == Decimal("-800.00")
        assert _reads(_row_of(payoff, _JAN_16), _JAN_10) == Decimal(payoff_asks)
        assert _ends_at(seed_user, card, _JAN_10) == (Decimal(checking), Decimal("0.00"))

    @pytest.mark.usefixtures("on_jan_17")
    @pytest.mark.parametrize("owes, answer", [
        ("800.00", _NO),
        ("500.00", _yes(_JAN_16)),
    ])
    def test_a_payoff_typed_over(self, seed_user, seed_periods, card, owes, answer):
        """ruling#6516: Jan 30 asks $500.00 and checking ends at 1,000 - 300 - 500 = $200.00."""
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        payoff = payday_payoff(seed_user, card)
        typed_over = _row_of(payoff, _JAN_16)
        type_over_payment(typed_over, "300.00")

        _asked_then(card, owes, _JAN_17, {typed_over: answer})

        assert _reads(_row_of(payoff, _JAN_30), _JAN_17) == Decimal("500.00")
        assert _ends_at(seed_user, card, _JAN_17) == (Decimal("200.00"), Decimal("0.00"))


class TestWhatIsAsked:
    """Which payments, and what a page is given to ask with."""

    @pytest.mark.usefixtures("on_jan_10")
    def test_the_question_carries_the_payment(self, seed_user, card, extra):
        """The payment by name, its amount and date, where it leaves, and the day a Yes holds.

        And the last balance typed for checking, which a Yes goes on to ask about
        (**ruling#6763**).
        """
        asked = _refusal(card, "800.00", _JAN_10)

        assert (asked.facts, asked.about) == (_UNANSWERED, None)
        assert asked.payments == (PaymentAsked(
            transfer_id=extra.id, version_id=extra.version_id, name="Extra to the Visa",
            amount=Decimal("200.00"), dated=_JAN_5, paid_from="Checking",
            yes=YesAsks(sent_on=_JAN_5, paying=PayingQuestion(
                account_name="Checking", typed=Decimal("1000.00"),
                balance=cash_ledger.cash_anchor_facts(seed_user["account"].id)[-1],
                already_out=None,
            ), sent=None),
        ),)

    @pytest.mark.usefixtures("on_jan_10")
    def test_every_payment_oldest_first(self, seed_user, seed_periods, card, extra):
        """$50.00 for Jan 4, the $200.00 for Jan 5 and $70.00 for Jan 11, still to come.

        ruling#7165: the one for Jan 30 is past the paycheck after Jan 10's.
        """
        earlier = one_off_payment(seed_user, card, seed_periods[0], "50.00", _JAN_4)
        later = one_off_payment(seed_user, card, seed_periods[0], "70.00", _JAN_11)
        one_off_payment(seed_user, card, seed_periods[2], "90.00", _JAN_30)

        asked = _refusal(card, "800.00", _JAN_10)

        assert [(payment.transfer_id, payment.amount) for payment in asked.payments] == [
            (earlier.id, Decimal("50.00")), (extra.id, Decimal("200.00")),
            (later.id, Decimal("70.00")),
        ]

    @pytest.mark.usefixtures("on_jan_17")
    def test_a_payoff_is_not_asked_about_at_what_the_records_say(
        self, seed_user, seed_periods, card,
    ):
        """$800.00 typed, which the records come to: nothing says the payoff was sent.

        Typed lower, it is asked about (``test_a_payment_sent_early_asks``).
        """
        plan_charge(seed_user, card, seed_periods[0], "800.00", _JAN_3)
        payday_payoff(seed_user, card)

        assert _save(card, "800.00", _JAN_17).outcome is AnchorTrueUpOutcome.COMMITTED

    @pytest.mark.usefixtures("on_jan_10")
    @pytest.mark.parametrize("gone", ["cancelled", "deleted", "paid"])
    def test_a_payment_no_longer_unpaid_is_not_asked_about(self, card, extra, gone):
        """Nothing is left to ask: it never left, or its own day says where it is."""
        if gone == "cancelled":
            cancel_payment(extra)
        elif gone == "deleted":
            transfer_service.delete_transfer(extra.id, extra.user_id)
        else:
            transfer_service.settle_transfer(extra.id, extra.user_id)
        db.session.commit()

        assert _save(card, "800.00", _JAN_10).outcome is AnchorTrueUpOutcome.COMMITTED

    @pytest.mark.usefixtures("on_jan_10")
    def test_only_a_cards_balance_asks(self, seed_user, seed_periods):
        """$200.00 from checking to savings: each one's own list asks what its bank has taken."""
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings",
            anchor_balance=Decimal("700.00"), observed_on=_JAN_2,
        )
        row = one_off_payment(seed_user, savings, seed_periods[0], "200.00", _JAN_5)

        for account in (seed_user["account"], savings):
            report = apply_anchor_true_up(
                account=account, new_balance=Decimal("2000.00"), observed_on=_JAN_10,
            )
            assert report.outcome is AnchorTrueUpOutcome.COMMITTED
        db.session.refresh(row)
        assert is_projected(row)

    @pytest.mark.usefixtures("on_jan_10")
    def test_the_day_the_cards_records_start(self, seed_user, seed_periods):
        """The first balance put right the same day has the payment on his word, and no day."""
        card = create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa",
            anchor_balance=Decimal("-700.00"), observed_on=_JAN_5,
        )
        db.session.commit()
        row = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_4)

        _asked_then(card, "800.00", _JAN_5, {row: _yes(_JAN_5)})

        assert side_on(event_of(row), card).in_balance_id == _balance_for(card, _JAN_5)
        assert _ends_at(seed_user, card, _JAN_10)[1] == Decimal("800.00")


class TestWhatIsRecorded:
    """Yes is Paid on both accounts, shown by this balance; No names this balance."""

    @pytest.mark.usefixtures("on_jan_10")
    def test_yes(self, seed_user, card, extra):
        """Paid on Jan 6, the day he gives, on both sides, and not asked about on the list."""
        _asked_then(card, "800.00", _JAN_10, {extra: _yes(_JAN_6)})

        balance = _balance_for(card, _JAN_10)
        assert event_of(extra).sides == (
            Side(seed_user["account"].id, None, BankDay(_JAN_6, HowKnown.OWNER)),
            Side(card.id, balance, BankDay(_JAN_6, HowKnown.BALANCE)),
        )
        paid = db.session.get(Transfer, extra.id)
        assert (paid.status_id, balance_it_is_not_in(paid, card)) == (
            ref_cache.status_id(StatusEnum.DONE), None,
        )
        assert reconcile_service.marked_payments(
            panel_of(seed_user, card),
        ) == reconcile_service.MarkedPayments()

    @pytest.mark.usefixtures("on_jan_10")
    def test_no(self, card, extra):
        """Still unpaid, and known not to be in this balance."""
        _asked_then(card, "800.00", _JAN_10, {extra: _NO})

        assert is_projected(extra)
        assert extra.after_balance_id == _balance_for(card, _JAN_10)


@pytest.mark.usefixtures("on_jan_17")
class TestTheNextBalance:
    """$800.00 on Jan 10 without the $200.00, then $600.00 on Jan 15, its paycheck's last day."""

    @pytest.fixture(name="first")
    def _not_in_the_first(self, card, extra):
        """The Jan 10 balance, which the payment is not in."""
        _asked_then(card, "800.00", _JAN_10, {extra: _NO})
        return _balance_for(card, _JAN_10)

    def test_it_asks_again_and_yes_keeps_the_first_answer(
        self, seed_user, card, extra, first,
    ):
        """Filled in with Jan 10: $800.00 was read, then 800 - 200 = $600.00, as Jan 15 says."""
        asked = _refusal(card, "600.00", _JAN_15)
        assert [payment.yes.sent_on for payment in asked.payments] == [_JAN_10]

        _asked_then(card, "600.00", _JAN_15, {extra: _yes(_JAN_10)})

        assert balance_it_is_not_in(extra, card) == first
        assert _ends_at(seed_user, card, _JAN_17, _JAN_14)[1] == Decimal("600.00")
        assert _ends_at(seed_user, card, _JAN_17, _JAN_15)[1] == Decimal("600.00")

    def test_an_earlier_day_ends_the_first_answer(self, seed_user, card, extra, first):
        """Sent Jan 6: Jan 10's $800.00 had already dropped, so it reads $800.00 to Jan 14."""
        assert extra.after_balance_id == first

        _asked_then(card, "600.00", _JAN_15, {extra: _yes(_JAN_6)})

        assert balance_it_is_not_in(extra, card) is None
        assert _ends_at(seed_user, card, _JAN_17, _JAN_14)[1] == Decimal("800.00")
        assert _ends_at(seed_user, card, _JAN_17, _JAN_15)[1] == Decimal("600.00")

    def test_no_again_names_the_second(self, seed_user, card, extra, first):
        """$800.00 on Jan 15 too: the $200.00 is still to come off, 800 - 200 = $600.00."""
        _asked_then(card, "800.00", _JAN_15, {extra: _NO})

        second = _balance_for(card, _JAN_15)
        assert second != first
        assert extra.after_balance_id == second
        assert _ends_at(seed_user, card, _JAN_17)[1] == Decimal("600.00")

    @pytest.mark.usefixtures("first")
    def test_a_yes_after_its_paycheck_is_filled_in_with_the_balances_day(self, card):
        """Its paycheck ended Jan 15: an old date could fall inside a checking balance since."""
        asked = _refusal(card, "600.00", _JAN_17)

        assert [payment.yes.sent_on for payment in asked.payments] == [_JAN_17]


class TestABalanceForAnEarlierDay:
    """$800.00 stands for Jan 17, and one is then typed for Jan 10."""

    @pytest.mark.usefixtures("on_jan_17")
    def test_a_payment_not_in_the_later_one_is_left_alone(self, card, extra):
        """Not in Jan 17's, so not in Jan 10's either: nothing is asked, the answer stands."""
        _asked_then(card, "800.00", _JAN_17, {extra: _NO})

        report = _save(card, "700.00", _JAN_10)

        assert report.outcome is AnchorTrueUpOutcome.COMMITTED
        assert report.governing_after == report.governing_before
        assert extra.after_balance_id == _balance_for(card, _JAN_17)

    @pytest.mark.usefixtures("on_jan_17")
    @pytest.mark.parametrize("answer, owed_jan_30", [
        (_yes(_JAN_5), "800.00"),
        (_NO, "600.00"),
    ])
    def test_a_payment_planned_since_is_asked_about(
        self, seed_user, seed_periods, card, answer, owed_jan_30,
    ):
        """In Jan 10's, so in Jan 17's $800.00 too; or still to come off, 800 - 200.

        The answer names Jan 10's balance, the one asked about, not the card's last.
        """
        _save(card, "800.00", _JAN_17)
        late = one_off_payment(seed_user, card, seed_periods[0], "200.00", _JAN_5)

        _asked_then(card, "700.00", _JAN_10, {late: answer})

        asked_of = _balance_for(card, _JAN_10)
        assert asked_of != _balance_for(card, _JAN_17)
        if answer[0]:
            assert side_on(event_of(late), card) == Side(
                card.id, asked_of, BankDay(_JAN_5, HowKnown.BALANCE),
            )
        else:
            assert (is_projected(late), late.after_balance_id) == (True, asked_of)
        assert _ends_at(seed_user, card, _JAN_17)[1] == Decimal(owed_jan_30)


@pytest.mark.usefixtures("on_jan_10")
class TestTheSameBalanceAgain:
    """$800.00 for Jan 10, typed when it already stands."""

    @pytest.fixture(name="answered")
    def _answered_no(self, card, extra):
        """The balance, the payment answered No about it."""
        _asked_then(card, "800.00", _JAN_10, {extra: _NO})
        return _balance_for(card, _JAN_10)

    def test_nothing_new_to_ask(self, card, extra, answered):
        """Asked nothing, and nothing is written."""
        version, stored = extra.version_id, _stored(card)

        assert _save(card, "800.00", _JAN_10).outcome is AnchorTrueUpOutcome.UNCHANGED

        assert (extra.after_balance_id, extra.version_id) == (answered, version)
        assert _stored(card) == stored

    def test_only_the_payment_added_since(self, seed_user, seed_periods, card, extra, answered):
        """$50.00 planned since is asked about alone, and answered on the same one balance."""
        added = one_off_payment(seed_user, card, seed_periods[0], "50.00", _JAN_6)
        stored = _stored(card)

        report = _asked_then(card, "800.00", _JAN_10, {added: _NO})

        assert report.outcome is AnchorTrueUpOutcome.COMMITTED
        assert _stored(card) == stored
        assert (extra.after_balance_id, added.after_balance_id) == (answered, answered)

    @pytest.mark.parametrize("answer", [_NO, _yes(_JAN_5)])
    def test_the_same_save_sent_twice(self, card, extra, answer):
        """The second finds what the first stored: a success that writes nothing."""
        said = _answers(_refusal(card, "800.00", _JAN_10), **{f"of_{extra.id}": answer})
        assert _save(card, "800.00", _JAN_10, said).outcome is AnchorTrueUpOutcome.COMMITTED
        version, stored = extra.version_id, _stored(card)

        assert _save(card, "800.00", _JAN_10, said).outcome is AnchorTrueUpOutcome.UNCHANGED

        assert extra.version_id == version
        assert _stored(card) == stored


class TestNothingIsSaved:
    """Every refusal leaves the balance, the payments and their answers as they were."""

    @pytest.mark.usefixtures("on_jan_10")
    def test_one_of_two_unanswered(self, seed_user, seed_periods, card, extra):
        """Both are named again, and the one answered is not recorded."""
        other = one_off_payment(seed_user, card, seed_periods[0], "50.00", _JAN_6)
        asked = _refusal(card, "800.00", _JAN_10)

        refused = _refusal(
            card, "800.00", _JAN_10, _answers(asked, **{f"of_{extra.id}": _yes(_JAN_5)}),
        )

        assert refused.facts == _UNANSWERED
        assert refused.payments == asked.payments
        assert is_projected(extra) and is_projected(other)

    @pytest.mark.usefixtures("on_jan_10")
    def test_an_amount_typed_over_since(self, card, extra):
        """A Yes about $200.00 is none about $500.00: asked again, with the new figure."""
        said = _answers(
            _refusal(card, "800.00", _JAN_10), **{f"of_{extra.id}": _yes(_JAN_5)},
        )
        type_over_payment(extra, "500.00")

        refused = _refusal(card, "800.00", _JAN_10, said)

        assert refused.facts == _CHANGED
        assert [payment.amount for payment in refused.payments] == [Decimal("500.00")]
        assert is_projected(extra)

    @pytest.mark.usefixtures("on_jan_10")
    @pytest.mark.parametrize("since", ["cancelled", "deleted", "paid"])
    @pytest.mark.parametrize("answer", [_NO, _yes(_JAN_5)])
    def test_a_payment_no_longer_unpaid(self, card, extra, since, answer):
        """Another tab cancelled it, deleted it, or marked it paid: refused, nothing to ask."""
        said = _answers(_refusal(card, "800.00", _JAN_10), **{f"of_{extra.id}": answer})
        if since == "cancelled":
            cancel_payment(extra)
        elif since == "deleted":
            transfer_service.delete_transfer(extra.id, extra.user_id)
        else:
            transfer_service.settle_transfer(extra.id, extra.user_id)
        db.session.commit()

        refused = _refusal(card, "800.00", _JAN_10, said)

        assert (refused.facts, refused.payments) == (_CHANGED, ())

    @pytest.mark.parametrize("already_in, sent_on", [_NO, _yes(_JAN_5)])
    @pytest.mark.usefixtures("on_jan_10")
    def test_another_cards_payment(
        self, seed_user, seed_periods, card, already_in, sent_on,
    ):
        """A payment into another card is none of this balance's."""
        other = create_account_via_service(
            seed_user, db.session, "Credit Card", "Mastercard",
            anchor_balance=Decimal("0.00"), observed_on=_JAN_2,
        )
        row = one_off_payment(seed_user, other, seed_periods[0], "200.00", _JAN_5)

        refused = _refusal(card, "800.00", _JAN_10, {
            row.id: PaymentAnswer(f"{row.version_id}-200.00", already_in, sent_on),
        })

        assert (refused.facts, refused.payments) == (_CHANGED, ())

    @pytest.mark.usefixtures("on_jan_17")
    @pytest.mark.parametrize("sent_on, says", [
        (None, "Nothing was saved. Say which day the payment already in the balance was sent."),
        (_JAN_11, (
            "Nothing was saved. A payment sent Jan 11 cannot be in the balance you typed for "
            "Jan 10. Give the day it was sent, or say it is not in it."
        )),
    ])
    def test_a_day_that_cannot_be(self, seed_user, seed_periods, card, extra, sent_on, says):
        """The refusal is of that payment, and the other's No is not kept either."""
        other = one_off_payment(seed_user, card, seed_periods[0], "50.00", _JAN_4)
        asked = _refusal(card, "800.00", _JAN_10)

        refused = _refusal(card, "800.00", _JAN_10, _answers(
            asked, **{f"of_{other.id}": _NO, f"of_{extra.id}": _yes(sent_on)},
        ))

        assert (refused.facts, refused.about) == (says, extra.id)
        assert refused.payments == asked.payments
        assert other.after_balance_id is None
        assert is_projected(extra)

    @pytest.mark.usefixtures("on_jan_10")
    def test_a_day_before_the_paying_accounts_records(self, seed_user, seed_periods, card):
        """Savings starts on Jan 6, after the Jan 5 payment, and he does not say if it had gone."""
        savings = create_account_via_service(
            seed_user, db.session, "Savings", "Savings",
            anchor_balance=Decimal("700.00"), observed_on=_JAN_6,
        )
        row = one_off_payment(
            {**seed_user, "account": savings}, card, seed_periods[0], "200.00", _JAN_5,
        )
        asked = _refusal(card, "800.00", _JAN_10)

        refused = _refusal(
            card, "800.00", _JAN_10, _answers(asked, **{f"of_{row.id}": _yes(_JAN_5)}),
        )

        assert refused.about == row.id
        assert refused.facts == (
            "Nothing was saved. Say whether this payment was already out of the $700.00 you "
            "opened Savings with on Jan 6."
        )
        assert is_projected(row)
