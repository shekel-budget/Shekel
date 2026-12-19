"""What each retirement account is worth, today and at retirement: the balance the page shows
against the seam's own, the projection that continues it, and the paychecks it runs over.
"""

from datetime import date, timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import EmployerContributionTypeEnum
from app.models.investment_params import InvestmentParams
from app.models.ref import AccountType, FilingStatus
from app.models.salary_profile import SalaryProfile
from app.services.balance_at import BalanceContext
from app.services.pay_calendar import calendar_for
from app.services import account_service, balance_at, growth_engine, retirement_projection
from tests._test_helpers import (
    record_paydays_across_a_hole,
    rhythm_of,
    all_periods,
    current_pay_period,
    derived_span,
    last_covered_day,
    make_investment_account,
    open_books_before_the_first_assertion,
    start_test_pay_list,
)

from ._helpers import _picture, _add_envelope_expense_with_settled_entries_ret


class TestRetirementProjectionEntryAware:
    """C8-4: per-account current balance routed through canonical producer.

    Pins the R-1 finding for the retirement dashboard's gap-analysis
    inputs: the ``acct_balance_map`` is now built via
    ``balance_resolver.balances_for`` so the per-account
    ``current_balance`` in ``retirement_account_projections`` cannot
    disagree with the grid or /investment dashboard for the same
    inputs.
    """

    def test_retirement_projection_entry_aware(
        self, app, db, seed_user, seed_periods_today,
    ):
        """C8-4: ``current_balance`` in projections == canonical producer value.

        Reproduction:

          - Retirement 401(k) account anchor 50,000.00 on the current
            pay period (created via ``account_service.create_account``
            which writes the matching ``AccountAnchorHistory`` row).
          - One Projected envelope expense on the same account in the
            same period, ``estimated_amount = 500.00``.
          - Three CLEARED debit entries summing 45.71 (20 + 15.71 + 10).
          - InvestmentParams set so the account is loaded into the
            retirement-types filter.
          - Active salary profile so ``compute_gap_data`` reaches the
            ``_project_retirement_accounts`` path that this commit
            touches.

        Hand arithmetic (CRIT-01 / F-009 / R-1) for the CASH BASIS:

          cleared_debit   = 45.71
          uncleared_debit = 0
          sum_credit      = 0
          checking_impact = max(500.00 - 45.71 - 0, 0) = 454.29
          cash basis      = 50,000.00 + 0 - 454.29 = 49,545.71

        Pre-Commit-8 the projection's ``current_balance`` was
        50,000 - 500 = 49,500.00 via the silent-degrade seam.

        **The projection is no longer EQUAL to that basis, and this test used
        to assert it was.**  Ruling R-Y (plan step X-g2b) gives the anchor
        period its own accrual, so an INVESTMENT account is worth more than the
        number last typed into it from the day after it was typed -- the same
        divergence ``TestInvestmentCrossPageEquality`` and
        ``TestPropertyCrossPageEquality`` already state for their kinds.  On a
        clean $50,000 anchor at 7%/yr, measured: ``$0.00`` the day before the
        assertion, ``+$9.27`` the day of it, and ``+$92.77`` at the period end
        the per-period map answers at.

        It passed before only because the anchor row's ``created_at`` came from
        the DATABASE clock, which ``freeze_today`` did not reach -- so the
        assertion was stamped four months PAST the end of its own seeded window
        and the replay had nothing inside the window to accrue from (finding
        N-65).  With the database clock frozen too, the anchor is dated inside
        its own period and the tile carries the accrual it should.

        So the basis is asserted as the hand-computed figure it has always
        been, and the projection is asserted against the SEAM's own modelled
        map -- strictly above the basis, which is what would fail if a surface
        fell back to the cash producer.
        """
        with app.app_context():
            user = seed_user["user"]
            scenario = seed_user["scenario"]
            current_period = current_pay_period(user.id)
            assert current_period is not None

            # Active salary profile so the gap path is reachable.
            filing = db.session.query(FilingStatus).first()
            profile = SalaryProfile(
                period_end_days_before_payday=6,
                user_id=user.id,
                scenario_id=scenario.id,
                filing_status_id=filing.id,
                name="Day Job",
                state_code="NC",
                is_active=True,
            )
            db.session.add(profile)
            start_test_pay_list(profile, Decimal("3076.92"))  # $80,000.00 a year / 26

            inv_type = (
                db.session.query(AccountType)
                .filter_by(name="401(k)").one()
            )
            # ``account_service.create_account`` anchors against the
            # current pay period and writes the matching
            # ``AccountAnchorHistory`` row, so the resolver reads a
            # consistent dated source of truth without an explicit
            # override.
            acct = account_service.create_account(
                account_service.AccountSpec(
                    user_id=user.id,
                    account_type_id=inv_type.id,
                    name="C8 401k",
                    anchor_balance=Decimal("50000.00"),
                ),
            )
            db.session.flush()
            # **Its books open before the entries below** (plan step X-f3c-2b,
            # ruling **R-HG**).  ``create_account`` opens them on the
            # assertion's own day and those entries settle on that same day, so
            # they are inside the $50,000.00 that was declared.  Moves no
            # figure here -- the assertion, which is what every number in the
            # docstring is computed from, does not move.
            open_books_before_the_first_assertion(db.session, acct)

            db.session.add(InvestmentParams(
                account_id=acct.id,
                assumed_annual_return=Decimal("0.07000"),
                employer_contribution_type_id=ref_cache.employer_contribution_type_id(EmployerContributionTypeEnum.NONE),
            ))

            _add_envelope_expense_with_settled_entries_ret(
                db.session,
                seed_user=seed_user,
                account=acct,
                period=current_period,
                category_key="Groceries",
                estimated=Decimal("500.00"),
                settled_amounts=(
                    Decimal("20.00"), Decimal("15.71"), Decimal("10.00"),
                ),
            )
            db.session.commit()

            # The entries-aware CASH BASIS the modelled balance is computed
            # ON: 50,000 - max(500 - 45.71 - 0, 0) = 49,545.71.  Read through
            # the seam's cash-flow view at plan step X-g4b, which deleted the
            # anchor-forward producer this asserted against; that view is the
            # same fold the modelled replay folds beneath its accrual, so the
            # basis under test is genuinely the one the tile is built on.
            ctx = BalanceContext.build(user.id)
            basis = balance_at.cash_balance_map(
                acct, ctx,
            )
            # CRIT-01 / F-009 / R-1: 50000 - max(500 - 45.71, 0)
            #                      = 50000 - 454.29 = 49,545.71.
            # Pre-Commit-8 this was 49,500.00.
            assert basis[current_period.id] == Decimal("49545.71")

            target = next(
                p for p in _picture(user.id).projections
                if p["account"].id == acct.id
            )
            # The projection reads the MODELLED map, which folds ruling R-Y's
            # anchor-period accrual over the cash basis above.  Read once from
            # the seam so this cannot drift from the producer it locks, exactly
            # as the per-kind cross-page classes do.
            modelled = balance_at.balance_map(acct, ctx)
            assert target["current_balance"] == modelled[current_period.id]
            # And the accrual is really there: a surface that fell back to the
            # cash producer would land ON the basis, not above it.
            assert target["current_balance"] > basis[current_period.id]
            # PINNED to the figure, not only to the producer.  The two
            # assertions above are a WIRING identity and an inequality: both
            # survive a wrong RATE, which plan step X-h's adversarial review
            # demonstrated by injecting a 10x return and watching this test
            # stay green.  49,545.71 accruing 7%/yr from the 2026-03-20
            # assertion to the current period's end (2026-03-29, 10 days --
            # $9.27/day at this balance) is 49,637.72.
            assert target["current_balance"] == Decimal("49637.72")


class TestRetirementAnchorInPastModeledHeadlineDatedSeed:
    """Anchor-in-past: modelled headline, and a seed read the day before.

    The displayed per-account ``current_balance`` is the model-from-anchor
    value (so it agrees with the /savings net-worth tile and the /investment
    dashboard).  The forward growth projection seeds from the MODELLED balance
    on the day BEFORE its window opens (plan step X-g2b, rulings R-AB / R-AE).

    **The seed's basis changed and the reason it changed is the point.**  It
    used to be the flat CASH carry, with the current period's own contribution
    subtracted back out, because the window opened INSIDE the period the seed
    was read at the end of -- so something had to be removed or the engine
    re-applied it.  Read the seed a day before the window and the two are
    disjoint: nothing it holds can be re-applied, and nothing it has earned is
    thrown away.  Seeding from the flat cash basis instead now DROPS every cent
    the account earned between its anchor and today, which is the error this
    class newly locks in the other direction.

    Every other retirement test anchors at the CURRENT period, where the three
    candidate seeds nearly coincide, so the divergence is invisible to them.
    """

    def test_displayed_modeled_projection_seeds_cash(
        self, app, db, seed_user, seed_periods_today,
    ):
        """current_balance == modelled; the projection seeds the day before.

        A 401(k) opening at V0 = $100,000, 7% return, no contributions,
        anchored at the FIRST seeded period while today falls in period 4 --
        so the anchor is in the past and the model-from-anchor map compounds
        V0 forward to today, STRICTLY ABOVE the flat $100,000 cash carry.

        Two locks, both falsifiable because the modeled value diverges from
        V0:

          * ``current_balance`` equals the seam's model-from-anchor value at
            today (``balance_at.balance_map[current_period]``) -- the
            DISPLAYED headline is modeled, not the flat cash carry.
          * ``projected_balance`` equals the growth engine re-run from the
            MODELLED balance on the day before the window opens, and equals
            NEITHER the run seeded from the flat cash V0 (which would discard
            the anchor-to-today growth) NOR the run seeded from the modelled
            value at the current period's END (which would compound that
            period twice).  Three seeds, three different answers, so the
            equality is falsifiable in both directions.

        ``seed_user`` sets no retirement horizon (``planned_retirement_date``
        is None, no pensions), so the projection runs over the real
        current-period-forward run; with no deductions / employer match the
        engine inputs are its defaults, so the reconstruction is exact.
        """
        with app.app_context():
            user = seed_user["user"]
            scenario = seed_user["scenario"]
            v0 = Decimal("100000.00")
            past_anchor = seed_periods_today[0]
            acct = make_investment_account(
                seed_user, db.session, past_anchor, v0, name="Past 401k",
            )

            owner_periods = all_periods(user.id)
            current_period = current_pay_period(user.id)
            assert current_period is not None
            assert derived_span(past_anchor).period_index < derived_span(current_period).period_index, (
                "fixture regressed: the anchor must be strictly before today"
            )

            # The seam's model-from-anchor value at today (the figure the
            # rerouted headline now reads), strictly above the flat carry.
            bctx = BalanceContext.build(seed_user["user"].id)
            modeled = balance_at.balance_map(
                acct, bctx,
            )[current_period.id]
            assert modeled > v0, (
                f"modeled {modeled!r} did not compound above the flat anchor "
                f"{v0!r}; the divergence this lock needs is absent"
            )

            # _project_one_account runs project_balance over the real
            # current-period-forward run (no retirement horizon -> no
            # synthetic periods); with no contributions / employer match the
            # other engine kwargs are their defaults.  Seeding from V0 (cash)
            # and from the modeled value give DIFFERENT end balances, so the
            # equality below is non-tautological.
            # A ``PeriodWindow`` off the owner's own calendar, which is what
            # ``growth_engine.project_balance`` is typed for and what
            # ``_project_one_account`` hands it.  It was a list of ORM rows
            # filtered by ordinal, and that only ran while the row still
            # carried an ``end_date`` for the engine to read -- the duck type
            # plan step ``pay_calendar:C4-c`` removed the second inhabitant of.
            forward_periods = calendar_for(user.id).window(
                derived_span(current_period).period_index, len(owner_periods),
            )
            def _run(seed):
                return growth_engine.project_balance(
                    current_balance=seed,
                    assumed_annual_return=Decimal("0.07000"),
                    periods=forward_periods,
                )[-1].end_balance

            # The ruled seed: the modelled balance the day BEFORE the window.
            dated_seed = balance_at.balance_at(
                acct, bctx,
                forward_periods[0].start_date - timedelta(days=1),
            )
            expected_dated = _run(dated_seed)
            # The two errors it sits between: the retired flat cash carry
            # (drops the anchor-to-today growth) and the current period's END
            # (compounds that period twice).
            expected_cash = _run(v0)
            expected_end = _run(modeled)
            assert len({expected_dated, expected_cash, expected_end}) == 3, (
                "the three candidate seeds must diverge for a "
                "non-tautological lock"
            )
            assert expected_cash < expected_dated < expected_end

            target = next(
                p for p in _picture(user.id).projections
                if p["account"].id == acct.id
            )

            # Displayed headline is the modelled value.
            assert target["current_balance"] == modeled
            # The forward projection continues that curve from the day before
            # its own window -- neither restarting from the flat basis nor
            # re-growing the period the window opens in.
            assert target["projected_balance"] == expected_dated
            assert target["projected_balance"] != expected_cash
            assert target["projected_balance"] != expected_end


class TestTheProjectionAxisIsTheOwnersOwnCalendar:
    """Plan step **C2-e**, ledger rows **P7**, **P17**, **P20**, **P22**.

    ``retirement_projection`` built its axis with
    ``growth_engine.generate_projection_periods`` -- a fabricated period list
    with ids numbered from 1 in the same integer namespace as real
    ``budget.pay_periods.id`` (P17) and a ``cadence_days=14`` default that not
    one of its six call sites overrode (P20).  The growth engine applies
    ``periodic_contribution`` -- a per-PAYCHECK figure -- once per axis period,
    so a monthly-paid owner was credited ``365/14`` contributions a year.

    Measured through the real engine, that is **+83%** over twenty years:
    ``$1,300,344.92`` shown against a true ``$711,385.70`` on a $50,000 seed at
    7% with $1,000 a paycheck.  It cost ``$0.00`` on production, whose cadence
    is 14 -- and ``ck_pay_schedule_cadence_range`` permits 1..365, so a
    monthly-paid owner is an ordinary user rather than a contrived one.
    """

    @staticmethod
    def _axis_for(user_id, horizon):
        """Return the axis the retirement projection would run over."""
        # pylint: disable=import-outside-toplevel
        from app.services import retirement_projection
        # The pass carries the owner's calendar, so the two period arguments
        # this took went with pay-calendar plan step C2-f2d-3.
        ctx = retirement_projection.build_projection_context(
            BalanceContext.build(user_id), horizon, None,
        )
        return retirement_projection.resolve_projection_axis(ctx)

    def test_a_monthly_owner_gets_monthly_paychecks_not_biweekly_ones(
        self, app, db, seed_user,
    ):  # pylint: disable=unused-argument
        """The P20 count, at the axis rather than in dollars.

        A monthly schedule bracketing today, and a horizon a year out.  Every
        axis period spans exactly 30 days -- the owner's own cadence, saved and
        projected alike -- so a year holds 12 paychecks and the engine applies
        12 contributions.  The deleted producer put 26 periods in the same span
        whatever the schedule said.
        """
        with app.app_context():
            # pylint: disable=import-outside-toplevel
            from app.services import pay_period_write
            user_id = seed_user["user"].id
            as_of = BalanceContext.build(user_id).as_of
            record_paydays_across_a_hole(
                user_id=user_id,
                first_payday=as_of - timedelta(days=150),
                num_periods=10,
                rhythm=rhythm_of(30),
            )
            db.session.commit()

            axis = self._axis_for(user_id, as_of + timedelta(days=360))
            assert axis[0].start_date <= as_of <= axis[0].end_date
            for period in axis:
                assert (period.end_date - period.start_date).days + 1 == 30, (
                    "an axis period is not one of this owner's paychecks"
                )
            starts = [period.start_date for period in axis]
            assert all(
                (later - earlier).days == 30
                for earlier, later in zip(starts, starts[1:])
            )
            # A 360-day horizon at a 30-day cadence: 12 whole paychecks plus
            # the part-elapsed one the axis opens on.  The firing control is
            # the count a hardcoded biweekly rhythm would have produced.
            assert len(axis) == 13
            assert len(axis) < 26

    def test_the_axis_projects_past_the_saved_schedule_at_that_cadence(
        self, app, db, seed_user,
    ):  # pylint: disable=unused-argument
        """Ledger row **P7**: the calendar ANSWERS past the last payday.

        Past the schedule the periods are projections -- no ``period_id``, so
        nothing can mistake one for a row a foreign key points at -- and they
        continue the saved ordinal sequence, which is the key the projection's
        consumers index on (row **P21**).
        """
        with app.app_context():
            # pylint: disable=import-outside-toplevel
            from app.services import pay_period_write
            user_id = seed_user["user"].id
            as_of = BalanceContext.build(user_id).as_of
            saved = record_paydays_across_a_hole(
                user_id=user_id,
                first_payday=as_of - timedelta(days=60),
                num_periods=4,
                rhythm=rhythm_of(30),
            )
            db.session.commit()
            last_saved_end = saved[-1].start_date + timedelta(days=29)

            axis = self._axis_for(user_id, last_saved_end + timedelta(days=200))
            head = [p for p in axis if p.start_date <= last_saved_end]
            tail = [p for p in axis if p.start_date > last_saved_end]

            assert head and tail
            assert all(period.period_id is not None for period in head)
            assert all(period.period_id is None for period in tail)
            # The ordinals run unbroken ACROSS the boundary, which is what
            # makes them a usable map key where the id is not.
            ordinals = [period.period_index for period in axis]
            assert ordinals == list(range(ordinals[0], ordinals[0] + len(axis)))
            assert len(set(ordinals)) == len(axis)

    def test_with_no_retirement_date_the_axis_runs_to_the_saved_horizon(
        self, app, db, seed_user, seed_periods,
    ):
        """The two arms collapsed into one expression at plan step C2-e.

        The no-horizon arm used to walk the REAL pay periods from the current
        one while the horizon arm built a synthetic list -- two answers to
        "when is this owner's next paycheck", only one of which read the
        schedule.  With no retirement date the axis simply ends at the last day
        the saved schedule covers, and every period in it is saved.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            axis = self._axis_for(user_id, None)
            # ``axis`` holds ``DerivedPeriod`` values, which carry the span
            # already; only the ORM row on the right needs the calendar.
            assert axis[-1].end_date == last_covered_day(seed_periods[-1])
            assert all(period.period_id is not None for period in axis)

    def test_a_retirement_date_already_past_gives_an_EMPTY_axis(
        self, app, db, seed_user, seed_periods,
    ):  # pylint: disable=unused-argument
        """The lever page's ``past_horizon`` state, and it must not raise.

        A stored plan date ages; the settings schema refuses a new past date
        but not an old one that has become past.  No paycheck remains for new
        money to land in, so the axis is empty and the annuity factor is zero
        -- which is the state the contribution lever reports rather than
        solving for.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            assert len(self._axis_for(user_id, date(2020, 1, 1))) == 0
