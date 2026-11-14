"""Savings dashboard service tests: the Horizon reads every account the engine does not project
through the balance seam's forward view.

Plan task plan#4147 (rulings plan#4134 and plan#4135), which closes finding BAL-520 (plan#1522).
Until then the Horizon valued checking, interest savings and a Property with a growth model of its
own (today's balance compounded at the account's rate, plain cash flat) and read only a DEBT
through the seam, so a planned move between two accounts counted one leg.  Each case below plants
such a move, or a modelled tier, and grades the Horizon against hand-computed dollars or the seam's
own scalar for the same date, the figure the account page shows.

Split out of ``test_horizon.py``, which would pass 1,000 lines with these cases in it.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.services import balance_at, savings_dashboard_service
from app.services.balance_at import BalanceContext

from tests._test_helpers import (
    create_account_of_type,
    create_hysa_account,
    create_transfer,
    derived_span,
    make_appreciating_account,
    one_off_row_of,
)


class TestTheHorizonReadsTheSeam:
    """Every account outside the /retirement engine follows its planned rows on the Horizon.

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
                seed_user, db.session, checking, card, periods[8],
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
        the account page shows, so the Horizon cannot carry an interest formula of its own.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = create_hysa_account(
                seed_user, db.session, seed_periods_today[4],
                Decimal("4000.00"), apy=Decimal("0.04000"),
            )
            create_transfer(
                seed_user, db.session, checking, savings, seed_periods_today[6],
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
                assert balance_at.balance_at(
                    checking, bctx, dates[index],
                ) == Decimal("500.00")
                savings_held = balance_at.balance_at(
                    savings, bctx, dates[index],
                )
                interest = savings_held - savings_today - Decimal("500.00")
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
        """A Property's appreciation on the Horizon is the seam's, at every sample date.

        This replaces ``test_the_asset_band_compounds_to_the_EXACT_sample_date``, which pinned
        the deleted model: the Property's value at the END of the current pay period,
        compounded at its rate from TODAY to each sample.  The seed and the clock were nine
        days apart, so every sample carried nine days of growth that had not happened: measured
        on this fixture, ``$415,597.89`` at 2026-12-31 where the seam holds ``$415,196.16``.
        Ruling plan#4134 changed that behaviour (CLAUDE.md rule 5's one exception).

        A ``400,000.00`` Property appreciating at 4.00% beside the seeded checking account,
        which has no row planned and so holds ``1,000.00`` at every date (asserted, from the
        seam).  The asset band at each later sample is therefore the Property's seam figure
        plus ``1,000.00``.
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
                assert balance_at.balance_at(
                    checking, bctx, dates[index],
                ) == Decimal("1000.00")
                assert band[index] == balance_at.balance_at(
                    prop, bctx, dates[index],
                ) + Decimal("1000.00"), dates[index]

            # The firing control: the Property really does grow, by far more
            # than a rounding error, so the equality above is not two flat lines.
            assert band[-1] - Decimal("1000.00") > property_today * Decimal("1.4")

    @pytest.mark.usefixtures("seed_periods_today")
    def test_every_band_carries_its_own_accounts_today(self, app, db, seed_user):
        """Each composition band at today is its accounts' money, engine bands included.

        The behavioural half of what ``test_net_worth_band_vocabulary``'s
        ``test_the_horizon_projects_every_band_it_publishes`` held statically until plan task
        plan#4147: that the Horizon's band producers left no band a permanent zero while the
        ``2 years`` range beside it reported the money.  The producers route ACCOUNTS now, and
        both ranges sum through one reduction, so this plants one account in each category and
        reads every band at today against the grid's own subtotal for it and against the
        ``2 years`` range's current point::

            asset        checking            1,000.00
            liability    a card owing          500.00
            retirement   a 401(k)           10,000.00   (the /retirement engine's)
            investment   a brokerage        25,000.00   (the /retirement engine's)
            other        nothing                 0.00

        Neither engine account carries investment parameters, so neither grows between its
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
