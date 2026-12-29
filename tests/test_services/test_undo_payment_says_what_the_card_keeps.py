"""
Shekel Budget App -- a paid bill's page says what the card keeps (task#3095)

**ruling#3955**: undoing a payment takes it off the card (task#3055), and
where the card's payoff already sent the money, the card keeps it.  The page
says so before the press: a read that changes nothing works out the card's
balance as if the payment were not on it, through the one fold the card's
balance always is (``balance_at.cash_balance_without_movement``), and the line
shows when that is above $0.00
(``transaction_service.payment_leaves_in_credit``).  A "Paid from" pick that
moves the payment to another account leaves the card the same (ruling#6496).

**The one example** (task#3095's): checking opens at $1,000.00; $800 of
groceries dated Jan 3, in the Jan 2 paycheck, put on the Visa by Credit; the
Visa's payoff row each payday works out what it owes, so Jan 16's is $800.
Each pass is read on Jan 20.  Each of the three worked cases checks the read
against the card's balance after the real undo, on a fresh pass: the line
says what the press then does.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ForeignAccountError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.balance_at import (
    BalanceContext,
    balance_at,
    cash_balance_at,
    cash_balance_without_movement,
)
from tests._card_payments import payday_payoff, payment_due, settle_payment
from tests._card_terms import a_visa
from tests._cards import tick_the_purchases
from tests._events import payment_of
from tests._typed_balances import true_up_card
from tests.test_services.test_credit_puts_the_row_on_the_card import _groceries, _press

_ZERO = Decimal("0.00")
_EIGHT_HUNDRED = Decimal("800.00")
_JAN_3 = date(2026, 1, 3)
_JAN_16 = date(2026, 1, 16)
_JAN_18 = date(2026, 1, 18)
_JAN_20 = date(2026, 1, 20)
_JAN_21 = date(2026, 1, 21)
_JAN_31 = date(2026, 1, 31)


def _pass(seed_user):
    """A read pass for the owner held at Jan 20."""
    return BalanceContext.build(seed_user["user"].id, as_of=_JAN_20)


def _on_the_visa(seed_user, seed_periods):
    """The Visa with its payoff, and the $800 groceries put on it by Credit."""
    card = a_visa(seed_user)
    template = payday_payoff(seed_user, card)
    row = _press(_groceries(seed_user, seed_periods[0]))
    return card, template, row


def _undo(row):
    """Press Undo payment on *row* and commit."""
    transaction_service.undo_payment(row)
    db.session.commit()
    db.session.expire_all()


def _card_after_the_press(seed_user, card, row, day):
    """Press Undo payment on *row*; return what the card holds at the end of *day*, read fresh."""
    _undo(row)
    return cash_balance_at(card, _pass(seed_user), day)


class TestTheLineSaysWhatTheCardKeeps:
    """The card's balance without the payment, and the line drawn from it."""

    def test_a_payoff_marked_paid_leaves_the_card_800_in_credit(
        self, seed_user, seed_periods,
    ):
        """Jan 16's $800 payoff marked Paid: the Visa would be $800.00 in credit.

        Now: -800 (Jan 3) + 800 (Jan 16) = $0.00.  Without the groceries'
        payment: 0 + 800 = $800.00.  After the press the card reads that
        $800.00 on Jan 20 and still on Jan 31, Jan 30's payoff working out
        $0.00 against a card owing nothing, and checking reads 1,000 - 800 -
        800 = -$600.00 from Jan 21, the groceries unpaid on it again
        (task#3095's figures).
        """
        card, template, row = _on_the_visa(seed_user, seed_periods)
        settle_payment(payment_due(template, _JAN_16), _JAN_16)
        ctx = _pass(seed_user)
        assert cash_balance_at(card, ctx, _JAN_20) == _ZERO

        left = transaction_service.payment_leaves_in_credit(row, ctx)

        assert (left.card.id, left.figure) == (card.id, _EIGHT_HUNDRED)
        assert left.by_an_undo is True
        _undo(row)
        after = _pass(seed_user)
        assert [cash_balance_at(card, after, day) for day in (_JAN_20, _JAN_31)] == [
            _EIGHT_HUNDRED, _EIGHT_HUNDRED,
        ]
        assert balance_at(seed_user["account"], after, _JAN_21) == Decimal("-600.00")

    @pytest.mark.parametrize("ticked", [True, False])
    def test_a_true_up_after_the_payoff_holds_the_card_at_zero(
        self, seed_user, seed_periods, ticked,
    ):
        """Paid, then the Visa trued up to owing $0.00 on Jan 18: no line.

        Without the payment the card holds 0 + 800 = $800.00 until Jan 18,
        and the true-up says $0.00 from then, so Jan 20 reads $0.00.  Today's
        balance plus the purchase would say 0 + 800 = $800.00 in credit
        where the card reads $0.00 (ruling#3955's option C).  Not ticked, the
        groceries count on top of the $0.00 (ruling ruling#5061), and leave with the
        press: $800.00 owed before it and the same $0.00 after.
        """
        card, template, row = _on_the_visa(seed_user, seed_periods)
        settle_payment(payment_due(template, _JAN_16), _JAN_16)
        true_up_card(card, "0.00", _JAN_18)
        if ticked:
            tick_the_purchases(card)
        ctx = _pass(seed_user)
        assert cash_balance_at(card, ctx, _JAN_20) == (
            _ZERO if ticked else -_EIGHT_HUNDRED
        )
        movement_id = payment_of(row).ref

        assert cash_balance_without_movement(card, ctx, _JAN_20, movement_id) == _ZERO
        assert transaction_service.payment_leaves_in_credit(row, ctx) is None
        assert _card_after_the_press(seed_user, card, row, _JAN_20) == _ZERO

    def test_a_payoff_not_yet_marked_has_sent_nothing(
        self, seed_user, seed_periods,
    ):
        """Jan 16's payoff unmarked: nothing was sent, so no line, and it re-prices.

        Read Jan 20 the unmarked row lands Jan 21 (ruling R-G), so the line's
        day holds no payment at all: without the purchase the card owes 0 =
        $0.00 on Jan 20, which is the line's whole answer.  The re-price is
        graded on Jan 21, the day the payoff lands: with the payment
        -800 + 800 = $0.00; without it the payoff works out what is then
        owed, $0.00, so 0 + 0 = $0.00.  Kept at its real $800 it would read
        0 + 800 = $800.00 there.
        """
        card, _template, row = _on_the_visa(seed_user, seed_periods)
        ctx = _pass(seed_user)
        movement_id = payment_of(row).ref
        assert cash_balance_at(card, ctx, _JAN_21) == _ZERO

        assert [
            cash_balance_without_movement(card, ctx, day, movement_id)
            for day in (_JAN_20, _JAN_21)
        ] == [_ZERO, _ZERO]
        assert transaction_service.payment_leaves_in_credit(row, ctx) is None
        assert _card_after_the_press(seed_user, card, row, _JAN_21) == _ZERO


class TestTheReadChangesNothing:
    """A read before the press: nothing written, nothing left on the pass."""

    def test_the_pass_still_reads_the_card_as_it_is(self, seed_user, seed_periods):
        """On one pass: $0.00, then the what-if's $800.00, then $0.00 again.

        The what-if is never stored where the pass keeps the card's fold, or
        the third read would return $800.00.  Committed and read back, the
        row is still Paid on the Visa from Jan 3: the read wrote nothing.
        """
        card, template, row = _on_the_visa(seed_user, seed_periods)
        settle_payment(payment_due(template, _JAN_16), _JAN_16)
        ctx = _pass(seed_user)
        movement_id = payment_of(row).ref

        readings = [
            cash_balance_at(card, ctx, _JAN_20),
            cash_balance_without_movement(card, ctx, _JAN_20, movement_id),
            cash_balance_at(card, ctx, _JAN_20),
        ]

        assert readings == [_ZERO, _EIGHT_HUNDRED, _ZERO]
        db.session.commit()
        db.session.expire_all()
        row = db.session.get(Transaction, row.id)
        payment = payment_of(row)
        assert row.status_id == ref_cache.status_id(StatusEnum.DONE)
        assert (payment.side.account_id, payment.happened_on) == (card.id, _JAN_3)

    def test_a_movement_on_another_account_is_refused(self, seed_user, seed_periods):
        """Checking asked to leave out the Visa's payment: refused, not read as it is."""
        _card_account, _template, row = _on_the_visa(seed_user, seed_periods)
        movement_id = payment_of(row).ref

        with pytest.raises(ValueError, match="holds no dated movement"):
            cash_balance_without_movement(
                seed_user["account"], _pass(seed_user), _JAN_20, movement_id,
            )

    def test_another_owners_pass_is_refused(
        self, seed_user, seed_periods, seed_second_user,
    ):
        """A pass built for another owner cannot read this owner's card."""
        _card_account, template, row = _on_the_visa(seed_user, seed_periods)
        settle_payment(payment_due(template, _JAN_16), _JAN_16)

        with pytest.raises(ForeignAccountError):
            transaction_service.payment_leaves_in_credit(
                row, BalanceContext.build(seed_second_user["user"].id, as_of=_JAN_20),
            )


class TestABillThatLivesOnTheCard:
    """The Visa's own $800 bill, paid there, with Jan 16's $800 payoff marked Paid.

    Its payment can leave the Visa two ways, and they leave it differently:
    moved to checking the bill is no longer the Visa's to pay; undone, it is
    planned on the Visa again and counts there from Jan 3, paid or not
    (task#2928).
    """

    @staticmethod
    def _paid_there(seed_user, seed_periods):
        """The Visa, and its own $800 groceries paid on it Jan 3, the payoff Paid Jan 16."""
        card = a_visa(seed_user)
        template = payday_payoff(seed_user, card)
        row = _groceries(seed_user, seed_periods[0], account=card)
        transaction_service.settle_transaction(row)
        db.session.commit()
        settle_payment(payment_due(template, _JAN_16), _JAN_16)
        ctx = _pass(seed_user)
        assert cash_balance_at(card, ctx, _JAN_20) == _ZERO, "CONTROL: -800 + 800"
        return card, row, transaction_service.payment_leaves_in_credit(row, ctx)

    def test_moved_to_checking_it_leaves_the_card_800_in_credit(
        self, seed_user, seed_periods,
    ):
        """"Paid from" changed to checking: 0 + 800 = $800.00, which the line says."""
        card, row, left = self._paid_there(seed_user, seed_periods)

        assert (left.card.id, left.figure) == (card.id, _EIGHT_HUNDRED)
        transaction_service.apply_requested_status(
            row, row.status_id,
            stated=transaction_service.StatedRecord(
                tender_account_id=seed_user["account"].id,
            ),
        )
        db.session.commit()
        db.session.expire_all()
        assert cash_balance_at(card, _pass(seed_user), _JAN_20) == left.figure

    def test_undone_it_leaves_the_card_owing_what_it_did(self, seed_user, seed_periods):
        """Undone: -800 + 800 = $0.00 on Jan 20 and after, so the undo says no line."""
        card, row, left = self._paid_there(seed_user, seed_periods)

        assert left.by_an_undo is False
        _undo(row)
        after = _pass(seed_user)
        assert [cash_balance_at(card, after, day) for day in (_JAN_20, _JAN_31)] == [
            _ZERO, _ZERO,
        ]


class TestNoLineWhereNothingIsOnACard:
    """No payment on a card: there is no line to draw."""

    def test_a_row_not_paid(self, seed_user, seed_periods):
        """$800 still Projected on checking: nothing is on a card."""
        a_visa(seed_user)
        row = _groceries(seed_user, seed_periods[0])

        assert transaction_service.payment_leaves_in_credit(row, _pass(seed_user)) is None

    def test_a_row_paid_from_checking(self, seed_user, seed_periods):
        """$800 paid from checking: its payment is on no card."""
        a_visa(seed_user)
        row = _groceries(seed_user, seed_periods[0])
        transaction_service.settle_transaction(row)
        db.session.commit()

        assert transaction_service.payment_leaves_in_credit(row, _pass(seed_user)) is None
