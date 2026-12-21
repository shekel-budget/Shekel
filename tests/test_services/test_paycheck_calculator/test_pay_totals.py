"""What a paycheck adds up to: the one function that adds one up (ruling#5263, step#2638).

:func:`app.services.paycheck_calculator._breakdown.pay_totals` is what the
paycheck the engine prices, a pay stub and each earlier payday of the year
read.  These cases give it lines of every kind by hand and check each figure
against arithmetic written out beside it.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.services.paycheck_calculator import Earnings, PricedLine, pay_totals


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

    def test_each_figure_of_a_paycheck_with_every_kind(  # pylint: disable=unused-argument
        self, app,
    ):
        """Base pay 3,000.00 and one line of each kind.

        Pylint: ``unused-argument`` -- ``app`` is asked for the reference
        cache the kind ids are read from.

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

    def test_two_lines_of_a_kind_add(self, app):  # pylint: disable=unused-argument
        """Two taxable earnings both join the gross: 2,000.00 + 45.00 + 60.00 = 2,105.00.

        Pylint: ``unused-argument`` -- ``app`` is asked for the reference
        cache the kind ids are read from.
        """
        totals = pay_totals(Decimal("2000.00"), (
            _line(PaycheckLineKindEnum.TAXABLE_EARNING, "45.00"),
            _line(PaycheckLineKindEnum.TAXABLE_EARNING, "60.00"),
        ))
        assert totals.gross == Decimal("2105.00")
        assert totals.net(Decimal("0.00")) == Decimal("2105.00")

    def test_the_two_wages_floor_at_zero(self, app):  # pylint: disable=unused-argument
        """Deductions above the gross leave both taxed wages at 0.00, and the net goes below it.

        Pylint: ``unused-argument`` -- ``app`` is asked for the reference
        cache the kind ids are read from.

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

    def test_no_lines_is_the_base_pay(self, app):  # pylint: disable=unused-argument
        """Base pay alone is the gross, the taxed gross, both wages and the net before tax.

        Nothing is taxed and not paid: 2,884.62 - 2,884.62 = 0.00.

        Pylint: ``unused-argument`` -- ``app`` is asked for the reference
        cache the kind ids are read from.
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

    def test_two_amounts_taxed_and_not_paid_add_and_no_other_kind_joins(  # pylint: disable=unused-argument
        self, app,
    ):
        """4.14 + 1.86 taxed and not paid, beside a line of every other kind: 6.00.

        Pylint: ``unused-argument`` -- ``app`` is asked for the reference
        cache the kind ids are read from.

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

    def test_a_priced_paycheck_reads_it_off_its_own_lines(  # pylint: disable=unused-argument
        self, app,
    ):
        """A paycheck's ``total_not_paid`` is its base pay's and lines' ``not_paid``: 4.14.

        Pylint: ``unused-argument`` -- ``app`` is asked for the reference
        cache the kind ids are read from.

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
