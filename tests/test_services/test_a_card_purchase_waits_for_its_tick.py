"""
Shekel Budget App -- a purchase on a card is inside its typed balance only once ticked or posted

Plan step **credit_card:CC-6**, its task plan#5063 (ruling **plan#5060**, answer A): a
card company leaves a pending charge out of the balance it shows, so a purchase ticked
CC counts on top of every balance typed for the card until it is ticked on the card's
list or its posting day is recorded.  Its own day never moves (rulings plan#2910 and
plan#5044); what changed is what a typed balance holds.

**The one example** is the ruling's: checking has $1,000.00 and a $500.00 groceries
envelope in the Jan 16 paycheck, $55.00 of it bought on the card.  Pending, Capital One
shows $250.00; posted, $305.00.  Either way the Jan 30 payoff is $305.00 and leaves
checking at 1,000 - 445 - 305 = **$250.00**.  **Paydays are Jan 2, Jan 16, Jan 30 and
Feb 13.**  Every read is held at Jan 21 or later, stated where it matters.

**The failing control** is the date rule: a balance typed on or after the day of the
purchase held it, ticked or not, so $250.00 typed on Jan 20 read $250.00 owed, a $250.00
payoff and $305.00 left in checking, $55.00 too high (measured on this tree before the
rule, ``~/projects/shekel-handoffs/credit_card-2026-12-20/plan4990/``).
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import CardPaymentModeEnum, SettledDayBasisEnum
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import cash_ledger, entry_service
from app.services.balance_at import (
    BalanceContext,
    balance_at,
    card_books,
    cash_anchor_history,
    cash_balance_at,
    records_balance_at,
)
from app.services.card_terms import set_terms
from app.services.settle_day import SettleDay, recorded_settle_day
from tests._test_helpers import add_entry, create_account_via_service
from tests.test_services.test_card_bill_counts_from_its_date import _envelope, _swipe
from tests.test_services.test_card_payment_follows_what_is_owed import (
    _payoff,
    _scheduled,
    _true_up,
)
from tests.test_services.test_card_payment_price import _card, _price, _spend
from tests.test_services.test_card_reconcile_tick_keeps_its_date import (
    _statement,
    _the_swipe,
    _tick,
)
from tests.test_services.test_due_date_repeat_read_pass import _TERMS_FROM, _terms

_JAN_4 = date(2026, 1, 4)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_23 = date(2026, 1, 23)
_JAN_27 = date(2026, 1, 27)
_JAN_30 = date(2026, 1, 30)


def _owed(seed_user, card, day, *, read=_JAN_23):
    """What the card owes at the end of *day*, read at *read*."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=read)
    return -cash_balance_at(card, ctx, day)


def _checking_after(seed_user, *, read=_JAN_23):
    """What checking holds once the Jan 30 payoff has left it."""
    ctx = BalanceContext.build(seed_user["user"].id, as_of=read)
    return balance_at(seed_user["account"], ctx, _JAN_30)


def _bought(seed_user, seed_periods, card, on, amount="55.00"):
    """*amount* of the $500.00 checking envelope bought on *card* on *on*, not yet posted."""
    row = _envelope(seed_user, seed_periods[1], "500.00")
    _swipe(seed_user, row, card, amount, on)
    return _the_swipe(card)


def _posted(seed_user, purchase, on):
    """Type *on* as the day the bank took *purchase*, as the purchase's edit form does."""
    entry_service.update_entry(
        purchase.id, seed_user["user"].id,
        settle_day=SettleDay(day=on, basis=SettledDayBasisEnum.ENTERED),
    )
    db.session.commit()


class TestItCountsOnTopOfATypedBalance:
    """Not ticked and not posted, no balance typed for the card holds it."""

    @pytest.mark.parametrize("bought_on", [_JAN_20, _JAN_18])
    @pytest.mark.parametrize(
        "typed,owed,left", [("250.00", "305.00", "250.00"), ("305.00", "360.00", "195.00")],
        ids=["pending", "posted_and_forgotten"],
    )
    def test_the_card_owes_what_was_typed_plus_it(
        self, seed_user, seed_periods, bought_on, typed, owed, left,
    ):
        """$250.00 typed Jan 20: $305.00 owed, paid Jan 30, $250.00 left in checking.

        The same bought that day or two days before.  $305.00 typed with the purchase
        inside and not ticked, the cost the ruling took: 305 + 55 = $360.00, and
        checking at 1,000 - 445 - 360 = $195.00, $55.00 low.
        """
        card = _card(seed_user)
        template = _payoff(seed_user, card)
        _bought(seed_user, seed_periods, card, bought_on)
        _true_up(card, typed, _JAN_20)

        assert _owed(seed_user, card, _JAN_20) == Decimal(owed)
        assert _price(template, _JAN_30, _JAN_23) == Decimal(owed)
        assert _checking_after(seed_user) == Decimal(left)

    def test_its_own_day_does_not_move(self, seed_user, seed_periods):
        """Bought Jan 18: $0.00 on Jan 17, $55.00 on Jan 18 and 19, 250 + 55 = $305.00 Jan 20.

        Counted from the day after the balance instead, it would be off Jan 18 to 20 and
        could land on a later statement.
        """
        card = _card(seed_user)
        _bought(seed_user, seed_periods, card, _JAN_18)
        _true_up(card, "250.00", _JAN_20)

        assert _owed(seed_user, card, _JAN_17) == Decimal("0.00")
        assert _owed(seed_user, card, _JAN_18) == Decimal("55.00")
        assert _owed(seed_user, card, _JAN_19) == Decimal("55.00")
        assert _owed(seed_user, card, _JAN_20) == Decimal("305.00")

    def test_typing_the_balance_again_does_not_hold_it_either(
        self, seed_user, seed_periods,
    ):
        """$250.00 typed Jan 20 and again Jan 22, still pending: $305.00 on each day since."""
        card = _card(seed_user)
        template = _payoff(seed_user, card)
        _bought(seed_user, seed_periods, card, _JAN_20)
        _true_up(card, "250.00", _JAN_20)
        _true_up(card, "250.00", _JAN_22)

        assert [
            _owed(seed_user, card, day) for day in (_JAN_20, _JAN_21, _JAN_22, _JAN_23)
        ] == [Decimal("305.00")] * 4
        assert _price(template, _JAN_30, _JAN_23) == Decimal("305.00")

    def test_a_refund_waits_too(self, seed_user, seed_periods):
        """$55.00 back on Jan 18, $250.00 typed Jan 20: 250 - 55 = $195.00 until ticked.

        Ticked on that balance it is inside it: $250.00.
        """
        card = _card(seed_user)
        refund = _bought(seed_user, seed_periods, card, _JAN_18, amount="-55.00")
        _true_up(card, "250.00", _JAN_20)
        assert _owed(seed_user, card, _JAN_20) == Decimal("195.00")

        assert _tick(_statement(seed_user, card), purchases={refund.id}) == 1

        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")

    def test_the_true_up_books_no_correction_for_it(self, seed_user, seed_periods):
        """$250.00 of the card's own records and $250.00 typed: nothing to correct.

        The $250.00 bill dated Jan 17 is what the balance holds, so Shekel has $250.00
        before it and the $55.00 pending is not reported as a difference.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[1], "250.00", _JAN_17)
        _bought(seed_user, seed_periods, card, _JAN_18)
        _true_up(card, "250.00", _JAN_20)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)

        newest = cash_anchor_history(card, ctx).rows[0]

        assert records_balance_at(card, ctx, _JAN_20).balance == Decimal("-250.00")
        assert (newest.ledger, newest.correction) == (
            Decimal("-250.00"), Decimal("0.00"),
        )
        assert _owed(seed_user, card, _JAN_20) == Decimal("305.00")


class TestATickPutsItInsideThatBalance:
    """Ticked, it is inside the balance it was ticked on, that one exactly."""

    @pytest.mark.parametrize(
        "typed,left", [("250.00", "305.00"), ("305.00", "250.00")],
    )
    def test_the_card_owes_what_was_typed(self, seed_user, seed_periods, typed, left):
        """$305.00 typed Jan 20 and ticked there: owed and paid $305.00, $250.00 left.

        $250.00 typed and ticked says the $250.00 held it: checking 1,000 - 445 - 250 =
        $305.00.
        """
        card = _card(seed_user)
        template = _payoff(seed_user, card)
        purchase = _bought(seed_user, seed_periods, card, _JAN_18)
        _true_up(card, typed, _JAN_20)

        assert _tick(_statement(seed_user, card), purchases={purchase.id}) == 1

        assert _owed(seed_user, card, _JAN_19) == Decimal("55.00")
        assert _owed(seed_user, card, _JAN_20) == Decimal(typed)
        assert _price(template, _JAN_30, _JAN_23) == Decimal(typed)
        assert _checking_after(seed_user) == Decimal(left)

    def test_ticked_on_a_later_balance_the_days_between_keep_it(
        self, seed_user, seed_periods,
    ):
        """$250.00 typed Jan 20, $305.00 typed Jan 22 and ticked there: $305.00 each day.

        Not ticked yet, Jan 22 reads 305 + 55 = $360.00.  The date rule put a ticked
        purchase in the first balance after its day, so Jan 20 and 21 dropped to
        $250.00 when the Jan 22 list was ticked.
        """
        card = _card(seed_user)
        purchase = _bought(seed_user, seed_periods, card, _JAN_20)
        _true_up(card, "250.00", _JAN_20)
        _true_up(card, "305.00", _JAN_22)
        days = (_JAN_20, _JAN_21, _JAN_22)
        assert [_owed(seed_user, card, day) for day in days] == [
            Decimal("305.00"), Decimal("305.00"), Decimal("360.00"),
        ]

        assert _tick(_statement(seed_user, card), purchases={purchase.id}) == 1

        assert [_owed(seed_user, card, day) for day in days] == [Decimal("305.00")] * 3

    def test_a_balance_typed_after_the_tick_still_holds_it(
        self, seed_user, seed_periods,
    ):
        """Ticked on Jan 20's $305.00, then $300.00 typed Jan 22: $300.00, not $355.00."""
        card = _card(seed_user)
        purchase = _bought(seed_user, seed_periods, card, _JAN_20)
        _true_up(card, "305.00", _JAN_20)
        _tick(_statement(seed_user, card), purchases={purchase.id})
        _true_up(card, "300.00", _JAN_22)

        assert _owed(seed_user, card, _JAN_20) == Decimal("305.00")
        assert _owed(seed_user, card, _JAN_22) == Decimal("300.00")

    def test_a_bill_on_the_card_ticked_later_keeps_the_date_rule(
        self, seed_user, seed_periods,
    ):
        """A $55.00 bill that lives on the card, dated Jan 18: its tick moves no day.

        Ruling plan#2926, "marked or not": Jan 20's $250.00 holds it before and after it
        is ticked on Jan 22's $305.00.  By the purchase's rule the tick would raise Jan
        20 and 21 to $305.00.
        """
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[1], "55.00", _JAN_18)
        bill = db.session.query(Transaction).filter_by(account_id=card.id).one()
        _true_up(card, "250.00", _JAN_20)
        _true_up(card, "305.00", _JAN_22)
        days = (_JAN_19, _JAN_20, _JAN_21, _JAN_22)
        read = [
            Decimal("55.00"), Decimal("250.00"), Decimal("250.00"), Decimal("305.00"),
        ]
        assert [_owed(seed_user, card, day) for day in days] == read

        assert _tick(_statement(seed_user, card), rows={bill.id}) == 1

        assert [_owed(seed_user, card, day) for day in days] == read

    def test_the_books_the_ledger_reads_still_add_up(self, seed_user, seed_periods):
        """The card's items, movements and corrections sum to its balance, ticked or not.

        $250.00 typed Jan 20, $305.00 typed Jan 22: a day's sum is that day's balance
        before the tick and after it, which is what the worked-out ledger books.
        """
        card = _card(seed_user)
        purchase = _bought(seed_user, seed_periods, card, _JAN_18)
        _true_up(card, "250.00", _JAN_20)
        _true_up(card, "305.00", _JAN_22)

        def _adds_up():
            ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)
            books = card_books(card, ctx)
            walk = cash_ledger.walk_cash_ledger(card.id, seed_user["scenario"].id)
            steps = [
                *((item.day, item.net) for item in books.on_their_dates),
                *cash_ledger.dated_deltas(walk),
                *((c.observed_on, c.delta) for c in books.corrections),
            ]
            return [
                walk.opening.opening_equity
                + sum((net for on, net in steps if on <= day), Decimal("0.00"))
                == cash_balance_at(card, ctx, day)
                for day in (_JAN_17, _JAN_18, _JAN_20, _JAN_21, _JAN_22)
            ]

        assert _adds_up() == [True] * 5
        _tick(_statement(seed_user, card), purchases={purchase.id})
        assert _adds_up() == [True] * 5


class TestAPostingDayGoesByTheDateRule:
    """A day the bank took it, typed or matched: a balance typed from that day holds it."""

    @pytest.mark.parametrize(
        "posted_on,owed",
        [
            (_JAN_20, ("250.00", "250.00", "250.00")),
            (_JAN_22, ("250.00", "250.00", "305.00")),
        ],
        ids=["by_the_balance", "after_it"],
    )
    def test_the_day_decides(self, seed_user, seed_periods, posted_on, owed):
        """$250.00 typed Jan 20.  Posted Jan 20, inside it; posted Jan 22, on top from then."""
        card = _card(seed_user)
        purchase = _bought(seed_user, seed_periods, card, _JAN_20)
        _true_up(card, "250.00", _JAN_20)

        _posted(seed_user, purchase, posted_on)

        assert tuple(
            _owed(seed_user, card, day) for day in (_JAN_20, _JAN_21, _JAN_22)
        ) == tuple(map(Decimal, owed))


class TestOffACardNothingMoves:
    """Checking's rule is untouched, a purchase's link included."""

    def test_a_purchase_on_checking_keeps_the_date_rule(self, seed_user, seed_periods):
        """$55.00 left checking Jan 18, its link naming the later of two balances.

        $945.00 stated Jan 20 and Jan 22: each day reads what was stated.  By the card's
        rule Jan 20 would read 945 - 55 = $890.00.  Planted, because checking's list
        dates a tick by the balance's own day and so never writes such a pair.
        """
        checking = seed_user["account"]
        row = _envelope(seed_user, seed_periods[1], "500.00")
        add_entry(
            db.session, seed_user, row, Decimal("55.00"), _JAN_18, settled_on=_JAN_18,
        )
        _true_up(checking, "-945.00", _JAN_20)
        _true_up(checking, "-945.00", _JAN_22)
        purchase = _the_swipe(checking)
        purchase.reconciled_by_id = cash_ledger.governing_anchor(checking.id).anchor_id
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)

        assert cash_balance_at(checking, ctx, _JAN_20) == Decimal("945.00")
        assert cash_balance_at(checking, ctx, _JAN_22) == Decimal("945.00")


class TestBoughtByTheDayTheCardsBooksOpen:
    """The balance typed when the card was added leaves a pending purchase out as well."""

    def _added(self, seed_user, owed, on):
        """A card added owing *owed* on *on*, its books opening that day.

        Closing on the 5th and falling due on the 27th, as :func:`_card` does.
        """
        card = create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", -Decimal(owed), on,
        )
        set_terms(card.id, card.user_id, _TERMS_FROM, _terms(5, 27))
        db.session.commit()
        return card

    @pytest.mark.parametrize("bought_on", [_JAN_20, _JAN_18])
    def test_it_counts_from_the_day_after(self, seed_user, seed_periods, bought_on):
        """Added Jan 20 owing $250.00: $250.00 that day, $305.00 from Jan 21."""
        card = self._added(seed_user, "250.00", _JAN_20)
        _bought(seed_user, seed_periods, card, bought_on)

        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")
        assert _owed(seed_user, card, _JAN_21) == Decimal("305.00")

    def test_a_tick_on_a_later_balance_records_that_day(self, seed_user, seed_periods):
        """$305.00 typed Jan 22 and ticked: moved Jan 21, and Jan 21 still reads $305.00.

        Dated the balance's own day, the tick would take it off Jan 21.
        """
        card = self._added(seed_user, "250.00", _JAN_20)
        purchase = _bought(seed_user, seed_periods, card, _JAN_20)
        _true_up(card, "305.00", _JAN_22)

        assert _tick(_statement(seed_user, card), purchases={purchase.id}) == 1

        purchase = db.session.get(TransactionEntry, purchase.id)
        assert purchase.settled_on == _JAN_21
        assert recorded_settle_day(purchase).basis is SettledDayBasisEnum.ENTERED
        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")
        assert _owed(seed_user, card, _JAN_21) == Decimal("305.00")
        assert _owed(seed_user, card, _JAN_22) == Decimal("305.00")

    def test_a_refund_made_by_then_stays_on_the_statement_it_was_made_in(
        self, seed_user, seed_periods,
    ):
        """Opened Jan 4 owing $2,000.00, $500.00 back that day: 2% of 1,500 = $30.00.

        The Jan 5 statement is valued at the end of Jan 4.  The refund joins the card on
        Jan 5 and is dated Jan 4, so Jan 27's minimum reads it as made before the close,
        ticked on Jan 20's $1,500.00 or not.  Dated the day it joins, it would be after
        the close and the minimum the whole 2% of 2,000 = $40.00.
        """
        card = self._added(seed_user, "2000.00", _JAN_4)
        refund = _bought(seed_user, seed_periods, card, _JAN_4, amount="-500.00")
        template = _scheduled(seed_user, card, CardPaymentModeEnum.MINIMUM_PAYMENT)
        assert _price(template, _JAN_27, _JAN_23) == Decimal("30.00")

        _true_up(card, "1500.00", _JAN_20)
        assert _tick(_statement(seed_user, card), purchases={refund.id}) == 1

        assert _price(template, _JAN_27, _JAN_23) == Decimal("30.00")
