"""Which account a settle books on, which tender the door admits, the tender kept across a revert,
and a Paid from correction on a settled row.
"""

from __future__ import annotations

import re
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import NotFoundError, ValidationError
from app.extensions import db
from app.models.transaction import Transaction
from app.services import entry_service, status_seam, transaction_service
from app.services.ledger_lines import linked_key
from app.services.row_valuation import settled_figure
from app.services.transaction_service import settle_transaction
from app.utils.dates import display_today
from tests._events import events_of, payment_of, purchases_of
from tests._ledger_reads import ledger_net
from tests._test_helpers import (
    create_account_of_type,
    create_loan_account,
    typed,
)

from tests._cards import add_savings

from ._helpers import (
    _HOTEL,
    _card,
    _hotel_bill,
    _payment,
    _revert,
    _per_day,
    _latest_anchor,
    _correct_tender,
)


class TestASettleBooksOnTheTender:
    """The covering movement's account is the tender's, else the row's."""

    def test_no_tender_named_books_on_the_rows_account(
        self, app, seed_user, seed_periods,
    ):
        """Every caller but the picker states nothing: the row's own account.

        The byte-identical default -- the cell's checkmark, the mobile card's
        Mark Paid, every settle through ``CC-5-2`` -- and the "Paid from"
        list's first member (ruling#3227).
        """
        with app.app_context():
            _card(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(txn)
            db.session.commit()
            assert _payment(txn).side.account_id == txn.account_id

    def test_a_bill_charged_to_the_card_holds_its_movement_on_the_card(
        self, app, seed_user, seed_periods,
    ):
        """The developer's worked case, read by every reader that counts money.

        Charged to the card by a Credit press, the verb's entry for a card
        (``_settle.settle_onto_card``) since ruling#3227 took the card
        out of "Paid from".  The row stays on Checking (its paycheck budgets
        it); its ONE movement is on the card, owned by the row's owner, dated
        the act's day on the ``entered`` basis; the card's fold reads
        `-120.00` that day and checking's reads nothing; the posted ledger
        books the leg against the CARD's linked ledger and nothing against
        checking's; and the row is worth `$120.00` to the grid exactly as a
        checking-settled bill is.
        """
        with app.app_context():
            checking = seed_user["account"]
            card = _card(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0])
            scenario_id = txn.scenario_id
            checking_ledger = linked_key(checking)
            card_ledger = linked_key(card)
            checking_before = ledger_net(db.session, checking_ledger, scenario_id)
            card_before = ledger_net(db.session, card_ledger, scenario_id)

            # Today typed under "Money moved on", the day a settle is dated
            # by default: the row's own date is before the card's first
            # balance, which would absorb the leg (``create_account_of_type``).
            transaction_service.mark_as_credit(
                txn, card_account_id=card.id, day=display_today(),
            )
            db.session.commit()

            payment = _payment(txn)
            assert txn.account_id == checking.id
            assert payment.side.account_id == card.id
            assert payment.record.owner_id == txn.user_id
            assert payment.amount == _HOTEL
            assert txn.settled_on == payment.happened_on == display_today()
            on_the_card = _per_day(card.id, scenario_id)
            on_checking = _per_day(checking.id, scenario_id)
            assert on_the_card[payment.happened_on] == -_HOTEL
            assert payment.happened_on not in on_checking
            assert ledger_net(db.session, card_ledger, scenario_id) - card_before == -_HOTEL
            assert ledger_net(db.session, checking_ledger, scenario_id) == checking_before
            assert settled_figure(txn) == _HOTEL

    def test_the_tender_may_be_the_rows_own_account_stated_outright(
        self, app, seed_user, seed_periods,
    ):
        """Naming the row's own account is the default, said aloud: admitted, same result."""
        with app.app_context():
            _card(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(txn, tender_account_id=txn.account_id)
            db.session.commit()
            assert _payment(txn).side.account_id == txn.account_id

    def test_a_row_on_savings_may_be_paid_from_checking(
        self, app, seed_user, seed_periods,
    ):
        """A Savings bill paid from Checking: one list for every row (ruling#3227).

        The row's own account, then every cash account of the owner's, so a
        row off Checking names Checking as a row on Checking names Savings.
        """
        with app.app_context():
            checking = seed_user["account"]
            _card(seed_user)
            savings = create_account_of_type(
                seed_user, db.session, "Savings", "Rainy Day",
            )
            txn = _hotel_bill(seed_user, seed_periods[0], account=savings)
            settle_transaction(txn, tender_account_id=checking.id)
            db.session.commit()
            assert _payment(txn).side.account_id == checking.id


class TestTheTenderGate:
    """Foreign -> 404; archived, a card, or holding no cash -> refused; nothing written."""

    @staticmethod
    def _still_projected(txn):
        """The refusal fired before ANY mutation: nothing staged, nothing stored.

        Read BEFORE the rollback -- a rollback cannot tell a refusal that
        mutated from one that did not -- and again from the database after
        it.  The gate runs ahead of the seam, so the session holds no new
        movement and no dirtied row at the raise.
        """
        assert not db.session.new
        assert not db.session.dirty
        assert txn.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        db.session.rollback()
        db.session.expire_all()
        fresh = db.session.get(Transaction, txn.id)
        assert fresh.status_id == ref_cache.status_id(StatusEnum.PROJECTED)
        assert not events_of(fresh)

    def test_another_owners_account_is_not_found(
        self, app, seed_user, seed_periods, second_user,
    ):
        """The ROW's owner gates, and a foreign account answers the security rule's 404."""
        with app.app_context():
            other_card = create_account_of_type(
                second_user, db.session, "Credit Card", "Their Card",
                anchor_balance=Decimal("-10.00"),
            )
            db.session.commit()
            txn = _hotel_bill(seed_user, seed_periods[0])
            with pytest.raises(NotFoundError, match=r"^Account not found\.$"):
                settle_transaction(txn, tender_account_id=other_card.id)
            self._still_projected(txn)

    def test_a_missing_account_is_not_found_the_same_way(
        self, app, seed_user, seed_periods,
    ):
        """An id no account has: the sentence another owner's account gets."""
        with app.app_context():
            txn = _hotel_bill(seed_user, seed_periods[0])
            with pytest.raises(NotFoundError, match=r"^Account not found\.$"):
                settle_transaction(txn, tender_account_id=999_999)
            self._still_projected(txn)

    def test_an_archived_card_is_refused(self, app, seed_user, seed_periods):
        """An archived card takes no payment, and the refusal says it is archived."""
        with app.app_context():
            card = _card(seed_user)
            card.is_active = False
            db.session.commit()
            txn = _hotel_bill(seed_user, seed_periods[0])
            with pytest.raises(ValidationError, match=r"archived, so a payment"):
                settle_transaction(txn, tender_account_id=card.id)
            self._still_projected(txn)

    def test_a_card_is_refused_naming_credit_and_cc(self, app, seed_user, seed_periods):
        """A hand-built Paid naming the card is refused, not settled on the card (ruling#3227).

        task#3057's review (MEDIUM-2): Credit puts a bill on a card, and its
        own gate admits the card (``movement_account.the_card``); "Paid
        from" lists the cash a bill was paid with.
        """
        with app.app_context():
            card = _card(seed_user)
            db.session.commit()
            txn = _hotel_bill(seed_user, seed_periods[0])
            with pytest.raises(
                ValidationError,
                match=(
                    r"^'Rewards Card' is a credit card, so a payment cannot be "
                    r"paid from it: Credit puts a bill on a card, and CC puts a "
                    r"purchase on one\.$"
                ),
            ):
                settle_transaction(txn, tender_account_id=card.id)
            self._still_projected(txn)

    def test_an_account_that_holds_no_cash_is_refused_per_kind(
        self, app, seed_user, seed_periods,
    ):
        """A loan, a 401(k), a CD, a house: unwritable, one sentence (ruling#3227).

        A CD and a house are assets, so a predicate that widened to "not a
        loan" or to "an asset" fails on them.
        """
        with app.app_context():
            outsiders = [
                create_loan_account(seed_user, db.session, name="Car Loan"),
                create_account_of_type(seed_user, db.session, "401(k)", "Work 401k"),
                create_account_of_type(seed_user, db.session, "CD", "12-month CD"),
                create_account_of_type(seed_user, db.session, "Property", "House"),
            ]
            db.session.commit()
            for account in outsiders:
                txn = _hotel_bill(seed_user, seed_periods[0])
                assert account.is_active and account.user_id == txn.user_id
                with pytest.raises(
                    ValidationError,
                    match=r"not an account a payment can be paid from",
                ):
                    settle_transaction(txn, tender_account_id=account.id)
                self._still_projected(txn)

    def test_every_account_that_holds_cash_is_admitted_per_kind(
        self, app, seed_user, seed_periods,
    ):
        """Savings, an HYSA, a money market, a second checking: each holds the payment.

        ruling#3227: "Paid from" lists the row's own account, then every
        active account of the owner's that holds cash.  Until then the gate
        refused savings and a second checking as outside the cash-flow set
        (rulings R-CC37 and R-CC39).  How the paying account's balance and
        the posted ledger count it is ``test_a_payment_from_cash_counts_once``.
        """
        with app.app_context():
            cash = [
                create_account_of_type(seed_user, db.session, "Savings", "Rainy Day"),
                create_account_of_type(seed_user, db.session, "HYSA", "High Yield"),
                create_account_of_type(
                    seed_user, db.session, "Money Market", "Money Market",
                ),
                create_account_of_type(
                    seed_user, db.session, "Checking", "Second Checking",
                ),
            ]
            db.session.commit()
            for account in cash:
                txn = _hotel_bill(seed_user, seed_periods[0])
                settle_transaction(txn, tender_account_id=account.id)
                db.session.commit()
                assert txn.status_id == ref_cache.status_id(StatusEnum.DONE)
                assert _payment(txn).side.account_id == account.id

    def test_a_foreign_tender_on_a_replayed_settle_is_still_a_404(
        self, app, seed_user, seed_periods, second_user,
    ):
        """A bad REFERENCE is refused whatever the row's state, never a silent no-op."""
        with app.app_context():
            other_card = create_account_of_type(
                second_user, db.session, "Credit Card", "Their Card",
                anchor_balance=Decimal("-10.00"),
            )
            db.session.commit()
            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(txn)
            db.session.commit()
            with pytest.raises(NotFoundError):
                settle_transaction(txn, tender_account_id=other_card.id)


class TestAnUndoForgetsTheTender:
    """step#6229: where the money moved goes with the payment (ruling **R-CC42** kept it)."""

    def test_an_undone_bill_is_paid_from_its_own_account_when_nothing_is_named(
        self, app, seed_user, seed_periods,
    ):
        """A Savings bill paid from Checking, undone, then the one-click checkmark: Savings pays.

        The undo said the `$120` never left Checking, so the next payment is
        the plan's: Savings is `$120` lower on the day and Checking is not.  Until
        step#6229 the payment was kept on Checking and booked there again.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = add_savings(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0], account=savings)
            settle_transaction(txn, tender_account_id=checking.id)
            db.session.commit()
            first_ref = _payment(txn).ref

            _revert(txn)
            assert not events_of(txn)
            assert status_seam.tender_account_id_of(txn) == savings.id

            settle_transaction(txn)
            db.session.commit()
            payment = _payment(txn)
            assert payment.ref != first_ref
            assert payment.side.account_id == savings.id
            scenario_id = txn.scenario_id
            assert _per_day(savings.id, scenario_id)[payment.happened_on] == -_HOTEL
            assert payment.happened_on not in _per_day(checking.id, scenario_id)

    def test_naming_the_tender_again_books_there_again(
        self, app, seed_user, seed_periods,
    ):
        """The same Savings bill, undone, then paid naming Checking: Checking pays, once."""
        with app.app_context():
            checking = seed_user["account"]
            savings = add_savings(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0], account=savings)
            settle_transaction(txn, tender_account_id=checking.id)
            db.session.commit()
            _revert(txn)

            settle_transaction(txn, tender_account_id=checking.id)
            db.session.commit()
            payment = _payment(txn)
            assert payment.side.account_id == checking.id
            scenario_id = txn.scenario_id
            assert _per_day(checking.id, scenario_id)[payment.happened_on] == -_HOTEL
            assert payment.happened_on not in _per_day(savings.id, scenario_id)

    def test_a_row_holding_no_record_defaults_to_its_own_account(
        self, app, seed_user, seed_periods,
    ):
        """The default's other arm, read off the one producer the popover preselects from."""
        with app.app_context():
            txn = _hotel_bill(seed_user, seed_periods[0])
            assert status_seam.tender_account_id_of(txn) == txn.account_id


class TestATenderCorrectionOnASettledRow:
    """The popover's 'Paid from' on a settled row: the identity arm re-points the payment."""

    def test_the_movement_moves_and_both_clearing_links_are_released(
        self, app, seed_user, seed_periods,
    ):
        """A checking-settled bill, linked by checking's statement, corrected to Savings.

        The same movement (id kept) books on Savings; the link the row and
        its movement carried to checking's statement is withdrawn on both
        (a statement of checking never showed money that moved on Savings,
        and the movement's key would refuse the pair); the row's version
        counter moves, so a second stale tab meets a 409 rather than
        overwriting the correction; and the ledger follows: the bill leaves
        checking, which reads what it did before it was paid, and Savings' line
        carries the payment.  It was corrected to the card until ruling#3227
        took the card out of "Paid from".
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = add_savings(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0])
            scenario_id = txn.scenario_id
            checking_ledger = linked_key(checking)
            savings_ledger = linked_key(savings)
            checking_before = ledger_net(db.session, checking_ledger, scenario_id)
            savings_before = ledger_net(db.session, savings_ledger, scenario_id)
            settle_transaction(txn)
            status_seam.record_clearing(txn, _latest_anchor(checking.id).id)
            db.session.commit()
            payment = _payment(txn)
            assert payment.side.in_balance_id is not None
            assert txn.reconciled_by_id is not None
            # The $1,000.00 its link names is a check (step#1226), so the $120.00
            # comes out of checking's own records: 1000 - 120 = 880.
            assert (
                ledger_net(db.session, checking_ledger, scenario_id) - checking_before
                == -_HOTEL
            )
            before, version_before = (payment.ref, payment.happened_on), txn.version_id

            _correct_tender(txn, savings.id)

            payment = _payment(txn)
            assert payment.side.account_id == savings.id
            assert payment.side.in_balance_id is None
            assert txn.reconciled_by_id is None
            assert txn.version_id == version_before + 1
            assert (payment.ref, payment.happened_on) == before
            assert txn.settled_on == payment.happened_on
            assert _per_day(savings.id, scenario_id)[payment.happened_on] == -_HOTEL
            assert payment.happened_on not in _per_day(checking.id, scenario_id)
            assert ledger_net(db.session, checking_ledger, scenario_id) == checking_before
            assert (
                ledger_net(db.session, savings_ledger, scenario_id) - savings_before
                == -_HOTEL
            )

    def test_an_echo_of_the_recorded_tender_writes_nothing(
        self, app, seed_user, seed_periods,
    ):
        """An untouched picker re-states the record: no re-point, no version bump, link kept."""
        with app.app_context():
            checking = seed_user["account"]
            _card(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(txn)
            anchor_id = _latest_anchor(checking.id).id
            status_seam.record_clearing(txn, anchor_id)
            db.session.commit()
            version_before = txn.version_id

            _correct_tender(txn, checking.id)

            payment = _payment(txn)
            assert payment.side.account_id == checking.id
            assert payment.side.in_balance_id == anchor_id
            assert txn.reconciled_by_id == anchor_id
            assert txn.version_id == version_before

    def test_a_tender_beside_a_revert_is_refused_and_an_echo_beside_one_is_dropped(
        self, app, seed_user, seed_periods,
    ):
        """The figure's rule (ruling **R-EG**) for the account: refuse a change, drop an echo."""
        with app.app_context():
            checking = seed_user["account"]
            card = _card(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(txn)
            db.session.commit()
            projected = ref_cache.status_id(StatusEnum.PROJECTED)

            with pytest.raises(ValidationError, match=r"is not settling, so a 'Paid from'"):
                transaction_service.apply_requested_status(
                    txn, projected,
                    stated=transaction_service.StatedRecord(tender_account_id=card.id),
                )
            db.session.rollback()
            db.session.expire_all()
            fresh = db.session.get(Transaction, txn.id)
            assert fresh.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert _payment(fresh).side.account_id == checking.id

            transaction_service.apply_requested_status(
                fresh, projected,
                stated=transaction_service.StatedRecord(tender_account_id=checking.id),
            )
            db.session.commit()
            assert fresh.status_id == projected
            assert not events_of(fresh)

    def test_a_tender_on_a_row_settled_from_its_purchases_is_refused(
        self, app, seed_user, seed_periods,
    ):
        """An envelope's purchases each carry their own account: no ONE payment to move."""
        with app.app_context():
            card = _card(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0], is_envelope=True)
            entry_service.create_entry(
                txn.id, seed_user["user"].id,
                entry_service.EntryDetails(
                    figure=typed(Decimal("40.00")), description="Deposit",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            settle_transaction(txn)
            db.session.commit()
            assert txn.covering_movements == []
            with pytest.raises(
                ValidationError, match=r"no single account its money moved through",
            ):
                transaction_service.apply_requested_status(
                    txn, txn.status_id,
                    stated=transaction_service.StatedRecord(tender_account_id=card.id),
                )

    def test_a_tender_on_a_close_of_nothing_is_refused(
        self, app, seed_user, seed_periods,
    ):
        """A `$0.00` close records no movement, so there is nothing to book elsewhere."""
        with app.app_context():
            savings = add_savings(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0])
            settle_transaction(txn, submitted=typed(Decimal("0.00")))
            db.session.commit()
            assert payment_of(txn) is None
            with pytest.raises(ValidationError, match=re.escape(
                "Hotel was closed at $0.00, so it has no payment to move to Savings. "
                "Type the amount that moved too."
            )):
                transaction_service.apply_requested_status(
                    txn, txn.status_id,
                    stated=transaction_service.StatedRecord(tender_account_id=savings.id),
                )

    def test_the_settle_verb_ignores_a_tender_on_the_entries_branch(
        self, app, seed_user, seed_periods,
    ):
        """An envelope's close takes no tender: a named one is dropped, as a stated figure is.

        No door names one here since plan step ``credit_card:CC-5-4a-5``:
        the reconcile panel's tick named the statement's account for every
        row until its leaf 5c-1 (ruling **R-CC126**), and the popover renders
        no 'Paid from' picker on a row settling from its purchases.
        """
        with app.app_context():
            savings = add_savings(seed_user)
            txn = _hotel_bill(seed_user, seed_periods[0], is_envelope=True)
            entry_service.create_entry(
                txn.id, seed_user["user"].id,
                entry_service.EntryDetails(
                    figure=typed(Decimal("40.00")), description="Deposit",
                    purchased_on=seed_periods[0].start_date,
                ),
            )
            settle_transaction(txn, tender_account_id=savings.id)
            db.session.commit()
            assert txn.status_id == ref_cache.status_id(StatusEnum.DONE)
            assert txn.covering_movements == []
            assert [one.side.account_id for one in purchases_of(txn)] == [txn.account_id]
