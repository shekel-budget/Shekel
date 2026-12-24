"""
Shekel Budget App -- Undo payment takes the row off the card (task#3055, task#6502)

**ruling#2887**, "Paid means paid": a Credit press puts the row on the card
(task#2929), stored Paid with its payment on the card and drawn Credit
(task#3054).  Undo payment says no such payment was made, so it sets the row
back to Projected and the status seam takes its payment away
(``status_seam._covering._undo_payment``, step#6229; it kept the payment and
moved it onto the row's own account until then): a later Paid leaves
checking, and a later Credit puts it back on the card.  It was "Undo CC", a
verb of its own for a row on a card, until task#6502; a row paid from checking
is undone by the same act now.

**The one example**: $800 of groceries dated Jan 3, its row in the Jan 2
paycheck, on a card whose books open before Jan 2, closing on the 5th and due
on the 27th.  Checking opens at $1,000.00.  Each figure is worked in the test
that asserts it.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.services import cash_ledger, status_seam, transaction_service
from app.services.grid_view_service import DrawnStatus, drawn_status
from app.services.ledger_lines import linked_key
from app.services.settle_day import SettleDay
from tests._cards import DRAWN_CREDIT, DRAWN_PAID
from tests._ledger_reads import ledger_net
from tests._test_helpers import typed
from tests.test_services.test_card_payment_follows_what_is_owed import _balances
from tests.test_services.test_card_payment_price import _card
from tests.test_services.test_credit_puts_the_row_on_the_card import _groceries, _press

_ZERO = Decimal("0.00")
_EIGHT_HUNDRED = Decimal("800.00")
_JAN_3 = date(2026, 1, 3)
_JAN_10 = date(2026, 1, 10)


def _status(member):
    """The ``ref.statuses.id`` of *member*."""
    return ref_cache.status_id(member)


def _undo(row):
    """Press Undo payment on *row* and commit; return the row read fresh."""
    transaction_service.undo_payment(row)
    db.session.commit()
    db.session.expire_all()
    return db.session.get(Transaction, row.id)


def _paid_on(row, day):
    """Mark *row* Paid with nothing named, as the one-click tick does, on *day*."""
    transaction_service.settle_transaction(
        row, settle_day=SettleDay(day=day, basis=SettledDayBasisEnum.ENTERED),
    )
    db.session.commit()
    db.session.expire_all()
    return db.session.get(Transaction, row.id)


class TestUndoPaymentTakesTheRowOffTheCard:
    """The row goes back to Projected, planned on checking, its payment gone."""

    def test_the_row_is_projected_on_checking_with_no_payment(
        self, seed_user, seed_periods,
    ):
        """The $800.00 payment is gone; drawn Projected, to be paid from checking.

        The same movement waited on checking, un-dated, until step#6229.
        """
        _card(seed_user)
        row = _press(_groceries(seed_user, seed_periods[0]))
        movement_id = status_seam.covering_movement_of(row).id

        row = _undo(row)

        assert row.status_id == _status(StatusEnum.PROJECTED)
        assert row.settled_on is None
        assert row.entries == []
        assert db.session.get(TransactionEntry, movement_id) is None
        assert drawn_status(row) == DrawnStatus(
            name="Projected", is_settled=False, on_card=False,
        )
        assert status_seam.tender_account_id_of(row) == seed_user["account"].id

    def test_the_card_no_longer_owes_it(self, seed_user, seed_periods):
        """Read Jan 10: the card -$800.00 on Jan 3 before Undo payment, 0 - 0 = $0.00 after."""
        card = _card(seed_user)
        row = _press(_groceries(seed_user, seed_periods[0]))
        assert _balances(seed_user, card, _JAN_10, _JAN_3)[1] == Decimal("-800.00")

        _undo(row)

        assert _balances(seed_user, card, _JAN_10, _JAN_3)[1] == _ZERO

    def test_a_later_paid_leaves_checking(self, seed_user, seed_periods):
        """Undo payment, then Paid on Jan 10: checking 1,000 - 800 = $200.00, the card $0.00.

        The one-click tick names no account, so it books on the default
        (``tender_account_id_of``), the row's own account.  Before task#3055 the
        payment stayed on the card (trace S12): checking
        $1,000.00, the card -$800.00, and the row drawn Credit again.
        """
        card = _card(seed_user)
        row = _undo(_press(_groceries(seed_user, seed_periods[0])))

        row = _paid_on(row, _JAN_10)

        assert [m.account_id for m in row.entries] == [seed_user["account"].id]
        assert drawn_status(row) == DRAWN_PAID
        assert _balances(seed_user, card, _JAN_10, _JAN_10) == (Decimal("200.00"), _ZERO)

    def test_a_later_credit_puts_it_back_on_the_card(self, seed_user, seed_periods):
        """Undo payment, then Credit: $800.00 on the card from Jan 3 again, -$800.00."""
        card = _card(seed_user)
        row = _press(_groceries(seed_user, seed_periods[0]))

        row = _press(_undo(row))

        movement = status_seam.covering_movement_of(row)
        assert (movement.account_id, movement.amount, movement.settled_on) == (
            card.id, _EIGHT_HUNDRED, _JAN_3,
        )
        assert drawn_status(row) == DRAWN_CREDIT
        assert _balances(seed_user, card, _JAN_10, _JAN_3) == (
            Decimal("1000.00"), Decimal("-800.00"),
        )

    def test_a_figure_typed_on_the_card_goes_with_the_undo(self, seed_user, seed_periods):
        """$812.00 typed as what the card took, Undo payment, Paid: the plan's $800.00 leaves checking.

        The figure goes with the payment it recorded (step#6229), so
        1,000 - 800 = $200.00 on Jan 10.  A revert kept it until then (ruling
        R-BAL61): $812.00 left checking, 1,000 - 812 = $188.00.
        """
        card = _card(seed_user)
        row = _press(_groceries(seed_user, seed_periods[0]))
        transaction_service.apply_requested_status(
            row, row.status_id,
            stated=transaction_service.StatedRecord(figure=typed(Decimal("812.00"))),
        )
        db.session.commit()

        row = _paid_on(_undo(row), _JAN_10)

        movement = status_seam.covering_movement_of(row)
        assert (movement.account_id, movement.amount) == (
            seed_user["account"].id, _EIGHT_HUNDRED,
        )
        assert movement.figure_source_id == ref_cache.movement_figure_source_id(
            MovementFigureSourceEnum.RESOLVED,
        )
        assert _balances(seed_user, card, _JAN_10, _JAN_10) == (Decimal("200.00"), _ZERO)

    def test_a_payment_the_cards_statement_cleared_is_taken_away(
        self, seed_user, seed_periods,
    ):
        """Undo payment on a payment the card's statement showed: it goes, its link with it.

        The link is planted as the card's reconcile panel writes it, on the
        card's governing assertion.
        """
        card = _card(seed_user)
        row = _press(_groceries(seed_user, seed_periods[0]))
        movement = status_seam.covering_movement_of(row)
        movement.reconciled_by_id = cash_ledger.governing_anchor(card.id).anchor_id
        db.session.commit()
        assert status_seam.covering_movement_of(row).reconciled_by_id is not None

        row = _undo(row)

        assert row.entries == []
        assert row.reconciled_by_id is None
        assert row.status_id == _status(StatusEnum.PROJECTED)

    def test_the_posted_ledger_follows_the_payment(self, seed_user, seed_periods):
        """Credit posts -800.00 on the card, Undo payment reverses it, a later Paid posts it on checking.

        Each account's line of the ledger, as a change from before the press:
        the card -800.00 after Credit, then -800 + 800 = $0.00 after Undo payment;
        checking $0.00 until Paid on Jan 10 posts -800.00 there, the card still
        $0.00.
        """
        card = _card(seed_user)
        scenario_id = seed_user["scenario"].id
        ledgers = (linked_key(seed_user["account"]), linked_key(card))
        before = [ledger_net(db.session, ledger, scenario_id) for ledger in ledgers]

        def moved():
            """(checking, card): each account's net change since *before*."""
            return tuple(
                ledger_net(db.session, ledger, scenario_id) - start
                for ledger, start in zip(ledgers, before)
            )

        row = _press(_groceries(seed_user, seed_periods[0]))
        assert moved() == (_ZERO, -_EIGHT_HUNDRED)
        row = _undo(row)
        assert moved() == (_ZERO, _ZERO)
        _paid_on(row, _JAN_10)
        assert moved() == (-_EIGHT_HUNDRED, _ZERO)

    def test_a_second_undo_is_refused_and_changes_nothing(self, seed_user, seed_periods):
        """Undo payment on a row already off the card (a stale tab): refused in words, still a plan."""
        _card(seed_user)
        row = _undo(_press(_groceries(seed_user, seed_periods[0])))

        with pytest.raises(ValidationError, match=(
            "^Groceries is projected, so there is no payment to undo.$"
        )):
            transaction_service.undo_payment(row)

        db.session.rollback()
        db.session.expire_all()
        row = db.session.get(Transaction, row.id)
        assert row.status_id == _status(StatusEnum.PROJECTED)
        assert row.entries == []


class TestABillThatLivesOnTheCard:
    """A row whose own account is the card is planned there after its payment is undone."""

    def test_the_undo_leaves_it_planned_on_the_card(self, seed_user, seed_periods):
        """Paid on the card (drawn Credit), Undo payment: Projected, still the card's bill.

        The card is the account the bill names (ruling#2926), so it is
        planned there, and a bill on the card counts from its date marked or not
        (task#2928): the card still reads 0 - 800 = -$800.00 on Jan 3.  Whether
        a later Paid on such a row should leave checking instead is task#2931's,
        which stops offering Paid on it.
        """
        card = _card(seed_user)
        row = _groceries(seed_user, seed_periods[0], account=card)
        row = _paid_on(row, _JAN_3)
        assert drawn_status(row) == DRAWN_CREDIT
        assert status_seam.is_put_on_a_card(row) is False

        row = _undo(row)

        assert row.status_id == _status(StatusEnum.PROJECTED)
        assert row.entries == []
        assert status_seam.tender_account_id_of(row) == card.id
        assert _balances(seed_user, card, _JAN_10, _JAN_3)[1] == Decimal("-800.00")


class TestARowNotOnACard:
    """The one act, on a row whose payment is not on a card, and on one holding none.

    "Undo CC" refused every such row until task#6502, a paid one with "Only
    Credit transactions can be unmarked".
    """

    def test_a_row_paid_from_checking_is_undone_by_the_same_act(
        self, seed_user, seed_periods,
    ):
        """Paid from checking on Jan 10, then undone: checking 200.00 -> 1,000.00.

        Read Jan 10: 1,000 - 800 = $200.00 with the payment, and $1,000.00
        without it, the row planned on checking again and landing the next day
        (ruling R-G).  The card, never touched, stays $0.00.
        """
        card = _card(seed_user)
        row = _paid_on(_groceries(seed_user, seed_periods[0]), _JAN_10)
        assert _balances(seed_user, card, _JAN_10, _JAN_10) == (Decimal("200.00"), _ZERO)

        row = _undo(row)

        assert row.status_id == _status(StatusEnum.PROJECTED)
        assert (row.settled_on, row.entries) == (None, [])
        assert _balances(seed_user, card, _JAN_10, _JAN_10) == (Decimal("1000.00"), _ZERO)

    def test_a_cancelled_row_is_refused_and_stays_cancelled(self, seed_user, seed_periods):
        """Cancelled in another tab: a button that says "Undo payment" brings no plan back."""
        row = _groceries(seed_user, seed_periods[0])
        transaction_service.apply_requested_status(row, _status(StatusEnum.CANCELLED))
        db.session.commit()

        with pytest.raises(ValidationError, match=(
            "^Groceries is cancelled, so there is no payment to undo.$"
        )):
            transaction_service.undo_payment(row)

        db.session.commit()
        db.session.expire_all()
        assert db.session.get(Transaction, row.id).status_id == (
            _status(StatusEnum.CANCELLED)
        )
