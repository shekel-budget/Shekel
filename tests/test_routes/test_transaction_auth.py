"""
Shekel Budget App -- Transaction Ownership Authorization Tests

Verifies that transaction routes enforce user ownership:
an authenticated user cannot read, modify, or delete another
user's transactions.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.user import User, UserSettings
from app.models.scenario import Scenario
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.ref import AccountType, TransactionType
from app.services.auth_service import hash_password
from app.services import pay_period_write
from app.services import account_service, transaction_service
from app.utils.error_fragments import ROW_NO_LONGER_EXISTS_MSG
from tests._events import events_of, payment_of
from tests._test_helpers import (
    one_off_row_of,
    open_books_before_the_first_assertion,
    resolved_amount,
    rhythm_of,
    leftover_answer_for,
)


def _create_other_user_with_txn(seed_user, seed_periods_today):
    """Create a second user with their own period and transaction.

    Returns:
        dict with keys: user, period, transaction, scenario, category,
        account.
    """
    other_user = User(
        email="other@shekel.local",
        password_hash=hash_password("otherpass"),
        display_name="Other User",
    )
    db.session.add(other_user)
    db.session.flush()

    settings = UserSettings(user_id=other_user.id)
    db.session.add(settings)

    # E-19 (Commit 3): pay periods must exist before the account so
    # the NOT NULL anchor columns can be populated at construction.
    other_periods = pay_period_write.record_paydays(
        user_id=other_user.id,
        first_payday=date(2026, 1, 2),
        num_periods=3,
        rhythm=rhythm_of(14),
    )
    db.session.flush()

    checking_type = db.session.query(AccountType).filter_by(name="Checking").one()
    account = account_service.create_account(
        account_service.AccountSpec(
            user_id=other_user.id,
            account_type_id=checking_type.id,
            name="Other Checking",
            anchor_balance=Decimal("500.00"),
        ),
    )
    db.session.add(account)

    scenario = Scenario(
        user_id=other_user.id,
        name="Baseline",
        is_baseline=True,
    )
    db.session.add(scenario)
    db.session.flush()

    category = Category(
        user_id=other_user.id,
        group_name="Home",
        item_name="Rent",
    )
    db.session.add(category)
    db.session.flush()

    expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

    txn = one_off_row_of(
        other_periods[0],
        name="Other User Rent",
        amount=Decimal("1500.00"),
        user_id=other_periods[0].user_id,
        account_id=account.id,
        scenario_id=scenario.id,
        transaction_type_id=expense_type.id,
        category_id=category.id,
    )
    db.session.commit()

    return {
        "user": other_user,
        "period": other_periods[0],
        "transaction": txn,
        "scenario": scenario,
        "category": category,
        # The account is the fourth user-scoped id the cell fragments read and
        # the one no ownership test named until plan step C2-f3e.
        "account": account,
    }


class TestTransactionOwnership:
    """Verify that all transaction routes reject access to other users' data."""

    def test_get_cell_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """GET /transactions/<id>/cell returns 404 for another user's txn
        and does not leak the victim's transaction data."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            resp = auth_client.get(f"/transactions/{other['transaction'].id}/cell")
            assert resp.status_code == 404
            assert b"Other User Rent" not in resp.data
            assert b"1500.00" not in resp.data

    def test_quick_edit_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """GET /transactions/<id>/quick-edit returns 404 for another user's txn
        and does not leak the victim's transaction data."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            resp = auth_client.get(f"/transactions/{other['transaction'].id}/quick-edit")
            assert resp.status_code == 404
            assert b"Other User Rent" not in resp.data
            assert b"1500.00" not in resp.data

    def test_full_edit_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """GET /transactions/<id>/full-edit returns 404 for another user's txn
        and does not leak the victim's transaction data."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            resp = auth_client.get(f"/transactions/{other['transaction'].id}/full-edit")
            assert resp.status_code == 404
            assert b"Other User Rent" not in resp.data
            assert b"1500.00" not in resp.data

    def test_update_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """PATCH /transactions/<id> returns 404 for another user's txn."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            resp = auth_client.patch(
                f"/transactions/{other['transaction'].id}",
                data={"estimated_amount": "0.01"},
            )
            assert resp.status_code == 404

            # Verify the transaction was NOT modified.
            db.session.refresh(other["transaction"])
            # Unchanged, read through the resolver: the row is a ONE-OFF (plan step
            # balance:X-bi-7c), priced by its definition, so the raw column is None
            # and the app's resolver is the reader (ruling R-BAL60).
            assert resolved_amount(other["transaction"]) == Decimal("1500.00")

    def test_mark_done_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """POST /transactions/<id>/mark-done returns 404 for another user's txn."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            resp = auth_client.post(f"/transactions/{other['transaction'].id}/mark-done")
            assert resp.status_code == 404

            # Verify status unchanged.
            db.session.refresh(other["transaction"])
            assert other["transaction"].status.name == "Projected"

    def test_mark_credit_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """POST /transactions/<id>/mark-credit returns 404 for another
        user's txn and leaves the transaction status unchanged."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            txn_id = other["transaction"].id
            resp = auth_client.post(f"/transactions/{txn_id}/mark-credit")
            assert resp.status_code == 404

            # Verify status unchanged and no payment recorded: a press that
            # landed would settle the row with its movement on the card.
            db.session.expire_all()
            txn_after = db.session.get(Transaction, txn_id)
            assert txn_after.status.name == "Projected", (
                "IDOR attack changed transaction status!"
            )
            assert not events_of(txn_after), (
                "IDOR attack recorded a payment under the row!"
            )

    def test_cancel_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """POST /transactions/<id>/cancel returns 404 for another user's txn."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            resp = auth_client.post(f"/transactions/{other['transaction'].id}/cancel")
            assert resp.status_code == 404

            db.session.refresh(other["transaction"])
            assert other["transaction"].status.name == "Projected"

    def test_delete_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """DELETE /transactions/<id> returns 404 for another user's txn."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            txn_id = other["transaction"].id
            resp = auth_client.delete(f"/transactions/{txn_id}")
            assert resp.status_code == 404

            # Verify the transaction still exists and is not deleted.
            txn = db.session.get(Transaction, txn_id)
            assert txn is not None
            assert txn.is_deleted is False

    def test_undo_payment_blocked(self, app, auth_client, seed_user, seed_periods_today):
        """PATCH /transactions/<id> with act=undo returns 404 for another
        user's paid txn, whose payment and status stand."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            txn_id = other["transaction"].id
            open_books_before_the_first_assertion(db.session, other["account"])
            transaction_service.settle_transaction(other["transaction"])
            db.session.commit()
            press = {
                "act": "undo", "shown_lines": "",
                "version_id": str(other["transaction"].version_id),
            }

            resp = auth_client.patch(f"/transactions/{txn_id}", data=press)
            assert resp.status_code == 404
            assert ROW_NO_LONGER_EXISTS_MSG in resp.get_data(as_text=True), (
                "the door's own answer, not a missing URL's"
            )

            # Verify the payment stands.
            db.session.expire_all()
            txn_after = db.session.get(Transaction, txn_id)
            assert txn_after.status.name == "Paid", (
                "IDOR attack changed transaction status!"
            )
            assert payment_of(txn_after) is not None


class TestCreateOwnership:
    """Verify that transaction creation rejects foreign pay_period_id / category_id."""

    def test_inline_create_with_other_users_period(self, app, auth_client, seed_user, seed_periods_today):
        """POST /transactions/inline rejects another user's pay_period_id."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            resp = auth_client.post("/transactions/inline", data={
                "estimated_amount": "50.00",
                "category_id": seed_user["categories"]["Groceries"].id,
                "pay_period_id": other["period"].id,  # Other user's period
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "scenario_id": seed_user["scenario"].id,
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404

    def test_inline_create_with_other_users_category(self, app, auth_client, seed_user, seed_periods_today):
        """POST /transactions/inline rejects another user's category_id."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            resp = auth_client.post("/transactions/inline", data={
                "estimated_amount": "50.00",
                "category_id": other["category"].id,  # Other user's category
                "pay_period_id": seed_periods_today[0].id,
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "scenario_id": seed_user["scenario"].id,
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404

    def test_create_with_other_users_period(self, app, auth_client, seed_user, seed_periods_today):
        """POST /transactions rejects another user's pay_period_id."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            resp = auth_client.post("/transactions", data={
                "name": "Sneaky Expense",
                "estimated_amount": "50.00",
                "category_id": seed_user["categories"]["Groceries"].id,
                "pay_period_id": other["period"].id,  # Other user's period
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "scenario_id": seed_user["scenario"].id,
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404

    def test_create_with_other_users_category(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """POST /transactions rejects another user's category_id.

        ``category_id`` is required on TransactionCreateSchema and is
        persisted via ``Transaction(**data)``, so the ad-hoc create must
        ownership-check it (mirroring create_inline): a foreign category
        otherwise satisfies the FK constraint (the row exists) and links
        the victim's category onto the attacker's transaction.
        """
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(
                name="Expense"
            ).one()

            resp = auth_client.post("/transactions", data={
                "name": "Sneaky Category",
                "estimated_amount": "100.00",
                "pay_period_id": seed_periods_today[0].id,
                "scenario_id": seed_user["scenario"].id,
                "category_id": other["category"].id,  # Other user's category
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404

            # No transaction should have been created referencing the
            # other user's category.
            txn = db.session.query(Transaction).filter_by(
                name="Sneaky Category"
            ).first()
            assert txn is None

    def test_create_with_other_users_scenario_id(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """POST /transactions with another user's scenario_id returns 404."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(
                name="Expense"
            ).one()

            resp = auth_client.post("/transactions", data={
                "name": "Sneaky Scenario",
                "estimated_amount": "100.00",
                "pay_period_id": seed_periods_today[0].id,
                "scenario_id": other["scenario"].id,  # Other user's scenario
                "category_id": seed_user["categories"]["Groceries"].id,
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404

            # No transaction should have been created.
            txn = db.session.query(Transaction).filter_by(
                name="Sneaky Scenario"
            ).first()
            assert txn is None

    def test_inline_create_with_other_users_scenario_id(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """POST /transactions/inline with another user's scenario_id returns 404."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(
                name="Expense"
            ).one()

            resp = auth_client.post("/transactions/inline", data={
                "estimated_amount": "75.00",
                "category_id": seed_user["categories"]["Groceries"].id,
                "pay_period_id": seed_periods_today[0].id,
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "scenario_id": other["scenario"].id,  # Other user's scenario
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404

            # No transaction should have been created under the other
            # user's scenario.
            txn = db.session.query(Transaction).filter_by(
                scenario_id=other["scenario"].id,
                estimated_amount=Decimal("75.00"),
            ).first()
            assert txn is None

    def test_create_with_nonexistent_scenario_id(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """POST /transactions with nonexistent scenario_id returns 404."""
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(
                name="Expense"
            ).one()

            resp = auth_client.post("/transactions", data={
                "name": "Ghost Scenario",
                "estimated_amount": "50.00",
                "pay_period_id": seed_periods_today[0].id,
                "scenario_id": 999999,  # Nonexistent
                "category_id": seed_user["categories"]["Groceries"].id,
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404

    @pytest.mark.usefixtures("seed_periods_today")
    def test_create_with_nonexistent_pay_period_id(self, app, auth_client, seed_user):
        """POST /transactions with nonexistent pay_period_id returns 404."""
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(
                name="Expense"
            ).one()

            resp = auth_client.post("/transactions", data={
                "name": "Ghost Period",
                "estimated_amount": "100.00",
                "pay_period_id": 999999,
                "scenario_id": seed_user["scenario"].id,
                "category_id": seed_user["categories"]["Groceries"].id,
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404
            assert b"Pay period not found" in resp.data

            # Verify no transaction was created.
            count = db.session.query(Transaction).filter_by(
                name="Ghost Period"
            ).count()
            assert count == 0

    def test_create_with_nonexistent_category_id(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """POST /transactions with nonexistent category_id returns 404.

        Behaviour corrected alongside the create_transaction category
        ownership fix: category_id is now resolved through the same
        ``_resolve_owned_fks`` IDOR probe as the other user-scoped FKs, so
        a nonexistent (or foreign) category returns 404 -- the security
        rule's "404 for both not-found and not-yours" -- consistent with
        the scenario_id / pay_period_id / account_id cases above and with
        create_inline.  (Previously it fell through to the IntegrityError
        handler and returned 400, a side effect of the missing check.)
        """
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(
                name="Expense"
            ).one()

            resp = auth_client.post("/transactions", data={
                "name": "Ghost Category",
                "estimated_amount": "100.00",
                "pay_period_id": seed_periods_today[0].id,
                "scenario_id": seed_user["scenario"].id,
                "category_id": 999999,
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "account_id": str(seed_user["account"].id),
            })
            assert resp.status_code == 404
            assert b"Category not found" in resp.data

            count = db.session.query(Transaction).filter_by(
                name="Ghost Category"
            ).count()
            assert count == 0

    @pytest.mark.usefixtures("seed_periods_today")
    def test_inline_create_with_nonexistent_period(self, app, auth_client, seed_user):
        """POST /transactions/inline with nonexistent pay_period_id returns 404."""
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(
                name="Expense"
            ).one()

            resp = auth_client.post("/transactions/inline", data={
                "estimated_amount": "50.00",
                "category_id": seed_user["categories"]["Groceries"].id,
                "pay_period_id": 999999,
                "transaction_type_id": expense_type.id,
                "leftover_answer_id": leftover_answer_for(),
                "scenario_id": seed_user["scenario"].id,
                "account_id": str(seed_user["account"].id),
            })
            # Inline route checks category first (passes), then period (404).
            assert resp.status_code == 404

            count = db.session.query(Transaction).filter_by(
                pay_period_id=999999
            ).count()
            assert count == 0


class TestFormRenderingOwnership:
    """Verify form-rendering GET endpoints reject other users' resources.

    These endpoints load Category and PayPeriod by ID from query params.
    Without ownership checks, an attacker could enumerate IDs to discover
    another user's category names and pay period dates.
    """

    def test_quick_create_rejects_other_users_category(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/new/quick returns 404 for another user's category."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/new/quick", query_string={
                "category_id": other["category"].id,
                "period_id": seed_periods_today[0].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 404

    def test_quick_create_rejects_other_users_period(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/new/quick returns 404 for another user's period."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/new/quick", query_string={
                "category_id": seed_user["categories"]["Groceries"].id,
                "period_id": other["period"].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 404

    def test_quick_create_rejects_mixed_ownership(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/new/quick returns 404 when both resources are foreign."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/new/quick", query_string={
                "category_id": other["category"].id,
                "period_id": other["period"].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 404

    def test_full_create_rejects_other_users_category(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/new/full returns 404 for another user's category."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/new/full", query_string={
                "category_id": other["category"].id,
                "period_id": seed_periods_today[0].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 404

    def test_full_create_rejects_other_users_period(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/new/full returns 404 for another user's period."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/new/full", query_string={
                "category_id": seed_user["categories"]["Groceries"].id,
                "period_id": other["period"].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 404

    def test_empty_cell_rejects_other_users_category(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/empty-cell returns 404 for another user's category."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/empty-cell", query_string={
                "category_id": other["category"].id,
                "period_id": seed_periods_today[0].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 404

    def test_empty_cell_rejects_other_users_period(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/empty-cell returns 404 for another user's period."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/empty-cell", query_string={
                "category_id": seed_user["categories"]["Groceries"].id,
                "period_id": other["period"].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 404

    def test_quick_create_allows_own_resources(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/new/quick returns 200 for the user's own resources."""
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/new/quick", query_string={
                "category_id": seed_user["categories"]["Groceries"].id,
                "period_id": seed_periods_today[0].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 200

    def test_full_create_allows_own_resources(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/new/full returns 200 for the user's own resources."""
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/new/full", query_string={
                "category_id": seed_user["categories"]["Groceries"].id,
                "period_id": seed_periods_today[0].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 200

    def test_empty_cell_allows_own_resources(
        self, app, auth_client, seed_user, seed_periods_today
    ):
        """GET /transactions/empty-cell returns 200 for the user's own resources."""
        with app.app_context():
            expense_type = db.session.query(TransactionType).filter_by(name="Expense").one()
            resp = auth_client.get("/transactions/empty-cell", query_string={
                "category_id": seed_user["categories"]["Groceries"].id,
                "period_id": seed_periods_today[0].id,
                "transaction_type_id": expense_type.id,
                "account_id": seed_user["account"].id,
            })
            assert resp.status_code == 200


class TestCarryForwardOwnership:
    """Verify carry-forward rejects another user's period."""

    def test_carry_forward_other_users_period(self, app, auth_client, seed_user, seed_periods_today):
        """POST /pay-periods/<id>/carry-forward returns 404 for another user's period."""
        with app.app_context():
            other = _create_other_user_with_txn(seed_user, seed_periods_today)
            resp = auth_client.post(f"/pay-periods/{other['period'].id}/carry-forward")
            assert resp.status_code == 404
