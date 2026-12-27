"""
Shekel Budget App -- a card's balance, what he ticks and what he answers are saved together

step#7183, task#7210 (**ruling#7208**).  A card's payment sent and not marked Paid is hidden, as
the card's new balance is typed, by the purchases nobody has ticked as posted.  So the save takes
the ticks too, asks about the payment from what then stands, and stores all of it or none.

**The one example.**  Checking holds $1,000.00.  $200.00 is owed, typed for Jan 17.  $400.00 is
bought Jan 20, all $600.00 is sent on Jan 27 and not marked Paid, $250.00 is bought that day, and
$250.00 is typed for Jan 28.  A payoff is planned each payday: Jan 16, Jan 30, Feb 13.

By hand, once everything is paid off, checking holds:

* **Yes**, the $600.00 was sent: 1,000 - 600 - 250 = $150.00.
* **No**, a refund brought the card down: 1,000 - 250 = $750.00.

**The failing control**, measured at 1c1ee0b02: the save asked nothing, before the ticks and after
them, and checking read $750.00 with the $600.00 sent.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.exceptions import PageOutOfDate
from app.extensions import db
from app.models.account import AccountAnchorHistory
from app.models.transfer import Transfer
from app.services import anchor_service
from app.services.anchor_service import AnchorTrueUpOutcome
from app.services.balance_at import BalanceContext, records_balance_at
from app.services.cash_anchor_service import (
    Ticked,
    Told,
    apply_anchor_true_up,
    what_a_card_is_asked,
)
from app.services.reconcile_service import Ticks
from app.services.transfer_service import PaymentAnswer, PaymentsUnanswered
from app.utils.balance_predicates import is_projected
from tests._cards import tick_the_purchases
from tests._events import all_events, event_of, side_on, transferred
from tests.test_routes.test_card_repeating_row_moved import _row_of
from tests.test_routes.test_card_row_with_no_date import _held_at
from tests.test_services.test_card_bill_counts_from_its_date import (
    _envelope,
    _swipe,
)
from tests.test_services.test_card_interest_for_a_cycle import (
    _bought as _bought_at_29_percent,
)
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _balances,
    _cancel,
    _payoff,
    _true_up,
)
from tests.test_services.test_card_payment_price import _card, _one_off, _works_out

_JAN_17 = date(2026, 1, 17)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_23 = date(2026, 1, 23)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_JAN_31 = date(2026, 1, 31)
_FEB_1 = date(2026, 2, 1)
_FEB_4 = date(2026, 2, 4)
_FEB_10 = date(2026, 2, 10)
_FEB_13 = date(2026, 2, 13)


@pytest.fixture(name="on_jan_29", autouse=True)
def _on_jan_29():
    """Today is Jan 29."""
    with _held_at(_JAN_29):
        yield


@pytest.fixture(name="card")
def _the_card(seed_user):
    """A card owing nothing."""
    return _card(seed_user)


@pytest.fixture(name="payoff")
def _the_payoff(seed_user, seed_periods, card):
    """The payoff of everything owed, one each payday of the schedule."""
    assert seed_periods[1].start_date == date(2026, 1, 16), "the example's paydays"
    return _payoff(seed_user, card)


@pytest.fixture(name="buy")
def _buy(seed_user, seed_periods, card, payoff):
    """$200.00 owed for Jan 17, then buy *purchases*, all their envelope holds; their ids."""
    def buy(*purchases):
        assert _row_of(payoff, _JAN_30) is not None, "the payoff he sends"
        _true_up(card, "200.00", _JAN_17)
        envelope = _envelope(
            seed_user, seed_periods[1], str(sum(Decimal(amount) for amount, _day in purchases)),
        )
        for amount, day in purchases:
            _swipe(seed_user, envelope, card, amount, day)
        return [
            event.ref for event in sorted(all_events(), key=lambda event: event.ref)
            if card.id in {side.account_id for side in event.sides}
        ]
    return buy


@pytest.fixture(name="bought")
def _bought(buy):
    """The example's two purchases, the $400.00's id first."""
    return buy(("400.00", _JAN_20), ("250.00", _JAN_27))


@pytest.fixture(name="ends_at")
def _ends_at(seed_user, card):
    """What checking holds once the card is paid off, read on *as_of*."""
    def read(as_of=_JAN_29):
        db.session.expire_all()
        checking, held = _balances(seed_user, card, as_of, _FEB_13)
        assert held == Decimal("0.00"), "the card is paid off"
        return checking
    return read


def _ticked(*purchases, left_out=()):
    """What the card's list posts for *purchases* ticked, and the payments *left_out* unticked."""
    return Ticked(
        ticks=Ticks(
            entry_ids=set(purchases), transaction_ids=set(), corrections={},
            transfer_ids=set(), transfer_corrections={},
        ),
        left_out=frozenset(left_out),
    )


def _save(card, owes, on=_JAN_28, *, ticked=None, answers=None):
    """Save *owes* as the card's balance for *on*, as its form does, and re-read everything."""
    try:
        return apply_anchor_true_up(
            account=card, new_balance=-Decimal(owes), observed_on=on,
            told=Told(ticked, answers or {}),
        )
    finally:
        db.session.expire_all()


def _stored(card):
    """Everything the save writes for *card*: its balances, and each purchase and payment."""
    return (
        [
            (row.id, row.observed_on, row.anchor_balance)
            for row in db.session.query(AccountAnchorHistory)
            .filter_by(account_id=card.id).order_by(AccountAnchorHistory.id)
        ],
        all_events(),
        sorted(
            (row.id, row.status_id, row.after_balance_id, row.version_id)
            for row in db.session.query(Transfer)
        ),
    )


def _refusal(card, owes, on=_JAN_28, *, ticked=None, answers=None):
    """Save as :func:`_save`, expecting the question, with nothing stored."""
    before = _stored(card)
    with pytest.raises(PaymentsUnanswered) as refused:
        _save(card, owes, on, ticked=ticked, answers=answers)
    assert _stored(card) == before
    return refused.value


def _asks(refused):
    """The one payment *refused* asks about: ``(its id, set to pay, filled in with)``."""
    (payment,) = refused.payments
    return payment.transfer_id, payment.amount, payment.yes.sent


def _yes(refused, sent):
    """Yes to the one payment *refused* asks about, *sent* on Jan 27."""
    (payment,) = refused.payments
    return {payment.transfer_id: PaymentAnswer(
        payment.shown, True, _JAN_27, amount=Decimal(sent),
    )}


def _no(refused):
    """No to the one payment *refused* asks about."""
    (payment,) = refused.payments
    return {payment.transfer_id: PaymentAnswer(payment.shown, False)}


def _last_balance(card):
    """The id of the last balance stored for *card*."""
    return _stored(card)[0][-1][0]


class TestTheExample:
    """$250.00 typed for Jan 28, both purchases ticked with it."""

    def test_nothing_ticked_asks_nothing(self, card, bought, ends_at):
        """Records $200.00, no lower than the $250.00 typed; 1,000 - 250 - 650 = $100.00."""
        assert len(bought) == 2
        report = _save(card, "250.00", ticked=_ticked())

        assert report.outcome is AnchorTrueUpOutcome.COMMITTED
        assert ends_at() == Decimal("100.00")

    def test_the_ticks_ask(self, card, payoff, bought):
        """Records 200 + 650 = $850.00, typed $250.00: $600.00 of the $850.00 it was to pay."""
        refused = _refusal(card, "250.00", ticked=_ticked(*bought))

        assert _asks(refused) == (
            _row_of(payoff, _JAN_30).id, Decimal("850.00"), Decimal("600.00"),
        )
        assert refused.asked.lower_by == Decimal("600.00")

    def test_yes(self, card, payoff, bought, ends_at):
        """The balance, both ticks and the payment, on both accounts: checking $150.00."""
        ticked = _ticked(*bought)
        refused = _refusal(card, "250.00", ticked=ticked)

        report = _save(card, "250.00", ticked=ticked, answers=_yes(refused, "600.00"))

        assert (report.outcome, report.not_waiting) == (AnchorTrueUpOutcome.COMMITTED, 0)
        paid = event_of(_row_of(payoff, _JAN_30))
        assert paid.amount == Decimal("600.00")
        assert {side.bank_day.day for side in paid.sides} == {_JAN_27}
        assert self._ticked_on(card, bought) == {_last_balance(card)}
        assert ends_at() == Decimal("150.00")

    def test_no(self, card, payoff, bought, ends_at):
        """The balance, both ticks and the answer: checking $750.00, and not asked again."""
        ticked = _ticked(*bought)
        refused = _refusal(card, "250.00", ticked=ticked)

        _save(card, "250.00", ticked=ticked, answers=_no(refused))

        row = _row_of(payoff, _JAN_30)
        assert is_projected(row)
        assert row.after_balance_id == _last_balance(card)
        assert self._ticked_on(card, bought) == {_last_balance(card)}
        assert ends_at() == Decimal("750.00")
        assert _save(card, "250.00").outcome is AnchorTrueUpOutcome.UNCHANGED

    def test_one_ticked(self, card, payoff, bought):
        """The $400.00 alone: 200 + 400 - 250 = $350.00, of the same $850.00."""
        assert _asks(_refusal(card, "250.00", ticked=_ticked(bought[0]))) == (
            _row_of(payoff, _JAN_30).id, Decimal("850.00"), Decimal("350.00"),
        )

    def test_a_balance_the_ticks_explain(self, card, bought, ends_at):
        """$850.00 typed, as the records come to: nothing is asked, 1,000 - 850 = $150.00."""
        report = _save(card, "850.00", ticked=_ticked(*bought))

        assert report.outcome is AnchorTrueUpOutcome.COMMITTED
        assert self._ticked_on(card, bought) == {_last_balance(card)}
        assert ends_at() == Decimal("150.00")

    def test_a_refund_shekel_does_not_have(self, seed_user, card, payoff, buy):
        """All $600.00 sent, nothing bought since and $30.00 back: $30.00 in credit is typed.

        Records 200 + 400 = $600.00, so it is $630.00 lower, but the payment was to pay $600.00.
        Checking 1,000 - 600 = $400.00, and the card keeps its $30.00.
        """
        ticked = _ticked(*buy(("400.00", _JAN_20)))
        refused = _refusal(card, "-30.00", ticked=ticked)

        assert refused.asked.lower_by == Decimal("630.00")
        assert _asks(refused) == (
            _row_of(payoff, _JAN_30).id, Decimal("600.00"), Decimal("600.00"),
        )
        _save(card, "-30.00", ticked=ticked, answers=_yes(refused, "600.00"))
        assert _balances(seed_user, card, _JAN_29, _FEB_13) == (
            Decimal("400.00"), Decimal("30.00"),
        )

    @staticmethod
    def _ticked_on(card, purchases):
        """The balances *purchases* are ticked on."""
        return {
            side_on(event, card).in_balance_id
            for event in all_events() if event.ref in purchases
        }


class TestWhatItWouldAsk:
    """What a page shows before he saves is the save's own answer, with nothing kept."""

    @pytest.mark.parametrize("ticks", [(), (0,), (1,), (0, 1)])
    def test_it_is_what_the_save_asks(self, card, bought, ticks):
        """Every set of ticks: the save's question, and what the card's records come to.

        $200.00, and each purchase ticked.  With only the $250.00: 200 + 250 - 250 = $200.00.
        """
        ticked = _ticked(*(bought[position] for position in ticks))
        before = _stored(card)

        would = what_a_card_is_asked(
            card, Decimal("-250.00"),
            anchor_service.resolve_observation_day(card.user_id, _JAN_28), ticked,
        )

        db.session.expire_all()
        assert _stored(card) == before
        worth = [Decimal("400.00"), Decimal("250.00")]
        owed = Decimal("200.00") + sum(worth[position] for position in ticks)
        assert -would.records.balance == owed
        if ticks:
            assert would.asked == _refusal(card, "250.00", ticked=ticked).asked
            assert would.asked.lower_by == owed - Decimal("250.00")
        else:
            assert would.asked.in_turn == ()


class TestTheRecordsItIsComparedWith:
    """What the form says the records come to is the same with the balance staged as without."""

    @pytest.mark.parametrize(("typed", "on"), [
        ("0.00", _FEB_10), ("300.00", _FEB_10), ("800.00", _FEB_10), ("819.94", _FEB_10),
        # A day that has a balance already, the $300.00 of Feb 4, and one before it.
        ("250.00", _FEB_4), ("300.00", _FEB_4), ("790.00", _FEB_1),
    ])
    def test_the_figure_typed_moves_none_of_them(self, seed_user, seed_periods, typed, on):
        """$800.00 owed at 29%, its Jan 27 payment unmarked: a figure typed can say it was missed.

        That charges $19.94 on Feb 5 (:mod:`tests.test_services.test_card_interest_is_owed`), and
        he is shown the $800.00 of before he typed.  For Feb 4 and before no interest is charged.
        """
        with _held_at(_FEB_10):
            card = _bought_at_29_percent(seed_user, seed_periods)
            _works_out(
                seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
            )
            if on < _FEB_10:
                _true_up(card, "300.00", _FEB_4)
            read_on = anchor_service.resolve_observation_day(card.user_id, on)
            shown = records_balance_at(card, BalanceContext.build(card.user_id), on)

            would = what_a_card_is_asked(card, -Decimal(typed), read_on)

        assert shown.balance == Decimal("-800.00")
        assert would.records == shown


class TestAllOfItOrNone:
    """The balance, the ticks and the answers are one save."""

    def test_the_same_save_sent_twice(self, card, bought):
        """The second finds it all there: it writes nothing, and says both ticks were done."""
        ticked = _ticked(*bought)
        said = _yes(_refusal(card, "250.00", ticked=ticked), "600.00")
        _save(card, "250.00", ticked=ticked, answers=said)
        stored = _stored(card)

        report = _save(card, "250.00", ticked=ticked, answers=said)

        assert (report.outcome, report.not_waiting) == (AnchorTrueUpOutcome.UNCHANGED, 2)
        assert _stored(card) == stored

    def test_ticks_alone_are_a_save(self, card, bought):
        """$850.00 stands and is typed again, with both ticked: they are kept."""
        _save(card, "850.00")
        balances = _stored(card)[0]

        report = _save(card, "850.00", ticked=_ticked(*bought))

        assert (report.outcome, report.not_waiting) == (AnchorTrueUpOutcome.COMMITTED, 0)
        assert _stored(card)[0] == balances
        assert {
            side_on(event, card).in_balance_id for event in all_events() if event.ref in bought
        } == {balances[-1][0]}

    def test_a_tick_refused_keeps_nothing(self, card, bought):
        """A payment unticked that the list does not hold: the balance and both ticks go too."""
        before = _stored(card)

        with pytest.raises(PageOutOfDate):
            _save(card, "850.00", ticked=_ticked(*bought, left_out=[1]))

        assert _stored(card) == before

    def test_a_payment_marked_paid_and_unticked(
        self, seed_user, seed_periods, card, bought, ends_at,
    ):
        """$300.00 paid Jan 23, not in the $850.00 typed for Jan 28: it comes off after.

        Without it the records come to $850.00, so nothing is asked.  By hand:
        1,000 - 300 - (850 - 300) = $150.00.
        """
        extra = _one_off(seed_user, card, seed_periods[1], "300.00", _JAN_23)
        transferred(extra, on=_JAN_23)

        report = _save(card, "850.00", ticked=_ticked(*bought, left_out=[extra.id]))

        assert report.outcome is AnchorTrueUpOutcome.COMMITTED
        assert db.session.get(Transfer, extra.id).after_balance_id == _last_balance(card)
        assert ends_at() == Decimal("150.00")


class TestAPaymentNobodyWasAskedAbout:
    """$250.00 typed for Jan 28, and the purchases ticked on the card's page after it."""

    @pytest.fixture(name="ticked_after", autouse=True)
    def _ticked_after(self, card, bought):
        """The $600.00 is unexplained, and he has not been asked."""
        assert len(bought) == 2
        _save(card, "250.00")
        tick_the_purchases(card)

    @pytest.mark.parametrize("on", [_JAN_28, _JAN_29])
    def test_typing_it_again_asks(self, card, payoff, ends_at, on):
        """The same balance, or the next day's: the $600.00 of $850.00, and $150.00 after Yes."""
        refused = _refusal(card, "250.00", on)

        assert _asks(refused) == (
            _row_of(payoff, _JAN_30).id, Decimal("850.00"), Decimal("600.00"),
        )
        _save(card, "250.00", on, answers=_yes(refused, "600.00"))
        assert ends_at() == Decimal("150.00")

    def test_after_a_no_only_what_is_new_is_asked_about(self, card, payoff):
        """No, then $240.00 for Jan 29: $10.00 lower than the $250.00 the records come to."""
        _save(card, "250.00", answers=_no(_refusal(card, "250.00")))

        assert _asks(_refusal(card, "240.00", _JAN_29)) == (
            _row_of(payoff, _JAN_30).id, Decimal("250.00"), Decimal("10.00"),
        )

    @pytest.mark.parametrize("since", ["paid", "cancelled"])
    def test_a_no_stands_once_its_payment_is_gone(self, card, payoff, since):
        """No about the $600.00, then Jan 30's payment is paid or cancelled.

        Typed for Jan 31, when Feb 13's is in reach: $0.00 once the $250.00 is paid, $250.00
        where it is not.  The records come to the same, so nothing is asked.
        """
        _save(card, "250.00", answers=_no(_refusal(card, "250.00")))
        row = _row_of(payoff, _JAN_30)
        with _held_at(_FEB_1):
            if since == "paid":
                assert transferred(row, on=_JAN_30).amount == Decimal("250.00")
            else:
                _cancel(row)

            report = _save(card, "0.00" if since == "paid" else "250.00", _JAN_31)

        assert report.outcome is AnchorTrueUpOutcome.COMMITTED

    def test_an_earlier_day_does_not_ask(self, card, payoff):
        """$200.00 for Jan 19, as the records come to: saved, and Jan 28's is asked of itself."""
        report = _save(card, "200.00", _JAN_19)

        assert report.outcome is AnchorTrueUpOutcome.COMMITTED
        assert _asks(_refusal(card, "250.00")) == (
            _row_of(payoff, _JAN_30).id, Decimal("850.00"), Decimal("600.00"),
        )


def test_a_no_about_an_extra_payment_answers_for_nothing(
    seed_user, seed_periods, card, payoff, bought,
):
    """$50.00 planned for Jan 30 is asked about before the ticks, and said not to be in it.

    The ticks then show the $600.00, of the 850 - 50 = $800.00 the payoff was to pay.
    """
    assert len(bought) == 2
    extra = _one_off(seed_user, card, seed_periods[2], "50.00", _JAN_30)
    refused = _refusal(card, "250.00")
    assert _asks(refused) == (extra.id, Decimal("50.00"), None)
    _save(card, "250.00", answers=_no(refused))
    tick_the_purchases(card)

    assert _asks(_refusal(card, "250.00")) == (
        _row_of(payoff, _JAN_30).id, Decimal("800.00"), Decimal("600.00"),
    )
