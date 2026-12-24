"""The books boundary is the tender's account's, and the row's clearing link stays on the row's
account.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import SettledDayBasisEnum, StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import (
    cash_ledger,
    pay_calendar,
    reconcile_service,
    statement_match,
    status_seam,
    transaction_service,
)
from app.services.cash_ledger import account_opening_fact
from app.services.settle_day import SettleDay
from app.services.transaction_service import settle_transaction
from tests._cards import add_savings
from tests._test_helpers import typed
# Pylint: ``shekel-private-module-import`` -- the one way a test stages a bank
# line and a bill as the statement-match suites do.
# pylint: disable-next=shekel-private-module-import
from tests.test_services.test_statement_match._builders import (
    a_bank_line,
    a_scope,
    a_submission,
    a_transaction,
    an_import,
)

from ._helpers import (
    _ONE_DAY,
    _HOTEL,
    _hotel_bill,
    _movement,
    _revert,
    _per_day,
    _latest_anchor,
)


class TestTheBooksBoundaryIsTheTendersAccounts:
    """A payment is dated against the account it books on, at the settle and at a re-point.

    The tender is Savings, whose books open after checking's: since
    ruling#3227 "Paid from" names a cash account, never a card.  The card's
    own boundary for a Credit press is ``test_credit_puts_the_row_on_the_card``'s.
    """

    def test_a_settle_dated_on_the_tenders_opening_day_is_refused_for_the_tender_alone(
        self, app, seed_user, seed_periods,
    ):
        """The same day settles on checking and is refused on Savings before any write."""
        with app.app_context():
            savings = add_savings(seed_user)
            savings_opening = account_opening_fact(savings.id).opened_on
            assert savings_opening > account_opening_fact(seed_user["account"].id).opened_on
            that_day = SettleDay(day=savings_opening, basis=SettledDayBasisEnum.ENTERED)

            on_checking = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(on_checking, settle_day=that_day)
            db.session.commit()
            assert _movement(on_checking).settled_on == savings_opening

            on_savings = _hotel_bill(seed_user, seed_periods[0])
            with pytest.raises(ValidationError, match=r"books open on"):
                settle_transaction(
                    on_savings, settle_day=that_day, tender_account_id=savings.id,
                )
            db.session.rollback()
            db.session.expire_all()
            fresh = db.session.get(Transaction, on_savings.id)
            assert fresh.settled_on is None
            assert fresh.covering_movements == []

    def test_a_correction_cannot_move_a_dated_payment_inside_the_tenders_opening(
        self, app, seed_user, seed_periods,
    ):
        """Equal days ask no day writer, so the re-point asks the boundary; nothing moves."""
        with app.app_context():
            checking = seed_user["account"]
            savings = add_savings(seed_user)
            savings_opening = account_opening_fact(savings.id).opened_on
            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(
                txn, settle_day=SettleDay(
                    day=savings_opening, basis=SettledDayBasisEnum.ENTERED,
                ),
            )
            status_seam.record_clearing(txn, _latest_anchor(checking.id).id)
            db.session.commit()
            anchor_id = _movement(txn).reconciled_by_id
            assert anchor_id is not None

            with pytest.raises(ValidationError, match=r"books open on"):
                transaction_service.apply_requested_status(
                    txn, txn.status_id,
                    stated=transaction_service.StatedRecord(tender_account_id=savings.id),
                )
            db.session.rollback()
            db.session.expire_all()
            movement = _movement(db.session.get(Transaction, txn.id))
            assert movement.account_id == checking.id
            assert movement.reconciled_by_id == anchor_id
            assert db.session.get(Transaction, txn.id).reconciled_by_id == anchor_id

    def test_a_day_move_and_a_tender_in_one_save_are_graded_on_the_day_the_payment_ends_with(
        self, app, seed_user, seed_periods,
    ):
        """The popover posts both; the re-point grades the ROW's new day, never the old one.

        A payment dated on Savings' opening day (valid on checking),
        corrected in ONE Save to the day after AND Savings: the end state is
        valid, so it lands -- the first cut graded the movement's OLD day
        against the tender and refused a day the payment was leaving (the
        review of this leaf).  And the reverse: a payment dated after the
        opening, moved in one Save ONTO the opening day and Savings, is
        refused, so the new day is what is graded.
        """
        with app.app_context():
            savings = add_savings(seed_user)
            savings_opening = account_opening_fact(savings.id).opened_on
            on_the_opening = SettleDay(day=savings_opening, basis=SettledDayBasisEnum.ENTERED)
            the_day_after = SettleDay(
                day=savings_opening + _ONE_DAY, basis=SettledDayBasisEnum.ENTERED,
            )

            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(txn, settle_day=on_the_opening)
            db.session.commit()
            transaction_service.apply_requested_status(
                txn, txn.status_id, settle_day=the_day_after,
                stated=transaction_service.StatedRecord(tender_account_id=savings.id),
            )
            db.session.commit()
            movement = _movement(txn)
            assert movement.account_id == savings.id
            assert movement.settled_on == txn.settled_on == the_day_after.day

            other = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(other, settle_day=the_day_after)
            db.session.commit()
            with pytest.raises(ValidationError, match=r"books open on"):
                transaction_service.apply_requested_status(
                    other, other.status_id, settle_day=on_the_opening,
                    stated=transaction_service.StatedRecord(tender_account_id=savings.id),
                )
            db.session.rollback()
            db.session.expire_all()
            movement = _movement(db.session.get(Transaction, other.id))
            assert movement.account_id == other.account_id
            assert movement.settled_on == the_day_after.day


def _linked_here_and_paid_from_savings(seed_user, seed_periods):
    """A Checking bill Checking's statement showed, whose payment is Savings' now.

    Three ordinary saves (measured at step#6229's review): ticked on
    Checking's statement, corrected to $0.00, which takes the payment and
    keeps the row's link, since its day did not move, then given $50.00 and
    Savings together.  The link on the row names Checking's statement; a link
    on the payment would have to name one of Savings', and
    ``fk_transaction_entries_reconciled_by`` refuses any other.

    Returns:
        The row, committed.
    """
    savings = add_savings(seed_user)
    txn = _hotel_bill(seed_user, seed_periods[0])
    settle_transaction(
        txn, settle_day=SettleDay(
            day=seed_periods[0].start_date, basis=SettledDayBasisEnum.ENTERED,
        ),
    )
    anchor_id = _latest_anchor(txn.account_id).id
    status_seam.record_clearing(txn, anchor_id)
    db.session.commit()
    for record in (
        transaction_service.StatedRecord(figure=typed(Decimal("0.00"))),
        transaction_service.StatedRecord(
            figure=typed(Decimal("50.00")), tender_account_id=savings.id,
        ),
    ):
        transaction_service.apply_requested_status(txn, txn.status_id, stated=record)
        db.session.commit()
    assert txn.reconciled_by_id == anchor_id
    assert _movement(txn).account_id == savings.id
    return txn


class TestTheRowsClearingLinkStaysOnTheRowsAccount:
    """A movement on another account carries its own link; the row's never reaches it.

    The case is :func:`_linked_here_and_paid_from_savings`'s.  A payment moved
    by "Paid from" while it stands releases the row's link with its own, so
    only one recorded afresh meets a link already on its row.
    """

    def test_a_payment_recorded_elsewhere_takes_no_link_and_a_day_move_brings_none(
        self, app, seed_user, seed_periods,
    ):
        """The mirror's differing-day arm, for a new payment and then a day later.

        Savings' $50.00 is born under a row Checking's statement showed, and
        takes no link.  The day move releases the row's.
        """
        with app.app_context():
            txn = _linked_here_and_paid_from_savings(seed_user, seed_periods)
            assert _movement(txn).reconciled_by_id is None
            moved_to = seed_periods[0].start_date + timedelta(days=1)

            transaction_service.apply_requested_status(
                txn, txn.status_id,
                settle_day=SettleDay(
                    day=moved_to, basis=SettledDayBasisEnum.ENTERED,
                ),
            )
            db.session.commit()

            assert (txn.settled_on, txn.reconciled_by_id) == (moved_to, None)
            movement = _movement(txn)
            assert (movement.settled_on, movement.reconciled_by_id) == (moved_to, None)

    def test_a_basis_rise_on_a_linked_row_does_not_copy_its_link_onto_a_movement_elsewhere(
        self, app, seed_user, seed_periods,
    ):
        """The mirror's EQUAL-days arm: the bank confirms the day.

        The row's basis rises to ``observed`` and its link STANDS (the day did
        not move); the payment on Savings rises with it and takes NO link --
        the row's names checking's statement, and the movement's own key
        holds a link to the movement's account.  Under the copy this arm
        made through ``CC-5-2`` the flush would meet
        ``fk_transaction_entries_reconciled_by``.  The payment was on the
        card until ruling#3227 took the card out of "Paid from".
        """
        with app.app_context():
            txn = _linked_here_and_paid_from_savings(seed_user, seed_periods)
            anchor_id = txn.reconciled_by_id
            observed = ref_cache.settled_day_basis_id(SettledDayBasisEnum.OBSERVED)
            assert _movement(txn).settled_day_basis_id != observed

            transaction_service.apply_requested_status(
                txn, txn.status_id,
                settle_day=SettleDay(
                    day=txn.settled_on, basis=SettledDayBasisEnum.OBSERVED,
                ),
            )
            db.session.commit()

            assert txn.reconciled_by_id == anchor_id
            movement = _movement(txn)
            assert movement.settled_day_basis_id == observed
            assert movement.reconciled_by_id is None

    def test_an_undo_takes_a_linked_payment_on_another_account(
        self, app, seed_user, seed_periods,
    ):
        """A Savings bill paid from Checking, linked by Checking's statement, undone: it goes.

        The tender's statement writes a movement's own link (leaf
        ``CC-5-4``), planted here as that writer plants it, on the tender's
        own assertion.  The payment was un-dated and its link released until
        step#6229.
        """
        with app.app_context():
            checking = seed_user["account"]
            txn = _hotel_bill(seed_user, seed_periods[0], account=add_savings(seed_user))
            settle_transaction(txn, tender_account_id=checking.id)
            db.session.commit()
            movement = _movement(txn)
            movement.reconciled_by_id = _latest_anchor(checking.id).id
            db.session.commit()
            assert _movement(txn).reconciled_by_id is not None

            _revert(txn)

            db.session.expire(txn)
            assert txn.entries == []
            assert txn.reconciled_by_id is None

    def test_an_echo_of_a_since_archived_tender_is_not_gated(
        self, app, seed_user, seed_periods,
    ):
        """The popover shows the recorded tender even when it is no longer nameable.

        A Checking bill paid from Savings, Savings then ARCHIVED: the picker
        preselects the archived account (the route's ``_tender_picker``
        appends it), so a save of the paid bill posts it -- an ECHO of the
        record, dropped before the gate's archived refusal is asked.  Undone,
        the bill records it no more, so naming it is refused as it is for a
        bill never paid from it.  Until step#6229 the undone bill kept the
        payment, and the echo was graded there (ruling **R-CC42**).
        """
        with app.app_context():
            savings = add_savings(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(txn, tender_account_id=savings.id)
            db.session.commit()
            savings.is_active = False
            db.session.commit()

            transaction_service.apply_requested_status(
                txn, txn.status_id,
                stated=transaction_service.StatedRecord(tender_account_id=savings.id),
            )
            db.session.commit()
            assert _movement(txn).account_id == savings.id

            _revert(txn)
            with pytest.raises(ValidationError, match=r"archived, so a payment"):
                settle_transaction(txn, tender_account_id=savings.id)

    def test_an_undone_bill_is_matched_on_its_own_accounts_screen(
        self, app, seed_user,
    ):
        """A Savings bill paid from Checking and undone: Savings' statement offers and matches it.

        Its Savings line matches it and Savings is `$120.00` lower on the
        bank's day; Checking's screen does not list it.  Until step#6229 the
        payment stayed recorded on Checking, so Savings' screen withheld the
        bill and Checking's offered it (ruling **R-CC137**).
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = add_savings(seed_user)
            db.session.commit()
            bank_day = seed_user["bootstrap_period"].start_date
            savings_line = a_bank_line(
                seed_user, an_import(seed_user, savings), amount="-120.00",
                posted_on=bank_day,
            )
            txn = a_transaction(
                seed_user, name="Hotel", amount="120.00", account=savings,
            )
            db.session.commit()
            settle_transaction(txn, tender_account_id=checking.id)
            db.session.commit()
            _revert(txn)

            assert txn.id not in {
                row.transaction_id for row in a_scope(seed_user).candidates.rows
            }
            on_savings = a_scope(seed_user, savings)
            accepted = statement_match.accept_match(
                a_submission(on_savings, lines=[savings_line], transactions=[txn]),
                on_savings,
            )
            db.session.commit()

            assert accepted.settled_count == 1
            movement = _movement(txn)
            assert (movement.account_id, movement.settled_on) == (savings.id, bank_day)
            scenario_id = seed_user["scenario"].id
            assert _per_day(savings.id, scenario_id) == {bank_day: -_HOTEL}
            assert bank_day not in _per_day(checking.id, scenario_id)

    def test_an_undone_bill_is_ticked_on_its_own_accounts_panel(
        self, app, seed_user, seed_periods,
    ):
        """A Savings bill paid from Checking and undone, ticked on Savings' panel: Savings pays.

        Until step#6229 its payment stayed recorded on Checking, so Savings'
        panel left it out and the tick moved nothing (ruling **R-CC126**).
        """
        with app.app_context():
            savings = add_savings(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0], account=savings)
            settle_transaction(txn, tender_account_id=seed_user["account"].id)
            db.session.commit()
            _revert(txn)

            observed_on = seed_periods[0].start_date + timedelta(days=3)
            statement = reconcile_service.Statement(
                pay_calendar.calendar_for(seed_user["user"].id), savings.id,
                replace(cash_ledger.governing_anchor(savings.id), observed_on=observed_on),
            )
            settled = reconcile_service.record_reconciliation(
                reconcile_service.ReconcileSubmission(
                    statement=statement, entry_ids=set(),
                    transaction_ids={txn.id}, corrections={},
                    transfer_ids=set(), transfer_corrections={},
                ),
            )
            db.session.commit()
            assert settled == 1
            movement = _movement(txn)
            assert (movement.account_id, movement.amount) == (savings.id, _HOTEL)
            assert txn.status_id == ref_cache.status_id(StatusEnum.DONE)
