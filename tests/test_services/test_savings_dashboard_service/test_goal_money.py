"""Goals of one savings account divide its money, on both screens that show a goal.

step#7072's task#7657, **ruling#7654**: each goal shows its own share, and the shares and what is
left come to the account's balance.

**The schedule**, ``seed_periods``: ten biweekly paychecks from 2026-01-02, today 2026-03-01 in
the fifth, 02-27 to 03-12.  Savings opened with $900.00.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.services import savings_dashboard_service, transfer_service
from app.services.balance_at import BalanceContext, balance_at
from app.services.definition_accounts import accounts_of
from app.services.definition_goals import GoalsChange
from app.services.savings_dashboard_service._goal_money import divided
from app.services.savings_dashboard_service._tile import tile_reading_on
from tests._goal_splits import READ_ON, a_goal, a_named_goal, a_split, shared_savings
from tests._test_helpers import create_settled_transfer, make_transfer_template

_ZERO = Decimal("0.00")


@pytest.fixture(name="savings")
def _savings(monkeypatch, request, seed_user):
    """The account the goals share: $900.00 since 2026-01-02."""
    return shared_savings(monkeypatch, request, seed_user)


def _shown(user_id):
    """Each goal's record by its name, which the savings page and the dashboard must agree on."""
    db.session.commit()
    page = savings_dashboard_service.compute_dashboard_data(
        BalanceContext.build(user_id, as_of=READ_ON),
    )["goal_data"]
    track = savings_dashboard_service.compute_goal_progress(
        BalanceContext.build(user_id, as_of=READ_ON),
    )
    on_the_page, on_the_track = (
        [(goal.goal.name, goal.current_balance, goal.monthly_contribution) for goal in goals]
        for goals in (page, track)
    )
    assert on_the_page == on_the_track
    return {goal.goal.name: goal for goal in page}


def _has(user_id):
    """What each goal has, by its name."""
    return {name: goal.current_balance for name, goal in _shown(user_id).items()}


def _account_goals(account, *goals):
    """The account's whole division, as the pages will draw it."""
    db.session.commit()
    ctx = BalanceContext.build(account.user_id, as_of=READ_ON)
    return divided(goals, {account.id: tile_reading_on(account, ctx, READ_ON)}, ctx)[account.id]


class TestWhatEachGoalHas:
    """Its own money, and to one of them all that is left."""

    def test_a_goal_alone_has_the_account(self, seed_user, savings):
        """What it had before goals could share."""
        a_goal(savings, "Emergency")

        assert _has(seed_user["user"].id) == {"Emergency": Decimal("900.00")}

    def test_two_goals_come_to_the_account(self, seed_user, seed_periods, savings):
        """$1,150.00 after $250.00 is paid in, $50.00 of it for the trip: 250.00 and 900.00.

        The trip was given $200.00 by hand, so it has 200.00 + 50.00.  Its goal is $1,000.00, so
        it is 25% there where it counted all $1,150.00 and read as reached.
        """
        rest = a_goal(savings, "Emergency")
        trip = a_named_goal(savings, "Trip", "200.00")
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("250.00"),
            settled_on=date(2026, 2, 28),
        ).to_goal_split_id = a_split(savings, (trip, "50.00"), (rest, None)).id

        shown = _shown(seed_user["user"].id)

        assert {name: goal.current_balance for name, goal in shown.items()} == {
            "Emergency": Decimal("900.00"), "Trip": Decimal("250.00"),
        }
        assert shown["Trip"].progress_pct == Decimal("25.00")
        ctx = BalanceContext.build(seed_user["user"].id, as_of=READ_ON)
        assert balance_at(savings, ctx, date(2026, 3, 12)) == Decimal("1150.00")

    def test_money_naming_no_goal_is_the_rests(self, seed_user, seed_periods, savings):
        """$250.00 in with nothing said of it, the way every transfer before goals shared was."""
        a_goal(savings, "Emergency")
        a_named_goal(savings, "Trip", "200.00")
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("250.00"),
            settled_on=date(2026, 2, 28),
        )

        # 900.00 + 250.00 - 200.00.
        assert _has(seed_user["user"].id) == {
            "Emergency": Decimal("950.00"), "Trip": Decimal("200.00"),
        }

    def test_money_leaving_for_a_goal_is_that_goals(self, seed_user, seed_periods, savings):
        """$150.00 of the trip's $200.00 is spent, and the emergency fund is as it was."""
        a_goal(savings, "Emergency")
        trip = a_named_goal(savings, "Trip", "200.00")
        create_settled_transfer(
            seed_user, savings, seed_user["account"], seed_periods[4], Decimal("150.00"),
            settled_on=date(2026, 2, 28),
        ).from_goal_split_id = a_split(savings, (trip, None)).id

        assert _has(seed_user["user"].id) == {
            "Emergency": Decimal("700.00"), "Trip": Decimal("50.00"),
        }

    def test_a_deleted_goals_money_is_the_rests(self, seed_user, seed_periods, savings):
        """What it was given by hand, and what a transfer still names it for."""
        a_goal(savings, "Emergency")
        a_named_goal(savings, "Roof", "100.00")
        trip = a_named_goal(savings, "Trip", "200.00")
        create_settled_transfer(
            seed_user, seed_user["account"], savings, seed_periods[4], Decimal("250.00"),
            settled_on=date(2026, 2, 28),
        ).to_goal_split_id = a_split(savings, (trip, None)).id
        trip.is_active = False

        # 1,150.00 - 100.00.
        assert _has(seed_user["user"].id) == {
            "Emergency": Decimal("1050.00"), "Roof": Decimal("100.00"),
        }

    def test_an_archived_accounts_goals_divide_what_it_holds(self, seed_user, savings):
        """It read $0.00 saved while the money was there."""
        a_goal(savings, "Emergency")
        a_named_goal(savings, "Trip", "200.00")
        savings.is_active = False

        assert _has(seed_user["user"].id) == {
            "Emergency": Decimal("700.00"), "Trip": Decimal("200.00"),
        }


class TestTheAccountsGoals:
    """What the account's bar draws: each goal, what no goal has, and how much they are over."""

    def test_with_room_nothing_is_over(self, savings):
        """900.00 between 700.00 and 200.00."""
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "200.00")

        goals = _account_goals(savings, rest, trip)

        assert goals.has == {rest.id: Decimal("700.00"), trip.id: Decimal("200.00")}
        assert (goals.left, goals.over) == (_ZERO, _ZERO)
        assert (goals.reading.held, goals.reading.on) == (Decimal("900.00"), date(2026, 3, 12))

    def test_an_account_holding_less_than_the_others_have(self, savings):
        """The goals keep their figures and the rest goes below zero (ruling#7654's 2A).

        800.00 and 500.00 of an account holding 900.00: 900.00 - 1,300.00 = -400.00.
        """
        rest = a_goal(savings, "Emergency")
        trip, roof = (
            a_named_goal(savings, name, put_in)
            for name, put_in in (("Trip", "800.00"), ("Roof", "500.00"))
        )

        goals = _account_goals(savings, rest, trip, roof)

        assert goals.has == {
            rest.id: Decimal("-400.00"), trip.id: Decimal("800.00"), roof.id: Decimal("500.00"),
        }
        assert goals.over == Decimal("400.00")

    def test_a_goal_that_more_left_than_it_had(self, savings):
        """The others then have more than the account holds: 1,000.00 of its 900.00."""
        rest, trip = a_goal(savings, "Emergency"), a_named_goal(savings, "Trip", "-100.00")

        goals = _account_goals(savings, rest, trip)

        assert goals.has == {rest.id: Decimal("1000.00"), trip.id: Decimal("-100.00")}
        assert goals.over == Decimal("100.00")

    def test_where_no_goal_takes_the_rest(self, savings):
        """What is left is nobody's, and is short where the goals have more than there is."""
        trip = a_named_goal(savings, "Trip", "200.00")
        assert _account_goals(savings, trip).left == Decimal("700.00")

        trip.put_in_by_hand = Decimal("950.00")
        goals = _account_goals(savings, trip)
        assert (goals.left, goals.over) == (Decimal("-50.00"), Decimal("50.00"))


class TestWhatGoesIntoEachGoalAMonth:
    """Each repeating transfer's month, divided as one of it is."""

    def test_a_repeats_month_is_divided_as_one_of_it_is(self, seed_user, savings):
        """$250.00 every two weeks is 250.00 x 26 / 12 = $541.67 a month.

        $50.00 of each is the trip's: 50.00 x 26 / 12 = 108.33, and the rest is 541.67 - 108.33.
        """
        a_goal(savings, "Emergency")
        trip = a_named_goal(savings, "Trip")
        repeat = make_transfer_template(db.session, seed_user, savings, amount="250.00")
        repeat.to_goal_split_id = a_split(savings, (trip, "50.00")).id

        monthly = {
            name: goal.monthly_contribution
            for name, goal in _shown(seed_user["user"].id).items()
        }

        assert monthly == {"Emergency": Decimal("433.34"), "Trip": Decimal("108.33")}

    def test_a_change_still_to_come_is_not_this_months(self, seed_user, savings):
        """$50.00 of each is the trip's, 108.33 a month, and none will be from Apr 1."""
        a_goal(savings, "Emergency")
        trip = a_named_goal(savings, "Trip")
        repeat = make_transfer_template(db.session, seed_user, savings, amount="250.00")
        for split_id, since in (
            (a_split(savings, (trip, "50.00")).id, None), (None, date(2026, 4, 1)),
        ):
            on = accounts_of(repeat)
            transfer_service.write_definition_sides(
                repeat, on, {"to_goal_split_id": GoalsChange(split_id, since)}, of=on.newest,
            )
        assert repeat.to_goal_split_id is None

        assert _shown(seed_user["user"].id)["Trip"].monthly_contribution == Decimal("108.33")

    def test_a_repeat_naming_no_goal_is_the_rests(self, seed_user, savings):
        """So a goal with nothing coming in says so."""
        a_goal(savings, "Emergency")
        a_named_goal(savings, "Trip")
        make_transfer_template(db.session, seed_user, savings, amount="250.00")

        shown = _shown(seed_user["user"].id)

        assert shown["Emergency"].monthly_contribution == Decimal("541.67")
        assert shown["Trip"].monthly_contribution == _ZERO
        assert shown["Trip"].trajectory.months_to_goal is None
