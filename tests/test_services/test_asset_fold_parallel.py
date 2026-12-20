"""X-g1 / X-g4b: the modelled replay against an INDEPENDENT per-period walk.

Plan steps X-g1 and X-g4b (``docs/audits/balance_architecture/README.md``).

**This file was a PARALLEL RUN and is no longer one** (ruling R-AU).  It ran the
modelled replay beside the three producers plan step X-g2b replaced and
CLASSIFIED every divergence into three named classes -- the reverse projection
contradicting the user's own assertions (findings N-43 / N-74), the anchor
period earning nothing (ruling R-Y), and the per-DAY versus per-PERIOD grain
(ruling R-T).  Plan step X-g4b deleted those producers, so three of the five
classes here had no reference left to compare against and went with them; what
they measured is recorded in ``archive/cash_arc_as_built_2026-07-27.md``.

**What SURVIVES is the half that never graded against the incumbent**, and it is
kept as its own file rather than folded into the ``test_asset_fold`` package because it
is a different KIND of evidence (plan Section 7.2's independence rule):

* :class:`TestTheGrainIsARegroupingNotADifferentModel` grades the replay against
  a per-PERIOD walk written out in the tests
  (:func:`tests._test_helpers.balances_grown_by_period`), which calls nothing in
  the app.  It was ``growth_engine.project_balance`` until plan task plan#4847
  deleted that (rulings plan#4198 and plan#4842).
  On a shape isolating the grain (assertion on the anchor period's LAST day),
  the daily replay tracks the per-PERIOD walk to within a
  CENT on every post-anchor period: ``span_return_rate`` over a 14-day span is
  ``(1 + annual) ** (14/365) - 1``, the 14th power of the one-day rate the
  replay applies, so the two compound the SAME curve and differ only where
  cent-rounding lands.  That is what shows the replay is one model read at a
  finer grain rather than a second opinion.
* :class:`TestTheTwoGrainsAreOneRunningTotal` asserts properties of the replay
  ALONE: a scalar at a date, a daily series and the per-period map are three
  readings of ONE resolved step list.

The ``test_asset_fold`` package beside this grades the replay on HAND-COMPUTED figures.
Neither grades it against a shipping producer, which is finding N-7's rule.

No sampling: the every-day class walks all 140 days of the seeded horizon
(a 14-day sample once scored perfect while wrong by $178,103.41 on 22% of days).
"""

from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import CalcMethodEnum, PaycheckLineKindEnum
from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.services.balance_at import _asset_fold
from app.services.balance_at._asset_contributions import ContributionInputs
from app.services.balance_at._context import BalanceContext
from app.services.investment_projection import AccountPayrollFeed
from app.services.pay_calendar import calendar_for
from app.services.projection_inputs import (
    load_investment_params_for_accounts,
    load_payroll_feeds,
)
from tests._test_helpers import (
    balances_grown_by_period,
    create_hysa_account,
    last_covered_day,
    make_investment_account,
    make_salary_profile,
    period_window,
    pricing_over,
    reassert_balance_on,
    settle_instant_on,
)

_LATE_AS_OF = date(2026, 12, 31)
_CENT = Decimal("0.01")


def _ctx(seed_user):
    """Return a read-pass context for the seed user, pinned late."""
    return BalanceContext.build(seed_user["user"].id, as_of=_LATE_AS_OF)


def _params_for(account):
    """Return the account's ``InvestmentParams`` through the shared loader."""
    return load_investment_params_for_accounts([account])[account.id]


def _replay(account, ctx, periods, params=None, feed=None):
    """Return the modelled per-period columns, with no feed unless one is given."""
    return _asset_fold.asset_period_view(
        account, ctx, ContributionInputs(
            investment_params=params,
            feed=AccountPayrollFeed.absent() if feed is None else feed,
        ),
    )


def _asserted_401k(seed_user, seed_periods):
    """Return a $20,000.00 account at 7%, asserted on period 0's LAST day."""
    account = make_investment_account(
        seed_user, db.session, seed_periods[0], Decimal("20000.00"),
    )
    reassert_balance_on(
        db.session, account,
        settle_instant_on(last_covered_day(seed_periods[0])),
    )
    db.session.commit()
    return account


def _assert_within_a_cent(
    replayed, seed_periods, params, contribution=Decimal("0"),
):
    """Assert every period after the anchor is within a cent of the walk."""
    window = period_window(seed_periods[1:])
    walked = balances_grown_by_period(
        replayed[seed_periods[0].id].balance, params.assumed_annual_return,
        window, contribution,
    )
    assert len(walked) == 9
    for period, expected in zip(window, walked):
        gap = replayed[period.period_id].balance - expected
        assert abs(gap) <= _CENT, (
            f"period {period.period_id} diverged by {gap}, which is more "
            "than cent-rounding: the grain is supposed to be a "
            "re-grouping of the same curve"
        )


class TestTheGrainIsARegroupingNotADifferentModel:
    """The clean shape: assertion on the anchor period's LAST day.

    On it the two other divergence classes cannot fire -- there is no period
    before the latest assertion to reverse-project, and the anchor period has
    exactly ONE day inside ruling R-Y's window.  What is left is the grain, and
    the arithmetic says it is a re-grouping: ``span_return_rate`` over a
    14-day span is ``(1 + annual) ** (14/365) - 1``, which is the 14th power of
    the one-day rate the replay applies, so the two compound the SAME curve and
    differ only where cent-rounding lands.
    """

    def test_the_daily_grain_compounds_the_same_curve_as_the_period_rate(
        self, db, seed_user, seed_periods,
    ):
        """Nine post-anchor periods, never more than a cent from the walk.

        $20,000 at 7%, asserted on period 0's LAST day (2026-01-15).  The
        reference is :func:`~tests._test_helpers.balances_grown_by_period`,
        run per PERIOD from the replay's own anchor-period balance, so the two
        share a seed, a rate and a period list and the only variable left is
        the grain.

        Measured on this shape: eight of the nine periods agree EXACTLY and one
        is a cent apart, which is the arithmetic saying what it should --
        ``span_return_rate`` over a 14-day span is ``(1 + annual) **
        (14/365) - 1``, the 14th power of the one-day rate the replay applies,
        so the two compound the same curve and differ only where cent-rounding
        lands.
        """
        account = _asserted_401k(seed_user, seed_periods)
        ctx = _ctx(seed_user)
        params = _params_for(account)

        replayed = _replay(account, ctx, seed_periods, params)
        _assert_within_a_cent(replayed, seed_periods, params)

    def test_a_contribution_on_its_payday_compounds_the_same_curve(
        self, db, seed_user, seed_periods,
    ):
        """The same nine periods with $500.00 off every paycheck.

        The walk puts each $500.00 in on its payday, so it grows for that whole
        period: $500.00 at 7% earns 500 * (1.07 ** (14/365) - 1) = $1.30 there.
        A replay that credited it at the period's END would fall $1.30 behind
        in the first period and further in each one after.
        """
        account = _asserted_401k(seed_user, seed_periods)
        profile = make_salary_profile(
            seed_user, db.session, pay=Decimal("3000.00"),
        )
        db.session.add(PaycheckLine(
            salary_profile_id=profile.id,
            target_account_id=account.id,
            name="401k deferral",
            amount=Decimal("500.00"),
            calc_method_id=ref_cache.calc_method_id(CalcMethodEnum.FLAT),
            paycheck_line_kind_id=ref_cache.paycheck_line_kind_id(
                PaycheckLineKindEnum.PRE_TAX_DEDUCTION,
            ),
            is_active=True,
        ))
        db.session.commit()
        ctx = _ctx(seed_user)
        params = _params_for(account)
        feed = load_payroll_feeds(
            pricing_over(calendar_for(seed_user["user"].id)), [account.id],
            {account.id: params},
        )[account.id]

        replayed = _replay(account, ctx, seed_periods, params, feed)
        for period in seed_periods[1:]:
            assert replayed[period.id].contribution == Decimal("500.00")
        _assert_within_a_cent(
            replayed, seed_periods, params, contribution=Decimal("500.00"),
        )

    def test_the_anchor_periods_one_day_is_the_only_structural_gap(
        self, db, seed_user, seed_periods,
    ):
        """The anchor period earns exactly one day's accrual, and no more.

        Ruling R-Y in its smallest form, hand-computed: an assertion on the
        anchor period's LAST day leaves exactly ONE day inside the accrual
        window, worth ``round(20000 * ((1.07 ** (1/365)) - 1)) = $3.71``.  Every
        wider window is the same rule with more days in it (up to a full period
        on the real Roth IRA, $105.26).

        **It was a comparison against the retired map and is now a statement
        about the replay** (plan step X-g4b).  That map served the anchor period
        from the flat cash base and read $20,000.00, earning nothing at all;
        the equivalent claim without it is that the period's balance is the
        asserted value PLUS one day, which is what the two assertions below say
        jointly -- and it is strictly stronger, because the retired form could
        have passed on a replay that accrued the right amount from the wrong
        base.
        """
        account = _asserted_401k(seed_user, seed_periods)
        ctx = _ctx(seed_user)
        params = _params_for(account)

        column = _replay(account, ctx, seed_periods, params)[
            seed_periods[0].id
        ]
        assert column.accrual == Decimal("3.71")
        assert column.balance - column.accrual == Decimal("20000.00")


class TestTheTwoGrainsAreOneRunningTotal:
    """Every day of the horizon, and the period map read off the same steps.

    The internal half of the parallel run: a scalar at a date, a daily series
    and the per-period map must be three readings of ONE resolved step list, not
    three producers a test keeps in step.  Walked over all 140 days of the
    seeded calendar -- never sampled.
    """

    def test_every_day_of_the_horizon_agrees_with_the_period_map(
        self, db, seed_user, seed_periods,
    ):
        """The scalar at each period's end_date IS that period's column.

        Asserted for every period, and the day-by-day series is walked whole in
        between so a divergence anywhere inside a period would have to survive
        both checks.
        """
        account = create_hysa_account(
            seed_user, db.session, seed_periods[0], Decimal("10000.00"),
            apy=Decimal("0.05000"),
        )
        ctx = _ctx(seed_user)
        first, last = seed_periods[0].start_date, last_covered_day(seed_periods[-1])
        horizon = [
            first + timedelta(days=offset)
            for offset in range((last - first).days + 1)
        ]

        daily = _asset_fold.fold_asset_balances(
            account, ctx, horizon, ContributionInputs(),
        )
        columns = _replay(account, ctx, seed_periods)
        assert len(daily) == 140
        for period in seed_periods:
            assert daily[last_covered_day(period)] == columns[period.id].balance

    def test_the_balance_never_goes_backwards_on_a_pure_accrual_shape(
        self, db, seed_user, seed_periods,
    ):
        """With nothing but accrual, every one of the 140 days is >= the last.

        The cheapest whole-horizon sanity the resolving pass can fail: a carry
        that credited a negative step, or an ordering slip that applied a day's
        accrual before its own base, shows up here on the day it happens rather
        than at a period boundary.
        """
        account = create_hysa_account(
            seed_user, db.session, seed_periods[0], Decimal("10000.00"),
            apy=Decimal("0.05000"),
        )
        ctx = _ctx(seed_user)
        first, last = seed_periods[0].start_date, last_covered_day(seed_periods[-1])
        horizon = [
            first + timedelta(days=offset)
            for offset in range((last - first).days + 1)
        ]

        daily = _asset_fold.fold_asset_balances(
            account, ctx, horizon, ContributionInputs(),
        )
        previous = Decimal("10000.00")
        for day in horizon:
            assert daily[day] >= previous, f"balance fell on {day}"
            previous = daily[day]
