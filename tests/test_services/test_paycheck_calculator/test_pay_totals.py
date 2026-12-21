"""What a paycheck adds up to: the one function that adds one up (ruling#5263, step#2638).

:func:`app.services.paycheck_calculator._breakdown.pay_totals` is what the
paycheck the engine prices, a pay stub and each earlier payday of the year
read.  These cases give it lines of every kind by hand and check each figure
against arithmetic written out beside it.
"""

from decimal import Decimal

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.services.paycheck_calculator import PricedLine, pay_totals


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

    def test_each_figure_of_a_paycheck_with_every_kind(
        self, app,  # pylint: disable=unused-argument
    ):
        """Base pay 3,000.00 and one line of each kind.

        Pylint: ``unused-argument`` -- ``app`` is asked for the reference
        cache the kind ids are read from.

        gross          = 3,000.00 + 45.00                      = 3,045.00
        taxed_gross    = 3,045.00 + 5.00                       = 3,050.00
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
