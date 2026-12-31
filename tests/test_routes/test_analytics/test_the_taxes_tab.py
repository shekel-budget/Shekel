"""The Taxes tab: its hero, chips, ledger, W-2 and Schedule A."""

import re
from datetime import date
from decimal import Decimal

import pytest

from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.ref import FilingStatus
from app.models.salary_profile import SalaryProfile
from tests._test_helpers import (
    add_test_pay_stub,
    make_flat_paycheck_line,
    record_test_pay_stub_year_to_date,
    start_test_pay_list,
)

from ._helpers import _shell_autoload_target, _seed_taxes_profile


def _measured_stub(profile, payday, ytd_gross, ytd, deductions=()):
    """Seed a switched-on ``$5,000.00`` stub recording its year-to-date column (step#2637).

    It prints the formulas' own federal and North Carolina figures on the
    profile's 5,000.00 (766.69 and 179.93: the class docstring's per-period
    figures), so the paychecks it prices keep the modeled federal and state;
    its Social Security 301.66 and Medicare 71.03 are made up (no rate of the
    base, strict ruling balance:R-BAL132).

    Args:
        profile: The owning salary profile.
        payday: Its payday.
        ytd_gross: Its year-to-date gross, as a string.
        ytd: ``(federal, state, social security, medicare)`` year-to-date
            strings.
        deductions: ``(paycheck line, amount, year to date)`` for each pre-tax
            line it prints.

    Returns:
        The flushed stub.
    """

    kinds = (
        WithholdingKindEnum.FEDERAL_INCOME, WithholdingKindEnum.STATE_INCOME,
        WithholdingKindEnum.SOCIAL_SECURITY, WithholdingKindEnum.MEDICARE,
    )
    stub = add_test_pay_stub(
        profile, payday, "5000.00",
        taxes=dict(zip(kinds, ("766.69", "179.93", "301.66", "71.03"))),
        lines=tuple((line, amount) for line, amount, _ in deductions),
    )
    record_test_pay_stub_year_to_date(
        stub, ytd_gross, dict(zip(kinds, ytd)),
        deductions={line: year_to_date for line, _, year_to_date in deductions},
    )
    return stub


class TestTaxesTab:
    """Pins for the Taxes tab (T-P4): hero, chips, ledger, W-2, Schedule A.

    Hand-computed baseline (130k single/NC profile, no pay stub, no
    deductions).  ``seed_periods`` saves 10 paydays of 2026 from 01-02 and the
    year holds the 16 still to come too (step#7663), so it is 26 paychecks:

      per-period federal = round(19,934 / 26) = 766.69 -> x26 = 19,933.94
      per-period NC      = NC-30 2026 (step#2682), no NC-4 on file:
                           (130,000 - 12,750) x 4.09% / 26
                           = 4,795.525 / 26 = 184.44 -> 184.00 -> x26 = 4,784.00
      liability on hybrid gross 130,000 (the return's figures):
        federal taxable 113,900 -> 1,240 + 38,000 x 0.12 + 55,300 x 0.22
          + 8,200 x 0.24 = 1,240 + 4,560 + 12,166 + 1,968 = 19,934.00
        NC (130,000 - 12,750) x 0.0399 = 4,678.2750 -> 4,678.28
      federal 19,933.94 - 19,934.00 = -0.06: six cents OWED, the rounding of
        26 paychecks' withholding
      NC refund      4,784.00 - 4,678.28 = 105.72
      total refund                       = 105.66
      effective (19,934 + 4,678.28) / 130,000 = 0.189325 -> 18.93%
      marginal: 113,900 sits in the 105,700-201,775 band -> 24.00%
    """

    @pytest.mark.usefixtures("seed_periods")
    def test_taxes_tab_hand_pinned_figures(self, app, auth_client, seed_user):
        """The full-modeled baseline renders every hand-computed figure."""
        with app.app_context():
            profile = _seed_taxes_profile(seed_user)
            resp = auth_client.get(
                "/analytics/taxes?year=2026",
                headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()

            # The two figures lead, each on its own (ruling#7781); the ledger adds them up.
            lead = " ".join(re.sub(r"<[^>]+>", " ", html).split())
            assert (
                "Federal tax owed, estimated $0.06 NC state refund, estimated $105.72"
            ) in lead
            assert "$105.66" in html     # ledger total
            assert "18.93%" in html      # effective rate chip
            assert "24.00%" in html      # marginal rate chip
            assert "modeled estimate" in html

            # Derivation ledger + W-2 tie-out: Box 2 == federal withheld.
            assert "How the estimate is derived" in html
            assert "$19,933.94" in html
            assert "$19,934.00" in html  # federal tax line
            assert "$4,678.28" in html   # NC tax line
            assert "W-2 preview" in html
            assert "$130,000.00" in html  # Box 1 / Box 3 / Box 5 wages
            assert "$4,784.00" in html   # Box 17 == NC withheld

            # Schedule A: no loans seeded -> itemized = state tax only,
            # standard deduction 16,100 wins by 16,100 - 4,784.00 = 11,316.00.
            assert "Schedule A check" in html
            assert "standard deduction wins by" in html
            assert "$11,316.00" in html

            # The year-to-date card and assumptions card are present.  No
            # stub records its year to date, so the card offers to enter one
            # for the job, and holds no form of its own (step#2637: the YTD
            # checkpoint form it held is deleted, ruling#5247).
            text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
            assert (
                "Year to date, from your pay stub 2026 No 2026 pay stub used for "
                "pricing has its year-to-date figures entered yet, so withholding "
                "is fully modeled. Enter a pay stub"
            ) in text
            assert f'href="/salary/{profile.id}/stubs/new"' in html
            assert "checkpoint" not in html.lower()
            assert "Assumptions" in html
            # No pay stub seeded: the tax formulas priced every estimated
            # paycheck (R-SAL100, words R-SAL121; "bracket model" until plan
            # step salary:S11-c-2c deleted the calibration it stood against).
            assert "Withholding basis the tax formulas Measured through" in text

    def test_taxes_tab_names_the_formulas_then_each_pricing_stub(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The Withholding basis row lists what priced the estimated paychecks.

        Plan step salary:S11-c-2c, ruling R-SAL100 (its words R-SAL121).  Two
        made-up stubs on the fourth and seventh paydays, neither recording its
        year to date: the first three paydays take the tax formulas, the rest
        one stub or the other, so the row reads "the tax formulas, then your <4th> and <7th>
        pay stubs" -- the formulas first, the stubs in payday order.
        """
        with app.app_context():
            profile = _seed_taxes_profile(seed_user)
            for period in (seed_periods[6], seed_periods[3]):
                add_test_pay_stub(
                    profile, period.start_date, "5000.00",
                    taxes={
                        WithholdingKindEnum.FEDERAL_INCOME: "600.00",
                        WithholdingKindEnum.STATE_INCOME: "180.00",
                        WithholdingKindEnum.SOCIAL_SECURITY: "290.00",
                        WithholdingKindEnum.MEDICARE: "70.00",
                    },
                )
            db.session.commit()
            first, second = (
                seed_periods[i].start_date.strftime("%b %-d, %Y") for i in (3, 6)
            )

            resp = auth_client.get(
                "/analytics/taxes?year=2026",
                headers={"HX-Request": "true"},
            )
            text = " ".join(re.sub(r"<[^>]+>", " ", resp.data.decode()).split())

            assert resp.status_code == 200
            assert (
                f"Withholding basis the tax formulas, then your {first} and "
                f"{second} pay stubs Measured through"
            ) in text

    def test_taxes_tab_names_each_job_when_two_are_active(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """With two active jobs each line of the row starts with its job (R-BAL207).

        Plan step salary:S11-c-2c (the leaf review's MED-1): each job's
        paychecks are priced from its own stubs, so the row is one line per
        job, named only when more than one is active.  A made-up stub on the
        fourth payday of the first job; the second job has none.
        """
        with app.app_context():
            first = _seed_taxes_profile(seed_user)
            second = SalaryProfile(
                period_end_days_before_payday=6,
                user_id=seed_user["user"].id, scenario_id=seed_user["scenario"].id,
                name="Second Job", filing_status_id=first.filing_status_id,
                state_code="NC", is_active=True, sort_order=1,
            )
            db.session.add(second)
            start_test_pay_list(second, Decimal("1000.00"))
            add_test_pay_stub(
                first, seed_periods[3].start_date, "5000.00",
                taxes={
                    WithholdingKindEnum.FEDERAL_INCOME: "600.00",
                    WithholdingKindEnum.STATE_INCOME: "180.00",
                    WithholdingKindEnum.SOCIAL_SECURITY: "290.00",
                    WithholdingKindEnum.MEDICARE: "70.00",
                },
            )
            db.session.commit()
            day = seed_periods[3].start_date.strftime("%b %-d, %Y")

            resp = auth_client.get(
                "/analytics/taxes?year=2026",
                headers={"HX-Request": "true"},
            )
            text = " ".join(re.sub(r"<[^>]+>", " ", resp.data.decode()).split())

            assert resp.status_code == 200
            assert (
                f"Withholding basis Taxes Tab Profile: the tax formulas, then "
                f"your {day} pay stub Second Job: the tax formulas Measured through"
            ) in text

    @pytest.mark.usefixtures("seed_periods")
    def test_taxes_tab_says_nothing_is_left_to_estimate(
        self, app, auth_client, seed_user,
    ):
        """A stub's year to date covering every payday leaves no basis to name (R-SAL121).

        Plan step salary:S11-c-2c.  The stub is on the year's last payday,
        2026-12-18, and records its year-to-date column, so the year is
        measured through it, no paycheck is estimated and the row reads
        "nothing left to estimate".  Its figures are made up and none is read.
        """
        with app.app_context():
            profile = _seed_taxes_profile(seed_user)
            _measured_stub(profile, date(2026, 12, 18), "152341.18", (
                "4127.66", "1903.29", "3245.07", "761.14",
            ))
            db.session.commit()

            resp = auth_client.get(
                "/analytics/taxes?year=2026",
                headers={"HX-Request": "true"},
            )
            text = " ".join(re.sub(r"<[^>]+>", " ", resp.data.decode()).split())

            assert resp.status_code == 200
            assert "Withholding basis nothing left to estimate Measured through" in text

    def test_taxes_tab_a_stubs_year_to_date_reanchors_withholding(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """A stub's year-to-date column re-anchors the measured side of the refund.

        step#2637 (ruling#5247): the stub on 2026-01-16 (the second payday)
        records its year to date, so it covers paydays 1-2 and the remainder
        is the 24 later paydays.  It prints the formulas' own federal (766.69)
        on its 5,000.00, so the paychecks it prices keep theirs, and a
        year-to-date federal of 1,600.00 (vs 2 x 766.69 = 1,533.38 modeled):

          federal withheld = 1,600.00 + 24 x 766.69 = 20,000.56
          federal refund   = 20,000.56 - 19,934.00  = 66.56

        The card shows the column and links the stub it was read from.
        """
        with app.app_context():
            profile = _seed_taxes_profile(seed_user)
            stub = _measured_stub(profile, seed_periods[1].start_date, "10000.00", (
                "1600.00", "360.00", "611.66", "143.53",
            ))
            db.session.commit()

            resp = auth_client.get(
                "/analytics/taxes?year=2026",
                headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
            assert "$66.56" in html
            assert "measured through Jan 16" in html
            assert "Jan 16, 2026" in html   # assumptions "Measured through"
            assert (
                "Measured through Jan 16, 2026, as your Jan 16 pay stub prints it. "
                "Gross Pay $10,000.00 Pre-tax deductions $0.00 "
                "Federal $1,600.00 State $360.00 "
                "Social Security $611.66 Medicare $143.53"
            ) in text
            assert f'href="/salary/stubs/{stub.id}"' in html
            assert "Enter a pay stub" not in text

    def test_taxes_tab_the_deductions_are_measured_and_modeled(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The card shows the stub's pre-tax deductions, the ledger how the year's divide.

        step#7663 (ruling#7701).  A 200.00 "401k" line on every paycheck, and
        a stub on 2026-01-16, the second payday, printing 380.00 for the year
        so far (20.00 less than the app's own two, so it is the stub's figure
        that is read)::

            measured 380.00 + modeled 24 x 200.00 = 4,800.00 -> 5,180.00

        No caveat is left to print: until step#7663 the tab said they were
        modeled for the whole year.
        """
        with app.app_context():
            profile = _seed_taxes_profile(seed_user)
            line = make_flat_paycheck_line(
                profile, "401k", "200.00", PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
            )
            _measured_stub(profile, seed_periods[1].start_date, "10000.00", (
                "1600.00", "360.00", "611.66", "143.53",
            ), deductions=((line, "200.00", "380.00"),))
            db.session.commit()

            resp = auth_client.get(
                "/analytics/taxes?year=2026",
                headers={"HX-Request": "true"},
            )
            text = " ".join(re.sub(r"<[^>]+>", " ", resp.data.decode()).split())

            assert resp.status_code == 200
            assert "Gross Pay $10,000.00 Pre-tax deductions $380.00 Federal $1,600.00" in text
            assert (
                "Less pre-tax deductions ($380.00 measured + $4,800.00 modeled) $5,180.00"
            ) in text
            assert "Pre-tax deductions are modeled" not in text

    def test_taxes_tab_card_names_each_job_when_two_are_active(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """Two active jobs: the card shows each job's own year to date, or its link to enter one.

        step#2637 (ruling#5247).  The first job's stub on the fourth payday
        records its year-to-date column; the second job has no stub, so its
        year is fully modeled and the card offers to enter one for it.  Each
        is named, as more than one job is active.
        """
        with app.app_context():
            first = _seed_taxes_profile(seed_user)
            second = SalaryProfile(
                period_end_days_before_payday=6,
                user_id=seed_user["user"].id, scenario_id=seed_user["scenario"].id,
                name="Second Job", filing_status_id=first.filing_status_id,
                state_code="NC", is_active=True, sort_order=1,
            )
            db.session.add(second)
            start_test_pay_list(second, Decimal("1000.00"))
            _measured_stub(first, seed_periods[3].start_date, "20000.00", (
                "3066.76", "719.72", "1240.00", "290.00",
            ))
            db.session.commit()

            resp = auth_client.get(
                "/analytics/taxes?year=2026",
                headers={"HX-Request": "true"},
            )
            html = resp.data.decode()
            text = " ".join(re.sub(r"<[^>]+>", " ", html).split())

            assert resp.status_code == 200
            assert (
                "Taxes Tab Profile Measured through Feb 13, 2026, as your Feb 13 "
                "pay stub prints it. Gross Pay $20,000.00 Pre-tax deductions $0.00 "
                "Federal $3,066.76 State $719.72 Social Security $1,240.00 "
                "Medicare $290.00 "
                "Second Job No 2026 pay stub used for pricing has its "
                "year-to-date figures entered yet"
            ) in text
            assert f'href="/salary/{second.id}/stubs/new"' in html
            assert f'href="/salary/{first.id}/stubs/new"' not in html

    @pytest.mark.usefixtures("seed_periods")
    def test_taxes_tab_actc_and_nc_child_deduction(self, app, auth_client, seed_user):
        """An MFJ 4-child household renders the ACTC row and NC child deduction.

        Hand-computed (1,900.00 a paycheck, 49,400.00 over the year's 26, MFJ,
        4 qualifying children, no pre-tax, no pay stub, 2026 seeds w/ OBBBA CTC
        2,200 and ACTC cap 1,700).  It paid 5,000.00 until step#7663, on a year
        counted as its ten saved paychecks; the whole year of that is 130,000,
        whose tax uses the credit up, so the pay is what makes the case now:

          liability on hybrid gross 49,400:
            fed taxable 49,400 - 32,200 = 17,200 -> 10% band -> 1,720.00
            credits 4 x 2,200 = 8,800 -> liability clamps at 0
            unused 8,800 - 1,720 = 7,080
            ACTC = min(7,080, 4 x 1,700 = 6,800, 15% x 46,900 = 7,035)
                 = 6,800.00 (the CAP leg binds)
          fed withheld: annualized taxable 17,200 -> 1,720 - 8,800 -> 0
          fed refund = 0 - 0 + 6,800.00 = 6,800.00
          NC: base 49,400 -> tier 40-60k -> 2,500 x 4 = 10,000 child ded;
            taxable 49,400 - 25,500 - 10,000 = 13,900 x 0.0399 = 554.61
          NC withheld: NC-30 2026 (step#2682); no NC-4 on file, so single
            with no allowances: (49,400 - 12,750) x 4.09% / 26 = 57.65
            -> 58.00 x 26 = 1,508.00 -> NC refund 1,508.00 - 554.61 = 953.39
          total refund = 6,800.00 + 953.39 = 7,753.39
        """
        with app.app_context():
            filing_status = (
                db.session.query(FilingStatus)
                .filter_by(name="married_jointly").one()
            )
            profile = SalaryProfile(
                period_end_days_before_payday=6,
                user_id=seed_user["user"].id,
                scenario_id=seed_user["scenario"].id,
                name="MFJ Four Kids",
                filing_status_id=filing_status.id,
                state_code="NC",
                is_active=True,
                qualifying_children=4,
            )
            db.session.add(profile)
            start_test_pay_list(profile, Decimal("1900.00"))  # $49,400.00 a year / 26
            db.session.commit()

            resp = auth_client.get(
                "/analytics/taxes?year=2026",
                headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()

            assert "Plus refundable child tax credit" in html
            # The ACTC (its cap leg binds), the federal chip and the refund row.
            assert html.count("$6,800.00") == 3
            assert "$7,753.39" in html          # total refund
            assert "$953.39" in html            # NC refund
            assert "$10,000 child deduction" in html
            assert "ACTC refundable cap" in html
            assert "$1,700 / child" in html
            assert "Refundable child tax credit (ACTC) modeled" in html
            assert "nonrefundable" not in html  # the stale caveat is gone

    @pytest.mark.usefixtures("seed_user")
    def test_taxes_tab_empty_state_without_profile(self, app, auth_client):
        """No active salary profile renders the empty state, not a crash."""
        with app.app_context():
            resp = auth_client.get(
                "/analytics/taxes",
                headers={"HX-Request": "true"},
            )
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "No active salary profile" in html
            assert "Set up salary" in html

    @pytest.mark.usefixtures("seed_user")
    def test_taxes_tab_non_htmx_renders_shell(self, app, auth_client):
        """A non-HTMX GET renders the shell with Taxes active (D13)."""
        with app.app_context():
            resp = auth_client.get("/analytics/taxes")
            assert resp.status_code == 200
            html = resp.data.decode()
            assert "shekel-scroll-pills" in html
            assert _shell_autoload_target(html) == "/analytics/taxes"
