"""/investment's two forward lines are the account's own balance read further on (task plan#4846).

Rulings **plan#4198** (a real account's projection is the balance every other
page reads) and **plan#4842** (the what-if is the same balance with the typed
contribution in place of what recurs).

**The schedule every pinned case reads**, the ``seed_periods`` fixture: ten
biweekly paychecks from 2026-01-02, the last of them 05-08 .. 05-21, projected
at the same rhythm past it.  Every account is asserted at $20,000.00 on
2026-01-02 and the chart is drawn on **2026-03-01**, inside the paycheck
02-27 .. 03-12.  So four paydays are after the balance entry and behind the
axis (01-16, 01-30, 02-13, 02-27), and a one-year axis opens on 03-13 and holds
27 paychecks, the last of them 2027-03-12 .. 2027-03-25, since it covers the
day 365 days after it opens.

Most cases set the return to 0%, so every figure is a count of paydays times an
amount.
"""

from datetime import date
from decimal import Decimal

from app.extensions import db
from app.services import investment_dashboard_service
from app.services.balance_at import BalanceContext, ProjectionLevers
from app.services.investment_dashboard_service._chart import (
    _assemble_chart_context,
)
from app.services.investment_dashboard_service._context import _ChartContext
from app.services.paycheck_contributions import (
    LimitReached,
    PaycheckContribution,
)
from app.services.projection_inputs import load_investment_params_for_accounts
from tests._test_helpers import (
    create_transfer,
    make_investment_account,
    recording_folds,
)

from ._helpers import (
    _create_deduction,
    _create_investment_account,
    _create_investment_params,
    _create_salary_profile,
    _extract_data_attr,
)

# Inside the fifth paycheck, 02-27 .. 03-12.
_NOW = date(2026, 3, 1)

_AXIS_PAYDAYS = 27


def _account(seed_user, seed_periods, *, annual_return="0", deduction=None,
             limit=None, type_name="401(k)"):
    """Build the $20,000.00 account a pinned case draws.

    Args:
        seed_user: The ``seed_user`` fixture dict.
        seed_periods: The ten saved paychecks.
        annual_return: The assumed annual return, as a string.
        deduction: A flat dollar amount off each paycheck, or ``None``.
        limit: The annual contribution limit, as a string, or ``None``.
        type_name: The account's type.

    Returns:
        The account.
    """
    account = make_investment_account(
        seed_user, db.session, seed_periods[0], Decimal("20000.00"),
        type_name=type_name,
    )
    params = load_investment_params_for_accounts([account])[account.id]
    params.assumed_annual_return = Decimal(annual_return)
    params.annual_contribution_limit = (
        None if limit is None else Decimal(limit)
    )
    if deduction is not None:
        profile = _create_salary_profile(
            db.session, seed_user["user"].id, seed_user["scenario"].id,
        )
        _create_deduction(db.session, profile.id, account.id, deduction)
    db.session.commit()
    return account


def _planned(seed_user, from_account, to_account, period, amount):
    """Plan one transfer of *amount* into *period*, not recurring."""
    create_transfer(
        seed_user, from_account, to_account, period, amount=Decimal(amount),
    )
    db.session.commit()


def _chart(seed_user, account, what_if=None):
    """Return *account*'s one-year chart drawn on 2026-03-01."""
    balance_ctx = BalanceContext.build(seed_user["user"].id, as_of=_NOW)
    chart = _assemble_chart_context(
        account,
        _ChartContext(
            balance_ctx=balance_ctx,
            current_period=balance_ctx.calendar().period_containing(_NOW),
            planned_retirement_date=None,
        ),
        1, what_if,
    )
    assert len(chart["chart_balances"]) == _AXIS_PAYDAYS
    return chart


class TestTheTwoLinesDifferByTheTypedAmountAlone:
    """What is planned once, in or out, is in both lines."""

    def test_a_withdrawal_and_a_one_time_transfer_are_in_both(
        self, db, seed_user, seed_periods,
    ):
        """$500.00 a paycheck, $1,000.00 out of 03-27's and $2,000.00 into 04-10's.

        At 0%: 20,000 + 4 * 500 = 22,000.00 where the axis opens.  Then
        22,500.00; 23,000 - 1,000 = 22,000.00; 22,500 + 2,000 = 24,500.00; and
        after all 27 paydays 22,000 + 27 * 500 - 1,000 + 2,000 = 36,500.00.

        Typing the $500.00 already deducted draws the same line.  Typing zero
        leaves 22,000 - 1,000 + 2,000 = 23,000.00, which is 27 * 500 =
        13,500.00 less.  The what-if was an engine run that held neither
        planned transfer until this task.
        """
        account = _account(seed_user, seed_periods, deduction="500.00")
        checking = seed_user["account"]
        _planned(seed_user, account, checking, seed_periods[6], "1000.00")
        _planned(seed_user, checking, account, seed_periods[7], "2000.00")

        same = _chart(seed_user, account, "500.00")
        assert same["history_balances"][-1] == "22000.00"
        assert same["chart_balances"][:3] == [
            "22500.00", "22000.00", "24500.00",
        ]
        assert same["projection_end"] == Decimal("36500.00")
        assert same["what_if_balances"] == same["chart_balances"]
        assert same["comparison"]["difference"] == Decimal("0.00")
        assert same["comparison"]["is_zero"] is True

        stopped = _chart(seed_user, account, "0")["comparison"]
        assert stopped["committed_end"] == Decimal("36500.00")
        assert stopped["whatif_end"] == Decimal("23000.00")
        assert stopped["difference"] == Decimal("-13500.00")
        assert (stopped["is_positive"], stopped["is_zero"]) == (False, False)

    def test_typing_what_the_page_says_goes_in_changes_nothing(
        self, auth_client, db, seed_user, seed_periods_today,
    ):
        """The page offers $500.00; typing it reads "$0.00 -- same as current plan".

        Through the two routes, at a 7% return and a two-year horizon.  The
        engine's what-if read a figure that was not zero here.
        """
        account = _create_investment_account(seed_user, db.session)
        _create_investment_params(db.session, account.id)
        profile = _create_salary_profile(
            db.session, seed_user["user"].id, seed_user["scenario"].id,
        )
        _create_deduction(db.session, profile.id, account.id, "500.00")
        db.session.commit()
        url = f"/accounts/{account.id}/investment"

        page = auth_client.get(url)
        assert b"currently $500.00 per period" in page.data
        assert b'placeholder="500.00"' in page.data

        chart = auth_client.get(
            f"{url}/growth-chart?horizon_years=2&what_if_contribution=500.00",
            headers={"HX-Request": "true"},
        )
        assert b"$0.00 -- same as current plan" in chart.data
        # And the lines are lines: the deductions and the growth are in them.
        committed = _extract_data_attr(chart.data, "balances")
        assert Decimal(committed[-1]) > Decimal(committed[0]) + 500 * 50


class TestAFullLimitIsNotThePlan:
    """Ruling plan#4915: the amount set, and what a yearly cap left of one paycheck."""

    def test_both_pages_state_the_amount_set_beside_the_cut_paycheck(
        self, auth_client, db, seed_user, seed_periods_today,
    ):
        """$500.00 set under a $0.00 limit: $500.00, and $0.00 this paycheck.

        A $0.00 limit is met on every paycheck, so the case reads the same on
        whatever day the suite runs.  The what-if box offered $0.00 until this
        task, the amount this paycheck took.
        """
        account = _create_investment_account(seed_user, db.session)
        _create_investment_params(
            db.session, account.id,
            annual_contribution_limit=Decimal("0.00"),
        )
        profile = _create_salary_profile(
            db.session, seed_user["user"].id, seed_user["scenario"].id,
        )
        _create_deduction(db.session, profile.id, account.id, "500.00")
        db.session.commit()
        cut = b"$0.00 this paycheck: limit reached"

        page = auth_client.get(f"/accounts/{account.id}/investment")
        assert cut in page.data
        assert b"currently $500.00 per period" in page.data
        assert b'placeholder="500.00"' in page.data

        retirement = auth_client.get("/retirement")
        assert retirement.status_code == 200
        assert b"you $500.00 a paycheck" in retirement.data
        assert cut in retirement.data

    def test_the_note_names_the_day_it_starts_again(self, app):
        """"$0.00 this paycheck: limit reached, starts again January 1"."""
        with app.test_request_context():
            note = app.jinja_env.get_template(
                "_money_macros.html",
            ).module.limit_note
            assert note(PaycheckContribution(
                amount_set=Decimal("1400.00"), employer=Decimal("0"),
                year_to_date=Decimal("24500.00"),
                limit_reached=LimitReached(
                    this_paycheck=Decimal("0"),
                    starts_again=date(2027, 1, 1),
                ),
            )) == (
                "$0.00 this paycheck: limit reached, starts again January 1"
            )
            assert note(PaycheckContribution(
                amount_set=Decimal("1400.00"), employer=Decimal("0"),
                year_to_date=Decimal("0"),
            )) == ""


class TestWhatWasPutIn:
    """The dashed line: the balance with its growth taken out."""

    def test_it_moves_by_the_money_in_and_out_and_never_by_growth(
        self, db, seed_user, seed_periods,
    ):
        """The first case's plan at 7%: the same steps from the opening balance.

        The line opens on the history's last balance, growth and all, then
        moves by +500.00; +500.00 - 1,000.00; +500.00 + 2,000.00; and in all by
        27 * 500 - 1,000 + 2,000 = 14,500.00.  Every figure is exact, since
        the fold credits whole cents.  It only ever rose until this task: a
        withdrawal was not in it.
        """
        account = _account(
            seed_user, seed_periods, annual_return="0.07000",
            deduction="500.00",
        )
        checking = seed_user["account"]
        _planned(seed_user, account, checking, seed_periods[6], "1000.00")
        _planned(seed_user, checking, account, seed_periods[7], "2000.00")

        chart = _chart(seed_user, account)
        opening = Decimal(chart["history_balances"][-1])
        assert opening > Decimal("22000.00")
        put_in = [
            Decimal(value) - opening for value in chart["chart_contributions"]
        ]
        assert put_in[:3] == [
            Decimal("500.00"), Decimal("0.00"), Decimal("2500.00"),
        ]
        assert put_in[-1] == Decimal("14500.00")
        # The growth is the gap between the two lines, and it widens.
        assert (
            Decimal(chart["chart_balances"][0])
            - Decimal(chart["chart_contributions"][0])
        ) < (
            Decimal(chart["chart_balances"][-1])
            - Decimal(chart["chart_contributions"][-1])
        )


class TestWhatCheckingPaysArrives:
    """A transfer in is credited whole, whatever its date or the year's limit."""

    def test_a_transfer_past_the_years_limit_is_credited_whole(
        self, db, seed_user, seed_periods,
    ):
        """$6,500.00 then $1,000.00 into a $7,000.00-limit Roth: 27,500.00.

        The engine capped the second at the $500.00 of room left, so $500.00
        left checking and arrived nowhere (finding plan#4201).
        """
        account = _account(
            seed_user, seed_periods, limit="7000.00", type_name="Roth IRA",
        )
        checking = seed_user["account"]
        _planned(seed_user, checking, account, seed_periods[5], "6500.00")
        _planned(seed_user, checking, account, seed_periods[6], "1000.00")

        chart = _chart(seed_user, account)
        assert chart["chart_balances"][:2] == ["26500.00", "27500.00"]
        assert chart["projection_end"] == Decimal("27500.00")

    def test_an_overdue_planned_transfer_is_still_coming(
        self, db, seed_user, seed_periods,
    ):
        """$1,000.00 planned for 01-30 and never settled: 21,000.00 throughout.

        The balance holds it from the day after today, so it is in the history
        line's last point and in every projected one.  The engine's line held
        it in neither (finding plan#4202).
        """
        account = _account(seed_user, seed_periods)
        _planned(
            seed_user, seed_user["account"], account, seed_periods[2],
            "1000.00",
        )

        chart = _chart(seed_user, account)
        assert chart["history_balances"][-1] == "21000.00"
        assert set(chart["chart_balances"]) == {"21000.00"}


class TestARenderFoldsTheAccountOncePerLeverSet:
    """The chart, its what-if and the cards sample the pass's folds (plan#4878)."""

    def test_the_typed_line_holds_one_fold_beside_the_committed_one(
        self, db, seed_user, seed_periods,
    ):
        """Two lines, two folds to the axis's end, and no day folded twice."""
        account = _account(
            seed_user, seed_periods, annual_return="0.07", deduction="500.00",
        )
        with recording_folds() as folds:
            chart = _chart(seed_user, account, "650.00")

        assert chart["comparison"]["is_positive"] is True
        stored = [
            reach for _id, levers, reach in folds
            if levers == ProjectionLevers()
        ]
        typed = [
            reach for _id, levers, reach in folds
            if levers == ProjectionLevers(contribution=Decimal("650.00"))
        ]
        # The axis's last day, read by each line.
        assert stored[-1] == date(2027, 3, 25)
        assert typed == [date(2027, 3, 25)]
        assert len(stored) + len(typed) == len(folds)
        assert all(a < b for a, b in zip(stored, stored[1:]))

    def test_a_page_folds_again_only_for_a_later_day(
        self, db, seed_user, seed_periods_today,
    ):
        """Every card and both lines of one page: each fold runs past the last."""
        account = _account(
            seed_user, seed_periods_today, annual_return="0.07",
            deduction="500.00",
        )
        with recording_folds() as folds:
            investment_dashboard_service.compute_dashboard_data(
                seed_user["user"].id, account,
            )

        reaches = [reach for *_, reach in folds]
        assert len(reaches) >= 2
        assert all(a < b for a, b in zip(reaches, reaches[1:]))
        assert {levers for _id, levers, _reach in folds} == {
            ProjectionLevers(),
        }
