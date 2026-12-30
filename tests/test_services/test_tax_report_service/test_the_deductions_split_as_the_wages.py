"""The year's pre-tax deductions count the same paychecks as the wages they come off (step#7663).

The year's wages are what the latest pay stub prints for the year so far plus
the app's estimate for the paychecks after it.  Its deductions were a second
count, over the SAVED paychecks of the whole year, so a year whose first
paychecks came before the app's records had their wages and not their
deductions, and the tab worked out more tax than was owed.  Both are read off
the stub now, and estimated over the same paychecks after it (ruling#7701).

**The owner** (every figure made up): a single North Carolina filer paid
``$5,000.00`` every 14 days, with a ``$200.00`` "401k" line of the kind
"Pre-tax, income tax only" and a ``$100.00`` "Health" line of the kind
"Pre-tax, all payroll taxes", each on every paycheck.  2026's paydays are
2026-01-02 to 2026-12-18, 26 of them; the 13th is 2026-06-19.  The records
open on the sixth, 2026-03-13, so the app holds 21 of the 26 and knows of the
first five only what a stub prints.

The law is the app's own: single 2026, standard deduction ``$16,100.00``, 10%
to ``$12,400.00``, 12% to ``$50,400.00``, 22% to ``$105,700.00`` (``$17,966.00``
in all), 24% above; North Carolina 3.99% after ``$12,750.00``.
"""

from datetime import date
from decimal import Decimal

from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.services.tax_report_service import compute_tax_report
from tests._test_helpers import (
    add_test_pay_stub,
    make_flat_paycheck_line,
    make_tax_profile,
    record_test_pay_stub_year_to_date,
)

from ._helpers import a_stub_of_the_year, an_owner_with_two_deductions


def _report(seed_user):
    """The 2026 Taxes tab, read on 2026-07-01."""
    return compute_tax_report(seed_user["user"].id, 2026, date(2026, 7, 1))


class TestAYearThatBeganBeforeTheRecords:
    """21 paychecks saved of 26: the five before the records are on the stub alone."""

    def test_the_stubs_deductions_and_the_later_paychecks(self, seed_user):
        """A stub on 06-19 measures 13 paychecks; the 13 after it are estimated.

        The 401k began on the year's second paycheck, 12 x 200.00 = 2,400.00,
        and the premium was 5.00 less on ten of them: 1,300.00 - 50.00 =
        1,250.00.  Neither is 13 of the app's own line, so a figure the app
        estimated for those paychecks cannot pass for the stub's.

            measured   2,400.00 + 1,250.00                 = 3,650.00
            estimated  13 x (200.00 + 100.00)              = 3,900.00
            year                                           = 7,550.00
            wages      65,000.00 + 13 x 5,000.00           = 130,000.00
            box 1, 16  130,000.00 - 7,550.00               = 122,450.00
            box 3, 5   130,000.00 - 1,250.00 - 1,300.00    = 127,450.00
            federal    122,450.00 - 16,100.00 = 106,350.00
                       17,966.00 + 650.00 x 24%            = 18,122.00
            state      (122,450.00 - 12,750.00) x 3.99%    = 4,377.03

        Counted over the 21 saved paychecks the deductions were 21 x 300.00 =
        6,300.00, and box 1 1,250.00 too high.
        """
        profile, lines = an_owner_with_two_deductions(seed_user)
        a_stub_of_the_year(profile, lines, date(2026, 6, 19), ("65000.00", "2400.00", "1250.00"))
        report = _report(seed_user)

        assert report.withholding.measured.pre_tax == Decimal("3650.00")
        assert report.withholding.modeled.pre_tax == Decimal("3900.00")
        assert report.withholding.total.pre_tax == Decimal("7550.00")
        assert report.withholding.total.wages == Decimal("130000.00")
        assert report.liability.annual_pretax == Decimal("7550.00")
        wages = report.w2_preview.wages
        assert (wages.box1_wages, wages.box16_state_wages) == (
            Decimal("122450.00"), Decimal("122450.00"),
        )
        assert (wages.box3_ss_wages, wages.box5_medicare_wages) == (
            Decimal("127450.00"), Decimal("127450.00"),
        )
        assert report.liability.federal.taxable == Decimal("106350.00")
        assert report.liability.federal.liability == Decimal("18122.00")
        assert report.liability.state.liability == Decimal("4377.03")

    def test_the_years_last_stub_leaves_nothing_to_estimate(self, seed_user):
        """A stub on 12-18, the year's last payday: the year is the figures it prints.

            deductions  4,900.00 + 2,500.00                = 7,400.00
            box 1, 16   130,000.00 - 7,400.00              = 122,600.00
            box 3, 5    130,000.00 - 2,500.00              = 127,500.00
            federal     122,600.00 - 16,100.00 = 106,500.00
                        17,966.00 + 800.00 x 24%           = 18,158.00
            state       (122,600.00 - 12,750.00) x 3.99%   = 4,383.015 -> 4,383.02
        """
        profile, lines = an_owner_with_two_deductions(seed_user)
        a_stub_of_the_year(profile, lines, date(2026, 12, 18), ("130000.00", "4900.00", "2500.00"))
        report = _report(seed_user)

        assert report.withholding.modeled.pre_tax == Decimal("0")
        assert report.liability.annual_pretax == Decimal("7400.00")
        wages = report.w2_preview.wages
        assert (wages.box1_wages, wages.box5_medicare_wages) == (
            Decimal("122600.00"), Decimal("127500.00"),
        )
        assert report.liability.federal.liability == Decimal("18158.00")
        assert report.liability.state.liability == Decimal("4383.02")


def test_a_measured_deduction_counts_as_the_kind_its_stub_prints(seed_user):
    """The stub prints Health as "all payroll taxes", the salary page as "income tax only".

    Each part follows its own: the measured 1,250.00 leaves boxes 3 and 5, and
    the 13 estimated premiums, 1,300.00, stay in them.

        box 1, 16  130,000.00 - 2,400.00 - 1,250.00 - 3,900.00 = 122,450.00
        box 3, 5   130,000.00 - 1,250.00                       = 128,750.00
    """
    profile, lines = an_owner_with_two_deductions(
        seed_user, health=PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
    )
    a_stub_of_the_year(profile, lines, date(2026, 6, 19), ("65000.00", "2400.00", "1250.00"))
    wages = _report(seed_user).w2_preview.wages

    assert (wages.box1_wages, wages.box16_state_wages) == (
        Decimal("122450.00"), Decimal("122450.00"),
    )
    assert (wages.box3_ss_wages, wages.box5_medicare_wages) == (
        Decimal("128750.00"), Decimal("128750.00"),
    )


def test_two_jobs_deductions_add_up_part_by_part(seed_user):
    """One job measured to 06-19, the other estimated all year: each part adds the two.

    The records hold the whole year here.  The second job pays 1,000.00 a
    paycheck and takes 50.00 of it, "income tax only"::

        measured   2,400.00 + 1,250.00 + 0.00      =   3,650.00
        estimated  3,900.00 + 26 x 50.00           =   5,200.00
        year                                       =   8,850.00
        wages      130,000.00 + 26 x 1,000.00      = 156,000.00
        box 1      156,000.00 - 8,850.00           = 147,150.00
        box 5      156,000.00 - 2,550.00           = 153,450.00
    """
    profile, lines = an_owner_with_two_deductions(seed_user, opens=date(2026, 1, 2))
    second = make_tax_profile(seed_user, name="Second Job", pay="1000.00", sort_order=1)
    make_flat_paycheck_line(second, "403b", "50.00", PaycheckLineKindEnum.PRE_TAX_DEDUCTION)
    a_stub_of_the_year(profile, lines, date(2026, 6, 19), ("65000.00", "2400.00", "1250.00"))
    report = _report(seed_user)

    assert report.withholding.measured.pre_tax == Decimal("3650.00")
    assert report.withholding.modeled.pre_tax == Decimal("5200.00")
    assert report.liability.annual_pretax == Decimal("8850.00")
    assert report.withholding.total.wages == Decimal("156000.00")
    assert report.w2_preview.wages.box1_wages == Decimal("147150.00")
    assert report.w2_preview.wages.box5_medicare_wages == Decimal("153450.00")


def test_two_jobs_each_measured_from_its_own_stub(seed_user):
    """One job measured to 06-19, the other to 06-05: the measured part is both stubs'.

    The second job's 1,000.00 paycheck takes 50.00, "income tax only", and its
    stub on the year's 12th payday prints 450.00 of it, as it began on the
    fourth.  Fourteen of its paychecks are left to estimate::

        measured   wages    65,000.00 + 12,000.00        =  77,000.00
                   pre-tax  3,650.00 + 450.00            =   4,100.00
                   federal  6,900.00 + 240.00            =   7,140.00
                   state    2,340.00 + 120.00            =   2,460.00
                   SS       3,952.50 + 744.00            =   4,696.50
                   Medicare 924.38 + 174.00              =   1,098.38
        estimated  pre-tax  3,900.00 + 14 x 50.00        =   4,600.00
        wages      77,000.00 + 65,000.00 + 14 x 1,000.00 = 156,000.00
        box 1      156,000.00 - 4,100.00 - 4,600.00      = 147,300.00
        box 5      156,000.00 - 2,550.00                 = 153,450.00
    """
    profile, lines = an_owner_with_two_deductions(seed_user, opens=date(2026, 1, 2))
    second = make_tax_profile(seed_user, name="Second Job", pay="1000.00", sort_order=1)
    line = make_flat_paycheck_line(
        second, "403b", "50.00", PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
    )
    a_stub_of_the_year(profile, lines, date(2026, 6, 19), ("65000.00", "2400.00", "1250.00"))
    taxes = (
        WithholdingKindEnum.FEDERAL_INCOME, WithholdingKindEnum.STATE_INCOME,
        WithholdingKindEnum.SOCIAL_SECURITY, WithholdingKindEnum.MEDICARE,
    )
    stub = add_test_pay_stub(
        second, date(2026, 6, 5), "1000.00", lines=((line, "50.00"),),
        taxes=dict(zip(taxes, ("20.00", "10.00", "62.00", "14.50"))),
    )
    record_test_pay_stub_year_to_date(
        stub, "12000.00", dict(zip(taxes, ("240.00", "120.00", "744.00", "174.00"))),
        deductions={line: "450.00"},
    )
    db.session.commit()
    report = _report(seed_user)

    measured = report.withholding.measured
    assert (measured.wages, measured.pre_tax) == (Decimal("77000.00"), Decimal("4100.00"))
    assert (measured.federal, measured.state) == (Decimal("7140.00"), Decimal("2460.00"))
    assert (measured.social_security, measured.medicare) == (
        Decimal("4696.50"), Decimal("1098.38"),
    )
    assert report.withholding.measured_through == date(2026, 6, 19)
    assert report.withholding.modeled.pre_tax == Decimal("4600.00")
    assert report.withholding.total.wages == Decimal("156000.00")
    assert report.w2_preview.wages.box1_wages == Decimal("147300.00")
    assert report.w2_preview.wages.box5_medicare_wages == Decimal("153450.00")
