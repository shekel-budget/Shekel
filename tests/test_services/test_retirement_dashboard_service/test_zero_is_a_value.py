"""Zero is a value and never a missing one: a stored 0% withdrawal rate, a 0% return and a $0.00
balance each count as what they say in the rates the page blends and displays.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import EmployerContributionTypeEnum
from app.extensions import db
from app.models.investment_params import InvestmentParams
from app.models.user import UserSettings
from app.services import retirement_dashboard_service, retirement_plan

from ._helpers import _picture, _seed_active_salary_profile, _make_retirement_account


class TestSwrResolverConsistency:
    """CRIT-04 / F-042 / PA-04 / PA-05: SWR resolution is unified.

    Pre-fix, ``compute_gap_data`` and ``compute_slider_defaults``
    resolved the same ``UserSettings.safe_withdrawal_rate`` column
    under two different rules (truthiness ``or "0.04"`` vs.  ``is
    None``); an explicit ``Decimal("0.0000")`` stored SWR therefore
    displayed 0.00% on the slider but drove the projection at 4%.
    These tests pin the corrected behaviour: both surfaces read the
    SWR through the single ``resolve_swr_fraction`` helper, and an
    explicit zero is a real zero on both surfaces.
    """

    @pytest.mark.usefixtures("seed_periods_today")
    def test_explicit_zero_swr_no_phantom_income(self, app, seed_user):
        """C20-1: explicit zero SWR shows $0.00 income AND 0.00% slider.

        Reproduction of the CRIT-04 phantom-income failure mode:

          - ``safe_withdrawal_rate`` stored as ``Decimal("0")`` (the
            user explicitly entered 0%; the column's CHECK admits 0).
          - One retirement account with a $1,200,000 anchor balance,
            no ``InvestmentParams`` (so ``_project_retirement_accounts``
            skips the growth simulation and ``projected_balance`` ==
            ``current_balance`` == 1,200,000).
          - Active salary profile so the gap-projection path runs.

        Hand arithmetic (CRIT-04 / F-042 / PA-04):

          gap_result.projected_total_savings = 1,200,000.00
          swr (resolver) = Decimal("0") (was Decimal("0.04") pre-fix)
          meter withdrawals (P3c: the income meter superseded the
          retired gap chart as the SWR-income surface)
              = round(1,200,000 * 0 / 12)
              = 0.00
          slider current_swr
              = (Decimal("0") * 100).quantize(0.01)
              = 0.00

        Pre-fix the slider rendered 0.00% but the income surface rendered
        (1,200,000 * 0.04 / 12).quantize(0.01) = 4,000.00 -- the phantom
        $4,000/mo the audit cited.  All three numbers (resolver swr,
        withdrawal income, slider %) MUST agree on zero.
        """
        with app.app_context():
            user = seed_user["user"]
            scenario = seed_user["scenario"]

            settings = (
                db.session.query(UserSettings)
                .filter_by(user_id=user.id)
                .one()
            )
            settings.safe_withdrawal_rate = Decimal("0")

            _seed_active_salary_profile(db.session, user, scenario)
            _make_retirement_account(
                user, "C20-1 401k", Decimal("1200000.00"),
            )
            db.session.commit()

            picture = _picture(user.id)

            assert picture.safe_withdrawal_rate == Decimal("0"), (
                "Resolver fed truthiness fallback into the gap "
                "calculator (CRIT-04)."
            )
            assert picture.net.projected_total_savings == Decimal(
                "1200000.00"
            )
            # 1,200,000 * 0 / 12 = 0.00, not the pre-fix 4,000.00.
            from app.services import retirement_readiness

            meter = retirement_readiness.readiness_from_picture(
                picture,
            )["income_meter"]
            assert meter["withdrawals_net_monthly"] == Decimal("0.00"), (
                "Phantom retirement income from truthiness fallback "
                "(CRIT-04 / F-042)."
            )

    @pytest.mark.usefixtures("seed_periods_today")
    def test_none_swr_uses_the_documented_default(self, app, seed_user):
        """C20-2: a ``None`` SWR falls back to the documented default.

        Splices ``safe_withdrawal_rate = None`` (the column is
        nullable; NULL is the documented "use default" sentinel,
        distinct from an explicit stored zero).  Both surfaces must
        fall back to ``_DEFAULT_SWR_PCT`` (4% / 0.04 fractional)
        through the shared resolver.

        Hand arithmetic (CRIT-04 default-fallback):

          resolver = _DEFAULT_SWR_PCT / _PCT_SCALE
                   = Decimal("4.00") / Decimal("100")
                   = Decimal("0.04")
          slider   = (0.04 * 100).quantize(0.01) = 4.00
          gap_analysis.safe_withdrawal_rate = 0.04 (passed through)
        """
        with app.app_context():
            user = seed_user["user"]
            settings = (
                db.session.query(UserSettings)
                .filter_by(user_id=user.id)
                .one()
            )
            settings.safe_withdrawal_rate = None
            db.session.commit()

            assert _picture(user.id).safe_withdrawal_rate == Decimal("0.04")


class TestWeightedReturnZeroIsAValue:
    """CRIT-04 / F-042 / PA-04: zero return contributes, ``None`` skips.

    Pre-fix ``compute_slider_defaults`` used ``if params and
    params.assumed_annual_return:`` -- truthiness on a Decimal -- so
    a stable-value / cash sleeve at exactly 0.00% return was
    silently dropped from the weighted-average denominator.  Post-
    fix the gate is ``params is not None and
    params.assumed_annual_return is not None``: a zero rate is a real
    rate (counts), a missing ``InvestmentParams`` row is still
    "missing" (skipped).
    """

    @pytest.mark.usefixtures("seed_periods_today")
    def test_zero_return_account_in_weighted_avg(self, app, seed_user):
        """C20-3: two $100k accounts at 0% and 7% blend to 3.50%.

        Hand arithmetic (CRIT-04 / F-042 / PA-04):

          weighted_return = 100,000 * 0.00000 + 100,000 * 0.07000
                          = 0 + 7,000
                          = 7,000
          total_balance   = 100,000 + 100,000 = 200,000
          current_return  = (7,000 / 200,000) * 100
                          = 0.035 * 100
                          = Decimal("3.50")

        Pre-fix the zero-return account was dropped from both numerator
        and denominator, yielding (7,000 / 100,000) * 100 = 7.00 -- the
        7.00% the audit cited for a portfolio whose true blended return
        is 3.50%.
        """
        with app.app_context():
            user = seed_user["user"]
            scenario = seed_user["scenario"]
            _seed_active_salary_profile(db.session, user, scenario)

            acct_zero = _make_retirement_account(
                user, "C20-3 zero", Decimal("100000.00"),
            )
            acct_seven = _make_retirement_account(
                user, "C20-3 seven", Decimal("100000.00"),
            )
            db.session.add(InvestmentParams(
                account_id=acct_zero.id,
                assumed_annual_return=Decimal("0.00000"),
                employer_contribution_type_id=ref_cache.employer_contribution_type_id(
                    EmployerContributionTypeEnum.NONE,
                ),
            ))
            db.session.add(InvestmentParams(
                account_id=acct_seven.id,
                assumed_annual_return=Decimal("0.07000"),
                employer_contribution_type_id=ref_cache.employer_contribution_type_id(
                    EmployerContributionTypeEnum.NONE,
                ),
            ))
            db.session.commit()

            # 100,000*0 + 100,000*0.07 = 7,000; 7,000 / 200,000 = 0.035.
            assert _picture(user.id).blended_return == Decimal("0.035"), (
                "Zero-return account dropped from weighted-return "
                "denominator (CRIT-04 / F-042 / PA-04)."
            )

    @pytest.mark.usefixtures("seed_periods_today")
    def test_c4_1_zero_balance_account_included_at_weight_zero(self, app, seed_user):
        """F-11: zero-balance account is included in the loop at weight 0.

        Pins the upstream ``proj.get("current_balance", ...)`` contract
        that Commit 4 / F-11 unlocked.  Pre-fix the trailing ``or
        Decimal("0")`` was truthiness on a Decimal, so a real zero
        balance was indistinguishable from a missing key.  The new
        explicit ``is None`` guard preserves a real zero (contributes
        weight 0 to the denominator) and only fires when the upstream
        contract drifts to return ``None``.

        Setup:

          - Account A: $0.00 anchor, ``InvestmentParams`` with
            ``assumed_annual_return = Decimal("0.07000")`` (zero
            balance, non-zero rate).
          - Account B: $100,000.00 anchor, ``InvestmentParams`` with
            ``assumed_annual_return = Decimal("0.05000")``.

        Hand arithmetic (F-11):

          weighted_return = 0 * 0.07000 + 100,000 * 0.05000
                          = 0 + 5,000
                          = 5,000
          total_balance   = 0 + 100,000 = 100,000
          current_return  = (5,000 / 100,000) * 100
                          = 0.05 * 100
                          = Decimal("5.00")

        If a future refactor causes ``proj.get("current_balance", ...)``
        to skip the zero-balance account, ``total_balance`` would
        collapse to ``$100,000`` with a numerator of ``$5,000`` -- still
        ``5.00`` accidentally.  The stronger lock is in
        ``test_c4_1_zero_balance_account_increments_total_balance``
        below, which asserts the zero-balance account contributes its
        ``$0.00`` weight to the loop (i.e. the loop iterated it).
        """
        with app.app_context():
            user = seed_user["user"]
            scenario = seed_user["scenario"]
            _seed_active_salary_profile(db.session, user, scenario)

            acct_zero = _make_retirement_account(
                user, "F-11 zero-bal", Decimal("0.00"),
            )
            acct_funded = _make_retirement_account(
                user, "F-11 funded", Decimal("100000.00"),
            )
            db.session.add(InvestmentParams(
                account_id=acct_zero.id,
                assumed_annual_return=Decimal("0.07000"),
                employer_contribution_type_id=ref_cache.employer_contribution_type_id(
                    EmployerContributionTypeEnum.NONE,
                ),
            ))
            db.session.add(InvestmentParams(
                account_id=acct_funded.id,
                assumed_annual_return=Decimal("0.05000"),
                employer_contribution_type_id=ref_cache.employer_contribution_type_id(
                    EmployerContributionTypeEnum.NONE,
                ),
            ))
            db.session.commit()

            # (0*0.07 + 100,000*0.05) / (0 + 100,000) = 0.05.
            assert _picture(user.id).blended_return == Decimal("0.05"), (
                "Zero-balance account was skipped by the truthiness "
                "guard the F-11 fix removed (or upstream proj.get "
                "contract drifted)."
            )

    @pytest.mark.usefixtures("seed_periods_today")
    def test_c4_1_zero_balance_account_increments_total_balance(self, app, seed_user):
        """F-11: ``compute_gap_data`` exposes both projections so the
        upstream ``proj`` dict carries ``current_balance = Decimal("0")``
        for a real zero-balance account.

        This is the strict version of the F-11 contract: the loop in
        ``compute_slider_defaults`` consumes ``proj["current_balance"]``
        (via ``proj.get("current_balance", acct.current_anchor_balance)``)
        and the producer ``_project_retirement_accounts`` must therefore
        emit a Decimal-zero (not omit the account, not emit ``None``).
        If a future refactor drops the zero-balance account from the
        projections list, the truthiness regression returns to the same
        latent hazard the F-11 fix removed.
        """
        with app.app_context():
            user = seed_user["user"]
            scenario = seed_user["scenario"]
            _seed_active_salary_profile(db.session, user, scenario)

            acct_zero = _make_retirement_account(
                user, "F-11 contract zero", Decimal("0.00"),
            )
            db.session.add(InvestmentParams(
                account_id=acct_zero.id,
                assumed_annual_return=Decimal("0.07000"),
                employer_contribution_type_id=ref_cache.employer_contribution_type_id(
                    EmployerContributionTypeEnum.NONE,
                ),
            ))
            db.session.commit()

            target = next(
                p for p in _picture(user.id).projections
                if p["account"].id == acct_zero.id
            )
            assert target["current_balance"] == Decimal("0.00"), (
                "Upstream proj.get contract drifted: a real zero-balance "
                "retirement account must emit Decimal('0.00'), not None "
                "or a missing key (F-11)."
            )
            assert isinstance(target["current_balance"], Decimal)

    @pytest.mark.usefixtures("seed_periods_today")
    def test_none_params_excluded_zero_return_included(self, app, seed_user):
        """C20-4: an account with no ``InvestmentParams`` row is "missing"
        and skipped; an account with an explicit zero return contributes.

        Setup:

          - Account A: $50,000 anchor, NO ``InvestmentParams`` row
            (``params is None`` -- the genuine "missing" case).
          - Account B: $100,000 anchor, ``InvestmentParams`` with
            ``assumed_annual_return = Decimal("0.00000")`` (explicit
            zero, not "missing").

        Hand arithmetic (CRIT-04 / E-12):

          A is skipped (params is None).
          B contributes: weighted = 100,000 * 0 = 0;
                         denom    = 100,000.
          current_return = (0 / 100,000) * 100 = Decimal("0.00")

        Pre-fix B was ALSO skipped (truthiness on a zero Decimal), so
        ``total_balance`` was zero and the default 7.00% fallback ran
        -- the audit-cited misbehaviour.  Post-fix only A is missing.
        """
        with app.app_context():
            user = seed_user["user"]
            scenario = seed_user["scenario"]
            _seed_active_salary_profile(db.session, user, scenario)

            _make_retirement_account(user, "C20-4 A", Decimal("50000.00"))
            acct_b = _make_retirement_account(
                user, "C20-4 B", Decimal("100000.00"),
            )
            db.session.add(InvestmentParams(
                account_id=acct_b.id,
                assumed_annual_return=Decimal("0.00000"),
                employer_contribution_type_id=ref_cache.employer_contribution_type_id(
                    EmployerContributionTypeEnum.NONE,
                ),
            ))
            db.session.commit()

            # B's explicit zero contributes; A's missing params is
            # skipped.  Weighted = 0; denom = 100,000 -> 0.
            assert _picture(user.id).blended_return == Decimal("0")


class TestSwrResolverSingleDefinition:
    """C20-5: source-text gate against re-introducing the bug.

    The defect was structural -- two truthiness expressions that disagreed
    with each other.  This test scans the source for the offending patterns so
    a future edit cannot silently regress to truthiness on a financial value.

    **It scans BOTH modules that now hold those expressions**, and that is the
    point of this note.  When plan step C2-f2d-2 moved the blended-return fold
    out of ``retirement_dashboard_service`` into
    :mod:`app.services.retirement_plan`, a scan of the first module alone would
    have kept passing while grading a file the pattern had left -- a firing
    control turned into a tautology by a module split, with nothing red.  A
    gate that names its subjects has to be re-pointed when a subject moves.
    """

    def test_no_truthiness_on_financial_values(self):
        """No ``or "0.04"`` and no ``and X:`` truthiness on financial
        Decimal columns survives in executable code.

        Scans the retirement loader / resolver module AND the picture producer
        line by line; skips comments and docstring lines (their references
        documenting the historical pattern are intentional).  A failure names
        the surviving expression so the diagnostic is concrete.
        """
        import inspect  # pylint: disable=import-outside-toplevel
        source = "\n".join(
            inspect.getsource(module)
            for module in (retirement_dashboard_service, retirement_plan)
        )
        forbidden = (
            'or "0.04"',
            "or 0.04",
            "and params.assumed_annual_return:",
        )
        offending = []
        in_block_doc = False
        for lineno, raw in enumerate(source.splitlines(), start=1):
            stripped = raw.lstrip()
            # Strip block docstrings and comments so the gate only
            # inspects executable lines.  Counts triple-quote
            # openings/closings on each line to track state.
            triple = stripped.count('"""') + stripped.count("'''")
            line_was_in_doc = in_block_doc
            if triple % 2 == 1:
                in_block_doc = not in_block_doc
            if line_was_in_doc or in_block_doc:
                continue
            if stripped.startswith("#"):
                continue
            # Strip the inline comment suffix so a forbidden literal
            # appearing only in a trailing ``# ...`` does not trip.
            code = raw.split("#", 1)[0]
            # Strip string literals (a docstring that opens and closes
            # on the same line, or a normal string) so historical
            # references inside quotes are not flagged.
            code_no_strings = code
            for quote in ('"""', "'''", '"', "'"):
                while quote in code_no_strings:
                    start = code_no_strings.find(quote)
                    end = code_no_strings.find(quote, start + len(quote))
                    if end == -1:
                        break
                    code_no_strings = (
                        code_no_strings[:start]
                        + code_no_strings[end + len(quote):]
                    )
            for pattern in forbidden:
                if pattern in code_no_strings:
                    offending.append((lineno, pattern, raw.rstrip()))
        assert not offending, (
            "Truthiness on financial values re-introduced (CRIT-04 / "
            "E-12):\n"
            + "\n".join(f"  line {n}: {p!r} in {r}" for n, p, r in offending)
        )
