"""Unvalidated query parameters and schema gaps, cross-user access, SQL injection payloads, and
IDOR on salary profiles, categories and transfer templates.
"""

from datetime import date
from decimal import Decimal

import pytest

from tests._test_helpers import (
    one_off_row_of,
    record_paydays_across_a_hole,
    resolved_amount,
    rhythm_of,
    start_test_pay_list,
)

from app.extensions import db
from app.models.account import Account
from app.models.category import Category
from app.models.ref import AccountType, FilingStatus, TransactionType
from app.models.salary_profile import SalaryProfile
from app.models.transfer_template import TransferTemplate
from app.services import account_service

from ._helpers import _make_transaction, _make_savings_account


# ══════════════════════════════════════════════════════════════════════
# 5. Input Validation Bypass
# ══════════════════════════════════════════════════════════════════════


class TestInputValidationBypass:
    """Probe for unvalidated query params and schema gaps."""

    @pytest.mark.usefixtures("seed_periods")
    def test_grid_non_numeric_periods_param(self, app, auth_client):
        """?periods=abc gracefully falls back to default periods.

        Flask's request.args.get(..., type=int) returns the default
        when the value cannot be converted, instead of raising ValueError.
        """
        with app.app_context():
            resp = auth_client.get("/grid?periods=abc")
            assert resp.status_code == 200

    @pytest.mark.usefixtures("seed_periods")
    def test_grid_negative_periods_param(self, app, auth_client):
        """?periods=-1 → negative period count.

        Bug: No Range validation on the periods query param.
        With -1, get_periods_in_range returns empty and grid renders with
        no columns (but doesn't crash).
        """
        with app.app_context():
            resp = auth_client.get("/grid?periods=-1")
            # Current behavior: renders a valid page (grid or pay period setup).
            assert resp.status_code == 200
            assert b"Shekel" in resp.data
            assert b"Traceback" not in resp.data
            assert b"Internal Server Error" not in resp.data

    @pytest.mark.usefixtures("seed_periods")
    def test_grid_extreme_periods_param(self, app, auth_client):
        """?periods=10000 → resource exhaustion risk.

        Bug: No upper bound on the periods count.  With 10000, the query
        is bounded by actual data (only 10 periods exist), so it doesn't
        crash, but in production with more data this could be a problem.
        """
        with app.app_context():
            resp = auth_client.get("/grid?periods=10000")
            # Current behavior: works because only 10 periods exist in test data.
            assert resp.status_code == 200
            assert b"grid-table" in resp.data
            assert b"Traceback" not in resp.data
            assert b"Internal Server Error" not in resp.data

    @pytest.mark.usefixtures("auth_client")
    def test_transfer_zero_amount_via_schema(self, app, seed_user, seed_periods):
        """TransferCreateSchema should reject amount=0.

        The schema uses validate.Range(min=0, min_inclusive=False) which
        correctly rejects zero.  The DB CHECK constraint also requires > 0.
        """
        with app.app_context():
            from app.schemas.validation import TransferCreateSchema
            schema = TransferCreateSchema()

            savings = _make_savings_account(seed_user)
            db.session.commit()

            errors = schema.validate({
                "from_account_id": str(seed_user["account"].id),
                "to_account_id": str(savings.id),
                "amount": "0.00",
                "pay_period_id": str(seed_periods[0].id),
                "scenario_id": str(seed_user["scenario"].id),
            })
            # Schema correctly rejects amount=0.
            assert "amount" in errors


# ══════════════════════════════════════════════════════════════════════
# 8. Auth Edge Cases
# ══════════════════════════════════════════════════════════════════════


class TestAuthEdgeCases:
    """Cross-user resource access -- confirm defense in depth."""

    @pytest.mark.usefixtures("seed_periods")
    def test_access_other_users_transaction(self, app, auth_client, second_user):
        """User A tries to view User B's transaction → must get 404.

        Routes filter by current_user.id via _get_owned_transaction().
        Cross-user access should return 404, not 403 (no info leakage).
        Uses the shared second_user fixture from conftest.py.
        """
        with app.app_context():
            # Create a pay period for user 2.
            periods2 = record_paydays_across_a_hole(
                user_id=second_user["user"].id,
                first_payday=date(2026, 1, 2),
                num_periods=2,
                rhythm=rhythm_of(14),
            )
            db.session.flush()

            # Create a transaction for user 2.
            txn_type = db.session.query(TransactionType).filter_by(name="Expense").one()

            txn2 = one_off_row_of(
                periods2[0],
                name="Other's Expense",
                amount=Decimal("99.99"),
                user_id=periods2[0].user_id,
                account_id=second_user["account"].id,
                scenario_id=second_user["scenario"].id,
                transaction_type_id=txn_type.id,
                category_id=second_user["categories"]["Rent"].id,
            )
            db.session.commit()

            # Auth client is logged in as user 1 -- try to access user 2's txn.
            resp = auth_client.get(f"/transactions/{txn2.id}/cell")
            assert resp.status_code == 404

            resp = auth_client.patch(
                f"/transactions/{txn2.id}",
                data={"estimated_amount": "1.00"},
            )
            assert resp.status_code == 404

            # Verify DB state unchanged after IDOR PATCH attempt -- through
            # the resolver: the victim's row is a one-off, priced by its
            # definition (ruling R-BAL60).
            db.session.refresh(txn2)
            assert resolved_amount(txn2) == Decimal("99.99"), \
                "IDOR PATCH should not have modified the victim's amount"
            assert txn2.status.name == "Projected", \
                "IDOR PATCH should not have modified the victim's status"

    @pytest.mark.usefixtures("seed_periods")
    def test_access_other_users_account(self, app, auth_client, second_user):
        """User A tries to edit User B's account -- must get 404 (security).

        Account routes check user_id == current_user.id and return 404
        when the account doesn't belong to the current user (security
        rule: 404 for both not-found and not-yours).
        Uses the shared second_user fixture from conftest.py.
        """
        with app.app_context():
            # Auth client is logged in as user 1 -- try to edit user 2's account.
            resp = auth_client.get(f"/accounts/{second_user['account'].id}/edit")
            assert resp.status_code == 404
            assert b"Other Checking" not in resp.data

            # Verify DB state unchanged after IDOR attempt.
            acct2 = db.session.get(Account, second_user["account"].id)
            assert acct2.name == "Other Checking", \
                "IDOR attempt should not have modified the victim's account"


# ══════════════════════════════════════════════════════════════════════
# 9. SQL Injection Prevention
# ══════════════════════════════════════════════════════════════════════


class TestSQLInjectionPrevention:
    """Verify SQL injection payloads are rejected or stored literally.

    SQLAlchemy uses parameterized queries, so data fields are safe by
    construction.  Query parameters parsed via int() or schema validation
    also reject injection strings.  These tests verify that explicitly.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_grid_period_param_sql_injection(self, app, auth_client):
        """SQL injection in ?periods param is safely ignored.

        Flask's request.args.get(..., type=int) returns the default
        when the value cannot be converted, rejecting the injection.
        """
        with app.app_context():
            resp = auth_client.get(
                "/?periods=1;DROP%20TABLE%20budget.transactions--"
            )
            assert resp.status_code == 200

            # Verify the transactions table still exists.
            count = db.session.execute(
                db.text("SELECT count(*) FROM budget.transactions")
            ).scalar()
            assert count is not None

    def test_transaction_patch_sql_in_name(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """SQL injection payload in transaction name is stored literally.

        SQLAlchemy parameterized queries prevent execution.  The payload
        is stored as a plain string in the name column.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods)
            db.session.commit()

            payload = "'; DROP TABLE budget.transactions; --"
            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"name": payload},
            )
            assert resp.status_code == 200

            db.session.refresh(txn)
            assert txn.name == payload

            # Verify the table still exists and the transaction is intact.
            count = db.session.execute(
                db.text("SELECT count(*) FROM budget.transactions")
            ).scalar()
            assert count >= 1

    def test_transaction_patch_sql_in_amount(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """SQL injection in estimated_amount is rejected by schema validation.

        The Marshmallow schema validates estimated_amount as a Decimal.
        A SQL injection string is not a valid decimal and returns 422.
        """
        with app.app_context():
            txn = _make_transaction(seed_user, seed_periods)
            db.session.commit()
            # Through the resolver on both sides (ruling R-BAL60): a one-off's
            # row stores no figure, so the raw column read None == None and
            # the "unchanged" half graded nothing (found by 7c-5's review).
            original_amount = resolved_amount(txn)
            assert original_amount == Decimal("100.00")

            resp = auth_client.patch(
                f"/transactions/{txn.id}",
                data={"estimated_amount": "0; DROP TABLE budget.transactions"},
            )
            assert resp.status_code == 422

            db.session.refresh(txn)
            assert resolved_amount(txn) == original_amount

            # Verify the table still exists.
            count = db.session.execute(
                db.text("SELECT count(*) FROM budget.transactions")
            ).scalar()
            assert count >= 1


# ══════════════════════════════════════════════════════════════════════
# 10. Cross-Resource IDOR
# ══════════════════════════════════════════════════════════════════════


class TestCrossResourceIDOR:
    """IDOR tests for salary profiles, categories, and transfer templates.

    Authenticated as user 1, attempt to access/modify resources owned
    by user 2.  Each test verifies both the HTTP response and DB state.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_edit_other_users_salary_profile(self, app, auth_client, second_user):
        """User A tries to GET User B's salary profile edit page → redirect.

        The salary route checks user_id ownership and redirects with
        a flash warning when the profile doesn't belong to the current user.
        """
        with app.app_context():
            filing_single = db.session.query(FilingStatus).filter_by(
                name="single",
            ).one()

            profile = SalaryProfile(
                period_end_days_before_payday=6,
                user_id=second_user["user"].id,
                scenario_id=second_user["scenario"].id,
                filing_status_id=filing_single.id,
                name="Other User Job",
                state_code="NC",
            )
            db.session.add(profile)
            start_test_pay_list(profile, Decimal("2307.69"))  # $60,000.00 a year / 26
            db.session.commit()
            profile_id = profile.id
            # The salary is the profile's pay list since plan step
            # salary:X-av-3a.
            original_pay = [(e.payday, e.amount) for e in profile.pay_entries]

            # Auth client (user 1) tries to access user 2's salary profile.
            resp = auth_client.get(f"/salary/{profile_id}/edit")
            assert resp.status_code == 404

            # Verify profile is unchanged in DB.
            db.session.refresh(profile)
            assert [(e.payday, e.amount) for e in profile.pay_entries] == original_pay
            assert profile.name == "Other User Job"

    @pytest.mark.usefixtures("seed_periods")
    def test_delete_other_users_category(self, app, auth_client, second_user):
        """User A tries to DELETE User B's category -- rejected.

        The categories route checks user_id ownership and returns 404
        (security: 404 for not-found and not-yours).
        """
        with app.app_context():
            cat = second_user["categories"]["Rent"]
            cat_id = cat.id

            resp = auth_client.post(f"/categories/{cat_id}/delete")
            assert resp.status_code == 404

            # Verify category still exists.
            cat_after = db.session.get(Category, cat_id)
            assert cat_after is not None

    @pytest.mark.usefixtures("seed_periods")
    def test_delete_other_users_transfer_template(self, app, auth_client, second_user):
        """User A tries to DELETE User B's transfer template -- rejected.

        The transfers route checks user_id ownership and returns 404
        (security: 404 for not-found and not-yours).
        """
        with app.app_context():
            # Create a savings account and transfer template for second user.
            savings_type = db.session.query(AccountType).filter_by(
                name="Savings",
            ).one()
            savings_acct2 = account_service.create_account(
                account_service.AccountSpec(
                    user_id=second_user["user"].id,
                    account_type_id=savings_type.id,
                    name="Other Savings",
                    anchor_balance=Decimal("0.00"),
                ),
            )
            db.session.add(savings_acct2)
            db.session.flush()

            template2 = TransferTemplate(
                user_id=second_user["user"].id,
                newest_from_account_id=second_user["account"].id,
                newest_to_account_id=savings_acct2.id,
                name="Other Savings Transfer",
            )
            db.session.add(template2)
            db.session.commit()
            template2_id = template2.id

            # Auth client (user 1) tries to archive user 2's template.
            resp = auth_client.post(f"/transfers/{template2_id}/archive")
            assert resp.status_code == 404

            # Verify template still exists and is active.
            db.session.refresh(template2)
            assert template2.is_active is True
