"""/retirement's needed line is your path plus the shortfall, discounted back (plan#4917).

Ruling **plan#4915**: both lines are one plan, so they differ only by what is
missing at its end.  Every case draws the page's own chart for a target a stated
amount from where the plan ends, so *missing* ``0`` is a plan that lands on it.

**The schedule every case reads**, the ``seed_periods`` fixture: ten biweekly
paychecks from 2026-01-02, projected at the same rhythm past them.  Every
picture is taken on **2026-03-01**, inside the paycheck 02-27 .. 03-12, and
runs to the paycheck ending **2027-03-25**: 28 points, the first at 03-12, the
last 378 days after it.  Where the accounts return 0% the path is arithmetic,
worked out by hand in each case.

Each account opens at $20,000.00 on 2026-01-02, whose paycheck is already in it.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import CalcMethodEnum, PaycheckLineKindEnum
from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.models.transfer_template import TransferTemplate
from app.models.user import UserSettings
from app.services.projection_inputs import load_investment_params_for_accounts
from app.services.retirement_readiness import readiness_from_picture
from tests._test_helpers import (
    create_transfer,
    generate_transfer_of,
    make_cadence_rule,
    make_investment_account,
    make_recurring_raise,
    make_salary_profile,
    state_template_price,
)
from tests.oracles.recurrence_baseline import MONTHLY

from ._helpers import _picture

_NOW = date(2026, 3, 1)
_RETIRES_ON = date(2027, 3, 25)
_ENDS = [date(2026, 3, 12) + timedelta(days=14 * step) for step in range(28)]


def _account(seed_user, seed_periods, *, annual_return="0", **kwargs):
    """Build one $20,000.00 account and plan to retire on 2027-03-25.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        seed_periods: The ten saved paychecks.
        annual_return: The account's assumed annual return, as a string.
        kwargs: What :func:`make_investment_account` takes besides.

    Returns:
        ``(account, params)``, *params* its ``InvestmentParams`` row.
    """
    account = make_investment_account(
        seed_user, db.session, seed_periods[0], Decimal("20000.00"), **kwargs,
    )
    params = load_investment_params_for_accounts([account])[account.id]
    params.assumed_annual_return = Decimal(annual_return)
    _settings(seed_user).planned_retirement_date = _RETIRES_ON
    db.session.commit()
    return account, params


def _settings(seed_user):
    """Return the owner's ``UserSettings`` row."""
    return db.session.query(UserSettings).filter_by(
        user_id=seed_user["user"].id,
    ).one()


def _deduct(seed_user, account, params, amount, method=CalcMethodEnum.FLAT):
    """Have a $3,000.00 paycheck put *amount* into *account*.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        account: The account paid into.
        params: Its ``InvestmentParams`` row, which comes to name the job.
        amount: Dollars, or the fraction of pay for a percentage, as a string.
        method: Which of the two *amount* is.

    Returns:
        The job's ``SalaryProfile``.
    """
    profile = make_salary_profile(
        seed_user, db.session, pay=Decimal("3000.00"),
    )
    params.salary_profile_id = profile.id
    db.session.add(PaycheckLine(
        salary_profile_id=profile.id,
        target_account_id=account.id,
        name="401k deferral",
        amount=Decimal(amount),
        calc_method_id=ref_cache.calc_method_id(method),
        paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(
            PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
        ),
        is_active=True,
    ))
    db.session.commit()
    return profile


def _withdraw(seed_user, account, seed_periods):
    """Plan $1,000.00 out of *account* into checking on 2026-03-26."""
    create_transfer(
        seed_user, account, seed_user["account"], seed_periods[5],
        amount=Decimal("1000.00"), due_date=date(2026, 3, 26),
    )
    db.session.commit()


def _lines(seed_user, *, missing=None):
    """Return ``(your path, needed line)`` as the page's chart draws them.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        missing: How far the target is above where the plan ends, negative for
            a surplus; ``None`` for a target of zero.

    Returns:
        Two lists of 28 ``Decimal`` figures, one per paycheck's end.
    """
    picture = _picture(seed_user["user"].id, as_of=_NOW)
    ends_at = picture.net.after_tax_projected_savings
    chart = readiness_from_picture(replace(picture, net=replace(
        picture.net,
        required_retirement_savings=(
            Decimal("0") if missing is None else ends_at + Decimal(missing)
        ),
    )))["chart"]
    assert chart["dates"] == [day.isoformat() for day in _ENDS]
    return (
        [Decimal(held) for held in chart["your_path"]],
        [Decimal(needed) for needed in chart["needed_path"]],
    )


def _rising(start, steps):
    """Return the balances from *start*, each *steps* entry added in turn."""
    balances = [Decimal(start)]
    for step in steps:
        balances.append(balances[-1] + Decimal(step))
    return balances


class TestAPlanThatLandsOnItsTarget:
    """Nothing is missing, so the needed line is your path at every paycheck.

    One flat contribution for every paycheck parted the two in each case here.
    """

    @pytest.mark.parametrize("match, january", [
        # $300.00 a paycheck against $1,400.00 a year.
        ({}, ["300.00"] * 4 + ["200.00", "0"]),
        # And the employer's: all of the deduction up to 4% of $3,000.00,
        # $120.00, which stops when the deduction does.
        (
            {
                "employer_type": "match", "match_pct": Decimal("1.0000"),
                "match_cap_pct": Decimal("0.0400"),
            },
            ["420.00"] * 4 + ["320.00", "0"],
        ),
    ], ids=["the limit", "the limit and a match"])
    def test_a_yearly_limit_reached_part_way(
        self, seed_user, seed_periods, match, january,
    ):
        """Nothing goes in from 03-13 to December, then January starts again.

        The four paychecks 01-02 .. 02-13 take $1,200.00 of 2026's $1,400.00
        and 02-27's takes the $200.00 left.  2027's paydays are 01-01, 01-15,
        01-29, 02-12, 02-26 and 03-12: four whole, one of $200.00, one of none.
        So 22 points hold what today does, and six follow.
        """
        account, params = _account(seed_user, seed_periods, **match)
        params.annual_contribution_limit = Decimal("1400.00")
        _deduct(seed_user, account, params, "300.00")

        held, needed = _lines(seed_user, missing="0")
        assert held == _rising(held[0], ["0"] * 21 + january)
        assert needed == held

    def test_a_raise_ahead(self, seed_user, seed_periods):
        """10% of $3,000.00 is $300.00; a 5% raise on 06-28 makes it $315.00.

        A paycheck pays the two weeks ending six days before it, so the first
        one worked wholly at the raise, 06-28 .. 07-11, is paid on 07-17.  Nine
        paydays, 03-13 .. 07-03, take $300.00, and the eighteen from 07-17 take
        $315.00.
        """
        account, params = _account(seed_user, seed_periods)
        profile = _deduct(
            seed_user, account, params, "0.1000", CalcMethodEnum.PERCENTAGE,
        )
        make_recurring_raise(
            profile.id, db.session, effective_date=date(2026, 6, 28),
        )
        db.session.commit()

        held, needed = _lines(seed_user, missing="0")
        assert held == _rising(held[0], ["300.00"] * 9 + ["315.00"] * 18)
        assert needed == held

    def test_a_monthly_transfer_in_and_a_withdrawal(
        self, seed_user, seed_periods,
    ):
        """$300.00 on the 20th of every month, and $1,000.00 out on 03-26.

        $20,000.00 today; each paycheck's end holds $300.00 for every 20th
        come since, and is $1,000.00 down from 03-26 on.
        """
        account, _ = _account(seed_user, seed_periods)
        template = TransferTemplate(
            user_id=seed_user["user"].id,
            from_account_id=seed_user["account"].id,
            to_account_id=account.id,
            name="To the 401k",
        )
        db.session.add(template)
        db.session.flush()
        state_template_price(template, Decimal("300.00"))
        make_cadence_rule(template, MONTHLY, starts_on=date(2026, 3, 20))
        # The saved paychecks holding 03-20, 04-20 and 05-20; the later ones
        # are estimated from the definition.
        for index in (5, 7, 9):
            generate_transfer_of(template, seed_periods[index])
        _withdraw(seed_user, account, seed_periods)

        held, needed = _lines(seed_user, missing="0")
        twentieths = [date(2026, month, 20) for month in range(3, 13)] + [
            date(2027, month, 20) for month in range(1, 4)
        ]
        assert held == [
            Decimal("20000.00")
            + 300 * sum(1 for day in twentieths if day <= end)
            - (1000 if end >= date(2026, 3, 26) else 0)
            for end in _ENDS
        ]
        assert needed == held

    def test_two_accounts_at_different_returns_after_tax(
        self, seed_user, seed_periods,
    ):
        """A taxed 401(k) at 7% beside a Roth IRA at 3%, under a 20% rate.

        Walked back from the target at one blended return the line left both, and it
        took the 401(k)'s whole $300.00 where an after-tax target sees $240.00.
        """
        account, params = _account(
            seed_user, seed_periods, annual_return="0.07000",
        )
        _account(
            seed_user, seed_periods, annual_return="0.03000",
            name="Roth", type_name="Roth IRA",
        )
        _settings(seed_user).estimated_retirement_tax_rate = Decimal("0.2000")
        _deduct(seed_user, account, params, "300.00")

        held, needed = _lines(seed_user, missing="0")
        assert len(set(held)) == 28
        assert needed == held


class TestAPlanThatMissesItsTarget:
    """What is missing at the end is discounted back to each point."""

    def test_a_shortfall_is_discounted_to_each_paycheck(
        self, seed_user, seed_periods,
    ):
        """$10,000.00 missing at 7%: $9,323.30 at the first point.

        10,000.00 / 1.07 ** (378 / 365) = 9,323.300..., and one paycheck
        before the end 10,000.00 / 1.07 ** (14 / 365) = 9,974.082...
        """
        account, params = _account(
            seed_user, seed_periods, annual_return="0.07000",
        )
        _deduct(seed_user, account, params, "300.00")

        held, needed = _lines(seed_user, missing="10000.00")
        gaps = [need - have for need, have in zip(needed, held)]
        assert gaps[0] == Decimal("9323.30")
        assert gaps[-2:] == [Decimal("9974.08"), Decimal("10000.00")]
        assert gaps == sorted(gaps)

    def test_a_surplus_sits_below_and_never_under_zero(
        self, seed_user, seed_periods,
    ):
        """$22,000.00 more than needed, at 0%, off a path rising $300.00 a paycheck.

        Today's $21,200.00 is the opening and the four paychecks since it, and
        the path after *k* more is 21,200.00 + 300.00 * k.  The plan needs
        nothing until the third, 22,100.00 - 22,000.00 = 100.00.
        """
        account, params = _account(seed_user, seed_periods)
        _deduct(seed_user, account, params, "300.00")

        held, needed = _lines(seed_user, missing="-22000.00")
        assert held == _rising("21200.00", ["300.00"] * 27)
        assert needed == [Decimal("0")] * 3 + _rising(
            "100.00", ["300.00"] * 24,
        )

    def test_a_target_of_zero_needs_nothing_at_any_paycheck(
        self, seed_user, seed_periods,
    ):
        """The pension covers it all, so the line is zero, a withdrawal or not.

        $20,000.00 today and $19,000.00 at the end: the sum alone would ask for
        the $1,000.00 that is on its way out.
        """
        account, _ = _account(seed_user, seed_periods)
        _withdraw(seed_user, account, seed_periods)

        held, needed = _lines(seed_user)
        assert held == [Decimal("20000.00")] + [Decimal("19000.00")] * 27
        assert needed == [Decimal("0")] * 28
