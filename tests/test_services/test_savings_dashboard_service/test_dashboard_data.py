"""Savings dashboard service tests: the dashboard data, grouping by category, emergency-fund
metrics, and a transfer in the recent-expenses average.

Split from ``tests/test_services/test_savings_dashboard_service.py`` by ``tools/split`` (ruling
R-BAL301).
"""

from decimal import Decimal

import pytest

from app.extensions import db
from app.models.ref import AccountType
from app.models.scenario import Scenario
from app.services import savings_dashboard_service
from app.services import account_service
from app.services.balance_at import BalanceContext
from tests._empty import EMPTY_LIST
from tests._test_helpers import (
    create_account_of_type,
    create_settled_transfer,
    freeze_today,
)


class TestComputeDashboardData:
    """Tests for the top-level compute_dashboard_data orchestrator."""

    @pytest.mark.usefixtures("seed_periods")
    def test_returns_expected_keys(self, app, seed_user):
        """Return dict contains all template context keys."""
        with app.app_context():
            result = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            expected_keys = {
                "account_data", "grouped_accounts", "goal_data",
                "emergency_metrics", "total_savings",
                "avg_monthly_expenses", "savings_accounts",
                "archived_accounts", "debt_summary",
                # Loop B Phase 1: the net-worth cockpit region.
                "net_worth",
                # Loop B Phase 2: per-group grid subtotals and the
                # Property equity card data.
                "group_subtotals", "property_equity",
                # Loop B P3 slice 3c: the per-account card sparklines.
                # (The diverging allocation bar split retired with P-AC1:
                # the net-worth stream reads net_worth.series.composition
                # instead.)
                "sparklines",
            }
            assert set(result.keys()) == expected_keys

    def test_empty_user_returns_safe_defaults(self, app, seed_user):
        """User with no periods or goals gets safe zero-value defaults.

        The seed user has a Checking account ($1000) which is liquid,
        so total_savings reflects that even without pay periods.
        """
        with app.app_context():
            result = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            assert result["total_savings"] == Decimal("1000.00")
            assert result["avg_monthly_expenses"] == Decimal("0.00")
            assert result["goal_data"] == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods")
    def test_checking_account_appears_in_account_data(self, app, seed_user):
        """The seed user's checking account appears in account_data."""
        with app.app_context():
            result = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            acct_names = [
                ad.account.name for ad in result["account_data"]
            ]
            assert "Checking" in acct_names

    @pytest.mark.usefixtures("seed_periods")
    def test_account_has_current_balance(self, app, seed_user):
        """Every projection carries a current_balance of the declared type.

        The membership half of this assertion is gone with the dict (plan step
        X-t1): every field of an ``AccountProjection`` exists by construction,
        so "does the key exist" is no longer a question a test can ask or a
        consumer can get wrong.  What remains -- and what the key check never
        covered -- is the TYPE: a ``Decimal`` or the deliberate ``None``.
        """
        with app.app_context():
            result = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            for ad in result["account_data"]:
                assert isinstance(
                    ad.current_balance, (Decimal, type(None))
                )


class TestGroupAccountsByCategory:
    """Tests for the category grouping logic."""

    @pytest.mark.usefixtures("seed_periods")
    def test_checking_grouped_as_asset(self, app, seed_user):
        """Checking accounts are grouped under the 'asset' category."""
        with app.app_context():
            result = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            grouped = result["grouped_accounts"]
            assert "asset" in grouped
            asset_names = [
                ad.account.name for ad in grouped["asset"]
            ]
            assert "Checking" in asset_names

    @pytest.mark.usefixtures("seed_periods")
    def test_savings_account_grouped_as_asset(self, app, seed_user):
        """Savings accounts are grouped under 'asset'."""
        with app.app_context():
            savings_type = (
                db.session.query(AccountType)
                .filter_by(name="Savings").one()
            )
            savings = account_service.create_account(
                account_service.AccountSpec(
                    user_id=seed_user["user"].id,
                    account_type_id=savings_type.id,
                    name="Emergency Fund",
                    anchor_balance=Decimal("10000.00"),
                ),
            )
            db.session.add(savings)
            db.session.commit()

            result = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            grouped = result["grouped_accounts"]
            asset_names = [
                ad.account.name for ad in grouped.get("asset", [])
            ]
            assert "Emergency Fund" in asset_names


class TestEmergencyFundMetrics:
    """Tests for emergency fund coverage computation."""

    @pytest.mark.usefixtures("seed_periods")
    def test_total_savings_sums_savings_accounts(self, app, seed_user):
        """total_savings includes savings + HYSA balances only."""
        with app.app_context():
            savings_type = (
                db.session.query(AccountType)
                .filter_by(name="Savings").one()
            )
            savings = account_service.create_account(
                account_service.AccountSpec(
                    user_id=seed_user["user"].id,
                    account_type_id=savings_type.id,
                    name="Savings",
                    anchor_balance=Decimal("8000.00"),
                ),
            )
            db.session.add(savings)
            db.session.commit()

            result = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            # Both Checking ($1000, liquid) and Savings ($8000, liquid)
            # contribute to total_savings.
            assert result["total_savings"] == Decimal("9000.00")


class TestTheRecentAverageReadsATransferAsItsFromLeg:
    """A paid transfer out of checking is one expense: its FROM-side leg.

    The recent-expenses operand of the emergency-fund denominator
    (``_metrics._recent_expenses_monthly``) adds what left each checking
    account (``balance_at.expenses_paid_from``, task#4940), which reads a
    transfer as the leg it has on that account.  No test put a paid transfer
    through it (leaf ``balance:X-bi-6-4a``'s adversarial review, finding M3),
    so deleting the leg arm whole left the suite green.  This class grades the
    account, the window, the scenario and the side.
    """

    def test_a_transfer_out_of_checking_counts_once_and_nothing_else_does(
        self, app, seed_user, seed_periods,
    ):
        """Five settled transfers; two count, once each.

        The pass is pinned to the first period's start, so the window is that
        period alone, and the owner is paid
        biweekly (26 paychecks a year).  In the window period, baseline
        scenario:

        * ``$200.00`` checking -> savings counts.
        * ``$150.00`` checking -> a SECOND checking account counts ONCE.  Both
          of its legs sit on the checking set, so this is the case that
          grades the SIDE rather than the account: adding every leg on a
          checking account, whichever way it moved, counts it twice.
        * ``$300.00`` savings -> checking does not count: it arrives in
          checking, it does not leave it.

        Out of scope, each checking -> savings, neither counts:

        * ``$40.00`` in the SECOND period, which the one-period window ends
          before (the window clause).
        * ``$25.00`` in a what-if scenario (the scenario clause).

        Per period: ``200.00 + 150.00 = 350.00``.  Monthly, unquantized, in
        production's own order (``per_period * 26 / 12``):
        ``350.00 * 26 / 12 = 758.333...``.  What each lost clause reads
        instead, per period: legs arriving added too, ``200 + 150 + 150 +
        300 = 800``; no leg arm, ``0``; no window clause, ``350 + 40 = 390``;
        no scenario clause, ``350 + 25 = 375``.
        """
        # Pylint: import-outside-toplevel -- the file-wide deferred-import
        # convention for test-local symbols.
        # pylint: disable=import-outside-toplevel
        from app.services.savings_dashboard_service._metrics import (
            _recent_expenses_monthly,
        )

        with app.app_context():
            checking = seed_user["account"]
            second_checking = create_account_of_type(
                seed_user, db.session, "Checking", "Joint Checking",
                anchor_balance=Decimal("500.00"),
            )
            savings = create_account_of_type(
                seed_user, db.session, "Savings", "Savings",
                anchor_balance=Decimal("5000.00"),
            )
            what_if = Scenario(
                user_id=seed_user["user"].id, name="What if",
                is_baseline=False,
            )
            db.session.add(what_if)
            db.session.flush()
            in_window, after_window = seed_periods[0], seed_periods[1]
            for from_account, to_account, amount, period, scenario in (
                (checking, savings, "200.00", in_window, None),
                (checking, second_checking, "150.00", in_window, None),
                (savings, checking, "300.00", in_window, None),
                (checking, savings, "40.00", after_window, None),
                (checking, savings, "25.00", in_window, what_if),
            ):
                create_settled_transfer(
                    seed_user, from_account, to_account, period,
                    amount=Decimal(amount), settled_on=period.start_date,
                    scenario=scenario,
                )
            db.session.commit()

            ctx = BalanceContext.build(
                seed_user["user"].id, as_of=in_window.start_date,
            )
            calendar = ctx.calendar()
            monthly = _recent_expenses_monthly(
                [checking, second_checking],
                ctx,
                calendar.period_containing(ctx.as_of),
                calendar.cadence,
            )

            assert monthly == Decimal("350.00") * 26 / 12, (
                f"expected $350.00 a period ($200.00 + $150.00, each from-side "
                f"leg once) as 350.00 * 26 / 12 a month, got {monthly}"
            )

    def test_the_average_covers_six_paychecks_the_current_one_the_last(
        self, app, seed_user, seed_periods, monkeypatch,
    ):
        """Eight paychecks, each with a transfer out twice the last one's; six count.

        ``$10.00`` in the first paycheck, ``$20.00`` in the second and so on to
        ``$1,280.00`` in the eighth, read on the seventh's payday.  The second
        to the seventh count: ``20 + 40 + 80 + 160 + 320 + 640 = 1260``, over
        six paychecks ``$210.00``, a month ``210 * 26 / 12 = $455.00``.  Each
        other window is another figure, because no two paychecks are alike.
        The day is held at the eighth payday, so every transfer has happened.
        """
        freeze_today(monkeypatch, seed_periods[7].start_date)
        with app.app_context():
            savings = create_account_of_type(
                seed_user, db.session, "Savings", "Savings",
                anchor_balance=Decimal("5000.00"),
            )
            for index, period in enumerate(seed_periods[:8]):
                create_settled_transfer(
                    seed_user, seed_user["account"], savings, period,
                    amount=Decimal("10.00") * 2 ** index,
                    settled_on=period.start_date,
                )
            db.session.commit()

            data = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(
                    seed_user["user"].id, as_of=seed_periods[6].start_date,
                ),
            )

            assert data["avg_monthly_expenses"] == Decimal("455.00")
