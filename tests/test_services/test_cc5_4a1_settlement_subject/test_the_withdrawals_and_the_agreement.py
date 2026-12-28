"""A re-point or a deleted bill withdraws the match naming the payment, and the bank agreement
reads a payment's claim through the movement.

A payment goes on the card by a Credit press, and a "Paid from" correction
re-points one onto Savings: since ruling#3227 "Paid from" names a cash
account, never a card.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.services import (
    bank_agreement,
    match_press,
    match_withdrawal,
    status_seam,
    transaction_service,
)
from app.services.balance_at import BalanceContext
from app.services.statement_match import RowKind
from app.services.transaction_service import settle_transaction
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._events import match_on, matches
from tests._explained import lines_explained_on
from tests._test_helpers import an_entered_day, generate_row_of, make_expense_template
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_transaction,
    an_import,
)

from ._helpers import (
    _HOTEL,
    _card,
    _savings,
    _hotel_bill,
    _payment,
    _on_the_card,
    _correct_tender,
    _first_day,
    _offered_for,
    _accept,
)


class TestARePointWithdrawsTheMatchNamingThePayment:
    """Ruling **R-CC46**: the correction goes through; the match it falsifies goes."""

    def test_a_paid_from_correction_withdraws_the_match_and_frees_the_line(
        self, app, seed_user,
    ):
        """The disclosure before, the withdrawal at the seam, the line free after."""
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            bank_day = _first_day(seed_user)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            settle_transaction(txn, settle_day=an_entered_day(bank_day))
            db.session.commit()
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-120.00",
                posted_on=bank_day, description="GROCERIES",
            )
            db.session.commit()
            _accept(seed_user, checking, [line], [txn])

            pending = status_seam.pending_payment_withdrawal(txn)
            assert pending.matches == 1
            assert [freed.line_id for freed in pending.lines] == [line.id]
            assert pending.lines[0].description == "GROCERIES"
            assert pending.lines[0].amount == Decimal("-120.00")
            assert len(matches()) == 1

            _correct_tender(txn, savings.id)

            assert _payment(txn).side.account_id == savings.id
            assert not matches()
            assert lines_explained_on(checking.id) == set()
            # ...and the payment is the SAVINGS screen's candidate now.
            (on_savings,) = _offered_for(seed_user, savings, txn)
            assert on_savings.kind is RowKind.SETTLEMENT
            assert _offered_for(seed_user, checking, txn) == EMPTY_LIST

    def test_a_payment_that_shares_its_line_moves_to_no_other_account(
        self, app, seed_user,
    ):
        """One -$200 line for Hotel $120 and Parking $80: refused, and both stand (ruling#563).

        Hotel's payment moved to Savings and Parking's match stood, flagged, until step#7250.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            bank_day = _first_day(seed_user)
            hotel = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            other = generate_row_of(
                make_expense_template(
                    db.session, seed_user, amount="80.00",
                    name="Parking", category_key="Rent",
                ),
                seed_user["bootstrap_period"],
            )
            db.session.commit()
            for row in (hotel, other):
                settle_transaction(row, settle_day=an_entered_day(bank_day))
            db.session.commit()
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-200.00", posted_on=bank_day,
            )
            db.session.commit()
            _accept(seed_user, checking, [line], [hotel, other])
            match = match_on(line.id)
            assert match.line_ids == {line.id}
            assert match.event_refs == {_payment(hotel).ref, _payment(other).ref}
            assert not match.transfer_ids

            pending = status_seam.pending_payment_withdrawal(hotel)
            assert pending.matches == 0 and pending.lines == EMPTY_TUPLE

            with pytest.raises(ValidationError, match="with 1 other item[.]"):
                _correct_tender(hotel, savings.id)
            db.session.rollback()

            assert matches() == (match,)
            assert _payment(hotel).side.account_id == checking.id
            assert lines_explained_on(checking.id) == {line.id}

    def test_an_unmatched_payments_re_point_withdraws_nothing(
        self, app, seed_user,
    ):
        """The ordinary case, so the door's cost is a query and a no-op."""
        with app.app_context():
            savings = _savings(seed_user)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            settle_transaction(txn, settle_day=an_entered_day(_first_day(seed_user)))
            db.session.commit()

            pending = status_seam.pending_payment_withdrawal(txn)
            assert pending.matches == 0 and not pending.frees_a_line
            _correct_tender(txn, savings.id)

            assert _payment(txn).side.account_id == savings.id


class TestADeletedBillWithdrawsTheActNamingItsPaymentOnAnotherAccount:
    """The withdrawal's scope is the going SUBJECTS, not the going rows' account."""

    def test_deleting_a_checking_bill_matched_on_the_card_withdraws_the_cards_act(
        self, app, seed_user,
    ):
        """A bill that does not repeat, so nothing remembers it."""
        with app.app_context():
            card = _card(seed_user)
            bank_day = _first_day(seed_user)
            txn = a_transaction(
                seed_user, name="Hotel", amount="120.00", template=False,
            )
            db.session.commit()
            _on_the_card(txn, card, bank_day)
            line = a_bank_line(
                seed_user, an_import(seed_user, card), amount="-120.00",
                posted_on=bank_day, description="GROCERIES",
            )
            db.session.commit()
            _accept(seed_user, card, [line], [txn])

            pending = match_withdrawal.pending_for_rows([txn])
            assert pending.matches == 1
            assert [freed.line_id for freed in pending.lines] == [line.id]

            with match_press.Press(match_press.Shown(
                    transaction_service.preview_deletion(txn).withdrawn.line_ids,
                )) as press:
                outcome = transaction_service.delete_transaction(
                    txn, seed_user["user"].id,
                    press=press,
                )
            db.session.commit()

            assert outcome.is_remembered is False
            assert outcome.withdrawn.matches == 1
            assert not matches()
            assert lines_explained_on(card.id) == set()


class TestTheBankAgreementReadsAPaymentsClaimThroughTheMovement:
    """The day detail's match state for a covering fact, under both member homes."""

    def test_a_matched_payment_reads_as_matched_on_the_cards_day(
        self, app, seed_user,
    ):
        """A ``$120.00`` payment on the card reads matched once its line is accepted."""
        with app.app_context():
            card = _card(seed_user)
            bank_day = _first_day(seed_user)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            _on_the_card(txn, card, bank_day)
            line = a_bank_line(
                seed_user, an_import(seed_user, card), amount="-120.00",
                posted_on=bank_day,
            )
            db.session.commit()
            ctx = BalanceContext.build(seed_user["user"].id)
            before = bank_agreement.day_detail(card, ctx, bank_day)
            assert [(row.amount, row.matched) for row in before.rows] == [
                (-_HOTEL, False),
            ]

            _accept(seed_user, card, [line], [txn])

            after = bank_agreement.day_detail(
                card, BalanceContext.build(seed_user["user"].id), bank_day,
            )
            assert [(row.amount, row.matched) for row in after.rows] == [
                (-_HOTEL, True),
            ]
            assert [ln.matched for ln in after.lines] == [True]
