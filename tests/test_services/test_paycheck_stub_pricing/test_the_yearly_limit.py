"""The yearly Social Security limit binds the whole charge, and the year is counted by what was
charged (plan step step#2637; ruling#5248, finding#2658).

Each paycheck's Social Security is::

    max(0, min(round(rate x W) + e, limit - withheld before))

``e`` the pricing stub's steady difference (its printed figure less the rule
on its own wages), and the withheld before counted at what each earlier
paycheck was charged.  A stub whose own figure the limit set supplies no
``e``: the picker's next stub the limit did not set does, else ``$0.00``.

**The made-up law** here is the package's (5% North Carolina in 2026, 4% in
2027, federal ``$0.00``) with the Social Security wage base cut to
``$30,600.00``, so the package's owner reaches it in May::

    limit       30,600.00 x 6.2%  = 1,897.20
    rule        3,060.00 x 6.2%   =   189.72   (every paycheck's wages, 3,060.00)
    Medicare    3,060.00 x 1.45%  =    44.37   (no surtax: 200,000 is never reached)

The owner is paid every 14 days from 2026-01-02: the 10th payday is
2026-05-08, the 11th 2026-05-22, the 26th and last of 2026 is 2026-12-18,
and 2027's first is 2027-01-01.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

from app.services.balance_at import BalanceContext
from app.services.salary_paydays import paycheck_on
from app.tax_law import TaxLaw
from tests._test_helpers import made_up_fica, made_up_state, made_up_year

from ._helpers import _four, _priced, _same_lines_stub, _taxes


_PAYDAYS_OF_2026 = tuple(date(2026, 1, 2) + timedelta(days=14 * k) for k in range(26))


def _law_with_a_small_base():
    """The package's law with the Social Security wage base cut to ``$30,600.00``."""
    fica = replace(made_up_fica(), ss_wage_base=Decimal("30600.00"))
    return TaxLaw(years=tuple(
        made_up_year(
            year, fica=fica,
            states={"NC": made_up_state(Decimal(rate), Decimal("0.00"))},
        )
        for year, rate in ((2026, "0.0500"), (2027, "0.0400"))
    ))


def _social_security_of_2026(owner):
    """Each 2026 paycheck's Social Security, in payday order, from one read pass."""
    ctx = BalanceContext.build(owner["profile"].user_id)
    pricer = ctx.paychecks().for_profile(owner["profile"])
    return [
        pricer.at(paycheck_on(ctx.calendar(), day)).taxes.social_security
        for day in _PAYDAYS_OF_2026
    ]


class TestAStubOffTheRuleEndsItsYearAtTheLimit:
    """A stub's steady difference is charged only up to the limit (finding#2658)."""

    def test_a_stub_fifty_cents_over_ends_its_year_at_exactly_the_limit(self, owner, tax_law):
        """A 2026-01-02 stub printing 190.22 (``e = +0.50``): nine at 190.22, 185.22, then 0.00.

        Hand calculation::

            paychecks 1-9    189.72 + 0.50                     = 190.22 each
                             9 x 190.22                        = 1,711.98
            paycheck 10      min(190.22, 1,897.20 - 1,711.98)  =   185.22
            paychecks 11-26  min(190.22, 1,897.20 - 1,897.20)  =     0.00
            year             1,711.98 + 185.22                 = 1,897.20, the limit

        Until step#2637 the limit capped the rule alone, so paycheck 10 was
        charged 190.22 and each of 11-26 the stub's 0.50 past the limit: a
        year of ``10 x 190.22 + 16 x 0.50 = 1,910.20``.
        """
        tax_law(_law_with_a_small_base())
        _same_lines_stub(
            owner, date(2026, 1, 2), "3000.00", _taxes("0.00", "143.00", "190.22", "44.37"),
        )
        charged = _social_security_of_2026(owner)
        assert charged == (
            [Decimal("190.22")] * 9 + [Decimal("185.22")] + [Decimal("0.00")] * 16
        )
        assert sum(charged) == Decimal("1897.20")

    def test_a_stub_fifty_cents_under_ends_its_year_at_exactly_the_limit(self, owner, tax_law):
        """A 2026-01-02 stub printing 189.22 (``e = -0.50``): ten at 189.22, then 5.00, then 0.00.

        Hand calculation::

            paychecks 1-10   189.72 - 0.50                     = 189.22 each
                             10 x 189.22                       = 1,892.20
            paycheck 11      min(189.22, 1,897.20 - 1,892.20)  =     5.00
            paychecks 12-26  min(189.22, 0.00)                 =     0.00
            year             1,892.20 + 5.00                   = 1,897.20, the limit

        Until step#2637 paycheck 11's wages before were the whole base, so
        it was ``189.22 + 0.00 - 189.72``, floored at 0.00: a year of
        1,892.20, five dollars under the limit.
        """
        tax_law(_law_with_a_small_base())
        _same_lines_stub(
            owner, date(2026, 1, 2), "3000.00", _taxes("0.00", "143.00", "189.22", "44.37"),
        )
        charged = _social_security_of_2026(owner)
        assert charged == (
            [Decimal("189.22")] * 10 + [Decimal("5.00")] + [Decimal("0.00")] * 15
        )
        assert sum(charged) == Decimal("1897.20")


class TestAStubTheLimitSetLendsNoDifference:
    """A stub whose Social Security is the rest of a limit is not the employer's rounding."""

    def test_january_after_a_december_stub_at_zero_is_charged_the_rule(self, owner, tax_law):
        """2027-01-01, priced by a 2026-12-18 stub printing 0.00: 0.00 / 114.40 / 189.72 / 44.37.

        The year to the stub: no other stub, so paychecks 1-10 are charged the
        rule, ``10 x 189.72 = 1,897.20``, the limit.  On the stub's own
        paycheck the rule is 189.72 but the limit leaves 0.00, so the limit
        set its 0.00 and it lends no difference.  With no other stub ``e`` is
        0.00, and 2027 starts with nothing withheld::

            federal   0.00 (the stub's figure; the formulas withhold 0.00)
            state     143.00 + 2,860.00 x 4% - 2,860.00 x 5%
                      = 143.00 + 114.40 - 143.00                    = 114.40
            SS        min(189.72 + 0.00, 1,897.20 - 0.00)           = 189.72
            Medicare  44.37 + 44.37 - 44.37                         =  44.37

        Taking the stub's own difference, ``0.00 - 189.72``, would charge
        2027's first paycheck 0.00.
        """
        tax_law(_law_with_a_small_base())
        _same_lines_stub(
            owner, date(2026, 12, 18), "3000.00", _taxes("0.00", "143.00", "0.00", "44.37"),
        )
        breakdown = _priced(owner, date(2027, 1, 1))
        assert breakdown.taxes.stub_payday == date(2026, 12, 18)
        assert _four(breakdown) == (
            Decimal("0.00"), Decimal("114.40"), Decimal("189.72"), Decimal("44.37"),
        )

    def test_january_takes_the_difference_of_the_stub_before_it(self, owner, tax_law):
        """A 2026-01-02 stub at 190.22 lends 2027-01-01 its 0.50 past a December stub at 0.00.

        The 2026-12-18 stub still prices the other three taxes, as the
        latest stub of the paycheck's lines.  Its 0.00 is the rest of the
        limit (the 2026-01-02 stub's year reached 1,897.20 on 2026-05-08, as
        in ``TestAStubOffTheRuleEndsItsYearAtTheLimit``), so the picker is
        asked again without it and names the 2026-01-02 stub, whose
        difference ``190.22 - 189.72 = 0.50`` the limit did not set::

            SS        min(189.72 + 0.50, 1,897.20 - 0.00)           = 190.22

        and federal, state and Medicare as in the case above.
        """
        tax_law(_law_with_a_small_base())
        _same_lines_stub(
            owner, date(2026, 1, 2), "3000.00", _taxes("0.00", "143.00", "190.22", "44.37"),
        )
        _same_lines_stub(
            owner, date(2026, 12, 18), "3000.00", _taxes("0.00", "143.00", "0.00", "44.37"),
        )
        breakdown = _priced(owner, date(2027, 1, 1))
        assert breakdown.taxes.stub_payday == date(2026, 12, 18)
        assert _four(breakdown) == (
            Decimal("0.00"), Decimal("114.40"), Decimal("190.22"), Decimal("44.37"),
        )
