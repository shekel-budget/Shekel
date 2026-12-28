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

import pytest

from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.salary_paydays import paycheck_on
from app.tax_law import TaxLaw
from tests._test_helpers import add_test_pay_stub, made_up_fica, made_up_state, made_up_year

from ._helpers import _FEDERAL, _SS, _STATE, _four, _priced, _same_lines_stub, _taxes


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
        """2027-01-01, priced by a 2026-12-18 stub printing 0.00: 0.00 / 114.00 / 189.72 / 44.37.

        The year to the stub: no other stub, so paychecks 1-10 are charged the
        rule, ``10 x 189.72 = 1,897.20``, the limit.  On the stub's own
        paycheck the rule is 189.72 but the limit leaves 0.00, so the limit
        set its 0.00 and it lends no difference.  With no other stub ``e`` is
        0.00, and 2027 starts with nothing withheld::

            federal   0.00 (the stub's figure; the formulas withhold 0.00)
            state     143.00 + 2,860.00 x 4% - 2,860.00 x 5%, each side
                      to the dollar by NC-30's method (step#2682)
                      = 143.00 + 114.00 - 143.00                    = 114.00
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
            Decimal("0.00"), Decimal("114.00"), Decimal("189.72"), Decimal("44.37"),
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
            Decimal("0.00"), Decimal("114.00"), Decimal("190.22"), Decimal("44.37"),
        )

    def test_january_passes_over_every_stub_the_limit_set(self, owner, tax_law):
        """Two December stubs at 0.00, both set by the limit: 2027-01-01 still takes the 0.50.

        As the case above, with a 2026-12-04 stub at 0.00 as well.  Each
        December stub's own paycheck has ``1,897.20`` withheld before it, so
        the rule's 189.72 is more than the nothing left: the limit set both.
        The picker names the 2026-12-18 stub, then without it the 2026-12-04
        stub, then without both the 2026-01-02 stub, whose difference the
        limit did not set::

            SS        min(189.72 + 0.50, 1,897.20 - 0.00)           = 190.22

        and federal, state and Medicare from the 2026-12-18 stub, as above.
        Stopping at the second stub would lend its ``0.00 - 189.72``, and
        charge ``max(0, 189.72 - 189.72) = 0.00``.
        """
        tax_law(_law_with_a_small_base())
        _same_lines_stub(
            owner, date(2026, 1, 2), "3000.00", _taxes("0.00", "143.00", "190.22", "44.37"),
        )
        for december in (date(2026, 12, 4), date(2026, 12, 18)):
            _same_lines_stub(
                owner, december, "3000.00", _taxes("0.00", "143.00", "0.00", "44.37"),
            )
        breakdown = _priced(owner, date(2027, 1, 1))
        assert breakdown.taxes.stub_payday == date(2026, 12, 18)
        assert _four(breakdown) == (
            Decimal("0.00"), Decimal("114.00"), Decimal("190.22"), Decimal("44.37"),
        )



def _stub_without_medicare(owner, payday):
    """A same-lines stub recording no Medicare, refused when priced (``_printed_taxes``).

    The entry door refuses such a stub; this one is written around it.
    """
    return add_test_pay_stub(
        owner["profile"], payday, "3000.00",
        taxes={_FEDERAL: "0.00", _STATE: "143.00", _SS: "189.72"},
        lines=((owner["health"], "200.00"), (owner["phone"], "60.00")),
    )


class TestTheYearsCountOutlivesARefusal:
    """A count held across paychecks never reads a year short after a refusal (ruling#5356).

    The pricer holds one count for its life, so a year's walk refused
    part-way must leave no count that stops short.  Each case has a stub
    dated 2026-06-05 that records no Medicare and a good one dated
    2026-06-19, and asks ONE read pass's pricer 2026-07-03 first: priced by
    the 06-19 stub, whose year to date walks the year through 06-05, it is
    refused there.  A fresh pricer, a read pass of its own, is the oracle.
    """

    def test_a_good_ask_reads_the_year_the_refused_walk_counted(self, owner, tax_law):
        """After the refusal, 2026-05-08 and 2026-05-22 price as a fresh pricer prices them.

        On the limit law, so each figure reads the count::

            05-08 (10th)  min(189.72, 1,897.20 -  9 x 189.72) = 189.72
            05-22 (11th)  min(189.72, 1,897.20 - 10 x 189.72) =   0.00

        Both are read off the walk the refused ask made, which stopped short
        of 06-05 and counted every payday before it.
        """
        tax_law(_law_with_a_small_base())
        _stub_without_medicare(owner, date(2026, 6, 5))
        _same_lines_stub(
            owner, date(2026, 6, 19), "3000.00", _taxes("0.00", "143.00", "0.00", "44.37"),
        )
        db.session.commit()
        ctx = BalanceContext.build(owner["profile"].user_id)
        held = ctx.paychecks().for_profile(owner["profile"])

        with pytest.raises(ValueError, match="MEDICARE"):
            held.at(paycheck_on(ctx.calendar(), date(2026, 7, 3)))

        tenth = held.at(paycheck_on(ctx.calendar(), date(2026, 5, 8)))
        eleventh = held.at(paycheck_on(ctx.calendar(), date(2026, 5, 22)))
        assert tenth.taxes.social_security == Decimal("189.72")
        assert eleventh.taxes.social_security == Decimal("0.00")
        assert _four(tenth) == _four(_priced(owner, date(2026, 5, 8)))
        assert _four(eleventh) == _four(_priced(owner, date(2026, 5, 22)))

    def test_an_ask_past_the_refused_payday_is_refused_as_a_fresh_one_is(self, owner):
        """After the refusal, 2026-06-19 is refused too, as a fresh pricer refuses it.

        On the package's law, whose limit is never reached, so the 06-19
        stub's own figure is not the limit's and the 06-19 paycheck reads no
        other stub: the one way it meets 06-05 is its year to date, walked
        through it.  A count that had moved its reach past 06-05 when the
        first ask was refused would read the year without 06-05 and price
        the paycheck (measured: with the walk's reach set to the day asked
        for on every exit, this case prices it).
        """
        _stub_without_medicare(owner, date(2026, 6, 5))
        _same_lines_stub(
            owner, date(2026, 6, 19), "3000.00", _taxes("0.00", "143.00", "189.72", "44.37"),
        )
        db.session.commit()
        ctx = BalanceContext.build(owner["profile"].user_id)
        held = ctx.paychecks().for_profile(owner["profile"])

        with pytest.raises(ValueError, match="MEDICARE"):
            held.at(paycheck_on(ctx.calendar(), date(2026, 7, 3)))

        with pytest.raises(ValueError, match="MEDICARE"):
            held.at(paycheck_on(ctx.calendar(), date(2026, 6, 19)))
        with pytest.raises(ValueError, match="MEDICARE"):
            _priced(owner, date(2026, 6, 19))
