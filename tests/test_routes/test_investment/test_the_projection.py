"""The growth projection continues the history line: the current period's contribution is in it
once, and its first point is the history's last one, a paycheck later, with or without a saved
schedule covering today.
"""

from datetime import timedelta
from decimal import Decimal

from app.services import balance_at, growth_engine, investment_dashboard_service
from app.services.balance_at import BalanceContext
from app.services.investment_dashboard_service._chart import _projection_start
from app.services.investment_dashboard_service._context import (
    _load_chart_context,
)
from tests._test_helpers import (
    current_pay_period,
    last_covered_day,
    reassert_balance_on,
    settle_instant_on,
)

from ._helpers import (
    _create_investment_account,
    _create_investment_params,
    _make_projected_shadow_income,
)


class TestTheProjectionAppliesEachContributionOnce:
    """deep-quality-hunt #9: the investment dashboard projection applies the
    current period's transfer contribution exactly once.

    The projection once seeded an engine with the END-of-current-period
    balance (which already contains the current period's contribution) while
    also projecting the current period, so the contribution was counted twice
    on the first row and the whole forward curve.  It is the account's own
    balance read further on since plan task plan#4846.
    """

    def test_current_period_transfer_applied_once_in_projection(
        self, auth_client, seed_user, db, seed_periods_today,
    ):
        """A $1,000 current-period transfer is applied once, not twice.

        Setup (0% return isolates the contribution from growth):
          401(k) anchored at the current period at $10,000.
          $1,000 PROJECTED shadow contribution in the current period.

        The modelled end-of-current balance = 10,000 + 1,000 = $11,000: the
        displayed tile, and the history line's last point.  Nothing else is
        planned and nothing is earned, so every projected point is $11,000.00
        too.  A double count would land the first at $12,000.00.

        **The first point was $12,000.00 until plan task plan#4846**, for
        another reason: the engine spread a ONE-TIME transfer over every
        period to come as if it recurred.  Ruling plan#4198 took that average
        out of the projection.
        """
        from app.services.investment_dashboard_service import (  # pylint: disable=import-outside-toplevel
            compute_dashboard_data,
        )

        acct = _create_investment_account(
            seed_user, db.session, type_name="401(k)",
            name="Double-count 401k", balance="10000.00",
        )
        _create_investment_params(
            db.session, acct.id,
            assumed_annual_return=Decimal("0.00000"),
            annual_contribution_limit=Decimal("100000.00"),
        )
        current_period = current_pay_period(
            seed_user["user"].id,
        )
        assert current_period is not None
        _make_projected_shadow_income(
            seed_user, acct, current_period, Decimal("1000.00"), db.session,
        )

        data = compute_dashboard_data(seed_user["user"].id, acct)

        # Displayed tile = the modelled end-of-current balance.
        assert data["current_balance"] == Decimal("11000.00")

        # The two lines MEET: the history line's last point is the balance the
        # projection seeds from, so there is no step at the Today marker for a
        # caption to explain (ruling R-AF).
        history = data["history_balances"]
        chart_balances = data["chart_balances"]
        assert history, "the chart should render modelled history"
        assert chart_balances, "chart should project the horizon forward"
        assert Decimal(history[-1]) == Decimal("11000.00")

        # ...and nothing more arrives on any later paycheck.
        assert {Decimal(value) for value in chart_balances} == {
            Decimal("11000.00"),
        }


class TestTheProjectionOpensOnALapsedSchedule:
    """Plan step **C2-e**: the axis opens the day after the clock's paycheck, ALWAYS.

    Ruling R-AF opens the /investment chart's axis on the day after the
    history line's last valued point.  **The state this grades is an owner
    whose generated schedule has run out**, which nothing forces them to fix:
    no saved period CONTAINS today there, and the paycheck that does is a
    projection at the owner's cadence.
    """

    def test_the_axis_opens_after_the_projected_paycheck_covering_today(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The schedule ended months ago; the axis still opens on a payday.

        ``seed_periods`` opens 2026-01-02 and runs ten biweekly periods, so it
        closes 2026-05-21 -- behind the suite's clock.  There is no current
        period, and every axis period is a PROJECTION at the owner's cadence.
        """
        user_id = seed_user["user"].id
        assert current_pay_period(user_id) is None, (
            "this test needs a LAPSED schedule; the fixture changed"
        )
        ctx = _load_chart_context(user_id)
        # The feed PRESERVES the "no current period" answer (plan step C2-f2c,
        # ledger row P19): the TOTAL search beside the one it uses would answer
        # with a PROJECTED period carrying ``period_id = None``, which
        # ``_resolve_current_balance`` would then use to index a map keyed by
        # ``budget.pay_periods.id``.
        assert ctx.current_period is None

        opens_on = _projection_start(ctx.balance_ctx)
        covering = ctx.balance_ctx.calendar().span_containing(
            ctx.balance_ctx.as_of,
        )
        assert opens_on == covering.end_date + timedelta(days=1)
        head = ctx.balance_ctx.calendar().projection_axis(
            opens_on, opens_on + timedelta(days=365),
        )[0]
        assert head.start_date == opens_on
        assert head.period_id is None

    def test_the_first_plotted_point_is_one_axis_period_of_growth(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The money form of the same property, hand-checked against the span.

        With no contributions configured the first chart point is the balance
        the line opens on compounded over the head period's own inclusive
        span, and what was put in is that opening balance alone: no day's
        growth is counted twice and none is skipped.  Under the defect the
        span started before the opening balance's own date.
        """
        user_id = seed_user["user"].id
        acct = _create_investment_account(
            seed_user, db.session, name="Lapsed Roth", balance="100000.00",
        )
        _create_investment_params(db.session, acct.id)
        db.session.commit()

        chart = investment_dashboard_service.compute_growth_chart_data(
            user_id, acct, 1, None,
        )
        bctx = BalanceContext.build(user_id)
        opens_on = _projection_start(bctx)
        head = bctx.calendar().projection_axis(
            opens_on, opens_on + timedelta(days=365),
        )[0]
        opening = balance_at.balance_at(
            acct, bctx, opens_on - timedelta(days=1),
        )
        # 7.0% is ``_create_investment_params``' default assumed return.
        rate = growth_engine.span_return_rate(
            Decimal("0.07000"), head.start_date, head.end_date,
        )
        assert Decimal(chart["chart_contributions"][0]) == opening
        # Within a cent: the balance carries fractions of one from the balance
        # entry on, and *opening* is already rounded.
        assert abs(
            Decimal(chart["chart_balances"][0]) - opening * (1 + rate)
        ) <= Decimal("0.01")


class TestTheProjectionContinuesTheHistory:
    """Rulings R-AE / R-AF: the chart's two lines MEET, and nothing is filtered.

    The chart draws modelled HISTORY through the current pay period and then a
    PROJECTION, and both are the account's ordinary modelled balance.  The
    projection's opening balance once had its modelled growth filtered out, so
    the line started BELOW the history line by every cent the account had
    earned since its last balance entry: measured $161.31 / $109.10 / $292.11
    on the three real accounts (finding N-80).
    """

    def test_the_projection_opens_where_the_history_closes(
        self, seed_user, db, seed_periods_today,
    ):
        """The first projected point is the history's last, compounded once.

        The identity holds to a cent and it is what fires on BOTH regressions:
        restore the ACCRUAL filter and the seed drops to the un-grown basis, and open
        the axis at today instead of the day after the history ends and the
        first point carries a different span.  A bare "the projection rises"
        assertion catches neither -- it is true of every configuration.

        The opening assertion is restamped into the PAST so the account has
        modelled growth to lose (``account_service.create_account`` anchors at
        the current period and stamps the row with the database clock, which the
        suite's frozen today does not reach -- findings N-65 / N-77).
        """
        acct = _create_investment_account(
            seed_user, db.session, name="Grown 401k", balance="50000.00",
        )
        _create_investment_params(db.session, acct.id)
        # Anchor a full period back, so the history line has grown by the time
        # it reaches the current period's end.
        reassert_balance_on(
            db.session, acct,
            settle_instant_on(seed_periods_today[0].start_date),
        )
        db.session.commit()

        data = investment_dashboard_service.compute_dashboard_data(
            seed_user["user"].id, acct,
        )
        history = data["history_balances"]
        assert history, "the chart should render modelled history"
        # It HAS grown -- otherwise the ACCRUAL filter would be undetectable.
        assert Decimal(history[-1]) > Decimal("50000.00")

        bctx = BalanceContext.build(seed_user["user"].id)
        current = current_pay_period(seed_user["user"].id)
        seed = balance_at.balance_at(acct, bctx, last_covered_day(current))
        # The seed IS the history line's last point (ruling R-AE) ...
        assert Decimal(history[-1]) == seed
        # ... and the first projected point is that seed compounded over ONE
        # period of the axis that opens the next day (ruling R-AF), read off
        # the same door the chart resolves its axis through (plan step C2-e).
        # 7.0% is ``_create_investment_params``' default assumed return.
        axis_head = bctx.calendar().projection_axis(
            last_covered_day(current) + timedelta(days=1),
            last_covered_day(current) + timedelta(days=365),
        )[0]
        rate = growth_engine.span_return_rate(
            Decimal("0.07000"), axis_head.start_date, axis_head.end_date,
        )
        # Within a cent: the balance carries fractions of one from the balance
        # entry on, and *seed* is already rounded.
        assert abs(
            Decimal(data["chart_balances"][0]) - seed * (1 + rate)
        ) <= Decimal("0.01")
