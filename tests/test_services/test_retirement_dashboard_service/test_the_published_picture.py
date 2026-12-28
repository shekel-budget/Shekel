"""What the retirement picture publishes: the facts each plan point carries, the safe answers for
an owner with no accounts or no salary, the pensions it lists, and the withdrawal rate and
return the page displays.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.pension_profile import PensionProfile
from app.models.ref import FilingStatus
from app.models.salary_profile import SalaryProfile
from app.models.user import UserSettings
from app.services import retirement_dashboard_service
from tests._empty import EMPTY_LIST
from tests._test_helpers import start_test_pay_list

from ._helpers import _picture


class TestThePicturesPublishedSurface:
    """What one retirement picture carries, and where each fact lives.

    It replaced a fourteen-key dict at plan step C2-f2d-2, and WHERE a fact
    sits is the assertion worth making: the point-independent ones (settings,
    pensions, salary profiles, the cadence, the tax rate) are reachable through
    ``inputs`` and are the SAME on every picture of one render, while the
    point-dependent ones (the axis, the projections, the pension summary, the
    net analysis) belong to the picture.  A fact filed on the wrong side is a
    fact that would be recomputed per point or shared across points wrongly.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_the_picture_carries_the_point_dependent_facts(self, app, seed_user):
        """Every figure a render publishes is reachable from one object."""
        with app.app_context():
            picture = _picture(seed_user["user"].id)
            # Point-dependent: derived per plan.
            assert picture.point == picture.inputs.stored_plan
            assert picture.net is not None
            assert picture.pension is not None
            assert picture.axis is not None
            assert picture.projections == EMPTY_LIST
            # Derived, never stored beside their own inputs: the rate the
            # picture reports IS the rate its own analysis was solved at, so
            # there is no second copy that could drift from it.
            assert picture.safe_withdrawal_rate is (
                picture.net.safe_withdrawal_rate
            )
            # NOT asserted against ``funded_ratio_state(picture.net)``: the
            # property IS that call, so the comparison would be a tautology.
            # Assert the RELATIONSHIP instead -- the ratio the picture reports
            # is its own projected over its own required.
            ratio, no_savings_needed = picture.funded_state
            if picture.net.required_retirement_savings == Decimal("0"):
                assert (ratio, no_savings_needed) == (None, True)
            else:
                assert no_savings_needed is False
                assert ratio == (
                    picture.net.after_tax_projected_savings
                    / picture.net.required_retirement_savings
                ).quantize(Decimal("0.0001"))
            # Point-INDEPENDENT: on the inputs, shared by every point.
            assert picture.as_of == picture.inputs.balance_ctx.as_of
            assert picture.inputs.tax_rate_missing is True

    @pytest.mark.usefixtures("seed_periods")
    def test_user_with_no_accounts_returns_safe_defaults(self, app, seed_user):
        """User with no retirement accounts gets zero projections."""
        with app.app_context():
            picture = _picture(seed_user["user"].id)
            assert picture.projections == EMPTY_LIST
            # No qualifying pension -> no per-pension derivation entries.
            assert picture.pension.per_pension == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods")
    def test_user_with_no_salary_profile(self, app, seed_user):
        """User with no salary profile still returns a valid analysis."""
        with app.app_context():
            picture = _picture(seed_user["user"].id)
            assert picture.net is not None
            assert picture.inputs.gap.salary_profiles == EMPTY_LIST

    @pytest.mark.usefixtures("seed_periods")
    def test_pensions_list_populated(self, app, seed_user):
        """Active pensions are included in the pensions list."""
        with app.app_context():
            filing = db.session.query(FilingStatus).first()
            profile = SalaryProfile(
                period_end_days_before_payday=6,
                user_id=seed_user["user"].id,
                scenario_id=seed_user["scenario"].id,
                filing_status_id=filing.id,
                name="Main",
                state_code="NC",
                is_active=True,
            )
            db.session.add(profile)
            start_test_pay_list(profile, Decimal("3076.92"))  # $80,000.00 a year / 26
            db.session.flush()

            pension = PensionProfile(
                user_id=seed_user["user"].id,
                salary_profile_id=profile.id,
                name="State Pension",
                benefit_multiplier=Decimal("0.01750"),
                consecutive_high_years=4,
                hire_date=date(2010, 1, 1),
                planned_retirement_date=date(2050, 1, 1),
                is_active=True,
            )
            db.session.add(pension)
            db.session.commit()

            picture = _picture(seed_user["user"].id)
            assert len(picture.inputs.gap.pensions) == 1
            # One qualifying pension -> one per-pension derivation entry
            # carrying its computed benefit (D6 contract).
            assert len(picture.pension.per_pension) == 1
            assert picture.pension.per_pension[0]["benefit"] is not None


class TestTheDisplayedRates:
    """Tests for the slider default computation.

    Post-C-45 (F-100 / F-101): the returned ``current_swr`` and
    ``current_return`` keys carry :class:`~decimal.Decimal` percentages
    quantised to ``Decimal("0.01")``.  Earlier versions returned
    ``float`` and the dashboard template's ``"%.2f"|format(...)`` masked
    the precision drift; these tests pin the new Decimal contract.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_default_swr_uses_user_setting_as_decimal(self, app, seed_user):
        """The active SWR is the user's stored rate, as a fraction.

        ``seed_user`` constructs ``UserSettings`` with the model-level default
        ``safe_withdrawal_rate = Decimal("0.0400")``, and the picture reports
        the rate its own analysis was solved at: ``Decimal("0.04")``.

        **The percent-scaled ``current_swr`` this asserted on is GONE** (plan
        step C2-f2d-2): ``compute_slider_defaults`` published it and no
        template, route or producer ever read it, so it was a published figure
        with no consumer.  The rule it protected is unchanged and is asserted
        here at the surface that survives -- exact equality, which is what
        catches a float cast re-appearing (3.9999... or 4.000000000001).
        """
        with app.app_context():
            picture = _picture(seed_user["user"].id)
            assert isinstance(picture.safe_withdrawal_rate, Decimal)
            assert picture.safe_withdrawal_rate == Decimal("0.04")

    @pytest.mark.usefixtures("seed_periods")
    def test_default_return_when_no_accounts(self, app, seed_user):
        """The blended return falls back to 7% with nothing to weight.

        ``seed_user`` seeds no retirement or investment accounts, so the
        balance-weighted average has no inputs; the picture must report the
        documented ``_DEFAULT_RETURN_PCT`` baseline (the S&P 500 long-run real
        return), as the fraction the growth math takes: ``Decimal("0.07")``.
        Type is asserted as well as value to keep the Decimal contract pinned
        (F-100 fix).
        """
        with app.app_context():
            picture = _picture(seed_user["user"].id)
            assert isinstance(picture.blended_return, Decimal)
            assert picture.blended_return == Decimal("0.07")

    @pytest.mark.usefixtures("seed_periods")
    def test_default_swr_when_settings_none(self, app):
        """The SWR falls back to 4% when the user has no settings row.

        Asserted against the resolver directly, because ``settings is None``
        is the only way to reach this arm and a seeded user always HAS a
        settings row: the pre-C2-f2d-2 test spliced ``settings = None`` into a
        producer's returned dict, which the typed record no longer permits and
        which was never a state the producer could actually be in.  Testing the
        resolver is testing the branch rather than a dict edit.
        """
        with app.app_context():
            assert retirement_dashboard_service.resolve_swr_fraction(
                None,
            ) == Decimal("0.04")

    @pytest.mark.usefixtures("seed_periods")
    def test_zero_swr_round_trips_as_decimal_zero(self, app, seed_user):
        """An explicit Decimal('0') SWR survives as a real zero.

        Storing ``safe_withdrawal_rate = Decimal("0")`` is semantically
        distinct from ``None`` (the F-077 / C-24 CHECK constraint permits both
        NULL and zero; zero means "explicit zero rate," NULL means "use the
        default").  This pins the boundary: the rate must NOT collapse to the
        4% default.
        """
        with app.app_context():
            settings = (
                db.session.query(UserSettings)
                .filter_by(user_id=seed_user["user"].id)
                .one()
            )
            settings.safe_withdrawal_rate = Decimal("0")
            db.session.commit()

            picture = _picture(seed_user["user"].id)
            assert isinstance(picture.safe_withdrawal_rate, Decimal)
            assert picture.safe_withdrawal_rate == Decimal("0")
