"""Savings dashboard service tests: the Horizon reads every account through the balance seam's
forward view.

Plan task plan#4147 (rulings plan#4134 and plan#4135), which closes finding BAL-520 (plan#1522),
and plan task plan#4845 (ruling plan#4198).  Until the first the Horizon valued checking, interest
savings and a Property with a growth model of its own (today's balance compounded at the account's
rate, plain cash flat) and read only a DEBT through the seam; until the second a retirement or
investment account came from the /retirement engine.  So a planned move between two accounts could
count one leg.  Each case below plants such a move, or a modelled tier, and grades the Horizon
against hand-computed dollars or the seam's own scalar for the same date, the figure the account
page shows.

Every later sample is labelled with its year end and valued at the end of the pay period holding
it (plan task plan#4149, ruling plan#4139), so a case grading a band against the seam reads the
seam on that day (:func:`_valued_on`), and :class:`TestEveryBandValuesASampleOnOneDay` pins the
rule itself.

Split out of ``test_horizon.py``, which would pass 1,000 lines with these cases in it.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import AcctCategoryEnum, TxnTypeEnum
from app.models.investment_params import InvestmentParams
from app.services import balance_at, savings_dashboard_service
from app.services.balance_at import BalanceContext
from app.utils.dates import display_today

from tests._test_helpers import (
    create_account_of_type,
    create_hysa_account,
    create_transfer,
    derived_span,
    generate_transfer_of,
    make_appreciating_account,
    make_investment_account,
    make_transfer_template,
    one_off_row_of,
)


def _valued_on(bctx: BalanceContext, sample: date) -> date:
    """Return the day the Horizon values a later *sample* on: the end of the pay period holding it.

    Ruling plan#4139.  Read off the owner's calendar, saved or projected
    (``PayCalendar.span_containing``), rather than the Horizon's own frame, so
    the oracle does not share the producer's search.
    """
    return bctx.calendar().span_containing(sample).end_date


class TestTheHorizonReadsTheSeam:
    """Cash, savings, a Property and a card follow their planned rows on the Horizon.

    The seeded owner's checking account holds ``1,000.00`` with nothing planned on it, and the
    service suite's clock is 2026-03-20, so the first sample after today is 2026-12-31.  Every
    row these cases plant falls in a pay period that ends before that, so every later sample
    reads the account after the row.
    """

    def test_a_card_payment_from_checking_moves_both_legs(
        self, app, db, seed_user, seed_periods_today,
    ):
        """BAL-520's planted card: a planned payment from checking leaves net worth where it was.

        The card holds ``-500.00`` (it owes ``500.00``).  A ``120.00`` purchase is planned on it
        in period 6 and a ``200.00`` payment from checking to it in period 8.  Hand-computed::

            today        checking 1,000.00   card   -500.00   net   500.00
            past both    checking   800.00   card   -420.00   net   380.00
                         (1,000 - 200)      (-500 - 120 + 200)

        Net falls by the ``120.00`` purchase alone; the payment moves money between two of the
        owner's own accounts.  Before plan task plan#4147 checking held flat at ``1,000.00``
        while the card followed its fold, so the net read ``580.00``: the payment as an
        ``80.00`` gain over today, at every sample (finding BAL-520).
        """
        with app.app_context():
            user_id = seed_user["user"].id
            checking = seed_user["account"]
            periods = seed_periods_today
            card = create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            one_off_row_of(
                periods[6],
                name="Groceries on the card",
                amount=Decimal("120.00"),
                user_id=user_id,
                account_id=card.id,
                scenario_id=seed_user["scenario"].id,
                transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            )
            create_transfer(
                seed_user, checking, card, periods[8],
                Decimal("200.00"), name="Card payment",
            )
            db.session.commit()

            horizon = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(user_id),
            )["net_worth"].horizon
            dates = horizon["dates"]
            composition = horizon["composition"]
            later = len(dates) - 1

            # The premise: every sample after today is past both planted rows.
            assert dates[1] > derived_span(periods[8]).end_date
            assert later > 1, "a decade of samples, not a single point"

            assert horizon["net"][0] == Decimal("500.00")
            assert composition["asset"][1:] == [Decimal("800.00")] * later
            assert composition["liability"][1:] == [Decimal("420.00")] * later
            assert horizon["net"][1:] == [Decimal("380.00")] * later

    def test_a_planned_move_into_interest_savings_moves_net_by_the_interest_alone(
        self, app, db, seed_user, seed_periods_today,
    ):
        """Moving ``500.00`` from checking into a 4% savings account adds only its interest.

        Ruling plan#4134's worked example, one account at a time.  Savings holds ``4,000.00`` at
        a 4.00% APY compounded daily, and ``500.00`` moves from checking into it in period 6.
        Past the move, checking holds ``1,000.00 - 500.00 = 500.00`` (hand-computed: it has
        no other row), and savings holds whatever the seam says it holds: its balance today,
        plus the ``500.00``, plus its interest.  So at every later sample::

            net = 500.00 + savings held
                = net today + (savings held - savings today - 500.00)
                = net today + interest

        Reading checking's plan alone (ruling plan#4134's option B) fails here: savings would
        still grow from today's balance without the move, so the move would read as a
        ``500.00`` loss.  The deleted growth model read neither leg and compounded savings by a
        formula of its own; measured on this fixture, its net moved by ``125.03`` at 2026-12-31
        against the ``138.09`` of interest the seam holds there.

        Savings is read through the seam's own scalar (``balance_at.balance_at``), the figure
        the account page shows, so the Horizon cannot carry an interest formula of its own.  It
        is read at each sample's valuation day, the end of the pay period holding the year end
        (ruling plan#4139, the developer's confirmation under CLAUDE.md rule 5 for moving this
        oracle off the year end).
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = create_hysa_account(
                seed_user, db.session, seed_periods_today[4],
                Decimal("4000.00"), apy=Decimal("0.04000"),
            )
            create_transfer(
                seed_user, checking, savings, seed_periods_today[6],
                Decimal("500.00"), name="To savings",
            )
            db.session.commit()

            data = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            dates = data["net_worth"].horizon["dates"]
            net = data["net_worth"].horizon["net"]
            savings_today = next(
                ad.current_balance for ad in data["account_data"]
                if ad.account.id == savings.id
            )
            bctx = BalanceContext.build(seed_user["user"].id)

            assert dates[1] > derived_span(seed_periods_today[6]).end_date
            assert len(dates) > 2, "a decade of samples, not a single point"
            assert net[0] == Decimal("1000.00") + savings_today
            for index in range(1, len(dates)):
                valued_on = _valued_on(bctx, dates[index])
                assert balance_at.balance_at(
                    checking, bctx, valued_on,
                ) == Decimal("500.00")
                interest = balance_at.balance_at(
                    savings, bctx, valued_on,
                ) - savings_today - Decimal("500.00")
                # The firing control: savings really does earn, so the
                # identity below is not an identity of two flat figures.
                assert interest > Decimal("0.00"), dates[index]
                assert net[index] == net[0] + interest, (
                    f"{dates[index]}: net moved by {net[index] - net[0]}, "
                    f"not by the {interest} of interest"
                )

    def test_a_property_reads_the_seams_figure_at_each_sample(
        self, app, db, seed_user, seed_periods_today,
    ):
        """A Property's appreciation on the Horizon is the seam's, at every sample's valuation day.

        This replaces ``test_the_asset_band_compounds_to_the_EXACT_sample_date``, which pinned
        the deleted model: the Property's value at the END of the current pay period,
        compounded at its rate from TODAY to each sample.  The seed and the clock were nine
        days apart, so every sample carried nine days of growth that had not happened: measured
        on this fixture, ``$415,597.89`` at 2026-12-31 where the seam holds ``$415,196.16``.
        Ruling plan#4134 changed that behaviour (CLAUDE.md rule 5's one exception).

        A ``400,000.00`` Property appreciating at 4.00% beside the seeded checking account,
        which has no row planned and so holds ``1,000.00`` at every date (asserted, from the
        seam).  The asset band at each later sample is therefore the Property's seam figure
        plus ``1,000.00``, both read at the end of the pay period holding the year end (ruling
        plan#4139, the developer's rule-5 confirmation for moving this oracle off the year end).
        """
        with app.app_context():
            checking = seed_user["account"]
            prop = make_appreciating_account(
                seed_user, db.session, seed_periods_today[0],
                Decimal("400000.00"), Decimal("0.04000"),
            )

            data = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id),
            )
            band = data["net_worth"].horizon["composition"]["asset"]
            dates = data["net_worth"].horizon["dates"]
            property_today = next(
                ad.current_balance for ad in data["account_data"]
                if ad.account.id == prop.id
            )
            bctx = BalanceContext.build(seed_user["user"].id)

            assert len(dates) > 2, "a decade of samples, not a single point"
            assert band[0] == property_today + Decimal("1000.00")
            for index in range(1, len(dates)):
                valued_on = _valued_on(bctx, dates[index])
                assert balance_at.balance_at(
                    checking, bctx, valued_on,
                ) == Decimal("1000.00")
                assert band[index] == balance_at.balance_at(
                    prop, bctx, valued_on,
                ) + Decimal("1000.00"), dates[index]

            # The firing control: the Property really does grow, by far more
            # than a rounding error, so the equality above is not two flat lines.
            assert band[-1] - Decimal("1000.00") > property_today * Decimal("1.4")

    @pytest.mark.usefixtures("seed_periods_today")
    def test_every_band_carries_its_own_accounts_today(self, app, db, seed_user):
        """Each composition band at today is its accounts' money.

        The behavioural half of what ``test_net_worth_band_vocabulary``'s
        ``test_the_horizon_projects_every_band_it_publishes`` held statically until plan task
        plan#4147: that the Horizon's band producers left no band a permanent zero while the
        ``2 years`` range beside it reported the money.  One producer values every ACCOUNT now,
        and both ranges sum through one reduction, so this plants one account in each category and
        reads every band at today against the grid's own subtotal for it and against the
        ``2 years`` range's current point::

            asset        checking            1,000.00
            liability    a card owing          500.00
            retirement   a 401(k)           10,000.00
            investment   a brokerage        25,000.00
            other        nothing                 0.00

        Neither of those two carries investment parameters, so neither grows between its
        opening and the end of the current pay period, the day the today figures read.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            create_account_of_type(
                seed_user, db.session, "Credit Card", "Rewards Card",
                anchor_balance=Decimal("-500.00"),
            )
            create_account_of_type(
                seed_user, db.session, "401(k)", "401k",
                anchor_balance=Decimal("10000.00"),
            )
            create_account_of_type(
                seed_user, db.session, "Brokerage", "Brokerage",
                anchor_balance=Decimal("25000.00"),
            )
            db.session.commit()

            data = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(user_id),
            )
            region = data["net_worth"]
            horizon = region.horizon["composition"]
            series = region.series

            expected = {
                "asset": Decimal("1000.00"),
                "liability": Decimal("500.00"),
                "retirement": Decimal("10000.00"),
                "investment": Decimal("25000.00"),
                "other": Decimal("0.00"),
            }
            assert set(horizon) == set(expected)
            for band, amount in expected.items():
                assert horizon[band][0] == amount, band
                assert series.composition[band][series.current_index] == (
                    amount
                ), band
                assert data["group_subtotals"].get(
                    band, Decimal("0.00"),
                ) == amount, band


class TestEveryBandValuesASampleOnOneDay:
    """Every Horizon band values a later sample at the end of the pay period holding its year end.

    Ruling plan#4139.  Until plan task plan#4149 cash and debts were read on the year end itself,
    a few days before the end of the period holding it, where the 401(k) was read.
    """

    def test_a_transfer_into_a_401k_due_just_after_a_year_end_moves_no_net(
        self, app, db, seed_user, seed_schedule_at_cadence,
    ):
        """A planned transfer from checking into a 401(k), due inside the gap, leaves net flat.

        A 40-paycheck biweekly calendar, so the pay period holding the first year end is saved and
        a transfer can be filed in it, and the read pass pinned to Dec 30, inside that period:
        the year end is in the CURRENT period, so the sample is valued at that period's end, as
        today's point is for every account but a loan.  The 401(k) holds ``10,000.00`` and earns
        0%, with no employer money, so the transfer alone moves it.  ``250.00``
        moves from checking (``1,000.00``, nothing else planned) into it, due Jan 1, inside that
        period.  Hand-computed, both bands read at the period's end::

            today (Dec 30)   checking   750.00   401(k) 10,250.00   net 11,000.00
            Dec 31           checking   750.00   401(k) 10,250.00   net 11,000.00
                             (1,000 - 250)      (10,000 + 250)

        Before plan task plan#4149 checking was read on Dec 31, before the transfer lands, while
        the 401(k) was read at the period's end, after it: net ``11,250.00``, the transfer as a
        ``250.00`` gain at that one sample.

        **Why the pass is pinned to the year end's own period.**  The gap this grades is inside
        one pay period, and only a saved one can hold the transfer.  Until plan task plan#4845 it
        was also the only place one transfer could read net worth flat: from a March clock the
        engine credited the transfer's AVERAGE to every earlier period too (finding plan#3923).
        :class:`TestAMoveIntoOrOutOfRetirementMovesNoNet` reads from March.
        """
        with app.app_context():
            checking = seed_user["account"]
            periods = seed_schedule_at_cadence(14)
            k401 = make_investment_account(
                seed_user, db.session, periods[0], Decimal("10000.00"),
            )
            db.session.query(InvestmentParams).filter_by(
                account_id=k401.id,
            ).one().assumed_annual_return = Decimal("0.00000")
            year_end = date(display_today().year, 12, 31)
            holding = next(
                period for period in periods
                if derived_span(period).start_date <= year_end
                <= derived_span(period).end_date
            )
            as_of = year_end - timedelta(days=1)
            due = year_end + timedelta(days=1)
            # The premise: the pass and the transfer sit in the period holding
            # Dec 31, the transfer in the gap past it.
            assert derived_span(holding).start_date <= as_of
            assert due <= derived_span(holding).end_date
            create_transfer(
                seed_user, checking, k401, holding,
                Decimal("250.00"), due_date=due, name="To the 401(k)",
            )
            db.session.commit()

            data = savings_dashboard_service.compute_dashboard_data(
                BalanceContext.build(seed_user["user"].id, as_of=as_of),
            )
            horizon = data["net_worth"].horizon
            composition = horizon["composition"]

            # The premise: the 401(k) is on the retirement band.
            assert next(
                ad.category for ad in data["account_data"]
                if ad.account.id == k401.id
            ) is AcctCategoryEnum.RETIREMENT
            assert horizon["dates"][:2] == [as_of, year_end]
            assert composition["asset"][:2] == [Decimal("750.00")] * 2
            # The firing control: the 401(k) holds the transfer by that
            # sample, so the flat net below is checking paying it.
            assert composition["retirement"][:2] == [Decimal("10250.00")] * 2
            assert horizon["net"][:2] == [Decimal("11000.00")] * 2


# Inside the fifth of ``seed_periods``' ten saved paychecks, 02-27 .. 03-12.
_MARCH = date(2026, 3, 1)

# The first three year ends' valuation days on that calendar, whose paydays are
# every fourteenth day from 2026-01-02: the paychecks holding them open on
# 2026-12-18, 2027-12-31 and 2028-12-29.
_VALUED_ON = (date(2026, 12, 31), date(2028, 1, 13), date(2029, 1, 11))


class TestAMoveIntoOrOutOfRetirementMovesNoNet:
    """Money between checking and a retirement account is one row, read on both (plan#4143).

    Checking holds ``1,000.00`` and the 401(k) ``10,000.00``, net ``11,000.00``, read on
    2026-03-01 over the ``seed_periods`` calendar.  The 401(k) earns 0% and has no employer money
    unless a case says otherwise, so the planted move is the only thing that can part the two.
    """

    @staticmethod
    def _401k(db, seed_user, seed_periods, *, annual_return="0", limit=None):
        """Build the ``10,000.00`` 401(k), opened on the first payday."""
        k401 = make_investment_account(
            seed_user, db.session, seed_periods[0], Decimal("10000.00"),
        )
        params = db.session.query(InvestmentParams).filter_by(
            account_id=k401.id,
        ).one()
        params.assumed_annual_return = Decimal(annual_return)
        if limit is not None:
            params.annual_contribution_limit = Decimal(limit)
        db.session.commit()
        return k401

    @staticmethod
    def _horizon(seed_user):
        """Return the Horizon of a fresh pass on 2026-03-01."""
        return savings_dashboard_service.compute_dashboard_data(
            BalanceContext.build(seed_user["user"].id, as_of=_MARCH),
        )["net_worth"].horizon

    @pytest.mark.parametrize(
        ("direction", "filed_in", "due", "amount", "limit", "today_moved"),
        [
            pytest.param(
                1, 6, date(2026, 4, 1), "250.00", None, "0.00",
                id="planned-in",
            ),
            pytest.param(
                -1, 6, date(2026, 4, 1), "250.00", None, "0.00",
                id="planned-out",
            ),
            pytest.param(
                1, 3, date(2026, 2, 20), "250.00", None, "250.00",
                id="overdue-in",
            ),
            pytest.param(
                -1, 3, date(2026, 2, 20), "250.00", None, "-250.00",
                id="overdue-out",
            ),
            pytest.param(
                1, 6, date(2026, 4, 1), "800.00", "500.00", "0.00",
                id="over-the-years-limit-in",
            ),
        ],
    )
    def test_one_transfer(  # pylint: disable=too-many-arguments
        self, app, db, seed_user, seed_periods,
        *, direction, filed_in, due, amount, limit, today_moved,
    ):
        """Net worth holds ``11,000.00`` at every sample, whichever way the transfer goes.

        Each account moves by the transfer, whole, and by nothing else::

            planned      250.00 due Apr 1, in the paycheck of Mar 27
            overdue      250.00 due Feb 20 and still planned, so it lands the day after today
                         (Mar 2) on both sides, inside the current paycheck: today's point, which
                         is that paycheck's end, already holds it
            over limit   800.00 into an account whose year allows 500.00: a planned transfer is
                         the owner's own instruction, so the limit does not shorten it (it caps
                         the modelled payroll deduction)

        Until plan task plan#4844 the /retirement engine read no transfer out, dropped an overdue
        one and stopped the third at ``500.00``, so each read as a gain or a loss: ``+250.00`` for
        a withdrawal, ``-300.00`` for the third.

        Pylint: ``too-many-arguments`` (10/5) -- four fixtures and the six columns of the
        parametrized table; a bundle would hide the table's headings.
        """
        with app.app_context():
            checking = seed_user["account"]
            k401 = self._401k(db, seed_user, seed_periods, limit=limit)
            source, target = (
                (checking, k401) if direction == 1 else (k401, checking)
            )
            create_transfer(
                seed_user, source, target, seed_periods[filed_in],
                Decimal(amount), due_date=due, name="The move",
            )
            db.session.commit()

            horizon = self._horizon(seed_user)
            composition = horizon["composition"]
            later = len(horizon["dates"]) - 1
            moved = direction * Decimal(amount)

            assert later > 1, "a decade of samples, not a single point"
            # The firing control: both accounts really do move, by the whole
            # transfer, so the flat net below is not two flat lines.
            assert composition["retirement"] == [
                Decimal("10000.00") + Decimal(today_moved),
                *[Decimal("10000.00") + moved] * later,
            ]
            assert composition["asset"] == [
                Decimal("1000.00") - Decimal(today_moved),
                *[Decimal("1000.00") - moved] * later,
            ]
            assert horizon["net"] == [Decimal("11000.00")] * (later + 1)

    def test_a_recurring_transfer_inside_the_saved_calendar_and_past_it(
        self, app, db, seed_user, seed_periods,
    ):
        """``50.00`` every paycheck, saved or estimated, leaves net at ``11,000.00`` for a decade.

        The five saved paychecks after today, Mar 13 .. May 8, hold a row each.  Every one after
        that is estimated from the definition.  Hand-counted, the paydays from Mar 13 through each
        valuation day, at 50.00::

            2026-12-31   21 paydays (Mar 13 .. Dec 18)    401(k) 11,050.00   checking    -50.00
            2028-01-13   27 more    (Jan 1 .. Dec 31)            12,400.00            -1,400.00
            2029-01-11   26 more    (Jan 14 .. Dec 29)           13,700.00            -2,700.00

        Until plan task plan#4844 the /retirement engine credited the AVERAGE of the account's
        transfers past the saved calendar, where checking pays the recurring amount itself.
        """
        with app.app_context():
            k401 = self._401k(db, seed_user, seed_periods)
            template = make_transfer_template(
                db.session, seed_user, k401, amount="50.00",
            )
            for period in seed_periods[5:]:
                generate_transfer_of(template, period)
            db.session.commit()

            horizon = self._horizon(seed_user)
            composition = horizon["composition"]
            bctx = BalanceContext.build(seed_user["user"].id, as_of=_MARCH)

            # The premise: the samples are valued on the days counted above.
            assert tuple(
                _valued_on(bctx, sample) for sample in horizon["dates"][1:4]
            ) == _VALUED_ON
            assert composition["retirement"][:4] == [
                Decimal("10000.00"), Decimal("11050.00"),
                Decimal("12400.00"), Decimal("13700.00"),
            ]
            assert composition["asset"][:4] == [
                Decimal("1000.00"), Decimal("-50.00"),
                Decimal("-1400.00"), Decimal("-2700.00"),
            ]
            assert horizon["net"] == (
                [Decimal("11000.00")] * len(horizon["dates"])
            )

    def test_a_withdrawal_costs_net_worth_the_growth_it_would_have_earned(
        self, app, db, seed_user, seed_periods,
    ):
        """``1,000.00`` out on Mar 26 at 7% a year: the band loses it and its growth, net the growth.

        The money would have grown on its own day and every day after, through the valuation day::

            2026-12-31   281 days   1,000.00 * 1.07 ** (281 / 365) = 1,053.47
            2028-01-13   659 days   1,000.00 * 1.07 ** (659 / 365) = 1,129.93
            2029-01-11  1023 days   1,000.00 * 1.07 ** (1023 / 365) = 1,208.80

        Checking keeps the ``1,000.00``, so net worth falls by the rest.  Each band is rounded to
        the cent once, with the withdrawal and without it, so each difference is within a cent.
        """
        with app.app_context():
            k401 = self._401k(
                db, seed_user, seed_periods, annual_return="0.07000",
            )
            before = self._horizon(seed_user)
            create_transfer(
                seed_user, k401, seed_user["account"], seed_periods[5],
                Decimal("1000.00"), due_date=date(2026, 3, 26),
                name="Withdrawal",
            )
            db.session.commit()
            after = self._horizon(seed_user)

            assert after["net"][0] == before["net"][0]
            for index, forgone in enumerate(
                (Decimal("1053.47"), Decimal("1129.93"), Decimal("1208.80")),
                start=1,
            ):
                band_fell = (
                    before["composition"]["retirement"][index]
                    - after["composition"]["retirement"][index]
                )
                net_fell = before["net"][index] - after["net"][index]
                assert abs(band_fell - forgone) <= Decimal("0.01"), index
                # Checking took the money in whole, and holds it flat.
                assert band_fell - net_fell == Decimal("1000.00"), index
