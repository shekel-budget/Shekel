"""The paycheck the income target compares against: the final year's gross at today's take-home
rate, the day the salary path opens on, and the pass's own pricer behind the current paycheck.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import WithholdingKindEnum
from app.models.pension_profile import PensionProfile
from app.models.ref import FilingStatus
from app.models.salary_profile import SalaryProfile
from app.models.user import UserSettings
from app.services import retirement_dashboard_service
from tests._test_helpers import (
    add_test_pay_stub,
    make_salary_profile,
    fica_only_law,
    start_test_pay_list,
)

from ._helpers import (
    _picture,
    _AS_OF,
    _pay_calendar,
    _paid,
    _gap_inputs,
    _stored_terms,
    _believed,
    _current_paycheck,
)


class TestComputeGapNetBiweekly:
    """Pin the gap-comparison net-biweekly scaling (quality-pass B7).

    ``compute_gap_net_biweekly`` scales the projected final-year gross
    biweekly by the current effective take-home rate (net / gross) so the
    gap calculator compares retirement income against a raise-adjusted
    pre-retirement take-home figure rather than today's pay.  The cleanup
    (ce65229) reshaped the inputs into a ``_CurrentPay`` snapshot but
    left the scaling arithmetic itself unpinned; these tests assert the
    formula and its early-return guards on hand-computed values,
    independent of the tax engine that produces the real net / gross.
    *The snapshot went at plan step salary:S3-f-2a and the paycheck arrives
    as the engine's own breakdown; the figures these cases pin did not move,
    which is what the scaling's exactness claim rests on.*

    *They supplied the salary series directly until plan step
    salary:X-av-3a*, which deleted that argument: the producer walks the
    profile's pay list to the retirement year's December 1 itself.  The
    cases hand it a transient profile with ONE raise-free pay entry
    (:func:`_paid`) and a derived calendar (:func:`_pay_calendar`), so the
    final year's pay is the entry's and the case stays pure (no DB) -- the
    asserted numbers still depend only on the scaling math under test.
    """


    def test_scales_final_gross_by_current_take_home_rate(self):
        """Final-year gross is scaled by today's net/gross take-home rate.

        Inputs chosen so every step is exact and hand-checkable:

          effective take-home rate = 2000.00 / 2500.00 = 0.80
          final-year gross biweekly = the pay entry, raise-free = 5038.46
                                      ($131,000.00 / 26 = 5038.4615...,
                                      the paycheck the migration records)
          gap net biweekly = 5038.46 * 0.80
                           = 4030.768  -> 4030.77 (quantize .01)

        Exact equality catches a regression in either quantize step or in
        the rate denominator -- the engine ``gross_biweekly`` is reused so
        the rate stays raise-aware (the pre-Commit-17 ``annual / periods``
        recompute silently dropped any applicable raise).
        """
        profile = _paid("5038.46")
        pay = _current_paycheck(
            Decimal("2000.00"), Decimal("2500.00"), Decimal("65000.00"),
        )
        result = retirement_dashboard_service.compute_gap_net_biweekly(
            _gap_inputs(profile), _believed(pay), date(2055, 1, 1),
            _AS_OF, _pay_calendar(),
        )
        assert result.net == Decimal("4030.77")

    def test_a_non_terminating_rate_is_carried_at_full_precision(self):
        """The take-home rate reaches the scaling UNROUNDED.

        Every other ratio in this class is exact at two decimals of percent
        (0.80, 0.7735), so none of them can see a rounding added to
        ``Earnings.take_home_rate_pct`` -- the engine property this scales by
        since plan step salary:S3-f-2a, whose docstring still calls it a
        DISPLAY pre-computation (an adversarial review of that step).  Here
        the rate is ``2000 / 3000 = 0.666...``:

          final-year gross = the pay entry, raise-free = 2,500.00
                             ($65,000.00 / 26)
          x 0.666...       = 1,666.666...  -> 1,666.67 (quantize .01)

        A rate quantized to two decimals of percent (66.67%) answers
        ``1,666.75``; to one decimal (66.7%) ``1,667.50``.  Only the
        unrounded ratio answers the line asserted.
        """
        profile = _paid("2500.00")
        pay = _current_paycheck(
            Decimal("2000.00"), Decimal("3000.00"), Decimal("65000.00"),
        )
        result = retirement_dashboard_service.compute_gap_net_biweekly(
            _gap_inputs(profile), _believed(pay), date(2055, 1, 1),
            _AS_OF, _pay_calendar(),
        )
        assert result.net == Decimal("1666.67")

    def test_returns_current_net_when_no_retirement_horizon(self):
        """No planned retirement date -> current net biweekly, unscaled.

        The first guard returns the paycheck's net verbatim when any of
        salary profile / horizon / positive current pay is missing.  A
        ``None`` horizon must not scale (and must not raise), so the gap
        calculator falls back to comparing against today's take-home.
        """
        profile = SalaryProfile()
        pay = _current_paycheck(
            Decimal("1800.00"), Decimal("2250.00"), Decimal("58500.00"),
        )
        result = retirement_dashboard_service.compute_gap_net_biweekly(
            _gap_inputs(profile), _believed(pay), None,
            _AS_OF, _pay_calendar(),
        )
        assert result.net == Decimal("1800.00")

    def test_returns_zero_when_there_is_no_current_paycheck(self):
        """No current paycheck -> ``Decimal("0")``, whatever else is set.

        The owner has no active profile or no saved period covers the pass's
        day, so :func:`compute_current_paycheck` answered ``None``.  There is
        no net to fall back on and nothing to scale; the producer answers zero
        pre-retirement pay rather than raising on the missing record, which is
        what the ``_CurrentPay(Decimal("0"), None)`` snapshot answered before
        plan step salary:S3-f-2a made the breakdown the argument.
        """
        result = retirement_dashboard_service.compute_gap_net_biweekly(
            _gap_inputs(SalaryProfile()), _believed(None), date(2055, 1, 1),
            _AS_OF, _pay_calendar(),
        )
        assert result.net == Decimal("0")

    def test_returns_current_net_when_current_gross_is_zero(self):
        """A non-positive gross -> unscaled net, no divide-by-zero.

        With profile, horizon and a positive net all present, the rate is the
        engine's ``take_home_rate_pct``, which is ``None`` when the gross is
        not positive.  The helper must return the current net rather than
        divide by zero.  The state is built by hand -- the engine prices no
        paycheck with a positive net over a zero gross -- so this pins the
        guard's arm, not a reachable render.
        """
        profile = SalaryProfile()
        pay = _current_paycheck(Decimal("1500.00"), Decimal("0"), Decimal("0"))
        result = retirement_dashboard_service.compute_gap_net_biweekly(
            _gap_inputs(profile), _believed(pay), date(2055, 1, 1),
            _AS_OF, _pay_calendar(),
        )
        assert result.net == Decimal("1500.00")


class TestTheRenderDayOpensTheSalaryPath:
    """Every salary path on ``/retirement`` starts at the READ PASS's year.

    The producers that open one -- :func:`compute_pension_summary`,
    :func:`compute_gap_net_biweekly`, and ``build_employer_salary_basis``
    until plan step salary:S3-e-2 deleted it (the payroll feed prices every
    period's gross through the paycheck engine now, so that page has no
    salary path of its own for the employer base) -- each called
    ``date.today().year`` for themselves until pay-calendar plan step
    **C2-f2e**, which is ledger row **P55**.  They run once per PLAN POINT
    and the retire-later lever probes about ten, so one render read the clock
    about thirteen times; because the reads are ``.year`` they diverge only
    across a NEW YEAR, and then the verdict card projects its path from year N
    while the lever card beside it projects from N+1.  The two cases that
    graded the deleted producer went with it.

    Each case asserts the path MOVES with the supplied day rather than sitting
    where the frozen fixture clock is.  Asserting "it starts this year" would
    pass on both trees, every day but one.

    **Measured on the merge base ``5ab457b7``**: the same pension, projected
    through ``compute_pension_summary`` with the suite's own ``freeze_today``
    set to 2026-12-31 and then to 2027-01-01, gave
    ``[2026, 2027, 2028, 2029, 2030]`` and ``[2027, 2028, 2029, 2030]`` -- a
    salary path one year shorter for no reason but the moment the process ran.
    (The first attempt at that probe used ``time_machine.travel`` and PASSED:
    these modules bind ``date`` at import, which is what
    ``tests._test_helpers.freeze_today`` exists to reach and what a bare
    traveller does not.)
    """

    def _profile(self):
        """A raise-free profile paying $3,846.15 a paycheck ($100,000.00 / 26).

        Raise-free, so the walk answers the same pay every year and the
        projected series is flat and exact.
        """
        return _paid("3846.15")

    def test_the_pension_path_opens_at_the_pass_year(self):
        """``compute_pension_summary`` projects from the pass's year.

        A pension retiring 2030-06-30, projected from a pass pinned to 2027
        and again from one pinned to 2028: the series opens on the pass's year
        both times and is one year shorter the second time.

        **Read off the benefit's high-salary window** since plan step
        salary:X-av-3a deleted the summary's copy of the series.  The series
        is flat (3,846.15 x 26 = 99,999.90 every year), and the window is the
        FIRST best run of ``consecutive_high_years`` = 3 years -- a later run
        replaces it only on a strictly higher average -- so the window opens
        on the series' first year: 2027-2029 from the 2027 pass (four years,
        2027-2030) and 2028-2030 from the 2028 pass (three).  A series opened
        at the wrong year shifts the window with it.
        """
        pension = PensionProfile(
            planned_retirement_date=date(2030, 6, 30),
            salary_profile=self._profile(),
            benefit_multiplier=Decimal("0.02"),
            consecutive_high_years=3,
            hire_date=date(2010, 1, 1),
        )

        early = retirement_dashboard_service.compute_pension_summary(
            [pension], date(2027, 3, 20), _stored_terms, _pay_calendar(),
        )
        late = retirement_dashboard_service.compute_pension_summary(
            [pension], date(2028, 3, 20), _stored_terms, _pay_calendar(),
        )

        early_window = early.per_pension[0]["benefit"].high_salary_years
        late_window = late.per_pension[0]["benefit"].high_salary_years
        assert [year for year, _ in early_window] == [2027, 2028, 2029]
        assert [year for year, _ in late_window] == [2028, 2029, 2030]

    def test_the_gap_path_opens_at_the_pass_year(self):
        """``compute_gap_net_biweekly``'s walk uses the pass's year.

        An owner with a retirement date in SETTINGS and no pension profile is
        reachable, and the producer walks the first profile's pay list to the
        retirement year itself.  A raise-free $3,846.15-a-paycheck profile
        walks flat, so the FIGURE is the same from any pass before the
        horizon; the observable difference is the horizon guard: a pass
        pinned PAST the retirement year has no final year to walk and the
        producer returns the current net unchanged.
        """
        pay = _current_paycheck(
            Decimal("2000.00"), Decimal("2500.00"), Decimal("100000.00"),
        )
        gap = _gap_inputs(self._profile())

        # Pass pinned BEFORE the horizon: the final year's gross (the entry,
        # $3,846.15) is scaled by the take-home rate (2000 / 2500 = 0.80) ->
        # $3,076.92.
        before = retirement_dashboard_service.compute_gap_net_biweekly(
            gap, _believed(pay), date(2030, 6, 30), date(2027, 3, 20),
            _pay_calendar(),
        )
        assert before.net == Decimal("3076.92")

        # Pass pinned AFTER it: no year to project, so the producer falls back
        # to the current net.  A producer reading its own clock would answer
        # the line above for both.
        after = retirement_dashboard_service.compute_gap_net_biweekly(
            gap, _believed(pay), date(2030, 6, 30), date(2032, 3, 20),
            _pay_calendar(),
        )
        assert after.net == Decimal("2000.00")

    def test_the_RENDER_threads_its_own_day_into_the_salary_path(
        self, app, db, seed_user, seed_periods,
    ):
        """A /retirement RENDER opens its salary path at the pass's year.

        **The three cases above cannot see the line this step actually
        changed** (found by C2-f2e's adversarial design review, 2026-08-18).
        They call each producer directly with a literal day, so they grade what
        a producer DOES with a day it is handed -- while the fix is one
        assignment, ``as_of = inputs.balance_ctx.as_of`` in
        ``retirement_plan._derive_picture``, which is the only place any of the
        three is called from in ``app/``. A regression writing ``date.today()``
        there would leave all three green, and
        ``TestOneReadPassPerRender`` counts passes rather than clocks.

        This case goes through the route's own two steps
        (:func:`_picture`) at two pinned days in DIFFERENT years and requires
        the pension's projected salary path to open on each. It is what makes
        the "this render is single-clock" claim in ``app/routes/retirement.py``
        and ``retirement_readiness`` a graded one.
        """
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
            db.session.add(PensionProfile(
                user_id=seed_user["user"].id,
                salary_profile_id=profile.id,
                name="State Pension",
                benefit_multiplier=Decimal("0.01750"),
                consecutive_high_years=4,
                hire_date=date(2010, 1, 1),
                planned_retirement_date=date(2030, 6, 30),
                is_active=True,
            ))
            db.session.commit()

            early = _picture(seed_user["user"].id, as_of=date(2027, 3, 20))
            late = _picture(seed_user["user"].id, as_of=date(2028, 3, 20))

            # Read off the benefit's high-salary window since plan step
            # salary:X-av-3a deleted the summary's copy of the series: with
            # ``consecutive_high_years`` = 4 the window is the whole series
            # whenever the series is four years or fewer, which both are.
            early_window = early.pension.per_pension[0]["benefit"].high_salary_years
            late_window = late.pension.per_pension[0]["benefit"].high_salary_years
            # The premise, asserted rather than assumed: a path was projected
            # at all, so the years below are the projection's and not an empty
            # list's.
            assert early_window
            assert [year for year, _ in early_window] == [
                2027, 2028, 2029, 2030,
            ]
            assert [year for year, _ in late_window] == [
                2028, 2029, 2030,
            ]


class TestTheCurrentPaycheckIsThePassPricers:
    """``/retirement``'s current paycheck is the pass's pricer's, STUB-PRICED.

    Plan step **salary:S3-f-2a**, ruling **R-SAL21** as amended.  The verdict's
    income target scaled by a paycheck ``_compute_current_pay`` priced with a
    direct engine call and NO calibration, while the payroll feed on the same
    page priced the same payday through
    :meth:`~app.services.balance_at.BalanceContext.paychecks` with the
    profile's calibration -- measured ``$31.29`` apart on the developer's
    2026-09-10 paycheck, ``+$41,562.00`` on the required savings.  Both cases
    here go through the route's own two steps (:func:`_picture`) and assert a
    HAND-COMPUTED figure at the surface the page publishes, so neither side of
    the equality is the producer under test.

    The owner: a raise-free ``$52,000.00`` profile on a 14-day cadence, no
    deductions, and a made-up law with FICA for 2026 and no federal or state
    rules (``fica_only_law``), so every line is arithmetic::

        gross per paycheck   52,000.00 / 26            = 2,000.00
        Social Security      2,000.00 x 6.20%          =   124.00
        Medicare             2,000.00 x 1.45%          =    29.00

    With no pay stub the formulas withhold no federal or state (no rules for
    either), so net is ``2,000.00 - 153.00 = 1,847.00``.  With a switched-on
    STUB of the paycheck's pay and (no) lines printing federal ``200.00``,
    state ``100.00``, SS ``124.00`` and Medicare ``29.00``, each tax is the
    stub's: the formulas price the stub's paycheck and the current one alike
    (same gross, the SS cap far away), so their difference is ``$0.00``, and
    net is ``2,000.00 - 453.00 = 1,547.00``.

    A retirement date is set so the SCALING arm runs -- the final-year gross
    of a raise-free profile is the same ``$2,000.00``, scaled by the engine's
    take-home rate back to the same net -- and the picture states it per
    MONTH: ``net x 26 / 12``, rounded once.  Both cases are the same seed with
    one stub present or not, which is what shows the stub is the whole
    difference; the priced case failed on the tree before plan step S3-f-2a
    (``4001.83`` where ``3351.83`` is asserted).

    **RE-BASED by rulings R-SAL42 and R-SAL100** (plan step salary:S11-c-2c):
    until that step the priced side was an ACTIVE calibration at the same
    four dollars as effective rates (10% / 5% / 6.2% / 1.45%), which the step
    deleted with the rates path; the subject -- the verdict scales the
    pricer's priced net -- and every figure are unchanged.
    """

    @pytest.fixture(autouse=True)
    def _fica_and_nothing_else(self, tax_law):
        """Install the law the owner above is priced on: 2026 FICA, nothing else."""
        tax_law(fica_only_law())

    @staticmethod
    def _seed_owner(db, seed_user, *, stubbed):
        """The owner above, with the pay stub present or not.

        The stub is dated on the pay list's first payday, the calendar's first
        saved one, so it is on or before the current paycheck whatever day
        the suite runs.
        """
        profile = make_salary_profile(
            seed_user, db.session, pay=Decimal("2000.00"),  # $52,000.00 / 26
        )
        db.session.flush()
        settings = (
            db.session.query(UserSettings)
            .filter_by(user_id=seed_user["user"].id)
            .one()
        )
        settings.planned_retirement_date = date(2050, 1, 1)
        if stubbed:
            add_test_pay_stub(
                profile, profile.pay_entries[0].payday, "2000.00",
                taxes={
                    WithholdingKindEnum.FEDERAL_INCOME: "200.00",
                    WithholdingKindEnum.STATE_INCOME: "100.00",
                    WithholdingKindEnum.SOCIAL_SECURITY: "124.00",
                    WithholdingKindEnum.MEDICARE: "29.00",
                },
            )
        db.session.commit()

    def test_the_stub_priced_net_is_what_the_verdict_scales_by(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A pay stub reaches the income target: $1,547.00 a paycheck.

        ``1,547.00 x 26 / 12 = 3,351.8333...`` -> ``3,351.83``.  The door
        that dropped the pricer answered ``1,847.00`` here, which is
        ``4,001.83``.
        """
        with app.app_context():
            self._seed_owner(db, seed_user, stubbed=True)
            picture = _picture(seed_user["user"].id)
            assert picture.net.pre_retirement_net_monthly == Decimal("3351.83")

    def test_without_a_stub_the_formulas_net_is_what_it_scales_by(
        self, app, db, seed_user, seed_periods_today,
    ):
        """The same owner with no pay stub: $1,847.00 a paycheck.

        ``1,847.00 x 26 / 12 = 4,001.8333...`` -> ``4,001.83``.  The pair is
        the control: one stub toggled, one figure moved, by the stub's
        ``$300.00`` of federal and state and nothing else.
        """
        with app.app_context():
            self._seed_owner(db, seed_user, stubbed=False)
            picture = _picture(seed_user["user"].id)
            assert picture.net.pre_retirement_net_monthly == Decimal("4001.83")
