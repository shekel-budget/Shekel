"""
Shekel Budget App -- a row Credit put on a card is inside its typed balance only once ticked

Plan step **credit_card:CC-6**, its task task#5065 (ruling **ruling#5061**, answer 2A): a
row Credit put on the card takes the purchase's rule (ruling#5060) and joins the card's
tick list.  Its day is the day he bought it, not the day it posted, so no balance typed for
the card holds it until it is ticked there or a bank line dates it.

**The one example** is the task's: checking has $1,000.00, a $500.00 groceries envelope and
a $55.00 pharmacy bill, both in the Jan 16 paycheck, and Credit puts the $55.00 on the card.
$250.00 is typed for the card on Jan 20.  Not posted yet, the card owes 250 + 55 =
**$305.00**, the Jan 30 payoff is $305.00 and checking is left 1,000 - 500 - 305 =
**$195.00**.  Ticked, the $250.00 held it: $250.00, $250.00 and 1,000 - 500 - 250 =
**$250.00**.  **Paydays are Jan 2, Jan 16, Jan 30 and Feb 13.**

**The failing control** is the date rule: the $250.00 held the row the moment Credit was
pressed, ticked or not, so the card owed $250.00 and checking read $250.00, $55.00 too high,
while the charge was still pending.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import SettledDayBasisEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import (
    cash_ledger,
    reconcile_service,
    status_seam,
    transaction_service,
)
from app.services.balance_at import (
    BalanceContext,
    card_books,
    cash_anchor_history,
    cash_balance_at,
    records_balance_at,
)
from app.services.settle_day import SettleDay
from tests._cards import add_savings
from tests._test_helpers import (
    add_txn,
    create_account_via_service,
    freeze_today,
    outstanding_set_of,
)
from tests.test_services.test_a_card_purchase_waits_for_its_tick import (
    _bought,
    _checking_after,
    _owed,
)
from tests.test_services.test_card_bill_counts_from_its_date import _envelope
from tests.test_services.test_card_payment_follows_what_is_owed import _payoff, _true_up
from tests.test_services.test_card_payment_price import _card, _price, _spend
from tests.test_services.test_card_reconcile_tick_keeps_its_date import (
    _statement,
    _tick,
)

_JAN_5 = date(2026, 1, 5)
_JAN_16 = date(2026, 1, 16)
_JAN_17 = date(2026, 1, 17)
_JAN_18 = date(2026, 1, 18)
_JAN_19 = date(2026, 1, 19)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_22 = date(2026, 1, 22)
_JAN_23 = date(2026, 1, 23)
_JAN_30 = date(2026, 1, 30)

_BILL = reconcile_service.OfferKind.BILL
_DEPOSIT = reconcile_service.OfferKind.DEPOSIT


def _pharmacy(seed_user, period, on, *, amount="55.00", **planned):
    """The $55.00 Pharmacy row planned in *period*, dated *on*, committed.

    *planned* is ``add_txn``'s own: the ``account`` it is planned on, ``is_income``.
    """
    row = add_txn(
        db.session, seed_user, period, "Pharmacy", Decimal(amount),
        due_date=on, **planned,
    )
    db.session.commit()
    return row


def _credit(row, **kwargs):
    """Press Credit on *row* and commit; return its payment on the card, read fresh."""
    transaction_service.mark_as_credit(row, **kwargs)
    db.session.commit()
    return _payment(row)


def _payment(row):
    """*row*'s one payment, read fresh."""
    db.session.expire_all()
    [payment] = db.session.get(Transaction, row.id).covering_movements
    return payment


def _put_on_the_card(seed_user, seed_periods, on):
    """The example's $55.00 row, dated *on* in the Jan 16 paycheck, put on the card."""
    return _credit(_pharmacy(seed_user, seed_periods[1], on))


def _offers(seed_user, account):
    """What *account*'s list offers against its latest balance."""
    return outstanding_set_of(_statement(seed_user, account))


class TestItCountsOnTopOfATypedBalance:
    """Not ticked, no balance typed for the card holds it."""

    @pytest.mark.parametrize("dated,paid", [
        (_JAN_20, ("0.00", "305.00")), (_JAN_5, ("55.00", "250.00")),
    ], ids=["that_day", "before"])
    @pytest.mark.parametrize("pressed_first", [True, False])
    def test_the_card_owes_what_was_typed_plus_it(
        self, seed_user, seed_periods, dated, paid, pressed_first,
    ):
        """$250.00 typed Jan 20: $305.00 owed and paid, $195.00 left in checking.

        The same whether Credit was pressed before or after the balance was typed, and for
        a row dated that day or two weeks before.  Dated Jan 5 the card owed it by Jan 16
        too, so that payday's payoff, not marked, pays the $55.00 and Jan 30's the $250.00.
        *paid* is what the two ask, Jan 16's then Jan 30's.
        """
        jan_16, jan_30 = paid
        card = _card(seed_user)
        template = _payoff(seed_user, card)
        _envelope(seed_user, seed_periods[1], "500.00")
        row = _pharmacy(seed_user, seed_periods[1], dated)
        if pressed_first:
            _credit(row)
        _true_up(card, "250.00", _JAN_20)
        if not pressed_first:
            _credit(row)

        assert _owed(seed_user, card, _JAN_20) == Decimal("305.00")
        assert _price(template, _JAN_16, _JAN_23) == Decimal(jan_16)
        assert _price(template, _JAN_30, _JAN_23) == Decimal(jan_30)
        assert _checking_after(seed_user) == Decimal("195.00")

    def test_its_own_day_does_not_move(self, seed_user, seed_periods):
        """Dated Jan 18: $0.00 on Jan 17, $55.00 on Jan 18 and 19, 250 + 55 on Jan 20."""
        card = _card(seed_user)
        _put_on_the_card(seed_user, seed_periods, _JAN_18)
        _true_up(card, "250.00", _JAN_20)

        assert [
            _owed(seed_user, card, day) for day in (_JAN_17, _JAN_18, _JAN_19, _JAN_20)
        ] == [Decimal("0.00"), Decimal("55.00"), Decimal("55.00"), Decimal("305.00")]

    def test_the_true_up_books_no_correction_for_it(self, seed_user, seed_periods):
        """$250.00 of the card's own records and $250.00 typed: nothing to correct."""
        card = _card(seed_user)
        _spend(seed_user, card, seed_periods[1], "250.00", _JAN_17)
        _put_on_the_card(seed_user, seed_periods, _JAN_18)
        _true_up(card, "250.00", _JAN_20)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)

        newest = cash_anchor_history(card, ctx).rows[0]

        assert records_balance_at(card, ctx, _JAN_20).balance == Decimal("-250.00")
        assert (newest.ledger, newest.correction) == (
            Decimal("-250.00"), Decimal("0.00"),
        )

    def test_a_refund_received_into_the_card_waits_too(self, seed_user, seed_periods):
        """$55.00 back, planned on checking and Received into the card: 250 - 55 = $195.00.

        Listed at -$55.00, as a refund in an envelope is.  Ticked, it is inside: $250.00.
        """
        card = _card(seed_user)
        row = _pharmacy(seed_user, seed_periods[1], _JAN_18, is_income=True)
        transaction_service.settle_transaction(row, tender_account_id=card.id)
        db.session.commit()
        _true_up(card, "250.00", _JAN_20)

        assert _owed(seed_user, card, _JAN_20) == Decimal("195.00")
        [group] = _offers(seed_user, card).groups
        assert (group.kind, group.charge.amount) == (_DEPOSIT, Decimal("-55.00"))

        assert _tick(_statement(seed_user, card), purchases={_payment(row).id}) == 1

        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")


class TestATickPutsItInsideThatBalance:
    """Ticked, it is inside the balance it was ticked on, that one exactly."""

    @pytest.mark.parametrize("dated,jan_19,paid", [
        (_JAN_20, "0.00", ("0.00", "250.00")), (_JAN_5, "55.00", ("55.00", "195.00")),
    ])
    def test_the_card_owes_what_was_typed(
        self, seed_user, seed_periods, dated, jan_19, paid,
    ):
        """$250.00 typed Jan 20 and ticked there: $250.00 owed, paid, and left in checking.

        Dated Jan 5, Jan 16's payoff pays $55.00 of the $250.00 and Jan 30's the $195.00.
        *paid* is what the two ask, Jan 16's then Jan 30's.
        """
        jan_16, jan_30 = paid
        card = _card(seed_user)
        template = _payoff(seed_user, card)
        _envelope(seed_user, seed_periods[1], "500.00")
        payment = _put_on_the_card(seed_user, seed_periods, dated)
        _true_up(card, "250.00", _JAN_20)

        assert _tick(_statement(seed_user, card), purchases={payment.id}) == 1

        assert _owed(seed_user, card, _JAN_19) == Decimal(jan_19)
        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")
        assert _price(template, _JAN_16, _JAN_23) == Decimal(jan_16)
        assert _price(template, _JAN_30, _JAN_23) == Decimal(jan_30)
        assert _checking_after(seed_user) == Decimal("250.00")

    def test_the_tick_writes_the_link_and_no_day(self, seed_user, seed_periods):
        """Dated Jan 18, ticked on Jan 20's balance: still Jan 18, still the owner's word."""
        card = _card(seed_user)
        payment = _put_on_the_card(seed_user, seed_periods, _JAN_18)
        _true_up(card, "250.00", _JAN_20)
        statement = _statement(seed_user, card)

        assert _tick(statement, purchases={payment.id}) == 1

        row = db.session.query(Transaction).filter_by(name="Pharmacy").one()
        [payment] = row.covering_movements
        entered = ref_cache.settled_day_basis_id(SettledDayBasisEnum.ENTERED)
        assert payment.reconciled_by_id == cash_ledger.governing_anchor(card.id).anchor_id
        assert (payment.settled_on, payment.settled_day_basis_id) == (_JAN_18, entered)
        assert payment.purchased_on == _JAN_18
        assert (row.settled_on, row.settled_day_basis_id) == (_JAN_18, entered)

    def test_ticked_on_a_later_balance_the_days_between_keep_it(
        self, seed_user, seed_periods,
    ):
        """$250.00 typed Jan 20, $305.00 typed Jan 22 and ticked there: $305.00 each day."""
        card = _card(seed_user)
        payment = _put_on_the_card(seed_user, seed_periods, _JAN_20)
        _true_up(card, "250.00", _JAN_20)
        _true_up(card, "305.00", _JAN_22)
        days = (_JAN_20, _JAN_21, _JAN_22)
        assert [_owed(seed_user, card, day) for day in days] == [
            Decimal("305.00"), Decimal("305.00"), Decimal("360.00"),
        ]

        assert _tick(_statement(seed_user, card), purchases={payment.id}) == 1

        assert [_owed(seed_user, card, day) for day in days] == [Decimal("305.00")] * 3

    def test_undo_cc_takes_the_tick_back(self, seed_user, seed_periods):
        """Ticked on $250.00, undone and put back on the card: $305.00 again, and listed.

        Undone, the card owes what was typed, $250.00, because the balance stated no row.
        """
        card = _card(seed_user)
        payment = _put_on_the_card(seed_user, seed_periods, _JAN_18)
        _true_up(card, "250.00", _JAN_20)
        _tick(_statement(seed_user, card), purchases={payment.id})
        row = db.session.query(Transaction).filter_by(name="Pharmacy").one()

        transaction_service.undo_credit(row)
        db.session.commit()

        assert _payment(row).reconciled_by_id is None
        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")

        assert _credit(row).reconciled_by_id is None
        assert _owed(seed_user, card, _JAN_20) == Decimal("305.00")
        assert _offers(seed_user, card).purchase_total == Decimal("55.00")

    def test_the_books_the_ledger_reads_still_add_up(self, seed_user, seed_periods):
        """The card's items, movements and corrections sum to its balance, ticked or not."""
        card = _card(seed_user)
        payment = _put_on_the_card(seed_user, seed_periods, _JAN_18)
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
        _tick(_statement(seed_user, card), purchases={payment.id})
        assert _adds_up() == [True] * 5


class TestTheListOffersIt:
    """The card's list names it with the purchases, and offers what counts on top."""

    def test_it_is_one_line_by_its_rows_name(self, seed_user, seed_periods):
        """"Pharmacy", dated Jan 18, $55.00, in the Jan 16 paycheck, among the bills."""
        card = _card(seed_user)
        payment = _put_on_the_card(seed_user, seed_periods, _JAN_18)
        _true_up(card, "250.00", _JAN_20)

        [group] = _offers(seed_user, card).groups

        assert (group.name, group.kind, group.period.start_date) == (
            "Pharmacy", _BILL, seed_periods[1].start_date,
        )
        assert group.settle is None
        assert group.charge == reconcile_service.OutstandingPurchase(
            entry_id=payment.id, purchased_on=_JAN_18, description="Pharmacy",
            amount=Decimal("55.00"), kind=_BILL,
        )

    def test_the_lists_total_is_what_counts_on_top(self, seed_user, seed_periods):
        """A $40.00 purchase and the $55.00 row: $95.00 listed, and $250.00 + 95 owed.

        The balance hands the list what it counts on top (task#5094), and each kind of row
        the rule leaves out is here as well: a $30.00 bill that lives on the card and a
        $20.00 row bought after the balance.
        """
        card = _card(seed_user)
        _bought(seed_user, seed_periods, card, _JAN_18, amount="40.00")
        _put_on_the_card(seed_user, seed_periods, _JAN_18)
        bill = _pharmacy(
            seed_user, seed_periods[1], _JAN_17, amount="30.00", account=card,
        )
        transaction_service.settle_transaction(bill)
        _credit(_pharmacy(seed_user, seed_periods[1], _JAN_21, amount="20.00"))
        _true_up(card, "250.00", _JAN_20)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)

        assert _offers(seed_user, card).purchase_total == Decimal("95.00")
        assert records_balance_at(card, ctx, _JAN_20).on_top == Decimal("-95.00")
        assert _owed(seed_user, card, _JAN_20) == Decimal("345.00")

    def test_a_ticked_one_is_not_offered_again(self, seed_user, seed_periods):
        """Ticked on Jan 20's balance, Jan 22's list does not name it."""
        card = _card(seed_user)
        payment = _put_on_the_card(seed_user, seed_periods, _JAN_18)
        _true_up(card, "250.00", _JAN_20)
        _tick(_statement(seed_user, card), purchases={payment.id})
        _true_up(card, "300.00", _JAN_22)

        assert _offers(seed_user, card).is_empty
        assert _tick(_statement(seed_user, card), purchases={payment.id}) == 0
        assert _owed(seed_user, card, _JAN_22) == Decimal("300.00")


class TestWhatKeepsTheDateRule:
    """A bank line's day, a bill that lives on the card, and any account but a card."""

    @pytest.mark.parametrize(
        "posted_on,owed",
        [
            (_JAN_20, ("250.00", "250.00", "250.00")),
            (_JAN_22, ("250.00", "250.00", "305.00")),
        ],
        ids=["by_the_balance", "after_it"],
    )
    def test_a_bank_lines_day_decides(self, seed_user, seed_periods, posted_on, owed):
        """$250.00 typed Jan 20.  The bank took it Jan 20, inside; Jan 22, on top from then."""
        card = _card(seed_user)
        _true_up(card, "250.00", _JAN_20)
        row = _pharmacy(seed_user, seed_periods[1], _JAN_18)
        _credit(row)

        status_seam.apply_status_change(
            row, row.status_id,
            settle_day=SettleDay(day=posted_on, basis=SettledDayBasisEnum.OBSERVED),
        )
        db.session.commit()

        assert tuple(
            _owed(seed_user, card, day) for day in (_JAN_20, _JAN_21, _JAN_22)
        ) == tuple(map(Decimal, owed))
        assert _offers(seed_user, card).is_empty

    def test_a_bill_that_lives_on_the_card_is_inside(self, seed_user, seed_periods):
        """The same $55.00 planned on the card and marked Paid there: $250.00, not listed.

        Rulings ruling#2926 and ruling#5061: marked or not, its date decides.
        """
        card = _card(seed_user)
        bill = _pharmacy(seed_user, seed_periods[1], _JAN_18, account=card)
        transaction_service.settle_transaction(bill)
        db.session.commit()
        _true_up(card, "250.00", _JAN_20)

        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")
        assert _offers(seed_user, card).is_empty

    def test_a_savings_bill_paid_from_checking_keeps_the_date_rule(
        self, seed_user, seed_periods,
    ):
        """$55.00 planned on Savings and paid from checking Jan 18: $945.00 typed is $945.00.

        Checking is no card, so the balance typed holds what was paid by then: by the
        card's rule it would read 945 - 55 = $890.00.
        """
        checking = seed_user["account"]
        savings = add_savings(seed_user)
        bill = _pharmacy(seed_user, seed_periods[1], _JAN_18, account=savings)
        transaction_service.settle_transaction(
            bill, tender_account_id=checking.id,
            settle_day=SettleDay(day=_JAN_18, basis=SettledDayBasisEnum.ENTERED),
        )
        db.session.commit()
        _true_up(checking, "-945.00", _JAN_20)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=_JAN_23)

        assert cash_balance_at(checking, ctx, _JAN_20) == Decimal("945.00")
        assert _offers(seed_user, checking).is_empty


class TestCreditDatedInsideTheCardsOpening:
    """Refused, and told the way past it: the opening typed may have left the charge out."""

    def _added(self, seed_user):
        """A Visa added owing $250.00 on Jan 20, its books opening that day."""
        card = create_account_via_service(
            seed_user, db.session, "Credit Card", "Visa", Decimal("-250.00"), _JAN_20,
        )
        db.session.commit()
        return card

    @pytest.mark.parametrize("today,says", [
        (_JAN_20, "press Credit tomorrow with 2026-01-21 or later"),
        (_JAN_22, "press Credit with 2026-01-21 or later"),
    ])
    def test_the_refusal_names_a_press_that_works(
        self, seed_user, seed_periods, monkeypatch, today, says,
    ):
        """Dated Jan 18, on the opening day and two days after it.

        The press the sentence names is then made, on the first day it says it can be:
        250 + 55 = $305.00 from Jan 21, and $250.00 on Jan 20.
        """
        card = self._added(seed_user)
        row = _pharmacy(seed_user, seed_periods[1], _JAN_18)
        freeze_today(monkeypatch, today)

        with pytest.raises(ValidationError) as refused:
            transaction_service.mark_as_credit(row)
        db.session.rollback()

        assert str(refused.value).startswith("Money cannot have moved on 2026-01-18")
        assert str(refused.value).endswith(
            f'If that balance left Pharmacy out, {says} under "Money moved on".'
        )

        freeze_today(monkeypatch, max(today, _JAN_21))
        _credit(row, day=_JAN_21)

        assert _owed(seed_user, card, _JAN_20) == Decimal("250.00")
        assert _owed(seed_user, card, _JAN_21) == Decimal("305.00")

    def test_a_bill_that_lives_on_the_card_is_not_told_to_press_credit(
        self, seed_user, seed_periods,
    ):
        """Paid on a bill dated Jan 18 there: the opening holds it, and nothing more is said."""
        card = self._added(seed_user)
        bill = _pharmacy(seed_user, seed_periods[1], _JAN_18, account=card)

        with pytest.raises(ValidationError) as refused:
            transaction_service.settle_transaction(bill)
        db.session.rollback()

        assert "press Credit" not in str(refused.value)
