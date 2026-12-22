"""The salary cockpit states what is taxed and never paid beside the gross (step#2638).

**ruling#5262**: "Gross stays $3,631.70, with '+ $4.14 taxed, not paid'
beside it so you can match it to the stub.  Take-home stays 70.8%."  The
cockpit's producers (:mod:`app.services.salary_cockpit_service`) hand the
hero's Gross chip and the "Where this paycheck goes" card the amount
(``not_paid`` and ``not_paid_total``, each a paycheck's
:attr:`~app.services.paycheck_calculator.Earnings.total_not_paid`), and the
"Lines this paycheck" card the kind's own group.  The gross, take-home and
the bar's four slices are what they were.

Each breakdown here is built as the engine builds one
(:func:`~app.services.paycheck_calculator._pricing.calculate_paycheck`'s
last step): the gross, the taxable wage and the net are
:func:`~app.services.paycheck_calculator.pay_totals`' answer for the base pay
and lines, so no case can hand in a taxable figure its lines do not make.
Only the taxes are typed, and only their total is read.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import PaycheckLineKindEnum
from app.services import salary_cockpit_service as svc
from app.services.pay_calendar import DerivedPeriod, PayCadence
from app.services.pay_rhythm import FixedDays
from app.services.paycheck_calculator import (
    Earnings,
    PaycheckBreakdown,
    PeriodInfo,
    PricedLine,
    TaxLines,
    pay_totals,
)
from tests._kind_table import change_kind_entry
from tests._tax_configs import own_year_rules

#: The paycheck every case prices: a Monday payday in June 2026.
_PAYDAY = date(2026, 6, 1)
#: A day before it, so the "next" chips look past it.
_TODAY = date(2026, 5, 29)
_BIWEEKLY = PayCadence(FixedDays(14))
_PERIOD = DerivedPeriod(
    period_id=1, period_index=0, start_date=_PAYDAY, end_date=date(2026, 6, 14),
    end_is_projected=False,
)


def _line(kind: PaycheckLineKindEnum, name: str, amount: str) -> PricedLine:
    """A line of *kind* priced at *amount*."""
    return PricedLine(
        name=name, amount=Decimal(amount),
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(kind),
    )


def _breakdown(base: str, lines: tuple[PricedLine, ...], taxes: str) -> PaycheckBreakdown:
    """The paycheck *base* pay and *lines* make, with *taxes* withheld, as the engine assembles it.

    The yearly salary is the base pay times 26, the biweekly count.  The
    taxes are put on the state line; the cockpit reads their total alone.
    """
    totals = pay_totals(Decimal(base), lines)
    withheld = Decimal(taxes)
    return PaycheckBreakdown(
        period=PeriodInfo(_PAYDAY, _PERIOD.period_id, cadence=_BIWEEKLY),
        earnings=Earnings(
            Decimal(base) * 26, Decimal(base), totals.gross,
            totals.taxable_wages, totals.net(withheld), lines=lines,
        ),
        taxes=TaxLines(state=withheld, rules=own_year_rules(_PAYDAY.year)),
    )


def _developers_paycheck() -> PaycheckBreakdown:
    """The developer's paycheck (step#2638's spec): base 3,631.70, 4.14 imputed, net 2,572.34.

    Taxes 1,059.36, so the net is 3,631.70 - 1,059.36 = 2,572.34, the
    deposit the ruling's question names.  The stub prints 3,631.70 + 4.14 =
    3,635.84 as its Gross Pay.
    """
    return _breakdown(
        "3631.70",
        (_line(PaycheckLineKindEnum.IMPUTED_INCOME, "Imputed Income", "4.14"),),
        "1059.36",
    )


def _a_paycheck_with_deductions(*, imputed: bool) -> PaycheckBreakdown:
    """Base 2,000.00, 200.00 pre-tax, 100.00 post-tax, 300.00 taxes; 4.14 imputed if asked."""
    lines = (
        *((_line(PaycheckLineKindEnum.IMPUTED_INCOME, "Imputed Income", "4.14"),)
          if imputed else ()),
        _line(PaycheckLineKindEnum.PRE_TAX_DEDUCTION, "401k", "200.00"),
        _line(PaycheckLineKindEnum.POST_TAX_DEDUCTION, "Roth", "100.00"),
    )
    return _breakdown("2000.00", lines, "300.00")


class TestTheGrossChip:
    """``build_chips``: the Gross chip's figure and what is stated beside it."""

    def test_the_gross_stays_the_money_paid_and_the_amount_sits_beside_it(self):
        """Gross 3,631.70, beside it 4.14; take-home off the gross, 70.8%.

        ruling#5262's own figures.  The chip's gross is the money paid, not
        the stub's 3,635.84, and take-home reads off it:
        2,572.34 / 3,631.70 x 100 = 70.8302...%, "Take-home stays 70.8%"
        (it would read 2,572.34 / 3,635.84 x 100 = 70.7495...%, 70.7%, off
        the stub's gross).
        """
        paycheck = _developers_paycheck()
        chips = svc.build_chips([(_PERIOD, paycheck)], paycheck, _TODAY)
        assert chips["gross"] == Decimal("3631.70")
        assert chips["not_paid"] == Decimal("4.14")
        assert chips["take_home_rate_pct"] == (
            Decimal("2572.34") / Decimal("3631.70") * Decimal("100")
        )
        assert chips["take_home_rate_pct"].quantize(Decimal("0.1")) == Decimal("70.8")

    def test_a_paycheck_with_none_states_nothing(self):
        """No line of the kind: ``not_paid`` is 0.00, so the chip shows its gross alone."""
        paycheck = _a_paycheck_with_deductions(imputed=False)
        chips = svc.build_chips([(_PERIOD, paycheck)], paycheck, _TODAY)
        assert chips["gross"] == Decimal("2000.00")
        assert chips["not_paid"] == Decimal("0.00")


class TestTheCompositionCard:
    """``build_composition``: the footer's line adds up, and the bar does not move."""

    def test_the_footer_adds_up_with_the_amount_beside_the_gross(self):
        """Gross 2,000.00 + 4.14 taxed, not paid - 200.00 pre-tax = 1,804.14 taxable.

        The taxable wage starts from the taxed gross, 2,000.00 + 4.14 =
        2,004.14, so the footer's taxable figure adds up only with the 4.14
        stated beside the gross.
        """
        comp = svc.build_composition(_a_paycheck_with_deductions(imputed=True))
        assert comp["gross"] == Decimal("2000.00")
        assert comp["not_paid_total"] == Decimal("4.14")
        assert comp["pre_tax_total"] == Decimal("200.00")
        assert comp["taxable"] == Decimal("1804.14")
        assert comp["taxable"] == comp["gross"] + comp["not_paid_total"] - comp["pre_tax_total"]

    def test_the_bar_and_the_net_are_what_they_are_without_it(self):
        """The four slices and the net match the same paycheck with no such line.

        net = 2,000.00 - 200.00 - 300.00 - 100.00 = 1,400.00 either way (the
        4.14's own tax is inside the 300.00 typed here).  Of gross 2,000.00:
        net 1,400.00 -> 70.0, pre-tax 200.00 -> 10.0, taxes 300.00 -> 15.0,
        post-tax 100.00 -> 5.0.  No segment holds the 4.14 (ruling#5262).
        """
        with_it = svc.build_composition(_a_paycheck_with_deductions(imputed=True))
        without = svc.build_composition(_a_paycheck_with_deductions(imputed=False))
        slices = ("net", "kept_from_gross", "pct_net", "pct_pre_tax", "pct_taxes", "pct_post_tax")
        assert [with_it[key] for key in slices] == [
            Decimal("1400.00"), Decimal("1400.00"),
            Decimal("70.0"), Decimal("10.0"), Decimal("15.0"), Decimal("5.0"),
        ]
        assert [without[key] for key in slices] == [with_it[key] for key in slices]
        assert without["not_paid_total"] == Decimal("0.00")
        assert without["taxable"] == Decimal("1800.00")  # 2,000.00 - 200.00

    def test_its_figures_follow_the_kind_tables_income_tax_column(self, monkeypatch):
        """The kind's income-tax entry 1 -> 0: nothing is taxed and not paid; the footer adds up.

        task#5500: the taxed gross and the pre-tax deductions are the
        income-tax column's additions and subtractions, and the taxable wage
        is their difference, so the amount stated beside the gross is the
        part of the income-tax wage that is never paid.  With the 4.14 out of
        that column::

            taxable        2,000.00 - 200.00            = 1,800.00
            not paid       2,000.00 - 2,000.00          =     0.00
            footer         2,000.00 + 0.00 - 200.00     = 1,800.00

        The Gross chip states nothing beside the gross either.  Until
        task#5500 the taxed gross summed the column's kinds taken off the
        table when it loaded: the card still stated 4.14 beside a taxable
        wage that left it out, 2,000.00 + 4.14 - 200.00 = 1,804.14 against
        1,800.00.
        """
        change_kind_entry(monkeypatch, PaycheckLineKindEnum.IMPUTED_INCOME, income_tax_wage=0)
        paycheck = _a_paycheck_with_deductions(imputed=True)
        comp = svc.build_composition(paycheck)
        assert (comp["gross"], comp["not_paid_total"], comp["pre_tax_total"], comp["taxable"]) == (
            Decimal("2000.00"), Decimal("0.00"), Decimal("200.00"), Decimal("1800.00"),
        )
        assert comp["taxable"] == comp["gross"] + comp["not_paid_total"] - comp["pre_tax_total"]
        chips = svc.build_chips([(_PERIOD, paycheck)], paycheck, _TODAY)
        assert chips["not_paid"] == Decimal("0.00")


class TestTheLinesCard:
    """``build_line_rows``: the kind's lines are a group of their own."""

    def test_the_kind_is_the_second_group_under_its_own_heading(self):
        """Taxable earnings, then "Taxed, not paid to you", then the deductions.

        The heading is ruling#5264's words, and the kind key, the bar's class
        suffix, is ``imputed_income``.  Bars scale to the largest line, 401k
        200.00:
          Phone 45.00 / 200.00 x 100 = 22.5
          Imputed 4.14 / 200.00 x 100 = 2.07 -> 2.1 (half up)
          401k 100.0      Roth 100.00 / 200.00 x 100 = 50.0
        """
        paycheck = _breakdown("2000.00", (
            _line(PaycheckLineKindEnum.TAXABLE_EARNING, "Phone Allowance", "45.00"),
            _line(PaycheckLineKindEnum.IMPUTED_INCOME, "Imputed Income", "4.14"),
            _line(PaycheckLineKindEnum.PRE_TAX_DEDUCTION, "401k", "200.00"),
            _line(PaycheckLineKindEnum.POST_TAX_DEDUCTION, "Roth", "100.00"),
        ), "300.00")
        rows = svc.build_line_rows(paycheck)
        assert [(r["name"], r["kind"], r["group_label"], r["bar_pct"]) for r in rows] == [
            ("Phone Allowance", "taxable_earning", "Taxable earnings", Decimal("22.5")),
            ("Imputed Income", "imputed_income", "Taxed, not paid to you", Decimal("2.1")),
            ("401k", "pre_tax_deduction", "Pre-tax, income tax only", Decimal("100.0")),
            ("Roth", "post_tax_deduction", "Post-tax deductions", Decimal("50.0")),
        ]
