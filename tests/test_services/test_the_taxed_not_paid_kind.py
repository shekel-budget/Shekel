"""An amount taxed and never paid (imputed income) is a line kind of its own (step#2638).

**ruling#5261** ("A new line kind") and **ruling#5264** (its name, "Taxed,
not paid to you"): the employer adds the amount to the taxed wages -- the
Social Security and Medicare wages and the income-tax wage -- and never pays
it out, so it raises all four taxes and never reaches the deposit.
**ruling#5262**: the gross stays the money paid.  The imputed cost of
group-term life insurance over $50,000 is the common case (IRC sec. 79; IRS
Publication 15-B, "Group-Term Life Insurance Coverage"): it is wages for
income tax and for Social Security and Medicare, and is not paid in cash.

Every case prices through the read pass's pricer on real rows, under the law
the app ships (``app.tax_law.LAW``; no case here installs another), so each
expected figure is worked by hand from the published 2026 law:

* federal (Pub 15-T 2026, single, a blank W-4): the period's wages times 26,
  less the $16,100.00 standard deduction, through 10% to $12,400.00, 12% to
  $50,400.00 and 22% to $105,700.00, divided back by 26;
* North Carolina's withholding, NC-30 (step#2682): the period's wages times
  26, less the $12,750.00 withholding deduction (with no NC-4 on file it
  withholds as single, with no allowances), at the year's rate plus 0.1%,
  3.99% + 0.1% = 4.09%, divided back by 26 and rounded to the whole dollar;
* Social Security 6.2% on a $184,500.00 wage base; Medicare 1.45%, and 0.9%
  more on the wages over $200,000.00 in the year.

**The owner** (every figure made up): a single North Carolina filer paid
``$3,000.00`` every 14 days from 2026-01-02, with a "Group Life" line of
``$5.00`` of the kind.  The formulas on a paycheck with and without it::

                     with the line (3,005.00)          without it (3,000.00)
    federal   78,130.00 - 16,100.00 = 62,030.00     61,900.00
              1,240.00 + 4,560.00                   1,240.00 + 4,560.00
              + 11,630.00 x 22% = 2,558.60          + 11,500.00 x 22% = 2,530.00
              8,358.60 / 26 = 321.4846 -> 321.48    8,330.00 / 26 = 320.3846 -> 320.38
    state     (78,130.00 - 12,750.00) x 4.09%       (78,000.00 - 12,750.00) x 4.09%
              = 2,674.042 / 26 = 102.8478           = 2,668.725 / 26 = 102.6433
              -> 103.00                             -> 103.00
    SS        3,005.00 x 6.2%  = 186.31             186.00
    Medicare  3,005.00 x 1.45% = 43.5725 -> 43.57   43.50

So the line costs ``1.10 + 0.00 + 0.31 + 0.07 = 1.48`` of tax a paycheck: its
22% and 7.65%.  Its 4.09%, about 0.20 a paycheck, is there, but NC-30's whole
dollar hides it at this pay, so :class:`TestNorthCarolinaWithholdsOnIt`
prices an amount that crosses a dollar.
"""

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import PaycheckLineKindEnum, WithholdingKindEnum
from app.extensions import db
from app.models.pay_stub import PayStubOneOff
from app.services import paycheck_calculator
from app.services.balance_at import BalanceContext
from app.services.salary_paydays import paycheck_on
from tests._empty import EMPTY_LIST, EMPTY_TUPLE
from tests._kind_table import change_kind_entry
from tests._test_helpers import (
    add_test_pay_stub,
    make_flat_paycheck_line,
    make_line_cadence_rule,
    make_salary_profile,
)

_KIND = PaycheckLineKindEnum.IMPUTED_INCOME

#: What the employer's stub prints for a paycheck with the line: its real
#: figures, which charge every tax on the 5.00 (made up, the federal
#: deliberately not the formulas' 321.48, as a real stub's need not be).
_PRINTED_WITH_THE_LINE = {
    WithholdingKindEnum.FEDERAL_INCOME: "300.00",
    WithholdingKindEnum.STATE_INCOME: "100.33",
    WithholdingKindEnum.SOCIAL_SECURITY: "186.31",
    WithholdingKindEnum.MEDICARE: "43.57",
}

#: What the employer's stub prints for a paycheck without it.
_PRINTED_WITHOUT_IT = {
    WithholdingKindEnum.FEDERAL_INCOME: "299.00",
    WithholdingKindEnum.STATE_INCOME: "100.13",
    WithholdingKindEnum.SOCIAL_SECURITY: "186.00",
    WithholdingKindEnum.MEDICARE: "43.50",
}


def _profile(seed_user, pay="3000.00", *, with_line=True, line="5.00"):
    """The module docstring's owner, committed: ``{"profile", "life"}``.

    ``life`` is the "Group Life" line of the kind, *line* (the module
    docstring's ``$5.00``) on every paycheck, or ``None`` when *with_line* is
    false.
    """
    profile = make_salary_profile(
        seed_user, db.session, name="Day Job", pay=Decimal(pay), pay_from=date(2026, 1, 2),
    )
    db.session.flush()
    life = make_flat_paycheck_line(profile, "Group Life", line, _KIND) if with_line else None
    db.session.commit()
    return {"profile": profile, "life": life}


def _priced(owner, day):
    """The paycheck the read pass's pricer prices on *day*."""
    ctx = BalanceContext.build(owner["profile"].user_id)
    period = paycheck_on(ctx.calendar(), day)
    assert period is not None, f"{day} is not one of the owner's paydays"
    return ctx.paychecks().for_profile(owner["profile"]).at(period)


def _four(breakdown):
    """The four priced taxes, in withholding order."""
    taxes = breakdown.taxes
    return (taxes.federal, taxes.state, taxes.social_security, taxes.medicare)


def _one_off(stub, name, amount):
    """Add a one-off of the kind to *stub*, as the entry door records one."""
    stub.one_offs.append(PayStubOneOff(
        name=name, amount=Decimal(amount),
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(_KIND),
    ))


@pytest.mark.usefixtures("seed_periods")
class TestTheFormulasChargeEveryTaxOnIt:
    """No stub: the formulas price the taxed gross, and the deposit is the money paid less tax."""

    def test_a_paycheck_with_the_line_is_taxed_on_it_and_never_paid_it(self, seed_user):
        """The 01-16 paycheck: the four taxes on 3,005.00, the gross and the deposit on 3,000.00.

        The module docstring's "with the line" column: federal 321.48, state
        103.00, Social Security 186.31, Medicare 43.57, together 654.36, so::

            gross    3,000.00                       (the money paid)
            taxable  3,005.00                       (the income-tax wage)
            net      3,000.00 - 654.36 = 2,345.64

        Without the line the net would be ``3,000.00 - 652.88 = 2,347.12``:
        the amount lowers the deposit by its tax, 1.48, and never raises it.
        The line is priced and listed, and is in neither the taxable earnings
        the gross holds nor the deductions.
        """
        owner = _profile(seed_user)
        breakdown = _priced(owner, date(2026, 1, 16))
        assert breakdown.taxes.stub_payday is None
        assert _four(breakdown) == (
            Decimal("321.48"), Decimal("103.00"), Decimal("186.31"), Decimal("43.57"),
        )
        assert breakdown.earnings.gross_biweekly == Decimal("3000.00")
        assert breakdown.earnings.taxable_income == Decimal("3005.00")
        assert breakdown.earnings.net_pay == Decimal("2345.64")
        assert [(line.name, line.amount) for line in breakdown.priced_lines] == [
            ("Group Life", Decimal("5.00")),
        ]
        assert breakdown.earnings.taxable == EMPTY_LIST
        assert breakdown.earnings.total_taxable == Decimal("0")
        assert breakdown.deductions.pre_tax == EMPTY_LIST
        assert breakdown.deductions.post_tax == EMPTY_LIST

    def test_each_tax_counts_it_as_the_kind_table_says(self, seed_user, monkeypatch):
        """The table's Social Security and Medicare entry for the kind 1 -> 0: those two leave it.

        task#5450, the change task#5280's kit made to the table (trial
        ``t1``): the 01-16 paycheck is charged Social Security and Medicare
        on 3,000.00, the module docstring's "without it" column, 186.00 and
        43.50, and the two income taxes on 3,005.00, its "with the line"
        column, 321.48 and 103.00::

            net  3,000.00 - (321.48 + 103.00 + 186.00 + 43.50 = 653.98) = 2,346.02

        Until task#5450 both wages started from the taxed gross, which the
        income-tax column fills, so the change left Social Security and
        Medicare at 186.31 and 43.57.
        """
        change_kind_entry(monkeypatch, _KIND, fica_wages=0)
        owner = _profile(seed_user)
        breakdown = _priced(owner, date(2026, 1, 16))
        assert _four(breakdown) == (
            Decimal("321.48"), Decimal("103.00"), Decimal("186.00"), Decimal("43.50"),
        )
        assert breakdown.earnings.taxable_income == Decimal("3005.00")
        assert breakdown.earnings.net_pay == Decimal("2346.02")


@pytest.mark.usefixtures("seed_periods")
class TestNorthCarolinaWithholdsOnIt:
    """NC-30 withholds on the income-tax wage, the amount in it, to the whole dollar.

    Federal withholds on the same wage (task#5500): both read the kind
    table's income-tax column, so a change to it moves the two together.
    """

    def test_an_amount_that_crosses_a_dollar_moves_the_state_line(self, seed_user, monkeypatch):
        """A 25.00 line: state 104.00 on 3,025.00; with the table's income-tax entry 0, 103.00.

        The module docstring's 5.00 moves the state by 0.20, inside one
        dollar, so the case there cannot see the state wage leave it out.
        25.00 crosses the dollar (2026, no NC-4 on file)::

            with it       (78,650.00 - 12,750.00) x 4.09% = 2,695.31
                          / 26 = 103.6658 -> 104.00
            without it    (78,000.00 - 12,750.00) x 4.09% = 2,668.725
                          / 26 = 102.6433 -> 103.00

        Federal moves with it (task#5500), from the same wage::

            with it       78,650.00 - 16,100.00 = 62,550.00
                          1,240.00 + 4,560.00 + 12,150.00 x 22% = 8,473.00
                          / 26 = 325.8846 -> 325.88
            without it    the module docstring's 320.38

        The 01-16 paycheck, no stub, priced first with the kind table as it
        ships, then with the kind's income-tax entry 1 -> 0, which the income-tax
        wage reads (task#5450).  Until task#5500 federal read the kinds of
        that column taken off the table when it loaded, so it stayed at 325.88
        while the state wage left the 25.00 out.
        """
        owner = _profile(seed_user, line="25.00")
        before = _priced(owner, date(2026, 1, 16))
        assert (before.taxes.federal, before.taxes.state, before.earnings.taxable_income) == (
            Decimal("325.88"), Decimal("104.00"), Decimal("3025.00"),
        )

        change_kind_entry(monkeypatch, _KIND, income_tax_wage=0)
        after = _priced(owner, date(2026, 1, 16))
        assert (after.taxes.federal, after.taxes.state, after.earnings.taxable_income) == (
            Decimal("320.38"), Decimal("103.00"), Decimal("3000.00"),
        )


@pytest.mark.usefixtures("seed_periods")
class TestTheYearToDateCountsIt:
    """The Social Security wage base and the Medicare surtax threshold count the amount."""

    def test_the_wage_base_and_the_surtax_threshold_are_reached_on_the_taxed_wages(
        self, seed_user,
    ):
        """At 10,000.00 a paycheck and 5.00 of the line, each paycheck's FICA wages are 10,005.00.

        Hand calculation (the 18th, 19th and 20th paychecks of 2026)::

            08-28  year-to-date 17 x 10,005.00 = 170,085.00
                   SS        10,005.00 x 6.2%                     = 620.31
            09-11  year-to-date 18 x 10,005.00 = 180,090.00
                   SS        (184,500.00 - 180,090.00) x 6.2%
                             = 4,410.00 x 6.2%                    = 273.42
                   Medicare  10,005.00 x 1.45% = 145.0725         -> 145.07
                             (180,090.00 + 10,005.00 = 190,095.00, under 200,000.00)
            09-25  year-to-date 19 x 10,005.00 = 190,095.00
                   SS        past the base                        =   0.00
                   Medicare  145.07 + (190,095.00 + 10,005.00 - 200,000.00) x 0.9%
                             = 145.07 + 100.00 x 0.9% = 145.07 + 0.90 = 145.97

        Were the year-to-date to leave the amount out (18 x 10,000.00), the
        09-11 Social Security would be ``4,500.00 x 6.2% = 279.00``, and the
        09-25 surtax ``(190,000.00 + 10,005.00 - 200,000.00) x 0.9% = 0.045 ->
        0.05``, Medicare 145.12.
        """
        owner = _profile(seed_user, pay="10000.00")
        breakdowns = [
            _priced(owner, day)
            for day in (date(2026, 8, 28), date(2026, 9, 11), date(2026, 9, 25))
        ]
        assert [bd.taxes.social_security for bd in breakdowns] == [
            Decimal("620.31"), Decimal("273.42"), Decimal("0.00"),
        ]
        assert [bd.taxes.medicare for bd in breakdowns[1:]] == [
            Decimal("145.07"), Decimal("145.97"),
        ]


@pytest.mark.usefixtures("seed_periods")
class TestThroughAPayStub:
    """A stub prices a paycheck by the formulas' difference, each side counting the amount."""

    def test_a_stub_that_records_it_prices_a_paycheck_with_it_and_a_third_without_it(
        self, seed_user,
    ):
        """The line twice a month; the 01-16 stub records it; 02-13 has it, 01-30 does not.

        The line's rule takes it on a month's first two paychecks, so the
        third paycheck of January, 01-30, skips it, as a benefit billed twice
        a month does.  The 01-16 stub records it at 5.00 and prints
        :data:`_PRINTED_WITH_THE_LINE`.

        02-13 carries the line, so the 01-16 stub is of its lines and prices
        it at the same pay: each formula's difference is 0.00, and the four
        taxes are the stub's own, 630.21 together; net ``3,000.00 - 630.21 =
        2,369.79``.  Had the stub's side left the amount out, Social Security
        alone would be ``186.31 + 186.31 - 186.00 = 186.62``.

        01-30 lacks the line, so no stub is of its lines and the 01-16 stub,
        the latest of any, prices it; the formulas take the amount's tax back
        out (the module docstring's columns)::

            federal   300.00 + 320.38 - 321.48 = 298.90
            state     100.33 + 103.00 - 103.00 = 100.33
            SS        186.31 + 186.00 - 186.31 = 186.00
            Medicare   43.57 +  43.50 -  43.57 =  43.50

        net ``3,000.00 - 628.73 = 2,371.27``.
        """
        owner = _profile(seed_user)
        make_line_cadence_rule(owner["life"], 24)
        add_test_pay_stub(
            owner["profile"], date(2026, 1, 16), "3000.00", _PRINTED_WITH_THE_LINE,
            lines=((owner["life"], "5.00"),),
        )
        db.session.commit()

        with_it = _priced(owner, date(2026, 2, 13))
        assert with_it.taxes.stub_payday == date(2026, 1, 16)
        assert _four(with_it) == (
            Decimal("300.00"), Decimal("100.33"), Decimal("186.31"), Decimal("43.57"),
        )
        assert with_it.earnings.net_pay == Decimal("2369.79")

        third = _priced(owner, date(2026, 1, 30))
        assert third.period.is_third_paycheck is True
        assert third.priced_lines == EMPTY_TUPLE
        assert third.taxes.stub_payday == date(2026, 1, 16)
        assert _four(third) == (
            Decimal("298.90"), Decimal("100.33"), Decimal("186.00"), Decimal("43.50"),
        )
        assert third.earnings.net_pay == Decimal("2371.27")

    def test_a_stub_that_does_not_record_it_counts_its_tax_twice(self, seed_user):
        """The card's stated cost: a stub transcribed without the amount double-counts its tax.

        The 01-16 stub records no line, though the employer's figures it
        prints, :data:`_PRINTED_WITH_THE_LINE`, already charge every tax on
        the 5.00.  Its side is priced on 3,000.00, the paycheck's on 3,005.00,
        so the 02-13 paycheck adds the amount's tax to figures that hold it::

            federal   300.00 + 321.48 - 320.38 = 301.10
            state     100.33 + 103.00 - 103.00 = 100.33
            SS        186.31 + 186.31 - 186.00 = 186.62
            Medicare   43.57 +  43.57 -  43.50 =  43.64

        631.69 together, 1.48 more than with the amount recorded (the case
        above's 630.21); net ``3,000.00 - 631.69 = 2,368.31``.  Recording the
        amount on the stub is the fix, so the owner adds the line and corrects
        the stubs in one sitting.
        """
        owner = _profile(seed_user)
        add_test_pay_stub(
            owner["profile"], date(2026, 1, 16), "3000.00", _PRINTED_WITH_THE_LINE,
        )
        db.session.commit()

        breakdown = _priced(owner, date(2026, 2, 13))
        assert breakdown.taxes.stub_payday == date(2026, 1, 16)
        assert _four(breakdown) == (
            Decimal("301.10"), Decimal("100.33"), Decimal("186.62"), Decimal("43.64"),
        )
        assert breakdown.earnings.net_pay == Decimal("2368.31")


@pytest.mark.usefixtures("seed_periods")
class TestAOneOffOfTheKind:
    """A one-off of the kind is taxed: it changes the stub's taxes, and its side counts it."""

    def test_the_picker_passes_over_a_stub_with_a_one_off_of_the_kind(self, seed_user):
        """R-SAL123: the kind changes taxes, so a stub with such a one-off is one of other lines.

        The owner has no line of the kind.  The 01-16 stub records nothing
        and prints :data:`_PRINTED_WITHOUT_IT`; the later 01-30 stub records a
        5.00 "Group Life" one-off of the kind and prints
        :data:`_PRINTED_WITH_THE_LINE`.  The one-off changes the 01-30 stub's
        taxes, so the 01-16 stub, of the 02-13 paycheck's lines, prices it at
        the same pay: its own figures, federal ``299.00``.  Were the one-off
        read as changing no tax, the later 01-30 stub would price it, federal
        ``300.10``.
        """
        owner = _profile(seed_user, with_line=False)
        add_test_pay_stub(owner["profile"], date(2026, 1, 16), "3000.00", _PRINTED_WITHOUT_IT)
        later = add_test_pay_stub(
            owner["profile"], date(2026, 1, 30), "3000.00",
            {**_PRINTED_WITH_THE_LINE, WithholdingKindEnum.FEDERAL_INCOME: "300.10"},
        )
        _one_off(later, "Group Life", "5.00")
        db.session.commit()

        assert paycheck_calculator.one_offs_change_taxes(later.one_offs) is True
        breakdown = _priced(owner, date(2026, 2, 13))
        assert breakdown.taxes.stub_payday == date(2026, 1, 16)
        assert _four(breakdown) == (
            Decimal("299.00"), Decimal("100.13"), Decimal("186.00"), Decimal("43.50"),
        )

    def test_a_stubs_side_counts_its_one_off_of_the_kind(self, seed_user):
        """The 01-30 stub alone prices 02-13, and the formulas take its one-off's tax back out.

        The stub's side is priced on 3,000.00 plus the 5.00 one-off, the
        paycheck's on 3,000.00 (the owner has no line of the kind)::

            federal   300.10 + 320.38 - 321.48 = 299.00
            state     100.33 + 103.00 - 103.00 = 100.33
            SS        186.31 + 186.00 - 186.31 = 186.00
            Medicare   43.57 +  43.50 -  43.57 =  43.50

        Had the stub's side left the one-off out, each but the state, whose
        whole dollar hides 5.00 here, would be the stub's printed figure, the
        tax on 5.00 that 02-13 never earns.
        """
        owner = _profile(seed_user, with_line=False)
        stub = add_test_pay_stub(
            owner["profile"], date(2026, 1, 30), "3000.00",
            {**_PRINTED_WITH_THE_LINE, WithholdingKindEnum.FEDERAL_INCOME: "300.10"},
        )
        _one_off(stub, "Group Life", "5.00")
        db.session.commit()

        breakdown = _priced(owner, date(2026, 2, 13))
        assert breakdown.taxes.stub_payday == date(2026, 1, 30)
        assert _four(breakdown) == (
            Decimal("299.00"), Decimal("100.33"), Decimal("186.00"), Decimal("43.50"),
        )
