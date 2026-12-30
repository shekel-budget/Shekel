"""The Taxes tab's wages hold an amount taxed but never paid to you (step#2638, task#5279).

**ruling#5261**: an amount the employer taxes and never pays (the imputed cost
of group-term life insurance; IRS Publication 15-B) is a line kind of its own,
"Taxed, not paid to you", and it is wages: W-2 boxes 1, 3, 5 and 16 hold it,
and so does the wage income the filing-time liability is charged on.
**ruling#5262**: a paycheck's gross stays the money paid, so the Taxes tab
cannot sum the gross; it sums each modeled paycheck's taxed gross.  The
measured part of the year is the Gross Pay the stub prints, which counts the
amount already.

**The owner** (every figure made up): a single North Carolina filer paid
every 14 days from 2026-01-02, 26 paydays to 2026-12-18, with a ``$5.00``
"Group Life" line of the kind taken twice a month, as a benefit billed twice
a month is.  The two months with a third payday skip it on that payday,
01-30 and 07-31, so 24 paychecks carry it: ``24 x 5.00 = 120.00`` a year.

Each case prices under the law the app ships, worked by hand from the
published 2026 law (single, standard deduction ``$16,100.00``; 10% to
``$12,400.00``, 12% to ``$50,400.00``, 22% to ``$105,700.00``, 24% to
``$201,775.00``; North Carolina 3.99% after ``$12,750.00``; Social Security
6.2% on a ``$184,500.00`` wage base; Medicare 1.45%).  Were the modeled
paychecks summed by their gross, every case would read ``120.00`` (or the
modeled part of it) less.
"""

from datetime import date
from decimal import Decimal

from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.services.tax_report_service import compute_tax_report
from tests._kind_table import change_kind_entry
from tests._test_helpers import (
    add_test_pay_stub,
    make_flat_paycheck_line,
    make_full_year_periods,
    make_line_cadence_rule,
    make_tax_profile,
    record_test_pay_stub_year_to_date,
)

from ._helpers import ZERO


def _owner(seed_user, pay):
    """The module docstring's owner, paid *pay* a paycheck, committed.

    The periods are built before the line's rule, which is authored off the
    owner's calendar.
    """
    profile = make_tax_profile(seed_user, pay=pay)
    make_full_year_periods(seed_user["user"])
    line = make_flat_paycheck_line(
        profile, "Group Life", "5.00", PaycheckLineKindEnum.IMPUTED_INCOME,
    )
    make_line_cadence_rule(line, 24)
    db.session.commit()
    return profile


def _report(seed_user):
    """The 2026 Taxes tab, its next-payday chip read on 2026-03-01."""
    return compute_tax_report(seed_user["user"].id, 2026, date(2026, 3, 1))


def _measured_stub(profile):
    """The 06-19 stub :class:`TestAYearWithAMeasuredStub` reads, committed.

    It records its year-to-date column (step#2637, ruling#5247): its Gross
    Pay, 65,060.00, is 13 paydays of 5,000.00 and 12 of the line's 5.00, and
    its own paycheck carries the line.  Its four withholding figures, this
    paycheck's and the year's, are made up and none is read.
    """
    (line,) = profile.lines
    kinds = (
        WithholdingKindEnum.FEDERAL_INCOME, WithholdingKindEnum.STATE_INCOME,
        WithholdingKindEnum.SOCIAL_SECURITY, WithholdingKindEnum.MEDICARE,
    )
    stub = add_test_pay_stub(
        profile, date(2026, 6, 19), "5000.00",
        taxes=dict(zip(kinds, ("530.00", "180.00", "310.29", "72.57"))),
        lines=((line, "5.00"),),
    )
    record_test_pay_stub_year_to_date(stub, "65060.00", dict(zip(
        kinds, ("6900.00", "2340.00", "4033.72", "943.37"),
    )))
    db.session.commit()


def _out_of_the_fica_wages(monkeypatch):
    """Set the kind table's Social Security and Medicare entry for the kind to 0, for one case."""
    change_kind_entry(monkeypatch, PaycheckLineKindEnum.IMPUTED_INCOME, fica_wages=0)


class TestAFullyModeledYear:
    """No measured stub: the wages, the four wage boxes and the liability hold the 120.00."""

    def test_the_wages_and_the_tax_owed_hold_the_amount(self, seed_user):
        """5,000.00 a paycheck, 24 of them carrying 5.00 of the kind.

        Wages = 26 x 5,000.00 + 24 x 5.00 = 130,000.00 + 120.00 = 130,120.00,
        all modeled.  No pre-tax line, so box 1 = box 16 = box 3 = box 5 =
        130,120.00 (under the wage base).

        Federal taxable = 130,120.00 - 16,100.00 = 114,020.00:
            1,240.00 + 4,560.00 + 55,300.00 x 22% = 12,166.00
            + (114,020.00 - 105,700.00) x 24% = 8,320.00 x 24% = 1,996.80
            = 19,962.80
        NC = (130,120.00 - 12,750.00) x 3.99% = 117,370.00 x 3.99%
           = 4,683.063 -> 4,683.06

        Boxes 4 and 6 are the engine's own withholding, each paycheck's tax
        on its own wages, so they tie to boxes 3 and 5:
            box 4 = 24 x (5,005.00 x 6.2% = 310.31) + 2 x 310.00
                  = 7,447.44 + 620.00 = 8,067.44 = 130,120.00 x 6.2%
            box 6 = 24 x (5,005.00 x 1.45% = 72.5725 -> 72.57) + 2 x 72.50
                  = 1,741.68 + 145.00 = 1,886.68

        Summed by the gross, the wages and every wage box would read
        130,000.00 and the federal tax 19,934.00, while boxes 4 and 6 stayed
        the tax on 130,120.00.
        """
        _owner(seed_user, "5000.00")
        report = _report(seed_user)

        assert report.withholding.measured.wages == ZERO
        assert report.withholding.modeled.wages == Decimal("130120.00")
        assert report.withholding.total.wages == Decimal("130120.00")
        assert report.liability.annual_wage_income == Decimal("130120.00")
        assert report.liability.federal.taxable == Decimal("114020.00")
        assert report.liability.federal.liability == Decimal("19962.80")
        assert report.liability.state.taxable_base == Decimal("130120.00")
        assert report.liability.state.liability == Decimal("4683.06")
        wages = report.w2_preview.wages
        assert wages.box1_wages == Decimal("130120.00")
        assert wages.box16_state_wages == Decimal("130120.00")
        assert wages.box3_ss_wages == Decimal("130120.00")
        assert wages.box5_medicare_wages == Decimal("130120.00")
        assert report.w2_preview.withheld.box4_ss_withheld == Decimal("8067.44")
        assert report.w2_preview.withheld.box6_medicare_withheld == Decimal("1886.68")


class TestAYearWithAMeasuredStub:
    """The measured part is the stub's Gross Pay, the modeled part each paycheck's taxed gross."""

    def test_each_part_holds_its_own_share_of_the_amount(self, seed_user):
        """A stub dated 06-19 recording its year to date measures 13 paydays; 13 are modeled.

        Measured, 01-02 to 06-19: 13 paydays, 12 carrying the line (01-30
        skips it).  The stub's year-to-date Gross Pay counts the amount:
            13 x 5,000.00 + 12 x 5.00 = 65,000.00 + 60.00 = 65,060.00
        Modeled, 07-03 to 12-18: 13 paydays, 12 carrying it (07-31 skips):
            13 x 5,000.00 + 12 x 5.00 = 65,060.00
        Wages = 65,060.00 + 65,060.00 = 130,120.00 = box 1, and the
        liability's wage income.  Summed by the gross, the modeled part would
        read 65,000.00 and the wages 130,060.00: the measured part held its
        60.00 and the modeled part lost its own.

        The stub's withholding figures are made up and none is read here.
        """
        _measured_stub(_owner(seed_user, "5000.00"))
        report = _report(seed_user)

        assert report.withholding.measured_through == date(2026, 6, 19)
        assert report.withholding.measured.wages == Decimal("65060.00")
        assert report.withholding.modeled.wages == Decimal("65060.00")
        assert report.withholding.total.wages == Decimal("130120.00")
        assert report.liability.annual_wage_income == Decimal("130120.00")
        assert report.w2_preview.wages.box1_wages == Decimal("130120.00")
        assert report.w2_preview.wages.box16_state_wages == Decimal("130120.00")


class TestBoxThreeAtTheWageBase:
    """The amount is what carries the year's Social Security wages past the base."""

    def test_the_amount_carries_box_3_to_the_base(self, seed_user):
        """7,095.00 a paycheck: the gross stops under the base, the wages pass it.

        Gross = 26 x 7,095.00 = 184,470.00, under the 184,500.00 base.
        Wages = 184,470.00 + 24 x 5.00 = 184,590.00 = box 5.
        Box 3 = min(184,590.00, 184,500.00) = 184,500.00.

        Box 4 is the statutory maximum, 184,500.00 x 6.2% = 11,439.00: 23
        paychecks of 7,100.00 x 6.2% = 440.20 (10,124.60) and the two third
        paychecks' 7,095.00 x 6.2% = 439.89 (879.78) bring the year to
        177,490.00 of wages before 12-18, which is taxed only to the base,
        (184,500.00 - 177,490.00) x 6.2% = 7,010.00 x 6.2% = 434.62:
        10,124.60 + 879.78 + 434.62 = 11,439.00 = box 3 x 6.2%.
        Box 6 = 24 x (7,100.00 x 1.45% = 102.95) + 2 x (7,095.00 x 1.45% =
        102.8775 -> 102.88) = 2,470.80 + 205.76 = 2,676.56.

        Summed by the gross, box 3 = box 5 = 184,470.00, and box 4, the
        engine's tax on the wages that reached the base, would be 1.86 more
        than box 3 x 6.2% = 11,437.14.
        """
        _owner(seed_user, "7095.00")
        report = _report(seed_user)

        assert report.withholding.total.wages == Decimal("184590.00")
        assert report.w2_preview.wages.box5_medicare_wages == Decimal("184590.00")
        assert report.w2_preview.wages.box3_ss_wages == Decimal("184500.00")
        assert report.w2_preview.withheld.box4_ss_withheld == Decimal("11439.00")
        assert report.w2_preview.withheld.box6_medicare_withheld == Decimal("2676.56")


class TestTheWageBoxesReadTheKindTable:
    """Each W-2 wage box counts the kind as its column of the kind table says (task#5450).

    The year is added up by the paycheck's own arithmetic
    (``pay_totals_from_taxed_gross``).  Until task#5450 boxes 3 and 5 were
    the wages less the all-payroll-taxes lines, so the kind table's Social
    Security and Medicare entry for an earning was never read.  Each case
    takes the kind out of that column alone, as task#5280's kit did (trial
    ``t1``): boxes 3 and 5 lose it, boxes 1 and 16 keep it.
    """

    def test_a_modeled_year(self, seed_user, monkeypatch):
        """No measured stub: boxes 3 and 5 lose the year's 120.00, and boxes 4 and 6 tie to them.

        Wages = 130,120.00 still (the taxed gross holds the line, as a stub's
        Gross Pay does), and box 1 = box 16 = 130,120.00.
        Box 5 = box 3 = 130,120.00 - 24 x 5.00 = 130,000.00.
        Each paycheck is charged Social Security and Medicare on 5,000.00:
            box 4 = 26 x (5,000.00 x 6.2%  = 310.00) = 8,060.00 = 130,000.00 x 6.2%
            box 6 = 26 x (5,000.00 x 1.45% =  72.50) = 1,885.00 = 130,000.00 x 1.45%
        """
        _out_of_the_fica_wages(monkeypatch)
        _owner(seed_user, "5000.00")
        report = _report(seed_user)

        assert report.withholding.total.wages == Decimal("130120.00")
        wages = report.w2_preview.wages
        assert (wages.box1_wages, wages.box16_state_wages) == (
            Decimal("130120.00"), Decimal("130120.00"),
        )
        assert (wages.box3_ss_wages, wages.box5_medicare_wages) == (
            Decimal("130000.00"), Decimal("130000.00"),
        )
        assert report.w2_preview.withheld.box4_ss_withheld == Decimal("8060.00")
        assert report.w2_preview.withheld.box6_medicare_withheld == Decimal("1885.00")

    def test_a_year_with_a_measured_stub(self, seed_user, monkeypatch):
        """The modeled 60.00 leaves box 5, and the stub's stays, inside the Gross Pay it prints.

        Wages = 65,060.00 measured + 65,060.00 modeled = 130,120.00 = box 1.
        The modeled part knows its lines: 12 of its 13 paydays carry the 5.00,
        so its base is 65,060.00 - 60.00 = 65,000.00 and the Social Security
        and Medicare column puts none of the 60.00 back.  The measured part is
        the Gross Pay and the pre-tax deductions the stub prints for the year
        (step#7663): it prints no year to date for this line, so its 60.00 is
        wages like the rest of the 65,060.00.
        Box 5 = box 3 = 65,060.00 + 65,000.00 = 130,060.00.

        It was 130,000.00 until step#7663, which stopped modeling the elapsed
        paychecks' lines.  As the table ships the two agree, 130,120.00: the
        kind is wages in every column, so nothing is taken back out.
        """
        _out_of_the_fica_wages(monkeypatch)
        _measured_stub(_owner(seed_user, "5000.00"))
        report = _report(seed_user)

        assert report.withholding.measured.wages == Decimal("65060.00")
        wages = report.w2_preview.wages
        assert wages.box1_wages == Decimal("130120.00")
        assert (wages.box3_ss_wages, wages.box5_medicare_wages) == (
            Decimal("130060.00"), Decimal("130060.00"),
        )


def _income_tax_figures(report) -> dict[str, Decimal]:
    """The Taxes tab's figures the income-tax wage makes, and boxes 3 and 5, which it does not."""
    wages = report.w2_preview.wages
    withheld = report.w2_preview.withheld
    return {
        "wages": report.withholding.total.wages,
        "box 1": wages.box1_wages,
        "box 16": wages.box16_state_wages,
        "box 2": withheld.box2_federal,
        "box 17": withheld.box17_state_withheld,
        "federal taxable": report.liability.federal.taxable,
        "federal liability": report.liability.federal.liability,
        "state liability": report.liability.state.liability,
        "box 3": wages.box3_ss_wages,
        "box 5": wages.box5_medicare_wages,
    }


class TestTheIncomeTaxWageHasOneSpelling:
    """Federal, state, box 1 and the liability read one income-tax wage (task#5500).

    The income-tax column of the kind table makes the taxed gross and the
    pre-tax deductions, and the income-tax wage is their difference, so a
    change to that column moves every figure that reads them together.
    Until task#5500 the taxed gross summed the kinds of that column taken
    off the table when it loaded, so the year's wages, federal withholding
    and the liability kept an amount box 1 and state withholding left out.
    """

    def test_the_kinds_income_tax_entry_moves_every_figure_that_reads_it(
        self, seed_user, monkeypatch,
    ):
        """The kind's income-tax entry 1 -> 0: each income-tax figure loses the 120.00.

        Fully modeled, 5,000.00 a paycheck, 24 of the 26 carrying 5.00.  As
        the table ships, the figures are :class:`TestAFullyModeledYear`'s,
        with the two withholding boxes worked out a paycheck at a time
        (2026, single, a blank W-4 and no NC-4)::

            federal a paycheck   5,005.00 x 26 = 130,130.00 - 16,100.00 = 114,030.00
                                 1,240.00 + 4,560.00 + 12,166.00
                                 + 8,330.00 x 24% = 19,965.20 / 26 = 767.8923 -> 767.89
                                 5,000.00: 113,900.00, + 8,200.00 x 24%
                                 = 19,934.00 / 26 = 766.6923 -> 766.69
            box 2                24 x 767.89 + 2 x 766.69 = 18,429.36 + 1,533.38 = 19,962.74
            state a paycheck     (130,130.00 - 12,750.00) x 4.09% = 4,800.842
                                 / 26 = 184.6478 -> 185.00
                                 5,000.00: (130,000.00 - 12,750.00) x 4.09%
                                 = 4,795.525 / 26 = 184.4433 -> 184.00
            box 17               24 x 185.00 + 2 x 184.00 = 4,808.00

        With the entry 0, no paycheck's income-tax wage holds the 5.00:
        26 paychecks of 766.69 and 184.00, so box 2 = 19,933.94 and box 17 =
        4,784.00.  The wages, boxes 1 and 16 and the liability's wage are
        130,000.00; federal taxable 130,000.00 - 16,100.00 = 113,900.00,
        liability 17,966.00 + 8,200.00 x 24% = 19,934.00; state
        (130,000.00 - 12,750.00) x 3.99% = 4,678.275 -> 4,678.28.  Boxes 3
        and 5 read the Social Security and Medicare column, which still counts
        the 120.00: 130,120.00.
        """
        _owner(seed_user, "5000.00")
        before = _income_tax_figures(_report(seed_user))
        change_kind_entry(monkeypatch, PaycheckLineKindEnum.IMPUTED_INCOME, income_tax_wage=0)
        after = _income_tax_figures(_report(seed_user))

        assert before == {
            "wages": Decimal("130120.00"),
            "box 1": Decimal("130120.00"),
            "box 16": Decimal("130120.00"),
            "box 2": Decimal("19962.74"),
            "box 17": Decimal("4808.00"),
            "federal taxable": Decimal("114020.00"),
            "federal liability": Decimal("19962.80"),
            "state liability": Decimal("4683.06"),
            "box 3": Decimal("130120.00"),
            "box 5": Decimal("130120.00"),
        }
        assert after == {
            "wages": Decimal("130000.00"),
            "box 1": Decimal("130000.00"),
            "box 16": Decimal("130000.00"),
            "box 2": Decimal("19933.94"),
            "box 17": Decimal("4784.00"),
            "federal taxable": Decimal("113900.00"),
            "federal liability": Decimal("19934.00"),
            "state liability": Decimal("4678.28"),
            "box 3": Decimal("130120.00"),
            "box 5": Decimal("130120.00"),
        }
