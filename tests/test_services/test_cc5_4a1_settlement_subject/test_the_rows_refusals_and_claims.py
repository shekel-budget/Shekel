"""A settlement is the row's record: the row's refusals apply to its payment, and the claims an act
already names see the row through it.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.exceptions import ValidationError
from app.extensions import db
from app.models.statement_match import StatementMatch, StatementMatchMember
from app.services import transfer_service
from app.services.statement_match import (
    RowKind,
    accept_match,
    matched_subjects,
)
from app.services.statement_match._claims import unmatched_rows
from app.services.transaction_service import settle_transaction
from tests._test_helpers import (
    an_entered_day,
    create_account_of_type,
    create_transfer,
    on_both_sides,
    undo_payment,
)
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    an_import,
    shown_by_the_other_statement,
)

from ._helpers import (
    _hotel_bill,
    _correct_tender,
    _first_day,
    _offered_for,
    _accept,
    _savings,
)


class TestTheRowsRefusalsApplyToItsPayment:
    """A SETTLEMENT is the row's record, so the row's refusals are its own."""

    def test_a_settled_transfer_sides_payment_refuses_a_correction(
        self, app, seed_user,
    ):
        """A transfer's figure is one, and Savings' statement has already stated it.

        ruling#5258 and ruling#5460: a settled side's payment takes the bank's
        figure until the other account's statement has shown the other side;
        here it has, at $100.00, so the two statements disagree about the
        transfer and the door refuses.

        The Checking side's payment is ticked as the transfer's side RECORD
        (``a_submission``'s ``transfers``), which hangs off the transfer since
        plan step ``balance:X-bi-6-4d-2`` (ruling **R-BAL88**); the case
        ticked the Checking shadow, whose ``covering_movements`` held it,
        until then (ruling **R-BAL167** class 4).
        """
        with app.app_context():
            checking = seed_user["account"]
            bank_day = _first_day(seed_user)
            savings = create_account_of_type(
                seed_user, db.session, "Savings", "Savings",
                anchor_balance=Decimal("100.00"),
                observed_on=seed_user["bootstrap_period"].start_date,
            )
            transfer = create_transfer(
                seed_user, checking, savings,
                seed_user["bootstrap_period"], amount=Decimal("100.00"),
            )
            transfer_service.settle_transfer(
                transfer.id, seed_user["user"].id,
                side_days=on_both_sides(
                    transfer.from_account_id, transfer.to_account_id,
                    an_entered_day(bank_day),
                ),
            )
            db.session.commit()
            shown_by_the_other_statement(
                seed_user, transfer, savings, amount="100.00",
                posted_on=bank_day,
            )
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-95.00", posted_on=bank_day,
            )
            db.session.commit()
            scope = a_scope(seed_user, checking)
            submission = a_submission(scope, lines=[line], transfers=[transfer])
            (reviewed,) = submission.rows
            assert reviewed.kind is RowKind.SETTLEMENT

            with pytest.raises(
                ValidationError, match="other account's statement already shows",
            ):
                accept_match(submission, scope)
            db.session.rollback()
            # Savings' match alone: Checking's was refused.
            assert db.session.query(StatementMatch).count() == 1


class TestTheClaimsSeeARowThroughItsPayment:
    """What an act already names, read through the row's payment."""

    def test_undoing_a_matched_payment_leaves_no_act_naming_the_row(
        self, app, seed_user,
    ):
        """The match goes with the payment, so the bill and the bank's line are both free again.

        The bill is planned on Savings, paid from Checking and matched on
        Checking.  While a revert kept the payment the act outlived it, and
        the claims held the row back until the act's own Undo; since
        step#6229 the undo withdraws the act, so nothing claims the row and
        Savings, the account it is planned on, offers it.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            bank_day = _first_day(seed_user)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"], account=savings)
            settle_transaction(
                txn, settle_day=an_entered_day(bank_day), tender_account_id=checking.id,
            )
            db.session.commit()
            line = a_bank_line(
                seed_user, an_import(seed_user, checking), amount="-120.00",
                posted_on=bank_day,
            )
            db.session.commit()
            _accept(seed_user, checking, [line], [txn])
            assert matched_subjects(checking.id).lines == {line.id}

            undo_payment(txn)

            assert db.session.query(StatementMatch).count() == 0
            for account in (checking, savings):
                claims = matched_subjects(account.id)
                assert (claims.lines, claims.transactions) == (set(), set())
            (offered,) = [
                row for row in unmatched_rows(
                    a_scope(seed_user, savings).candidates,
                    matched_subjects(savings.id),
                )
                if row.transaction_id == txn.id
            ]
            assert (offered.kind, offered.row_id) == (RowKind.TRANSACTION, txn.id)
            assert _offered_for(seed_user, checking, txn) == []

    def test_a_payment_re_pointed_since_the_screen_offered_it_is_refused_not_written(
        self, app, seed_user,
    ):
        """A stale screen cannot name money that moved elsewhere.

        Two guards, and the first is what answers here: the re-price re-asks
        the account (``settlement_candidate`` declines a movement not on the
        screen's account, so the row is "no longer available"), and behind
        it the movement's revision -- bumped by the re-point -- would refuse
        the form as moved.  The constructor's account test is graded
        DIRECTLY in ``test_cc5_3_settle_tender`` because on this path the
        second guard masks it (measured by mutation).  The money moves onto
        Savings: since ruling#3227 "Paid from" names a cash account,
        never a card.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _savings(seed_user)
            bank_day = _first_day(seed_user)
            txn = _hotel_bill(seed_user, seed_user["bootstrap_period"])
            settle_transaction(txn, settle_day=an_entered_day(bank_day))
            db.session.commit()
            line = a_bank_line(
                seed_user, an_import(seed_user), amount="-120.00", posted_on=bank_day,
            )
            db.session.commit()
            scope = a_scope(seed_user, checking)
            stale = a_submission(scope, lines=[line], transactions=[txn])
            assert {row.kind for row in stale.rows} == {RowKind.SETTLEMENT}

            _correct_tender(txn, savings.id)

            with pytest.raises(ValidationError, match="no longer available"):
                accept_match(stale, a_scope(seed_user, checking))
            db.session.rollback()
            assert db.session.query(StatementMatchMember).count() == 0
