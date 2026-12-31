"""
Shekel Budget App -- YTD Tax Withholding Service Tests (T-P2)

Hand-confirmed assertions for ``tax_withholding_service``'s
withholding-to-date producer (``compute_withholding_to_date``).

The producer's rule is "measured year to date + modeled remainder" (the
audit's words): the MEASURED side is the year-to-date column of the latest
switched-on pay stub of the year that records one (step#2637, ruling#5247,
which deleted the YTD tax checkpoint the five figures were typed into on the
Taxes tab), and the paydays after that stub are priced by the read pass's
pricer.  It re-implements no tax math, so the arithmetic these tests pin is:

* WHICH stub is measured from: the latest of the year, switched on, that
  records its year to date -- a later stub saved before the column, a
  switched-off one or one of another year is passed over;
* the period PARTITION (which periods are measured vs modeled), verified by
  comparing the producer's projected side against a ``project_salary`` call
  over the hand-determined remainder subset.  What that oracle checks
  independently is the SUBSET: it is HANDED the periods to sum, where the
  producer derives its own from the stub;
* the SPLIT IDENTITY ``total == measured + projected`` (component-wise);
* the measured side taken VERBATIM from the stub's year-to-date column;
* the four withholding lines priced from a PAY STUB of the paycheck's own
  lines and pay (``TestStubPricedWithholding``); and
* that the modeled remainder is counted from the SAME stub the measured side
  is read from (``TestTheCountStartsFromTheMeasuredStub``): a stub whose year
  to date holds wages the app never saw ends the year exactly at the Social
  Security limit and at the statutory Medicare, where a count of the app's own
  paychecks overshoots the limit.

Pay periods come from ``seed_periods`` (10 biweekly periods, all in 2026,
starting 2026-01-02 with a 14-day cadence), and a tax year holds the paychecks
still to come too (step#7663), so 2026 is 26 of them: the ten saved, and P10
05-22 to P25 12-18 projected every 14 days after them.

    P0 01-02  P1 01-16  P2 01-30  P3 02-13  P4 02-27
    P5 03-13  P6 03-27  P7 04-10  P8 04-24  P9 05-08

**The made-up stub figures.**  Every stub prints taxes that are no rate of
its base pay (strict ruling balance:R-BAL132), and its year-to-date column
covers its own paycheck (the column's CHECKs: never below the row's own
figure).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.enums import WithholdingKindEnum
from app.extensions import db
from app.services import paycheck_calculator
from app.services.income_service import derived_paycheck_pricing
from app.services.pay_calendar import calendar_for
from app.services.pay_history_write import set_history_opening
from app.services.payroll_basis import PayrollBasis
from app.services.tax_withholding_service import (
    WithholdingToDate,
    compute_withholding_to_date,
    year_paydays,
)
from tests._tax_configs import payroll_on, tax_configs_for
from tests._test_helpers import (
    add_test_pay_stub,
    make_full_year_periods,
    make_tax_profile,
    paychecks_of,
    record_test_pay_stub_year_to_date,
)

ZERO = Decimal("0")

#: The made-up taxes a ``$4,812.34`` stub prints: none is a rate of the base.
_PRINTED = {
    WithholdingKindEnum.FEDERAL_INCOME: "503.17",
    WithholdingKindEnum.STATE_INCOME: "186.42",
    WithholdingKindEnum.SOCIAL_SECURITY: "301.66",
    WithholdingKindEnum.MEDICARE: "71.03",
}


def _oracle_basis(seed_user, profile):
    """The oracle's :class:`PayrollBasis` -- the owner's REAL calendar.

    The producer counts paydays off ``basis.calendar`` for the FICA wage-base
    cumulative and the deduction cadence since plan step **balance:X-bh-1**, so
    an oracle built on a narrower schedule would differ from it for a reason
    that has nothing to do with the partition these cases grade.  What stays
    independent is the SUBSET each side is asked to price: the oracle is handed
    an explicit period list and sums all of it, where the producer derives its
    own from the stub it measures from.
    """
    return PayrollBasis(profile, calendar_for(seed_user["user"].id))


def _add_measured_stub(profile, payday, ytd, base_pay="4812.34", taxes=None):
    """Seed a switched-on stub of *profile* that records its year-to-date column.

    Args:
        profile: The owning salary profile.
        payday: The stub's payday.
        ytd: ``(gross, federal, state, social security, medicare)``
            year-to-date strings, in that order.
        base_pay: Its base pay, as a string.
        taxes: Its printed taxes by kind; :data:`_PRINTED` when omitted.

    Returns:
        The flushed :class:`~app.models.pay_stub.PayStub`.
    """
    ytd_gross, *tax_ytds = ytd
    stub = add_test_pay_stub(profile, payday, base_pay, taxes=taxes or _PRINTED)
    record_test_pay_stub_year_to_date(stub, ytd_gross, dict(zip(
        (
            WithholdingKindEnum.FEDERAL_INCOME, WithholdingKindEnum.STATE_INCOME,
            WithholdingKindEnum.SOCIAL_SECURITY, WithholdingKindEnum.MEDICARE,
        ),
        tax_ytds,
    )))
    return stub


def _report(seed_user, profile, year=2026):
    """The producer's answer for *profile* and *year*, on a fresh paycheck pricer."""
    return compute_withholding_to_date(
        profile, year, derived_paycheck_pricing(seed_user["user"].id),
    )


def _expected_projected(basis, year, periods):
    """Sum ``project_salary`` over *periods* -- the independent oracle.

    Same configs SSOT and engine as the producer, over the subset it is
    HANDED -- which is the whole of what it checks independently, and is
    what the producer derives for itself from the stub it measures from.  One year's
    law, where the producer resolves it per year (ruling **R-SAL77**, plan
    step salary:S11-c-2c): the two agree on a year's own periods, and only a
    pay stub of another year could part them, which no case using this
    oracle seeds.

    **Its cumulative context no longer restarts at zero**, and this docstring
    claimed it did until an adversarial review of plan step
    **balance:X-bh-1**: the engine reads the year's paydays off
    ``basis.calendar`` rather than off the list it is passed, so a subset
    projection carries the same year-to-date state a full-year one does.
    That removes a divergence rather than hiding one -- the case where the
    two USED to differ (a high earner crossing the SS cap mid-year) is
    pinned with absolute hand-computed dollars in ``TestFullYearCapContext``,
    which is where the context is graded.
    """
    configs = tax_configs_for(basis.profile, year)
    breakdowns = paycheck_calculator.project_salary(payroll_on(basis, {2026: configs}), periods)
    return {
        "wages": sum((b.earnings.taxed_gross for b in breakdowns), ZERO),
        "federal": sum((b.taxes.federal for b in breakdowns), ZERO),
        "state": sum((b.taxes.state for b in breakdowns), ZERO),
        "social_security": sum(
            (b.taxes.social_security for b in breakdowns), ZERO,
        ),
        "medicare": sum((b.taxes.medicare for b in breakdowns), ZERO),
    }


def _assert_projected_equals(projected, expected):
    """Assert a WithholdingComponents matches an oracle dict component-wise."""
    assert projected.wages == expected["wages"]
    assert projected.federal == expected["federal"]
    assert projected.state == expected["state"]
    assert projected.social_security == expected["social_security"]
    assert projected.medicare == expected["medicare"]


class TestComputeWithNoStub:
    """With no stub recording its year to date, the whole year is modeled."""

    @pytest.mark.usefixtures("seed_periods")
    def test_fully_modeled_sum(self, seed_user):
        """No stub -> measured zeros, remainder = all 26 paychecks of the year.

        Gross is exact: 130,000 / 26 = 5,000.00 per period, so
        projected.wages = 5,000.00 * 26 = 130,000.00.  The four withholding
        lines are delegated to project_salary and verified against the
        independent oracle over the same 26 periods.  total == projected
        (measured is zero).
        """
        profile = make_tax_profile(seed_user)
        db.session.commit()

        result = _report(seed_user, profile)
        expected = _expected_projected(
            _oracle_basis(seed_user, profile), 2026,
            paychecks_of(seed_user["user"].id),
        )

        assert isinstance(result, WithholdingToDate)
        assert result.measured_from is None
        assert result.measured_through is None
        # Measured side is all zeros.
        assert result.measured.wages == ZERO
        assert result.measured.federal == ZERO
        # Projected == oracle over all 26 periods.
        _assert_projected_equals(result.projected, expected)
        assert result.projected.wages == Decimal("130000.00")
        # total == measured + projected == projected (measured zero).
        assert result.total.wages == result.projected.wages
        assert result.total.federal == result.projected.federal
        assert result.total.state == result.projected.state
        assert result.total.social_security == result.projected.social_security
        assert result.total.medicare == result.projected.medicare

    @pytest.mark.usefixtures("seed_periods")
    def test_a_stub_saved_before_the_column_measures_nothing(self, seed_user):
        """A stub on P4 recording no year to date: fully modeled, though it prices.

        It is a stub saved before its year-to-date column existed, which the
        count passes over (``year_to_date_stubs``), so nothing is measured
        and all 26 paydays are modeled: gross 4,812.34 x 26 = 125,120.84.  It
        still prices the 22 paydays from its own (P4..P25) on; the formulas
        price P0..P3.
        """
        profile = make_tax_profile(seed_user, pay="4812.34")
        add_test_pay_stub(profile, date(2026, 2, 27), "4812.34", taxes=_PRINTED)
        db.session.commit()

        result = _report(seed_user, profile)

        assert result.measured_from is None
        assert result.measured.wages == ZERO
        assert result.measured.social_security == ZERO
        assert result.projected.wages == Decimal("125120.84")
        assert result.priced_from == (None,) * 4 + (date(2026, 2, 27),) * 22


class TestComputeFromTheLatestStub:
    """The latest stub of the year recording its year to date splits measured from modeled."""

    @pytest.mark.usefixtures("seed_periods")
    def test_a_stub_on_the_first_payday(self, seed_user):
        """A stub on P0 (01-02): measured is its column verbatim, P1..P25 are modeled.

        The year's first paycheck, so its year to date is its own figures:
        gross 4,812.34, federal 503.17, state 186.42, Social Security 301.66
        and Medicare 71.03 (made up; none is 10%, 4%, 6.2% or 1.45% of the
        base).  The remainder is P1..P25 (start_date > 2026-01-02), 25 periods:
        projected.wages = 4,812.34 x 25 = 120,308.50, the withholding == the
        oracle over P1..P25, and total.<line> = measured + projected.
        """
        profile = make_tax_profile(seed_user, pay="4812.34")
        stub = _add_measured_stub(
            profile, date(2026, 1, 2),
            ("4812.34", "503.17", "186.42", "301.66", "71.03"),
        )
        db.session.commit()

        remainder = paychecks_of(seed_user["user"].id)[1:]  # P1..P25
        result = _report(seed_user, profile)
        expected = _expected_projected(
            _oracle_basis(seed_user, profile), 2026, remainder,
        )

        assert result.measured_from is stub
        assert result.measured_through == date(2026, 1, 2)
        # Measured taken verbatim from the stub's year-to-date column.
        assert result.measured.wages == Decimal("4812.34")
        assert result.measured.federal == Decimal("503.17")
        assert result.measured.state == Decimal("186.42")
        assert result.measured.social_security == Decimal("301.66")
        assert result.measured.medicare == Decimal("71.03")
        # Projected == oracle over P1..P25 (P0 excluded).
        _assert_projected_equals(result.projected, expected)
        assert result.projected.wages == Decimal("120308.50")
        # Split identity, component-wise.
        assert result.total.wages == Decimal("4812.34") + expected["wages"]
        assert result.total.federal == Decimal("503.17") + expected["federal"]
        assert result.total.state == Decimal("186.42") + expected["state"]
        assert (
            result.total.social_security
            == Decimal("301.66") + expected["social_security"]
        )
        assert result.total.medicare == Decimal("71.03") + expected["medicare"]

    @pytest.mark.usefixtures("seed_periods")
    def test_the_stubs_own_paycheck_is_measured_not_modeled(self, seed_user):
        """A stub ON P1's payday (2026-01-16): P1 is in its column, so P2..P25 are modeled.

        ``start_date > stub.payday`` is STRICT, so P1 is not modeled a second
        time: the remainder is 24 periods, projected.wages = 4,812.34 x 24 =
        115,496.16, every one priced from the stub.
        """
        profile = make_tax_profile(seed_user, pay="4812.34")
        _add_measured_stub(
            profile, date(2026, 1, 16),
            ("9624.68", "1006.34", "372.84", "603.32", "142.06"),
        )
        db.session.commit()

        remainder = paychecks_of(seed_user["user"].id)[2:]  # P2..P25
        result = _report(seed_user, profile)
        expected = _expected_projected(
            _oracle_basis(seed_user, profile), 2026, remainder,
        )

        assert result.measured_through == date(2026, 1, 16)
        _assert_projected_equals(result.projected, expected)
        assert result.projected.wages == Decimal("115496.16")
        assert result.priced_from == (date(2026, 1, 16),) * 24

    @pytest.mark.usefixtures("seed_periods")
    def test_the_latest_stub_recording_it_is_measured_from(self, seed_user):
        """Stubs on P1 and P4 record their column and one on P6 does not: P4 is measured from.

        The P6 stub was saved before the column existed, so it is passed over
        for the latest stub that records one, P4 (02-27), whose column is
        five paychecks of the made-up figures: gross 4,812.34 x 5 =
        24,061.70, federal 503.17 x 5 = 2,515.85, state 186.42 x 5 = 932.10,
        Social Security 301.66 x 5 = 1,508.30, Medicare 71.03 x 5 = 355.15.
        P5..P25 are modeled (4,812.34 x 21 = 101,059.14 of gross); P5 is
        priced from the P4 stub and P6..P25 from the P6 stub, which prices
        though it measures nothing.
        """
        profile = make_tax_profile(seed_user, pay="4812.34")
        _add_measured_stub(
            profile, date(2026, 1, 16),
            ("9624.68", "1006.34", "372.84", "603.32", "142.06"),
        )
        latest = _add_measured_stub(
            profile, date(2026, 2, 27),
            ("24061.70", "2515.85", "932.10", "1508.30", "355.15"),
        )
        add_test_pay_stub(profile, date(2026, 3, 27), "4812.34", taxes=_PRINTED)
        db.session.commit()

        remainder = paychecks_of(seed_user["user"].id)[5:]  # P5..P25
        result = _report(seed_user, profile)
        expected = _expected_projected(
            _oracle_basis(seed_user, profile), 2026, remainder,
        )

        assert result.measured_from is latest
        assert result.measured_through == date(2026, 2, 27)
        assert result.measured.wages == Decimal("24061.70")
        assert result.measured.federal == Decimal("2515.85")
        assert result.measured.state == Decimal("932.10")
        assert result.measured.social_security == Decimal("1508.30")
        assert result.measured.medicare == Decimal("355.15")
        _assert_projected_equals(result.projected, expected)
        assert result.projected.wages == Decimal("101059.14")
        assert result.priced_from == (
            (date(2026, 2, 27),) + (date(2026, 3, 27),) * 20
        )

    @pytest.mark.usefixtures("seed_periods")
    def test_a_switched_off_stub_is_not_measured_from(self, seed_user):
        """A switched-off P4 stub recording its column: the P1 stub is measured from.

        Switched off, a stub prices as if it had never been entered (R-SAL42
        fork 8a), and the count does not start from it, so neither does the
        tab: measured through 01-16, P2..P25 modeled, every one priced from the
        P1 stub.
        """
        profile = make_tax_profile(seed_user, pay="4812.34")
        first = _add_measured_stub(
            profile, date(2026, 1, 16),
            ("9624.68", "1006.34", "372.84", "603.32", "142.06"),
        )
        off = _add_measured_stub(
            profile, date(2026, 2, 27),
            ("24061.70", "2515.85", "932.10", "1508.30", "355.15"),
        )
        off.use_for_pricing = False
        db.session.commit()

        result = _report(seed_user, profile)

        assert result.measured_from is first
        assert result.measured.wages == Decimal("9624.68")
        assert result.measured.social_security == Decimal("603.32")
        assert result.priced_from == (date(2026, 1, 16),) * 24

    @pytest.mark.usefixtures("seed_periods")
    def test_a_stub_of_another_year_is_not_measured_from(self, seed_user):
        """A 2027 stub recording its column is not a 2026 measure: 2026 is fully modeled.

        Its year to date is 2027's.  It prices no 2026 paycheck either (a stub
        prices only paychecks on or after it), so the formulas price all 26:
        gross 4,812.34 x 26 = 125,120.84.
        """
        profile = make_tax_profile(seed_user, pay="4812.34")
        _add_measured_stub(
            profile, date(2027, 1, 1),
            ("4812.34", "503.17", "186.42", "301.66", "71.03"),
        )
        db.session.commit()

        result = _report(seed_user, profile)

        assert result.measured_from is None
        assert result.measured.wages == ZERO
        assert result.projected.wages == Decimal("125120.84")
        assert result.priced_from == (None,) * 26


class TestComputeEmptyPeriods:
    """A year that ends before the owner's first payday is a stub's to answer, or nobody's.

    **The empty case is now a YEAR the calendar does not reach, not an empty
    list a caller passes.**  Plan step **balance:X-bh-1** dropped the
    ``periods`` argument -- it was ``year_paydays(calendar, year)`` at every
    call site, a third argument encoding what ``year`` and ``calendar``
    already said -- so these cases ask about 2023, which ends before the
    seeded owner's first payday, 2024-01-05.  They asked about 2099 until
    step#7663: a year past the saved schedule holds the paychecks still to
    come, and only the past before the record holds none.
    """

    def test_a_year_with_no_paydays_and_a_stub(self, seed_user):
        """A stub on the year's last payday: projected zeros; total == measured (its column).

        2023-12-22 is the payday before 2024-01-05, so the stub counts every
        paycheck of 2023 and leaves none to estimate.
        """
        profile = make_tax_profile(seed_user)
        _add_measured_stub(
            profile, date(2023, 12, 22),
            ("60000.00", "6000.00", "2400.00", "3720.00", "870.00"),
        )
        db.session.commit()

        result = _report(seed_user, profile, year=2023)

        assert not year_paydays(calendar_for(seed_user["user"].id), 2023)
        # Remainder is empty -> projected all zero.
        assert result.projected.wages == ZERO
        assert result.projected.federal == ZERO
        assert result.projected.state == ZERO
        assert result.projected.social_security == ZERO
        assert result.projected.medicare == ZERO
        # total == measured (the stub's year-to-date column verbatim).
        assert result.total.wages == Decimal("60000.00")
        assert result.total.federal == Decimal("6000.00")
        assert result.total.state == Decimal("2400.00")
        assert result.total.social_security == Decimal("3720.00")
        assert result.total.medicare == Decimal("870.00")

    def test_a_year_with_no_paydays_and_no_stub(self, seed_user):
        """No paydays AND no stub -> no answer: the app knows nothing of 2023's paychecks.

        It answered all zeros until step#7663 (ruling#7705), a year nobody
        was paid in as far as its reader could tell.
        """
        profile = make_tax_profile(seed_user)
        db.session.commit()
        assert not year_paydays(calendar_for(seed_user["user"].id), 2023)
        assert _report(seed_user, profile, year=2023) is None

    def test_a_year_with_no_paydays_and_a_stub_short_of_its_end(self, seed_user):
        """A stub of 2023-06-30 says nothing of the paychecks from July on -> no answer.

        Its year to date alone was the year's total until step#7663.
        """
        profile = make_tax_profile(seed_user)
        _add_measured_stub(
            profile, date(2023, 6, 30),
            ("60000.00", "6000.00", "2400.00", "3720.00", "870.00"),
        )
        db.session.commit()
        assert _report(seed_user, profile, year=2023) is None


class TestTheYearHoldsThePaychecksStillToCome:
    """Which paychecks a tax year is, by the decision on step#7663.

    The saved ones, then the ones the calendar projects at the owner's rhythm,
    and never one before the first it holds.  It was the saved ones alone, so
    a year the saved schedule stopped inside was short at its end.
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_a_year_the_saved_schedule_stops_inside_is_whole(self, seed_user):
        """Ten paydays saved, 01-02 to 05-08: 2026 is the 26 of them to 12-18."""
        db.session.commit()

        paydays = [p.start_date for p in year_paydays(
            calendar_for(seed_user["user"].id), 2026,
        )]

        assert len(paydays) == 26
        assert paydays[:2] == [date(2026, 1, 2), date(2026, 1, 16)]
        assert paydays[9:11] == [date(2026, 5, 8), date(2026, 5, 22)]
        assert paydays[-1] == date(2026, 12, 18)

    @pytest.mark.usefixtures("seed_periods")
    def test_a_year_past_the_saved_schedule_is_whole(self, seed_user):
        """2027, with nothing saved in it: 27 paydays, every 14 days from 01-01 to 12-31."""
        db.session.commit()

        paydays = [p.start_date for p in year_paydays(
            calendar_for(seed_user["user"].id), 2027,
        )]

        assert paydays == [date(2027, 1, 1) + timedelta(days=14 * step) for step in range(27)]
        assert paydays[-1] == date(2027, 12, 31)

    def test_no_payday_before_the_first_one_held_is_counted(self, seed_user):
        """The seeded owner's first payday is 2024-01-05, and a stated 2020 history adds none.

        What a year needs from before the record is its pay stub's to say, so
        2023 holds no paycheck and 2024 the 26 from 01-05.
        """
        user_id = seed_user["user"].id
        set_history_opening(user_id, date(2020, 1, 3))
        db.session.commit()

        assert not year_paydays(calendar_for(user_id), 2023)
        assert [p.start_date for p in year_paydays(calendar_for(user_id), 2024)] == [
            date(2024, 1, 5) + timedelta(days=14 * step) for step in range(26)
        ]


class TestStubPricedWithholding:
    """A pay stub gives hand-computable per-line withholding (plan step salary:S11-c-2c)."""

    @pytest.mark.usefixtures("seed_periods")
    def test_stub_priced_remainder_exact(self, seed_user):
        """A stub of the paycheck's lines and pay -> its own four taxes, exactly.

        RE-BASED by rulings **R-SAL42** and **R-SAL100** (plan step
        salary:S11-c-2c): this case seeded an ACTIVE calibration (effective
        rates 10% / 5% / 6.2% / 1.45%) until that path was deleted.  Its
        subject -- the remainder's per-line sums and the measured + projected
        identity -- is unchanged; the same dollars now come off a pay stub.

        The profile pays ``$4,812.34`` a paycheck and the stub, dated on the
        2026-04-10 payday, prints base pay 4,812.34 and no paycheck line --
        the profile holds none -- with federal 487.31, state 233.17, Social
        Security 298.43 and Medicare 69.79: made-up figures, no rate of the
        base (a stub's figures are its own), swapped at plan step
        salary:S11-c-2c, with the base, to equal no production salary amount
        (strict ruling balance:R-BAL132; this case paid the module's
        $5,000.00 and printed 6.2% of it, which equals one).
        All 18 modeled paychecks (04-24 to 12-18) pay the same 4,812.34 with
        the same lines, so it prices them all, and the formulas' difference between
        its paycheck and each is $0.00 on every line: federal and state
        annualise one paycheck's wages, which are equal, and the year to
        date the count starts from is the stub's own column (Social Security
        2,391.47 of an 11,439.00 limit; Medicare 561.08, which stands for
        561.08 / 1.45% = 38,695.17 of wages against a 200,000.00 surtax
        threshold), and it ends the year below both (Social Security 7,763.21;
        about 125,300.00 of Medicare wages).  Per paycheck the four taxes are the
        stub's; over the 18 modeled paychecks:
          gross 86,622.12; federal 8,771.58; state 4,197.06; medicare
          1,256.22; SS 5,371.74.
        """
        profile = make_tax_profile(seed_user, pay="4812.34")
        # EIGHTEEN periods are modeled, and the stub the measured side is read
        # from is what leaves them: the year runs 2026-01-02 every 14 days to
        # 2026-12-18, so a stub on 04-10 measures the first eight.
        _add_measured_stub(
            profile, date(2026, 4, 10),
            ("38498.72", "3851.23", "1925.61", "2391.47", "561.08"),
            taxes={
                WithholdingKindEnum.FEDERAL_INCOME: "487.31",
                WithholdingKindEnum.STATE_INCOME: "233.17",
                WithholdingKindEnum.SOCIAL_SECURITY: "298.43",
                WithholdingKindEnum.MEDICARE: "69.79",
            },
        )
        db.session.commit()

        remaining = [
            p for p in paychecks_of(seed_user["user"].id)
            if p.start_date > date(2026, 4, 10)
        ]
        assert len(remaining) == 18, (
            "this case is about EIGHTEEN modeled paychecks; the year "
            f"leaves {len(remaining)} after 2026-04-10"
        )

        result = _report(seed_user, profile)

        assert result.projected.wages == Decimal("86622.12")
        assert result.projected.federal == Decimal("8771.58")
        assert result.projected.state == Decimal("4197.06")
        assert result.projected.medicare == Decimal("1256.22")
        assert result.projected.social_security == Decimal("5371.74")
        # The split identity: total == measured + projected, component-wise
        # (federal 3,851.23 measured + 8,771.58 modeled; gross 38,498.72 +
        # 86,622.12).
        assert result.total.federal == Decimal("12622.81")
        assert result.total.wages == Decimal("125120.84")
        # Every modeled paycheck was priced from the 04-10 stub (R-SAL100).
        assert result.priced_from == (date(2026, 4, 10),) * 18


class TestTheCountStartsFromTheMeasuredStub:
    """The modeled remainder is counted from the stub the measured side is read from.

    step#2637 (ruling#5247, finding#1595).  The tab's measured side is the
    stub's year-to-date column, and the engine's count of the year starts
    from the same stub (``paycheck_calculator.year_to_date_stubs``), so a
    stub whose column holds wages the app never saw still ends the year at
    the Social Security limit and at the statutory Medicare.  Until then the
    measured side was a checkpoint the engine never read, and the remainder
    was counted from the app's own paychecks.
    """

    def test_the_year_ends_at_the_limit_and_the_statutory_medicare(self, seed_user):
        """260,000 a year, a 06-19 stub counting a 5,000 bonus the app never saw.

        Setup: 10,000.00 a paycheck (no lines), 26 paydays P0..P25 from
        2026-01-02 every 14 days; P12 = 06-19.  The 2026 law: Social Security
        6.2% to a 184,500.00 wage base, so the limit L = 11,439.00; Medicare
        1.45%, and 0.9% more on wages over 200,000.00.

        The stub on P12 prints base pay 10,000.00, Social Security 620.00 and
        Medicare 145.00 (the rule on its wages, so its steady difference is
        0.00), made-up federal 2,013.47 and state 452.18, and a year-to-date
        column of gross 135,000.00 -- thirteen paychecks and a 5,000.00 bonus
        the app never saw -- Social Security 8,370.00 (6.2% of it) and
        Medicare 1,957.50 (1.45% of it, so it stands for 135,000.00 of wages).

        Social Security, withheld before each paycheck counted from 8,370.00:
          P13..P16  620.00 each, reaching 8,370 + 4 x 620 = 10,850.00
          P17       min(620.00, 11,439.00 - 10,850.00) = 589.00 -> 11,439.00
          P18..P25  0.00
          modeled = 4 x 620.00 + 589.00 = 3,069.00; the year 8,370.00 +
          3,069.00 = 11,439.00, exactly L.
        (Counted from the app's own thirteen paychecks, 13 x 620.00 = 8,060.00,
        the remainder is 5 x 620.00 + 279.00 = 3,379.00 and the year 11,749.00,
        310.00 past L.)

        Medicare, wages before each paycheck counted from 135,000.00, each
        paycheck the stub's 145.00 + rule(paycheck) - rule(stub) with the
        stub's rule at its own 125,000.00 before (145.00):
          P13..P18  wages 135,000 to 185,000 before, 195,000 at most after,
                    under the line: 145.00 each
          P19       195,000 -> 205,000: 145.00 + 0.9% x 5,000 = 190.00
          P20..P25  over the line: 145.00 + 90.00 = 235.00 each
          modeled = 6 x 145.00 + 190.00 + 6 x 235.00 = 2,470.00; the year
          1,957.50 + 2,470.00 = 4,427.50 = 1.45% x 265,000 + 0.9% x 65,000,
          the statutory Medicare on the year's 265,000.00.
        (From the app's own count, 2,425.00 and 4,382.50: 45.00 short.)

        Federal and state: each paycheck pays the stub's pay, so the
        formulas' difference is 0.00 and each is the stub's figure:
        13 x 2,013.47 = 26,175.11 and 13 x 452.18 = 5,878.34.
        """
        profile = make_tax_profile(
            seed_user, name="High Earner", pay="10000.00",  # $260,000.00 a year / 26
        )
        make_full_year_periods(seed_user["user"])
        _add_measured_stub(
            profile, date(2026, 6, 19),
            ("135000.00", "26893.40", "6104.55", "8370.00", "1957.50"),
            base_pay="10000.00",
            taxes={
                WithholdingKindEnum.FEDERAL_INCOME: "2013.47",
                WithholdingKindEnum.STATE_INCOME: "452.18",
                WithholdingKindEnum.SOCIAL_SECURITY: "620.00",
                WithholdingKindEnum.MEDICARE: "145.00",
            },
        )
        db.session.commit()

        result = _report(seed_user, profile)

        assert result.measured_through == date(2026, 6, 19)
        assert result.priced_from == (date(2026, 6, 19),) * 13
        assert result.projected.wages == Decimal("130000.00")
        assert result.projected.federal == Decimal("26175.11")
        assert result.projected.state == Decimal("5878.34")
        # The limit, counted from the stub's 8,370.00.
        assert result.measured.social_security == Decimal("8370.00")
        assert result.projected.social_security == Decimal("3069.00")
        assert result.total.social_security == Decimal("11439.00")
        # The surtax line, met where the stub's 135,000.00 of wages puts it.
        assert result.measured.medicare == Decimal("1957.50")
        assert result.projected.medicare == Decimal("2470.00")
        assert result.total.medicare == Decimal("4427.50")
