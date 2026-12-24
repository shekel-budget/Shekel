"""
Shekel Budget App - Access Control Tests (IDOR Prevention), the planning pages

The routes for salary, savings goals, categories, retirement, loans and
investments, probed as ``test_access_control.py`` probes the accounts,
templates, transactions and transfers: User B (second_auth_client) asks for
User A's resources (seed_full_user_data), and every answer must be 404, never
200.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db as _db
from app.models.pension_profile import PensionProfile
from tests.test_integration._access_assertions import _assert_not_found


# ---- Section 5.5: Salary Routes -------------------------------------------


class TestSalaryAccessControl:
    """IDOR tests for salary profile routes."""

    def test_edit_profile_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot view User A's salary profile edit form."""
        with app.app_context():
            target_id = seed_full_user_data["salary_profile"].id
            response = second_auth_client.get(
                f"/salary/{target_id}/edit"
            )
            _assert_not_found(response, "GET /salary/<id>/edit")

    def test_update_profile_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot update User A's salary profile."""
        with app.app_context():
            target_id = seed_full_user_data["salary_profile"].id
            response = second_auth_client.post(
                f"/salary/{target_id}",
                data={"name": "BLOCKED_TEST"},
            )
            _assert_not_found(response, "POST /salary/<id>")

    def test_delete_profile_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot delete User A's salary profile."""
        with app.app_context():
            target_id = seed_full_user_data["salary_profile"].id
            response = second_auth_client.post(
                f"/salary/{target_id}/delete"
            )
            _assert_not_found(
                response, "POST /salary/<id>/delete",
            )

    def test_add_raise_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot add a raise to User A's salary profile."""
        with app.app_context():
            target_id = seed_full_user_data["salary_profile"].id
            response = second_auth_client.post(
                f"/salary/{target_id}/raises",
                data={
                    "name": "BLOCKED_TEST",
                    "amount": "1000",
                    "raise_type_id": "1",
                },
            )
            _assert_not_found(
                response, "POST /salary/<id>/raises",
            )

    def test_add_deduction_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot add a deduction to User A's salary profile."""
        with app.app_context():
            target_id = seed_full_user_data["salary_profile"].id
            response = second_auth_client.post(
                f"/salary/{target_id}/lines",
                data={
                    "name": "BLOCKED_TEST",
                    "amount": "100",
                    "paycheck_line_kind_id": "1",
                    "calc_method_id": "1",
                },
            )
            _assert_not_found(
                response, "POST /salary/<id>/lines",
            )

    def test_breakdown_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot view User A's paycheck breakdown (current)."""
        with app.app_context():
            target_id = seed_full_user_data["salary_profile"].id
            response = second_auth_client.get(
                f"/salary/{target_id}/breakdown"
            )
            _assert_not_found(
                response, "GET /salary/<id>/breakdown",
            )

    def test_breakdown_with_period_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot view User A's paycheck breakdown for a period."""
        with app.app_context():
            profile_id = seed_full_user_data["salary_profile"].id
            period_id = seed_full_user_data["periods"][0].id
            response = second_auth_client.get(
                f"/salary/{profile_id}/breakdown/{period_id}"
            )
            _assert_not_found(
                response,
                "GET /salary/<id>/breakdown/<period_id>",
            )

    def test_projection_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot view User A's salary projection."""
        with app.app_context():
            target_id = seed_full_user_data["salary_profile"].id
            response = second_auth_client.get(
                f"/salary/{target_id}/projection"
            )
            _assert_not_found(
                response, "GET /salary/<id>/projection",
            )


# ---- Section 5.7: Savings Routes ------------------------------------------


class TestSavingsAccessControl:
    """IDOR tests for savings goal routes."""

    def test_edit_goal_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot view User A's savings goal edit form."""
        with app.app_context():
            target_id = seed_full_user_data["savings_goal"].id
            response = second_auth_client.get(
                f"/savings/goals/{target_id}/edit"
            )
            _assert_not_found(
                response, "GET /savings/goals/<id>/edit",
            )

    def test_update_goal_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot update User A's savings goal."""
        with app.app_context():
            target_id = seed_full_user_data["savings_goal"].id
            response = second_auth_client.post(
                f"/savings/goals/{target_id}",
                data={"name": "BLOCKED_TEST"},
            )
            _assert_not_found(
                response, "POST /savings/goals/<id>",
            )

    def test_delete_goal_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot deactivate User A's savings goal."""
        with app.app_context():
            target_id = seed_full_user_data["savings_goal"].id
            response = second_auth_client.post(
                f"/savings/goals/{target_id}/delete"
            )
            _assert_not_found(
                response, "POST /savings/goals/<id>/delete",
            )


# ---- Section 5.8: Category Routes -----------------------------------------


class TestCategoryAccessControl:
    """IDOR tests for category routes."""

    def test_delete_category_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot delete User A's category."""
        with app.app_context():
            target_id = seed_full_user_data["categories"]["Rent"].id
            response = second_auth_client.post(
                f"/categories/{target_id}/delete"
            )
            _assert_not_found(
                response, "POST /categories/<id>/delete",
            )


# ---- Section 5.6: Retirement/Pension Routes -------------------------------


class TestRetirementAccessControl:
    """IDOR tests for retirement/pension routes."""

    @pytest.fixture()
    def user_a_pension(self, db, seed_full_user_data):
        """Create a pension profile for User A."""
        pension = PensionProfile(
            user_id=seed_full_user_data["user"].id,
            name="Test Pension",
            benefit_multiplier=Decimal("0.01850"),
            consecutive_high_years=4,
            hire_date=date(2020, 1, 1),
        )
        db.session.add(pension)
        db.session.commit()
        return pension

    def test_edit_pension_blocked(
        self, app, second_auth_client, user_a_pension,
    ):
        """User B cannot view User A's pension edit form."""
        with app.app_context():
            target_id = user_a_pension.id
            response = second_auth_client.get(
                f"/retirement/pension/{target_id}/edit"
            )
            _assert_not_found(
                response, "GET /retirement/pension/<id>/edit",
            )

    def test_update_pension_blocked(
        self, app, second_auth_client, user_a_pension,
    ):
        """User B cannot update User A's pension profile."""
        with app.app_context():
            target_id = user_a_pension.id
            response = second_auth_client.post(
                f"/retirement/pension/{target_id}",
                data={"name": "BLOCKED_TEST"},
            )
            _assert_not_found(
                response, "POST /retirement/pension/<id>",
            )

    def test_delete_pension_blocked(
        self, app, second_auth_client, user_a_pension,
    ):
        """User B cannot deactivate User A's pension profile."""
        with app.app_context():
            target_id = user_a_pension.id
            response = second_auth_client.post(
                f"/retirement/pension/{target_id}/delete"
            )
            _assert_not_found(
                response,
                "POST /retirement/pension/<id>/delete",
            )


# ---- Section 5.9: Loan Routes ---------------------------------------------


class TestLoanAccessControl:
    """IDOR tests for unified loan routes."""

    def test_loan_dashboard_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot view User A's loan dashboard."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.get(
                f"/accounts/{target_id}/loan"
            )
            _assert_not_found(
                response, "GET /accounts/<id>/loan",
            )

    def test_loan_setup_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot set up loan params on User A's account."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.post(
                f"/accounts/{target_id}/loan/setup",
                data={
                    "original_principal": "250000",
                    "anchor_balance": "200000",
                    "anchor_date": "2024-01-01",
                    "interest_rate": "6.5",
                    "term_months": "360",
                    "origination_date": "2024-01-01",
                    "payment_day": "1",
                },
            )
            _assert_not_found(
                response, "POST /accounts/<id>/loan/setup",
            )

    def test_loan_update_params_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot update User A's loan parameters."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.post(
                f"/accounts/{target_id}/loan/params",
                data={"payment_day": "28"},
            )
            _assert_not_found(
                response,
                "POST /accounts/<id>/loan/params",
            )

    def test_loan_add_rate_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot add a rate change to User A's loan."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.post(
                f"/accounts/{target_id}/loan/rate",
                data={
                    "effective_date": "2026-04-01",
                    "interest_rate": "7.0",
                },
            )
            _assert_not_found(
                response, "POST /accounts/<id>/loan/rate",
            )

    def test_loan_add_escrow_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot add an escrow component to User A's loan."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.post(
                f"/accounts/{target_id}/loan/escrow",
                data={
                    "name": "BLOCKED_TEST",
                    "annual_amount": "3600",
                },
            )
            _assert_not_found(
                response,
                "POST /accounts/<id>/loan/escrow",
            )

    def test_loan_payoff_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot calculate payoff on User A's loan."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.post(
                f"/accounts/{target_id}/loan/payoff",
                data={
                    "mode": "extra_payment",
                    "extra_monthly": "500",
                },
            )
            _assert_not_found(
                response, "POST /accounts/<id>/loan/payoff",
            )


# ---- Section 5.11: Investment Routes --------------------------------------


class TestInvestmentAccessControl:
    """IDOR tests for investment/retirement account routes."""

    def test_investment_dashboard_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot view User A's investment dashboard."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.get(
                f"/accounts/{target_id}/investment"
            )
            _assert_not_found(
                response, "GET /accounts/<id>/investment",
            )

    def test_investment_growth_chart_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot view User A's investment growth chart."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.get(
                f"/accounts/{target_id}/investment/growth-chart",
                headers={"HX-Request": "true"},
            )
            _assert_not_found(
                response,
                "GET /accounts/<id>/investment/growth-chart",
            )

    def test_investment_update_params_blocked(
        self, app, second_auth_client, seed_full_user_data,
    ):
        """User B cannot update User A's investment parameters."""
        with app.app_context():
            target_id = seed_full_user_data["account"].id
            response = second_auth_client.post(
                f"/accounts/{target_id}/investment/params",
                data={"assumed_annual_return": "0.07"},
            )
            _assert_not_found(
                response,
                "POST /accounts/<id>/investment/params",
            )
