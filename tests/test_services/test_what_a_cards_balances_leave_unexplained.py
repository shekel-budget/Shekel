"""
Shekel Budget App -- what a card's typed balances leave unexplained

step#7183, task#7209 (**ruling#7208**).  A card's payment sent and not marked Paid shows only as
a balance typed lower than the records come to, and purchases nobody has ticked hide it until they
are.  :func:`app.services.balance_at.unexplained_drop` reads how much is unexplained from what is
stored, and what each payment the card works out asked before those balances.

**The one example.**  $200.00 owed, typed for Jan 17.  $400.00 bought Jan 20, all $600.00 sent on
Jan 27, $250.00 bought that day, and $250.00 typed for Jan 28.  Paydays are Jan 2, Jan 16 and
Jan 30, a payoff on each.

**The rule, by hand**: ``drop = max(drop + records owed - typed, -purchases left out)``, over the
balances in order.  Jan 17's corrects nothing the example turns on and starts it at $0.00:
$200.00 typed over records of $0.00 is a rise of $200.00 with nothing waiting, so ``max(-200, 0)``.

Each figure is worked in the test that asserts it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum
from app.extensions import db
from app.services import cash_ledger
from app.services.balance_at import BalanceContext, unexplained_drop
from app.services.unpaid_item import key_of
from tests._card_charges import (
    groceries_envelope,
    swipe_card,
    visa_at_29_owing_800 as _bought_at_29_percent,
)
from tests._card_payments import cancel_payment, payday_payoff, payment_due, worked_out_payment
from tests._card_terms import a_visa
from tests._cards import tick_the_purchases
from tests._held_clock import held_at
from tests._recurring_items import row_answering
from tests._test_helpers import add_txn
from tests._typed_balances import true_up_card

_JAN_2 = date(2026, 1, 2)
_JAN_5 = date(2026, 1, 5)
_JAN_10 = date(2026, 1, 10)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_23 = date(2026, 1, 23)
_JAN_27 = date(2026, 1, 27)
_JAN_28 = date(2026, 1, 28)
_JAN_29 = date(2026, 1, 29)
_JAN_30 = date(2026, 1, 30)
_FEB_10 = date(2026, 2, 10)
_FEB_27 = date(2026, 2, 27)
_MAR_10 = date(2026, 3, 10)


@pytest.fixture(name="card")
def _the_card(seed_user):
    """A card owing nothing."""
    return a_visa(seed_user)


@pytest.fixture(name="payoff")
def _the_payoff(seed_user, seed_periods, card):
    """The payoff of everything owed, one each payday of the schedule."""
    assert seed_periods[0].start_date == _JAN_2, "the example's paydays"
    return payday_payoff(seed_user, card)


@pytest.fixture(name="on_jan_29", autouse=True)
def _on_jan_29():
    """Today is Jan 29."""
    with held_at(_JAN_29):
        yield


def _buy(seed_user, period, card, *purchases):
    """Enter *purchases*, each ``(amount, day)``, from one envelope of *period* on the card."""
    envelope = groceries_envelope(
        seed_user, period, "1500.00", name=f"Groceries {period.start_date:%b %d}",
    )
    for amount, day in purchases:
        swipe_card(seed_user, envelope, card, amount, day)


def _left(seed_user, account, *, as_of=_JAN_29, answered=None, since=None):
    """What *account*'s balances leave unexplained, on a read pass of its own."""
    return unexplained_drop(
        account, BalanceContext.build(seed_user["user"].id, as_of=as_of), answered,
        since=since,
    )


def _typed_for(account, day):
    """The id of the last balance typed for *account* for *day*."""
    return [
        fact.anchor_id for fact in cash_ledger.cash_anchor_facts(account.id)
        if fact.observed_on.civil == day
    ][-1]


def _asked_before(drop, payoff, *days):
    """What the payoff of each of *days* asked with the drop's balances left out."""
    return [drop.asked_before[key_of(row_answering(payoff, day))] for day in days]


@pytest.fixture(name="bought")
def _bought(seed_user, seed_periods, card, payoff):
    """The example's $200.00 balance and its two purchases, nothing ticked, beside its payoff."""
    assert row_answering(payoff, _JAN_30) is not None, "the payoff he sends"
    true_up_card(card, "200.00", _JAN_17)
    _buy(seed_user, seed_periods[1], card, ("400.00", _JAN_20), ("250.00", _JAN_27))


@pytest.mark.usefixtures("bought")
class TestTheExample:
    """$600.00 sent, whenever the purchases are ticked."""

    def test_nothing_shows_while_the_purchases_wait(self, seed_user, card):
        """Jan 28: records $200.00, typed $250.00, $650.00 left out: ``max(-50, -650)`` = -$50."""
        true_up_card(card, "250.00", _JAN_28)

        assert _left(seed_user, card) is None

    def test_the_ticks_show_it(self, seed_user, card, payoff):
        """Records 200 + 650 = $850.00, typed $250.00: $600.00, and Jan 30 had asked $850.00.

        The payoffs of Jan 2 and Jan 16 had nothing to send: the $200.00 was typed after both.
        """
        true_up_card(card, "250.00", _JAN_28)
        tick_the_purchases(card)

        drop = _left(seed_user, card)

        assert (drop.on, drop.by) == (_JAN_28, Decimal("600.00"))
        assert _asked_before(drop, payoff, _JAN_2, _JAN_16, _JAN_30) == [
            Decimal("0.00"), Decimal("0.00"), Decimal("850.00"),
        ]

    def test_the_next_balance_carries_it(self, seed_user, card, payoff):
        """$250.00 again for Jan 29, as recorded: 600 + 0, and Jan 30 asked $850.00 still."""
        true_up_card(card, "250.00", _JAN_28)
        tick_the_purchases(card)
        true_up_card(card, "250.00", _JAN_29)

        drop = _left(seed_user, card)

        assert (drop.on, drop.by) == (_JAN_29, Decimal("600.00"))
        assert _asked_before(drop, payoff, _JAN_30) == [Decimal("850.00")]

    def test_ticked_only_on_the_next_balance(self, seed_user, card, payoff):
        """Jan 28: ``max(-50, -650)`` = -$50.  Jan 29: records 250 + 650, typed $250.00.

        -50 + 650 = $600.00.  Read alone, Jan 29's balance says $650.00.
        """
        true_up_card(card, "250.00", _JAN_28)
        true_up_card(card, "250.00", _JAN_29)
        tick_the_purchases(card)

        drop = _left(seed_user, card)

        assert (drop.on, drop.by) == (_JAN_29, Decimal("600.00"))
        assert _asked_before(drop, payoff, _JAN_30) == [Decimal("850.00")]

    def test_two_balances_typed_for_one_day(self, seed_user, card):
        """Ticked on the second: the first still left $650.00 out, so -50 + 650 = $600.00."""
        true_up_card(card, "250.00", _JAN_28)
        true_up_card(card, "250.00", _JAN_28)
        tick_the_purchases(card)

        assert _left(seed_user, card).by == Decimal("600.00")

    @pytest.mark.parametrize(("typed", "left"), [
        # Part of it sent: 850 - 300 = $550.00 owed.
        ("550.00", "300.00"),
        # $600.00 sent, and a $40.00 purchase Shekel lacks: 850 - 600 + 40.
        ("290.00", "560.00"),
        # $600.00 sent, and a $30.00 refund Shekel lacks: 850 - 600 - 30.
        ("220.00", "630.00"),
    ])
    def test_what_he_sent_and_what_shekel_lacks(
        self, seed_user, card, payoff, typed, left,
    ):
        """The drop is 850 less what he typed, and Jan 30 asked $850.00 whatever that is."""
        true_up_card(card, typed, _JAN_28)
        tick_the_purchases(card)

        drop = _left(seed_user, card)

        assert drop.by == Decimal(left)
        assert _asked_before(drop, payoff, _JAN_30) == [Decimal("850.00")]

    def test_a_balance_the_ticks_explain(self, seed_user, card):
        """$850.00 typed, and 200 + 650 = $850.00 recorded: nothing."""
        true_up_card(card, "850.00", _JAN_28)
        tick_the_purchases(card)

        assert _left(seed_user, card) is None


class TestOtherHistories:
    """Rises, typos, a card paid to zero, and more than one payment."""

    def test_paid_to_zero(self, seed_user, seed_periods, card, payoff):
        """$600.00 bought and sent, $0.00 typed: every payoff asks $0.00; Jan 30 asked $600.00."""
        _buy(seed_user, seed_periods[1], card, ("600.00", _JAN_20))
        true_up_card(card, "0.00", _JAN_28)
        tick_the_purchases(card)

        drop = _left(seed_user, card)

        assert drop.by == Decimal("600.00")
        assert _asked_before(drop, payoff, _JAN_16, _JAN_30) == [
            Decimal("0.00"), Decimal("600.00"),
        ]

    def test_two_payoffs_sent(self, seed_user, seed_periods, card, payoff):
        """$500.00 bought Jan 5 and $800.00 Jan 20, both sent and $0.00 typed: $1,300.00.

        Jan 16 asked the $500.00 owed on Jan 15, and Jan 30 the 1,300 - 500 left.
        """
        _buy(seed_user, seed_periods[0], card, ("500.00", _JAN_5))
        _buy(seed_user, seed_periods[1], card, ("800.00", _JAN_20))
        true_up_card(card, "0.00", _JAN_28)
        tick_the_purchases(card)

        drop = _left(seed_user, card)

        assert drop.by == Decimal("1300.00")
        assert _asked_before(drop, payoff, _JAN_16, _JAN_30) == [
            Decimal("500.00"), Decimal("800.00"),
        ]

    @pytest.mark.usefixtures("payoff")
    def test_a_rise_before_the_payment_hides_none_of_it(self, seed_user, seed_periods, card):
        """$250.00 typed Jan 19 over $200.00, nothing waiting: ``max(-50, 0)`` = $0.00.

        Then $600.00 bought, sent, and $250.00 typed: 0 + 850 - 250 = $600.00.  Added up, the
        balances say $550.00.
        """
        true_up_card(card, "200.00", _JAN_17)
        true_up_card(card, "250.00", _JAN_19)
        _buy(seed_user, seed_periods[1], card, ("600.00", _JAN_20))
        true_up_card(card, "250.00", _JAN_28)
        tick_the_purchases(card)

        assert _left(seed_user, card).by == Decimal("600.00")

    def test_after_he_answered_no(self, seed_user, card, payoff):
        """Jan 28's $150.00 is answered for; Jan 29's 50 - 20 = $30.00 is not.

        Jan 30 asks $50.00 with Jan 29's balance left out, and not the $200.00 of before Jan 28's.
        """
        true_up_card(card, "200.00", _JAN_17)
        true_up_card(card, "50.00", _JAN_28)
        answered = cash_ledger.governing_anchor(card.id).anchor_id

        assert _left(seed_user, card).by == Decimal("150.00")
        assert _left(seed_user, card, answered=answered) is None

        true_up_card(card, "20.00", _JAN_29)
        drop = _left(seed_user, card, answered=answered)

        assert drop.by == Decimal("30.00")
        assert _asked_before(drop, payoff, _JAN_30) == [Decimal("50.00")]

    def test_checking_leaves_nothing_unexplained(self, seed_user):
        """A balance typed for checking only checks it: $900.00 over $1,000.00 is nothing here."""
        checking = seed_user["account"]
        true_up_card(checking, "-900.00", _JAN_28)

        assert _left(seed_user, checking) is None

    def test_a_balance_of_another_account_is_refused(self, seed_user, card):
        """Answered for a balance the card never had: said, and never read as none answered."""
        other = cash_ledger.governing_anchor(seed_user["account"].id).anchor_id

        with pytest.raises(ValueError, match=f"balance {other} is not one typed for account"):
            _left(seed_user, card, answered=other)


class TestCountedFromABalance:
    """For a payment that could be in none before it (the module's *since*)."""

    def test_what_stood_open_before_is_set_aside(self, seed_user, card, payoff):
        """Jan 28's 200 - 50 = $150.00 is not counted; Jan 29's 50 - 20 = $30.00 is.

        Jan 30 asks the $50.00 owed since Jan 28 with Jan 29's balance left out.
        """
        for typed, day in (("200.00", _JAN_17), ("50.00", _JAN_28), ("20.00", _JAN_29)):
            true_up_card(card, typed, day)

        drop = _left(seed_user, card, since=_typed_for(card, _JAN_29))

        assert (drop.by, drop.carried) == (Decimal("30.00"), False)
        assert drop.balances == (_typed_for(card, _JAN_29),)
        assert _asked_before(drop, payoff, _JAN_30) == [Decimal("50.00")]
        assert _left(seed_user, card).by == Decimal("180.00")

    @pytest.mark.usefixtures("payoff")
    @pytest.mark.parametrize(("typed", "left"), [
        # 30 - 5 = $25.00 of the new, and the older stays set aside.
        ("25.00", "25.00"),
        # All $30.00 of the new taken back, and nothing more.
        ("50.00", None),
        # $100.00 higher is $70.00 of the older $150.00 too, which leaves $80.00 in one.
        ("120.00", "80.00"),
    ])
    def test_a_later_rise_takes_the_new_back_and_then_the_older(
        self, seed_user, card, typed, left,
    ):
        """$150.00 lower on Jan 19 and $30.00 on Jan 27, then a balance above the $20.00."""
        for owes, day in (
            ("200.00", _JAN_17), ("50.00", _JAN_19), ("20.00", _JAN_27), (typed, _JAN_28),
        ):
            true_up_card(card, owes, day)

        drop = _left(seed_user, card, since=_typed_for(card, _JAN_27))

        assert (None if drop is None else str(drop.by)) == left

    @pytest.mark.usefixtures("bought")
    def test_an_earlier_rise_still_counts(self, seed_user, card, payoff):
        """Jan 28 was $50.00 above its records for what it left out: Jan 29's is 650 - 50."""
        true_up_card(card, "250.00", _JAN_28)
        true_up_card(card, "250.00", _JAN_29)
        tick_the_purchases(card)

        drop = _left(seed_user, card, since=_typed_for(card, _JAN_29))

        assert drop.by == Decimal("600.00")
        assert _asked_before(drop, payoff, _JAN_30) == [Decimal("850.00")]

    def test_a_balance_of_another_account_is_refused(self, seed_user, card):
        """As one answered for is."""
        other = cash_ledger.governing_anchor(seed_user["account"].id).anchor_id

        with pytest.raises(ValueError, match=f"balance {other} is not one typed for account"):
            _left(seed_user, card, since=other)


class TestInterestTheBalanceItselfBringsAbout:
    """$800.00 bought Jan 3 at 29%, its Jan 27 payment never marked, and a balance typed.

    Until one is, the payment reads as made and the records come to $800.00, which is what the
    form shows him.  One that shows it was not made charges ``800 x 0.024925941 = $19.94`` on
    Feb 5, so the records come to $819.94 once it stands.  What he typed is lower than the
    $800.00 he was shown or it is not.
    """

    @pytest.fixture(name="on_jan_29", autouse=True)
    def _on_mar_10(self):
        """Today is Mar 10, in place of the example's day."""
        with held_at(_MAR_10):
            yield

    @pytest.fixture(name="card")
    def _owing_800(self, seed_user, seed_periods):
        """The card, and nothing paid."""
        return _bought_at_29_percent(seed_user, seed_periods)

    @pytest.fixture(name="template")
    def _template(self, seed_user, card):
        """Each statement's balance, paid on its due date."""
        return worked_out_payment(
            seed_user, card, CardPaymentModeEnum.STATEMENT_BALANCE, on_due_dates=True,
        )

    @pytest.mark.parametrize(("typed", "by"), [
        ("800.00", None), ("790.00", "10.00"), ("300.00", "500.00"), ("0.00", "800.00"),
    ])
    def test_it_is_no_part_of_the_drop(self, seed_user, card, template, typed, by):
        """800 - typed, and the payment asked $800.00; with the interest, $800.00 leaves $19.94."""
        true_up_card(card, typed, _FEB_10)

        drop = _left(seed_user, card, as_of=_FEB_10)

        if by is None:
            assert drop is None
        else:
            assert drop.by == Decimal(by)
            assert drop.asked_before[key_of(payment_due(template, _JAN_27))] == Decimal("800.00")

    def test_what_the_records_hold_without_it_counts(self, seed_user, card, template):
        """Jan 27's payment cancelled: $819.94 shown, $800.00 typed, $19.94 unexplained."""
        cancel_payment(payment_due(template, _JAN_27))
        true_up_card(card, "800.00", _FEB_10)

        drop = _left(seed_user, card, as_of=_FEB_10)

        assert drop.by == Decimal("19.94")
        assert drop.asked_before[key_of(payment_due(template, _FEB_27))] == Decimal("819.94")

    def test_a_balance_explained_is_evidence_for_the_next(self, seed_user, card, template):
        """$800.00 typed Feb 10 is explained, and says Jan 27's payment was not made by then.

        Feb 27's is cancelled, so Mar 5 charges 28 days: ``800 x 0.022486908 = $17.99``, and the
        records come to $817.99.  $800.00 is sent Mar 8 and $17.99 typed Mar 10: $800.00.  Read
        as if Feb 10's had not been typed either, nothing is charged, and it is
        800 - 17.99 = $782.01.
        """
        cancel_payment(payment_due(template, _FEB_27))
        true_up_card(card, "800.00", _FEB_10)
        true_up_card(card, "17.99", _MAR_10)

        drop = _left(seed_user, card, as_of=_MAR_10)

        assert (drop.on, drop.by) == (_MAR_10, Decimal("800.00"))


@pytest.mark.usefixtures("payoff")
class TestTheExamplesOfRuling4178:
    """The three cases he ruled the page's line by come out as he ruled them."""

    @pytest.fixture(name="owing", autouse=True)
    def _owing_800(self, card):
        """$800.00 owed, typed for Jan 5."""
        true_up_card(card, "800.00", _JAN_5)

    def test_a_typo_put_right(self, seed_user, card):
        """$300.00 by mistake, then $800.00: ``max(500 - 500, 0)``, nothing."""
        true_up_card(card, "300.00", _JAN_10)
        true_up_card(card, "800.00", _JAN_20)

        assert _left(seed_user, card) is None

    def test_a_charge_that_posts_late(self, seed_user, seed_periods, card):
        """A $15.00 bill of Jan 18 not yet on the site: $800.00 on Jan 20 is $15.00 lower.

        $815.00 on Jan 23 takes the $15.00 back.
        """
        add_txn(
            db.session, seed_user, seed_periods[1], "Streaming", "15.00",
            due_date=_JAN_18, account=card,
        )
        db.session.commit()
        true_up_card(card, "800.00", _JAN_20)
        assert _left(seed_user, card).by == Decimal("15.00")

        true_up_card(card, "815.00", _JAN_23)

        assert _left(seed_user, card) is None

    def test_a_payment_and_a_charge_both_unrecorded(self, seed_user, card):
        """$500.00 sent, then $100.00 charged: 500 - 100 = $400.00 by Jan 20."""
        true_up_card(card, "300.00", _JAN_10)
        true_up_card(card, "400.00", _JAN_20)

        drop = _left(seed_user, card)

        assert (drop.on, drop.by) == (_JAN_20, Decimal("400.00"))
