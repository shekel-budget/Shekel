"""
Shekel Budget App -- What a page may promise about undoing a payment (task#6501)

A paid item's planned amount, paycheck and due date stay locked until its
payment is undone, so a page that meets the lock tells the owner to undo first.
It may say that only where the undo would be accepted: where it would be
refused, the page gives that refusal's own reason instead (step#6229).
``status_seam``'s way-back functions are the one answer, and each case here
grades the words against what the door then does.

**The bill**: $80.00, "Pharmacy", in the Jan 2 paycheck on checking.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.ref import Status
from app.services import status_seam, transaction_service
from app.services.state_machine import PlanFact
from app.utils.dates import display_today
from tests._cards import add_card
from tests._events import payment_of
from tests._test_helpers import (
    add_entry,
    add_txn,
    generate_row_of,
    make_expense_template,
    undo_payment,
)
from tests.test_services.test_carry_forward_service.test_a_revert_undoes_the_carry import (
    _carried,
)

# Pylint: ``shekel-private-module-import`` -- the one way a test records a
# redemption as the Redeem door does (``test_statement_reconcile``'s).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import redeemed_by_hand

_EVERY_FACT = tuple(PlanFact)


def _status(member):
    """The ``ref.statuses`` row of *member*."""
    return db.session.get(Status, ref_cache.status_id(member))


def _pharmacy(seed_user, period, *, is_income=False):
    """The $80.00 item in *period*, committed."""
    row = add_txn(
        db.session, seed_user, period, "Pharmacy", Decimal("80.00"),
        is_income=is_income,
    )
    db.session.commit()
    return row


def _paid(row):
    """Mark *row* paid as its button does, commit, and return it."""
    transaction_service.settle_transaction(row)
    db.session.commit()
    return row


class TestTheActsName:
    """What undoing is called follows what the row holds."""

    def test_a_bills_is_its_payment(self, seed_user, seed_periods):
        """A paid bill holds a payment."""
        row = _paid(_pharmacy(seed_user, seed_periods[0]))
        assert status_seam.undo_act(row) == "undo the payment"

    def test_money_coming_in_is_a_deposit(self, seed_user, seed_periods):
        """Income received holds one too, and it is a deposit."""
        row = _paid(_pharmacy(seed_user, seed_periods[0], is_income=True))
        assert status_seam.undo_act(row) == "undo the deposit"

    @pytest.mark.parametrize("bought, act", [
        (("30.00",), "reopen the envelope"), ((), "undo the payment"),
    ])
    def test_an_envelope_closed_from_its_purchases_is_reopened(
        self, seed_user, seed_periods, bought, act,
    ):
        """Closed from a $30.00 purchase it holds no payment; closed at its budget it does."""
        template = make_expense_template(
            db.session, seed_user, amount="80.00", name="Groceries", is_envelope=True,
        )
        row = generate_row_of(template, seed_periods[0])
        for amount in bought:
            add_entry(
                db.session, seed_user, row, Decimal(amount), seed_periods[0].start_date,
            )
        db.session.commit()
        row = _paid(row)

        assert (payment_of(row) is None) is bool(bought), "CONTROL: what it holds"
        assert status_seam.undo_act(row) == act


class TestTheLocksWords:
    """The facts the save named, and the way to change them."""

    @pytest.mark.parametrize("edited, said", [
        ((PlanFact.AMOUNT,), "its planned amount is locked. To change it, "),
        ((PlanFact.PAYCHECK, PlanFact.DUE_DATE),
         "its paycheck and due date are locked. To change them, "),
        (_EVERY_FACT,
         "its planned amount, paycheck and due date are locked. To change them, "),
    ])
    def test_it_names_what_the_save_tried_and_the_undo(
        self, seed_user, seed_periods, edited, said,
    ):
        """The category, open on a paid row, is never among them."""
        row = _paid(_pharmacy(seed_user, seed_periods[0]))

        assert status_seam.locked_edit_refusal(row, None, edited) == (
            f"Pharmacy is paid, so {said}undo the payment first."
        )

    def test_a_cancelled_item_names_the_undo_of_its_cancel(self, seed_user, seed_periods):
        """Nothing was paid, so there is nothing to undo, and the category is locked too."""
        row = _pharmacy(seed_user, seed_periods[0])
        transaction_service.apply_requested_status(
            row, ref_cache.status_id(StatusEnum.CANCELLED),
        )
        db.session.commit()

        assert status_seam.locked_edit_refusal(row, None, _EVERY_FACT) == (
            "Pharmacy is cancelled, so its planned amount, category, paycheck and "
            "due date are locked. To change them, undo the cancel first."
        )

    @pytest.mark.parametrize("paid, new_status, edited", [
        (False, None, _EVERY_FACT),
        (True, None, (PlanFact.CATEGORY,)),
        (True, None, ()),
        (True, StatusEnum.PROJECTED, _EVERY_FACT),
    ])
    def test_what_may_go_on_is_told_nothing(
        self, seed_user, seed_periods, paid, new_status, edited,
    ):
        """An unpaid item, a paid one's category or notes, and a save that also undoes it."""
        row = _pharmacy(seed_user, seed_periods[0])
        if paid:
            _paid(row)
        assert status_seam.locked_edit_refusal(
            row, None if new_status is None else _status(new_status), edited,
        ) is None


class TestWhereTheUndoIsRefused:
    """The words are the door's own refusal, and the door does refuse."""

    def test_an_envelope_whose_leftover_was_spent(self, seed_user, seed_periods):
        """Its leftover went into an envelope already paid: that one first."""
        source, target = _carried(seed_user, seed_periods)
        _paid(target)
        assert "Undo or reopen that one first" in status_seam.undo_refusal(source)

        words = status_seam.locked_edit_refusal(source, None, (PlanFact.AMOUNT,))

        with pytest.raises(ValidationError) as refused:
            undo_payment(source)
        db.session.rollback()
        assert words == (
            f"Spending Money is paid, so its planned amount is locked. {refused.value}"
        )

        undo_payment(target)
        assert status_seam.undo_refusal(source) is None, "the remedy it names works"
        undo_payment(source)

    @pytest.mark.usefixtures("seed_periods_today")
    def test_a_cards_cash_back(self, seed_user):
        """It stays paid, and the words send the owner to the list under it."""
        card = add_card(seed_user)
        db.session.commit()
        row = redeemed_by_hand(seed_user, card, "25.00", on=display_today()).transaction

        words = status_seam.undo_refusal(row)

        assert words == (
            f"{row.name} is cash back your card has already redeemed, so it stays "
            "paid. To correct or remove a redemption, edit or delete it in the list "
            "under the row."
        )
        with pytest.raises(ValidationError) as refused:
            undo_payment(row)
        assert str(refused.value) == words
        db.session.rollback()
