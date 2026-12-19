"""/retirement projects an account by running its own balance further (task plan#4844).

Ruling **plan#4198**: a real account's projection is the balance every other
page reads, at a later date, so what the fold knows the projection knows.

**The schedule every case reads**, the ``seed_periods`` fixture: ten biweekly
paychecks from 2026-01-02, the last of them 05-08 .. 05-21, projected at the
same rhythm past it.  Every picture is taken on **2026-03-01**, inside the
paycheck 02-27 .. 03-12, so 03-13 is the next payday.  Paychecks end on 03-12,
03-26 and every fourteenth day after; 2027-03-25 is the end of the 28th, 364
days after 03-26.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.user import UserSettings
from app.services import balance_at, retirement_levers
from app.services.balance_at import BalanceContext, ProjectionLevers
from app.services.projection_inputs import load_investment_params_for_accounts
from app.services.retirement_plan import load_retirement_inputs, picture_at
from app.services.retirement_readiness import _build_needed_path
from tests._test_helpers import (
    append_balance_assertion,
    capture_sql_statements,
    create_settled_transfer,
    create_transfer,
    generate_transfer_of,
    make_investment_account,
    make_salary_profile,
    make_transfer_template,
    settle_instant_on,
)

from ._helpers import _picture

# Inside the fifth paycheck, 02-27 .. 03-12.
_NOW = date(2026, 3, 1)

# The last day of a paycheck, 364 days after the sixth one's.
_RETIRES_ON = date(2027, 3, 25)

_OPENING = Decimal("20000.00")


def _params(account):
    """Return *account*'s ``InvestmentParams`` row."""
    return load_investment_params_for_accounts([account])[account.id]


def _plan(seed_user, seed_periods, *, retires_on, annual_return,
          type_name="401(k)"):
    """Build one $20,000.00 account on the first payday and a plan date.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        seed_periods: The ten saved paychecks.
        retires_on: The planned retirement date, stored in the settings.
        annual_return: The account's assumed annual return, as a string.
        type_name: The account's type.

    Returns:
        The account.
    """
    account = make_investment_account(
        seed_user, db.session, seed_periods[0], _OPENING, type_name=type_name,
    )
    _params(account).assumed_annual_return = Decimal(annual_return)
    db.session.query(UserSettings).filter_by(
        user_id=seed_user["user"].id,
    ).one().planned_retirement_date = retires_on
    db.session.commit()
    return account


def _projection(seed_user):
    """Return the one account's projection, pictured on 2026-03-01."""
    [projection] = _picture(seed_user["user"].id, as_of=_NOW).projections
    return projection


class TestAPlannedWithdrawalReachesTheProjection:
    """Money planned out of the account is out of every later balance."""

    def test_it_takes_the_withdrawal_and_the_growth_it_would_have_earned(
        self, db, seed_user, seed_periods,
    ):
        """$1,000.00 out on 03-26 is $1,070.00 less on 2027-03-25.

        Those two days are 365 days of growth apart, the withdrawal's own day
        included, so at 7% a year the money would have become
        1,000.00 * 1.07 = 1,070.00.  Each projection is rounded to the cent
        once, so their difference is that within a cent.

        The projection ignored the withdrawal entirely until this task.
        """
        account = _plan(
            seed_user, seed_periods,
            retires_on=_RETIRES_ON, annual_return="0.07000",
        )
        before = _projection(seed_user)
        create_transfer(
            seed_user, account, seed_user["account"], seed_periods[5],
            amount=Decimal("1000.00"), due_date=date(2026, 3, 26),
        )
        db.session.commit()
        after = _projection(seed_user)

        lost = before["projected_balance"] - after["projected_balance"]
        assert abs(lost - Decimal("1070.00")) <= Decimal("0.01")
        # The paycheck before it is untouched: it left on its own day.
        assert after["path"][0] == before["path"][0]
        assert after["current_balance"] == before["current_balance"]

    def test_an_account_stating_no_return_moves_by_its_transfers(
        self, db, seed_user, seed_periods,
    ):
        """No parameters, $20,000.00, $250.00 planned in on 03-13.

        20,000.00 through the current paycheck and 20,250.00 after it.  It was
        drawn flat at today's balance until this task.
        """
        account = _plan(
            seed_user, seed_periods,
            retires_on=date(2026, 4, 1), annual_return="0.07000",
        )
        db.session.delete(_params(account))
        create_transfer(
            seed_user, seed_user["account"], account, seed_periods[5],
            amount=Decimal("250.00"), due_date=date(2026, 3, 13),
        )
        db.session.commit()

        projection = _projection(seed_user)
        assert projection["annual_return_rate"] is None
        assert projection["path"] == [
            Decimal("20000.00"), Decimal("20250.00"), Decimal("20250.00"),
        ]
        assert projection["projected_balance"] == Decimal("20250.00")


class TestTheCurrentPaychecksMoneyIsInTheProjection:
    """What settled or was entered since the last payday counts (plan#4203).

    Every account here returns 0%, so the projection is the balance itself.
    The seed was the balance of 02-26, the day before the current paycheck, so
    both of these were missing until the next payday passed.
    """

    def test_a_balance_entered_this_paycheck(
        self, db, seed_user, seed_periods,
    ):
        """$25,000.00 entered on 02-28 is what the account retires with."""
        account = _plan(
            seed_user, seed_periods,
            retires_on=_RETIRES_ON, annual_return="0",
        )
        append_balance_assertion(
            db.session, account, Decimal("25000.00"),
            settle_instant_on(date(2026, 2, 28)),
        )
        db.session.commit()

        projection = _projection(seed_user)
        assert projection["current_balance"] == Decimal("25000.00")
        assert projection["projected_balance"] == Decimal("25000.00")

    def test_a_transfer_filed_last_paycheck_and_settled_in_this_one(
        self, db, seed_user, seed_periods,
    ):
        """$1,000.00 filed under 02-13 that settled on 02-28: 21,000.00."""
        account = _plan(
            seed_user, seed_periods,
            retires_on=_RETIRES_ON, annual_return="0",
        )
        create_settled_transfer(
            seed_user, db.session, seed_user["account"], account,
            seed_periods[3],
            amount=Decimal("1000.00"), settled_on=date(2026, 2, 28),
        )
        db.session.commit()

        projection = _projection(seed_user)
        assert projection["projected_balance"] == Decimal("21000.00")


class TestTheWhatIfRateReachesTheProjection:
    """The assumed-return box governs the days still to come, and only those."""

    def test_the_typed_rate_grows_every_day_after_today(
        self, db, seed_user, seed_periods,
    ):
        """7% through today, then the typed 5% to the retirement date.

        $20,000.00 from 2026-01-02 through today, 2026-03-01, is 59 days at the
        account's stored 7%; 2026-03-02 through 2027-03-25 is 389 days at 5%:

            20,000.00 * 1.07 ** (59 / 365) * 1.05 ** (389 / 365)

        The balance is rounded where the rate changes and at the end, so the
        two agree within a cent.
        """
        _plan(
            seed_user, seed_periods,
            retires_on=_RETIRES_ON, annual_return="0.07000",
        )
        inputs = load_retirement_inputs(
            BalanceContext.build(seed_user["user"].id, as_of=_NOW),
        )
        typed = picture_at(
            inputs, inputs.plan_with(return_rate_override=Decimal("0.05000")),
        )
        expected = (
            _OPENING
            * Decimal("1.07") ** (Decimal("59") / Decimal("365"))
            * Decimal("1.05") ** (Decimal("389") / Decimal("365"))
        )
        [projection] = typed.projections
        assert abs(projection["projected_balance"] - expected) <= Decimal("0.01")


class TestAPlanPointReadsNothingAgain:
    """What a plan point does not change is read from the database once."""

    def test_a_second_plan_point_issues_no_statement(
        self, db, seed_user, seed_periods,
    ):
        """The stored plan loads everything; a 5% what-if then loads nothing.

        The retire-later search pictures a page's accounts at ten or so plan
        points, and each one re-read every account's payroll rows and its
        transfers in, so this account has both: a job that funds it and a
        transfer planned in.
        """
        account = _plan(
            seed_user, seed_periods,
            retires_on=_RETIRES_ON, annual_return="0.07000",
        )
        _params(account).salary_profile_id = make_salary_profile(
            seed_user, db.session, pay=Decimal("3000.00"),
        ).id
        _params(account).annual_contribution_limit = Decimal("23500.00")
        create_transfer(
            seed_user, seed_user["account"], account, seed_periods[5],
            amount=Decimal("250.00"), due_date=date(2026, 3, 13),
        )
        db.session.commit()

        def _render():
            inputs = load_retirement_inputs(
                BalanceContext.build(seed_user["user"].id, as_of=_NOW),
            )
            return inputs, picture_at(inputs, inputs.stored_plan)

        (inputs, stored), loading = capture_sql_statements(_render)
        # The control: the counter sees this account's transfers being read.
        assert any("budget.transfers" in sql for sql, _ in loading)

        typed, again = capture_sql_statements(lambda: picture_at(
            inputs, inputs.plan_with(return_rate_override=Decimal("0.05000")),
        ))
        assert again == []
        # And it is a different plan, not the first one answered twice.
        assert (
            typed.projections[0]["projected_balance"]
            < stored.projections[0]["projected_balance"]
        )


class TestOneContributionDay:
    """The solver and the needed line pay in on the day the fold does."""

    def test_paying_in_the_solved_amount_reaches_the_target(
        self, db, seed_user, seed_periods,
    ):
        """The fold, given the solved amount each paycheck, ends on the target.

        A Roth IRA, so a dollar in it is a dollar toward the after-tax target,
        with nothing paid into it today.  The solved amount is rounded to the
        cent, so it misses by at most half a cent on each payday, grown to the
        horizon: ten years hold 260 paydays, each grown at most
        1.07 ** 10 = 1.97 times, so 260 * 1.97 * $0.005 = $2.56, and a cent
        of the fold's own rounding.

        Landing the money at the paycheck's END, or counting the paycheck
        whose payday has already come, each misses by thousands here.
        """
        account = _plan(
            seed_user, seed_periods, retires_on=date(2036, 2, 28),
            annual_return="0.07000", type_name="Roth IRA",
        )
        make_salary_profile(seed_user, db.session, pay=Decimal("3000.00"))
        db.session.commit()

        ctx = BalanceContext.build(seed_user["user"].id, as_of=_NOW)
        inputs = load_retirement_inputs(ctx)
        picture = picture_at(inputs, inputs.stored_plan)
        lever = retirement_levers.compute_lever_data(inputs)["contribution"]
        assert lever["state"] == "solved"
        # The premise: a shortfall large enough that a day's error shows.
        assert lever["solved_amount"] > Decimal("1000.00")

        [funded] = balance_at.forward_balances(
            [account], ctx, [picture.axis[-1].end_date],
            {account.id: _OPENING},
            {account.id: ProjectionLevers(
                contribution=lever["solved_amount"],
            )},
        )[account.id]
        missed = funded - picture.net.required_retirement_savings
        assert abs(missed) <= Decimal("2.57")

    def test_the_needed_line_retraces_a_projection_that_hits_its_target(
        self, db, seed_user, seed_periods,
    ):
        """Asked what reaching the projection's own end needs, it redraws it.

        $300.00 every paycheck at 7%.  Worked back from where the projection
        ends, at the same return and the same $300.00, the needed line is the
        projection at every paycheck.  Each step back rounds to the cent, and
        the 28 steps shrink what they carry, so the two stay within 28 half
        cents.  With the money at each paycheck's end instead they part by
        $0.78 a paycheck.
        """
        account = _plan(
            seed_user, seed_periods,
            retires_on=_RETIRES_ON, annual_return="0.07000",
        )
        template = make_transfer_template(
            db.session, seed_user, account, amount="300.00",
        )
        for period in seed_periods:
            generate_transfer_of(template, period)
        db.session.commit()

        picture = _picture(seed_user["user"].id, as_of=_NOW)
        [projection] = picture.projections
        assert projection["employee_per_period"] == Decimal("300.00")
        needed = _build_needed_path(
            projection["projected_balance"], picture.projections,
            picture.axis, picture.blended_return,
        )
        assert len(needed) == len(projection["path"]) == 28
        for need, held in zip(needed, projection["path"]):
            assert abs(need - held) <= Decimal("0.14")
