"""A pricer answers what its profile pays by the year, once per payday, on real rows (step#3129).

The figure's own cases are the engine package's
(``test_paycheck_calculator/test_the_level_of_pay.py``).  Graded here is what the pricer adds:
its law resolved year by year and a real pay stub priced on its own, the answer remembered, and
the salary row's door onto it.

``seed_periods`` saves ten paydays every 14 days from Friday 2026-01-02, so every payday asked
about below is projected past the record.  Every figure is made up.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.enums import WithholdingKindEnum
from app.services.balance_at import BalanceContext
from app.tax_law import TaxLaw
from tests._test_helpers import (
    NO_TAX_LAW,
    add_test_pay_stub,
    counting_calls,
    made_up_fica,
    made_up_year,
    no_income_tax_state,
)

from ._helpers import _create_profile, _make_salary_template

_ENGINE = ("app.services.paycheck_calculator._pricing", "calculate_paycheck")

#: 6.2% Social Security in 2026 and 7.2% in 2027, each with 1.45% Medicare,
#: and no income tax.
_TWO_YEARS = TaxLaw(years=(
    made_up_year(2026, fica=made_up_fica(), states={"NC": no_income_tax_state()}),
    made_up_year(
        2027, fica=replace(made_up_fica(), ss_rate=Decimal("0.0720")),
        states={"NC": no_income_tax_state()},
    ),
))


def _profile(db, seed_user, pay="2000.00"):
    """The seed owner's one active profile, paying *pay* from their first saved payday."""
    profile = _create_profile(seed_user["user"].id, seed_user["scenario"].id, pay=pay)
    db.session.commit()
    return profile


@pytest.mark.usefixtures("seed_periods")
class TestThePricersLevel:
    """``ProfilePaychecks.level`` over the one ``Payroll`` it holds."""

    def test_a_year_is_priced_once_however_often_it_is_asked(self, db, seed_user, tax_law):
        """26 paychecks for the first ask and none for the second: 26 x 2,000.00 = $52,000.00."""
        tax_law(NO_TAX_LAW)
        profile = _profile(db, seed_user)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 7, 20))
        pricer = ctx.paychecks().for_profile(profile)
        period = ctx.calendar().span_containing(date(2026, 7, 20))

        with counting_calls(_ENGINE) as counts:
            first = pricer.level(period)
            assert counts["calculate_paycheck"] == 26
            assert pricer.level(period) is first
            assert counts["calculate_paycheck"] == 26

        assert first.annual_net == Decimal("52000.00")

    def test_holding_the_terms_leaves_the_pricers_own_paychecks_alone(
        self, db, seed_user, tax_law,
    ):
        """After a level at 2026-12-18, 2027-01-01's own paycheck is still on 2027's law.

        2,000.00 - 144.00 - 29.00 = $1,827.00, where the level's year is on
        2026's 6.2%: 26 x (2,000.00 - 124.00 - 29.00) = $48,022.00.
        """
        tax_law(_TWO_YEARS)
        profile = _profile(db, seed_user)
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 12, 18))
        pricer = ctx.paychecks().for_profile(profile)
        calendar = ctx.calendar()

        level = pricer.level(calendar.span_containing(date(2026, 12, 18)))
        new_year = pricer.at(calendar.span_containing(date(2027, 1, 1)))

        assert level.annual_net == Decimal("48022.00")
        assert new_year.earnings.net_pay == Decimal("1827.00")

    def test_a_pay_stub_of_the_year_before_keeps_its_own_years_law(
        self, db, seed_user, tax_law,
    ):
        """A stub of 2026-12-04 printing $124.50 Social Security, asked about on 2027-01-01.

        2026's rule on $2,000.00 is $124.00, so the employer takes $0.50 more
        than the rule, and 2027's is $144.00 + 0.50 = $144.50: 26 x
        (2,000.00 - 144.50 - 29.00) = $47,489.00, $3,957.42 a month.  Were the
        stub read on 2027's law, its $124.50 would be $19.50 under the rule
        for good, and the year $48,009.00.
        """
        tax_law(_TWO_YEARS)
        profile = _profile(db, seed_user)
        add_test_pay_stub(profile, date(2026, 12, 4), "2000.00", {
            WithholdingKindEnum.FEDERAL_INCOME: "0.00",
            WithholdingKindEnum.STATE_INCOME: "0.00",
            WithholdingKindEnum.SOCIAL_SECURITY: "124.50",
            WithholdingKindEnum.MEDICARE: "29.00",
        })
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2027, 1, 1))

        level = ctx.paychecks().for_profile(profile).level(
            ctx.calendar().span_containing(date(2027, 1, 1)),
        )

        assert level.annual_net == Decimal("47489.00")


@pytest.mark.usefixtures("seed_periods")
class TestTheSalaryRowsLevel:
    """``SalaryPricing.level_on``: from a recurring definition to what its job pays."""

    def test_it_is_the_level_of_the_profile_the_definition_belongs_to(
        self, db, seed_user, tax_law,
    ):
        """The pass's own pricer's answer, the same object."""
        tax_law(NO_TAX_LAW)
        profile = _profile(db, seed_user)
        template = _make_salary_template(seed_user, profile)
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 7, 20))
        period = ctx.calendar().span_containing(date(2026, 7, 20))

        level = ctx.amounts().salary.level_on(template.id, period)

        assert level is ctx.paychecks().for_profile(profile).level(period)
        assert level.annual_net == Decimal("52000.00")

    def test_a_definition_no_job_drives_has_none(self, db, seed_user, tax_law):
        """An income definition of the owner's that no active profile names answers ``None``."""
        tax_law(NO_TAX_LAW)
        profile = _profile(db, seed_user)
        template = _make_salary_template(seed_user, profile)
        profile.is_active = False
        db.session.commit()
        ctx = BalanceContext.build(seed_user["user"].id, as_of=date(2026, 7, 20))

        assert ctx.amounts().salary.level_on(
            template.id, ctx.calendar().span_containing(date(2026, 7, 20)),
        ) is None
