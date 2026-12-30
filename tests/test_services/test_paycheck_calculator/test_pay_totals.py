"""What a paycheck adds up to: the one function that adds one up (ruling#5263, step#2638).

:func:`app.services.paycheck_calculator._breakdown.pay_totals` is what the
paycheck the engine prices, a pay stub and each earlier payday of the year
read, and :func:`~app.services.paycheck_calculator._breakdown.pay_totals_from_taxed_gross`
the Taxes tab's year.  These cases give it lines of every kind by hand and
check each figure against arithmetic written out beside it.  Since task#5450
each wage and the deposit read their own column of the kind table, which
:class:`TestEachFigureReadsItsColumn` changes one entry at a time, and since
task#5500 the taxed gross and the pre-tax deductions are the income-tax
column's two sides (:class:`TestTheIncomeTaxWageHasOneSpelling`).
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.services import paycheck_line_kinds
from app.services.paycheck_calculator import (
    DeductionBreakdown,
    Earnings,
    PricedLine,
    added_pay,
    pay_totals,
    pay_totals_from_taxed_gross,
)
from tests._kind_table import change_kind_entry


def _line(kind: PaycheckLineKindEnum, amount: str) -> PricedLine:
    """A priced line of *kind* worth *amount*."""
    return PricedLine(
        name=kind.value, amount=Decimal(amount),
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(kind),
    )


def _every_kind() -> tuple[PricedLine, ...]:
    """One line of each kind, built inside a test: the kind ids need the app's reference cache."""
    return (
        _line(PaycheckLineKindEnum.TAXABLE_EARNING, "45.00"),
        _line(PaycheckLineKindEnum.IMPUTED_INCOME, "5.00"),
        _line(PaycheckLineKindEnum.PRE_FICA_DEDUCTION, "150.00"),
        _line(PaycheckLineKindEnum.PRE_TAX_DEDUCTION, "180.00"),
        _line(PaycheckLineKindEnum.POST_TAX_DEDUCTION, "25.00"),
        _line(PaycheckLineKindEnum.AFTER_TAX_EARNING, "12.50"),
    )


class TestPayTotals:
    """Each figure of a paycheck with one line of every kind."""

    def test_each_figure_of_a_paycheck_with_every_kind(self):
        """Base pay 3,000.00 and one line of each kind.

        gross          = 3,000.00 + 45.00                      = 3,045.00
        taxed_gross    = 3,045.00 + 5.00                       = 3,050.00
        not_paid       = 3,050.00 - 3,045.00                   =     5.00
        pre_tax        = 150.00 + 180.00                       =   330.00
        pre_fica       = 150.00
        post_tax       = 25.00
        after_tax      = 12.50
        fica_wages     = 3,050.00 - 150.00                     = 2,900.00
        taxable_wages  = 3,050.00 - 330.00                     = 2,720.00
        net(500.00)    = 3,045.00 - 330.00 - 500.00 - 25.00 + 12.50 = 2,202.50

        The 5.00 taxed and not paid (step#2638) is in the taxed gross and
        both wages, and not the gross: the gross is the money paid
        (ruling#5262) and the net starts from it, so the 5.00 moves the
        deposit only through the taxes it raises, which *taxes* stands for.
        """
        totals = pay_totals(Decimal("3000.00"), _every_kind())
        assert totals.gross == Decimal("3045.00")
        assert totals.taxed_gross == Decimal("3050.00")
        assert totals.not_paid == Decimal("5.00")
        assert totals.pre_tax == Decimal("330.00")
        assert totals.pre_fica == Decimal("150.00")
        assert totals.post_tax == Decimal("25.00")
        assert totals.after_tax == Decimal("12.50")
        assert totals.fica_wages == Decimal("2900.00")
        assert totals.taxable_wages == Decimal("2720.00")
        assert totals.net(Decimal("500.00")) == Decimal("2202.50")

    def test_two_lines_of_a_kind_add(self):
        """Two taxable earnings both join the gross: 2,000.00 + 45.00 + 60.00 = 2,105.00."""
        totals = pay_totals(Decimal("2000.00"), (
            _line(PaycheckLineKindEnum.TAXABLE_EARNING, "45.00"),
            _line(PaycheckLineKindEnum.TAXABLE_EARNING, "60.00"),
        ))
        assert totals.gross == Decimal("2105.00")
        assert totals.net(Decimal("0.00")) == Decimal("2105.00")

    def test_the_two_wages_floor_at_zero(self):
        """Deductions above the gross leave both taxed wages at 0.00, and the net goes below it.

        gross 100.00; pre_fica 150.00 and pre_tax 150.00 + 50.00 = 200.00
        fica_wages    = max(100.00 - 150.00, 0) = 0.00
        taxable_wages = max(100.00 - 200.00, 0) = 0.00
        net(0.00)     = 100.00 - 200.00         = -100.00
        """
        totals = pay_totals(Decimal("100.00"), (
            _line(PaycheckLineKindEnum.PRE_FICA_DEDUCTION, "150.00"),
            _line(PaycheckLineKindEnum.PRE_TAX_DEDUCTION, "50.00"),
        ))
        assert totals.fica_wages == Decimal("0.00")
        assert totals.taxable_wages == Decimal("0.00")
        assert totals.net(Decimal("0.00")) == Decimal("-100.00")

    def test_no_lines_is_the_base_pay(self):
        """Base pay alone is the gross, the taxed gross, both wages and the net before tax.

        Nothing is taxed and not paid: 2,884.62 - 2,884.62 = 0.00.
        """
        totals = pay_totals(Decimal("2884.62"), ())
        assert (
            totals.gross, totals.taxed_gross, totals.fica_wages, totals.taxable_wages,
        ) == (
            Decimal("2884.62"), Decimal("2884.62"), Decimal("2884.62"), Decimal("2884.62"),
        )
        assert totals.net(Decimal("0.00")) == Decimal("2884.62")
        assert totals.not_paid == Decimal("0.00")


class TestNotPaid:
    """What is taxed and never paid: the one figure the salary pages show beside the gross.

    ``PayTotals.not_paid`` (step#2638), which the pay stub door's words and
    a priced paycheck's ``Earnings.total_not_paid`` both read.
    """

    def test_two_amounts_taxed_and_not_paid_add_and_no_other_kind_joins(self):
        """4.14 + 1.86 taxed and not paid, beside a line of every other kind: 6.00.

        gross       = 3,000.00 + 45.00            = 3,045.00 (the taxable earning)
        taxed_gross = 3,045.00 + 4.14 + 1.86      = 3,051.00
        not_paid    = 3,051.00 - 3,045.00         =     6.00
        The taxable earning is paid, the deductions leave, the after-tax
        earning is paid untaxed: none of them is taxed and not paid.
        """
        others = tuple(
            line for line in _every_kind()
            if line.paycheck_line_kind_id
            != ref_cache.paycheck_line_kind_id(PaycheckLineKindEnum.IMPUTED_INCOME)
        )
        totals = pay_totals(Decimal("3000.00"), (
            *others,
            _line(PaycheckLineKindEnum.IMPUTED_INCOME, "4.14"),
            _line(PaycheckLineKindEnum.IMPUTED_INCOME, "1.86"),
        ))
        assert totals.not_paid == Decimal("6.00")

    def test_a_priced_paycheck_reads_it_off_its_own_lines(self):
        """A paycheck's ``total_not_paid`` is its base pay's and lines' ``not_paid``: 4.14.

        Base 3,631.70 and the developer's own 4.14 (step#2638's spec), beside
        a 45.00 taxable earning: gross 3,676.70, the taxed gross 3,680.84, so
        3,680.84 - 3,676.70 = 4.14.  The gross the paycheck carries stays
        the money paid (ruling#5262).
        """
        lines = (
            _line(PaycheckLineKindEnum.TAXABLE_EARNING, "45.00"),
            _line(PaycheckLineKindEnum.IMPUTED_INCOME, "4.14"),
        )
        earnings = Earnings(
            annual_salary=Decimal("94424.20"), base_biweekly=Decimal("3631.70"),
            gross_biweekly=Decimal("3676.70"), lines=lines,
        )
        assert earnings.total_not_paid == Decimal("4.14")
        assert earnings.total_not_paid == pay_totals(Decimal("3631.70"), lines).not_paid


#: The withholding every net below is taken at.
_TAXES = Decimal("500.00")

#: Each column of the kind table, and the figure that reads it.
_FIGURE_OF_COLUMN = {
    "fica_wages": lambda totals: totals.fica_wages,
    "income_tax_wage": lambda totals: totals.taxable_wages,
    "deposit": lambda totals: totals.net(_TAXES),
}


def _figures(totals) -> dict[str, Decimal]:
    """The three figures the kind table's three columns make, keyed by column."""
    return {column: figure(totals) for column, figure in _FIGURE_OF_COLUMN.items()}


class TestEachFigureReadsItsColumn:
    """A kind counts in each wage and in the deposit exactly as its table entry says (task#5450).

    Until task#5450 both wages started from the taxed gross, the kinds the
    INCOME-TAX column adds, so the table's Social Security and Medicare
    entry for an earning was never read: taking the "Taxed, not paid to you"
    kind out of that column left every paycheck charged both taxes on it
    (task#5280's kit, trial ``t1``).  Each case changes one entry of the
    table (``EFFECTS``) and sees that column's figure move by the change
    times the kind's line, and the other two not move.  The set of kinds the
    gross reads was read off the table when it loaded, so a changed entry
    does not move the gross; the taxed gross and the pre-tax deductions read
    the income-tax column (:class:`TestTheIncomeTaxWageHasOneSpelling`).
    """

    def test_the_trials_change_takes_the_amount_out_of_the_fica_wages_alone(self, monkeypatch):
        """The kind's Social Security and Medicare entry 1 -> 0: those wages lose its 5.00.

        The lines of :func:`_every_kind` on base pay 3,000.00:

            fica_wages     3,000.00 + 45.00 + 5.00 - 150.00 = 2,900.00
                           -> with the kind's entry 0:  3,000.00 + 45.00 - 150.00 = 2,895.00
            taxable_wages  3,000.00 + 45.00 + 5.00 - 150.00 - 180.00 = 2,720.00, unchanged
            net(500.00)    3,000.00 + 45.00 - 150.00 - 180.00 - 25.00 + 12.50 - 500.00
                           = 2,202.50, unchanged
        """
        kind = PaycheckLineKindEnum.IMPUTED_INCOME
        change_kind_entry(monkeypatch, kind, fica_wages=0)
        totals = pay_totals(Decimal("3000.00"), _every_kind())
        assert _figures(totals) == {
            "fica_wages": Decimal("2895.00"),
            "income_tax_wage": Decimal("2720.00"),
            "deposit": Decimal("2202.50"),
        }

    @pytest.mark.parametrize("column", tuple(_FIGURE_OF_COLUMN))
    @pytest.mark.parametrize("kind", tuple(PaycheckLineKindEnum))
    def test_one_entry_moves_its_own_figure_by_the_kinds_line(self, monkeypatch, kind, column):
        """Every kind and every column: the entry changes, and only its figure follows.

        A non-zero entry becomes 0, and a 0 becomes the kind's own side: -1
        for a deduction, 1 for an earning.  With base pay 3,000.00 and the
        lines of :func:`_every_kind` no figure reaches its floor, so the
        figure moves by exactly ``(new entry - old entry) x the kind's line``:
        a 180.00 "Pre-tax, income tax only" line's 0 in the Social Security
        and Medicare column becoming -1 takes 2,900.00 to 2,720.00, say, and
        leaves 2,720.00 and 2,202.50 where they were.
        """
        lines = _every_kind()
        amount = next(
            line.amount for line in lines
            if line.paycheck_line_kind_id == ref_cache.paycheck_line_kind_id(kind)
        )
        before = _figures(pay_totals(Decimal("3000.00"), lines))
        old = getattr(paycheck_line_kinds.EFFECTS[kind], column)
        new = 0 if old != 0 else (-1 if kind in paycheck_line_kinds.DEDUCTION_KINDS else 1)
        change_kind_entry(monkeypatch, kind, **{column: new})
        after = _figures(pay_totals(Decimal("3000.00"), lines))
        assert after == {
            **before, column: before[column] + (new - old) * amount,
        }


#: The lines of :func:`_every_kind` on base pay 3,000.00, with one kind's
#: income-tax entry changed as :meth:`TestEachFigureReadsItsColumn
#: .test_one_entry_moves_its_own_figure_by_the_kinds_line` changes it, and the
#: taxed gross, pre-tax deductions and income-tax wage that make; as the table
#: ships they are 3,050.00, 330.00 and 2,720.00.
_INCOME_TAX_WAGE_WITH_ONE_ENTRY_CHANGED = {
    # 1 -> 0: the 45.00 leaves the taxed gross.  3,050.00 - 45.00 = 3,005.00
    PaycheckLineKindEnum.TAXABLE_EARNING: ("3005.00", "330.00", "2675.00"),
    # 1 -> 0: the 5.00 leaves it.  3,050.00 - 5.00 = 3,045.00
    PaycheckLineKindEnum.IMPUTED_INCOME: ("3045.00", "330.00", "2715.00"),
    # -1 -> 0: the 150.00 leaves the pre-tax deductions.  330.00 - 150.00 = 180.00
    PaycheckLineKindEnum.PRE_FICA_DEDUCTION: ("3050.00", "180.00", "2870.00"),
    # -1 -> 0: the 180.00 leaves them.  330.00 - 180.00 = 150.00
    PaycheckLineKindEnum.PRE_TAX_DEDUCTION: ("3050.00", "150.00", "2900.00"),
    # 0 -> -1: the 25.00 joins them.  330.00 + 25.00 = 355.00
    PaycheckLineKindEnum.POST_TAX_DEDUCTION: ("3050.00", "355.00", "2695.00"),
    # 0 -> 1: the 12.50 joins the taxed gross.  3,050.00 + 12.50 = 3,062.50
    PaycheckLineKindEnum.AFTER_TAX_EARNING: ("3062.50", "330.00", "2732.50"),
}


class TestTheIncomeTaxWageHasOneSpelling:
    """The taxed gross and the pre-tax deductions are the income-tax column's sides (task#5500).

    Federal withholding and the liability read the two, state withholding
    and W-2 box 1 the wage, so the wage must be the one less the other under
    any table.  Until task#5500 the two summed sets of kinds taken off the
    table when it loaded, while the wage read the column itself: a changed
    entry moved the wage and neither of them.
    """

    @pytest.mark.parametrize("kind", tuple(PaycheckLineKindEnum))
    def test_one_entry_moves_the_taxed_gross_the_pre_tax_deductions_and_the_wage(
        self, monkeypatch, kind,
    ):
        """Every kind's income-tax entry changed: :data:`_INCOME_TAX_WAGE_WITH_ONE_ENTRY_CHANGED`.

        The wage is the taxed gross less the pre-tax deductions in every row
        (none reaches its floor), and the deductions' own pre-tax total, the
        cockpit's figure, is the same pre-tax deductions.
        """
        old = paycheck_line_kinds.EFFECTS[kind].income_tax_wage
        new = 0 if old != 0 else (-1 if kind in paycheck_line_kinds.DEDUCTION_KINDS else 1)
        change_kind_entry(monkeypatch, kind, income_tax_wage=new)
        lines = _every_kind()
        totals = pay_totals(Decimal("3000.00"), lines)
        taxed_gross, pre_tax, wage = _INCOME_TAX_WAGE_WITH_ONE_ENTRY_CHANGED[kind]
        assert (totals.taxed_gross, totals.pre_tax, totals.taxable_wages) == (
            Decimal(taxed_gross), Decimal(pre_tax), Decimal(wage),
        )
        assert DeductionBreakdown(lines).total_pre_tax == Decimal(pre_tax)


class TestTheTaxesTabsYear:
    """Pay known by its taxed gross is added up by the same arithmetic (task#5450)."""

    def test_a_taxed_gross_and_its_lines_make_the_paychecks_figures(self):
        """The taxed gross 3,050.00 and the lines of every kind: the base pay is 3,000.00 again.

        base_pay  3,050.00 - 45.00 - 5.00 = 3,000.00 (the taxed-gross earnings
        taken back out), so every figure is
        :meth:`TestPayTotals.test_each_figure_of_a_paycheck_with_every_kind`'s:
        taxed gross 3,050.00, fica wages 2,900.00, taxable wages 2,720.00.
        """
        totals = pay_totals_from_taxed_gross(Decimal("3050.00"), _every_kind())
        assert totals.base_pay == Decimal("3000.00")
        assert totals.taxed_gross == Decimal("3050.00")
        assert totals.fica_wages == Decimal("2900.00")
        assert totals.taxable_wages == Decimal("2720.00")
        assert totals.pre_tax == Decimal("330.00")

    def test_its_wages_read_their_columns_too(self, monkeypatch):
        """The trial's change to the table: its Social Security and Medicare wages lose 5.00.

        The taxed gross 3,050.00 still holds the 5.00 (a stub's Gross Pay
        prints it); taken back out with the other taxed-gross earning, the
        base is 3,000.00, and the Social Security and Medicare column puts
        back the 45.00 and not the 5.00: 3,000.00 + 45.00 - 150.00 = 2,895.00.
        The income-tax column puts back both: 2,720.00.
        """
        kind = PaycheckLineKindEnum.IMPUTED_INCOME
        change_kind_entry(monkeypatch, kind, fica_wages=0)
        totals = pay_totals_from_taxed_gross(Decimal("3050.00"), _every_kind())
        assert totals.fica_wages == Decimal("2895.00")
        assert totals.taxable_wages == Decimal("2720.00")


class TestSeveralPartsAddedUp:
    """The pay of several spans or jobs is added as one paycheck's would be (step#7663)."""

    def test_every_figure_is_the_parts_added(self):
        """A stub's year to date and a later paycheck with one line of each kind.

        The first part is a taxed gross of 10,000.00 with 300.00 "all payroll
        taxes" and 400.00 "income tax only"; the second is
        :meth:`TestPayTotals.test_each_figure_of_a_paycheck_with_every_kind`'s.

            base pay       10,000.00 + 3,000.00              = 13,000.00
            taxed gross    10,000.00 + 3,050.00              = 13,050.00
            pre-tax        700.00 + 330.00                   =  1,030.00
            pre-FICA       300.00 + 150.00                   =    450.00
            fica wages     13,050.00 - 450.00                = 12,600.00
            taxable wages  13,050.00 - 1,030.00              = 12,020.00
        """
        year = added_pay((
            pay_totals_from_taxed_gross(Decimal("10000.00"), (
                _line(PaycheckLineKindEnum.PRE_FICA_DEDUCTION, "300.00"),
                _line(PaycheckLineKindEnum.PRE_TAX_DEDUCTION, "400.00"),
            )),
            pay_totals(Decimal("3000.00"), _every_kind()),
        ))
        assert year.base_pay == Decimal("13000.00")
        assert year.taxed_gross == Decimal("13050.00")
        assert year.pre_tax == Decimal("1030.00")
        assert year.pre_fica == Decimal("450.00")
        assert year.fica_wages == Decimal("12600.00")
        assert year.taxable_wages == Decimal("12020.00")

    def test_the_wages_floor_once_over_the_whole(self):
        """A part whose deductions pass its pay takes the rest off the other part's.

        100.00 less 150.00, and 1,000.00: 1,100.00 - 150.00 = 950.00 of wages.
        Each floored by itself they would be 0.00 + 1,000.00 = 1,000.00.
        """
        year = added_pay((
            pay_totals(Decimal("100.00"), (
                _line(PaycheckLineKindEnum.PRE_FICA_DEDUCTION, "150.00"),
            )),
            pay_totals(Decimal("1000.00"), ()),
        ))
        assert (year.taxable_wages, year.fica_wages) == (Decimal("950.00"), Decimal("950.00"))

    def test_no_part_at_all_is_no_pay(self):
        """Nothing to add: every figure is 0.00, a year no stub measures."""
        year = added_pay(())
        assert (year.taxed_gross, year.pre_tax, year.taxable_wages) == (
            Decimal("0"), Decimal("0"), Decimal("0"),
        )
