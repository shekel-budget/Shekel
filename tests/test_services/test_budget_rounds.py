"""What a repeating item came to, each time it came round (step#7650, task#7911).

``seed_periods_today`` puts today in paycheck 4 of 10: 0 to 3 have ended, and 5 on are to come.
"""

from decimal import Decimal

import pytest

from app.enums import LeftoverAnswerEnum
from app.extensions import db
from app.services.balance_at import BalanceContext
from app.services.budget_rounds import (
    RoundsAsked,
    RoundState,
    rounds_by_item,
    skipped_in_a_row,
    transfers_skipped_in_a_row,
)
from tests._budgets import a_budget, came_round, cancelled, charged, transfer_cancelled
from tests._cadences import EVERY_N_PERIODS
from tests._cards import add_savings
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._empty import EMPTY_LIST
from tests._events import transferred
from tests._test_helpers import (
    generate_row_of,
    generate_transfer_of,
    make_transfer_template,
    moved_by_the_owner,
    one_off_row_of,
)

_CAME, _WAITING = RoundState.CAME, RoundState.WAITING
_CANCELLED, _UNUSED = RoundState.CANCELLED, RoundState.UNUSED
_KEEPS = {"left_over": LeftoverAnswerEnum.CARRIES_OVER}


def _asked(item, periods, whole=()):
    """*item*'s rounds in *periods*, or all of them where it is among *whole*."""
    return RoundsAsked([item.id], [period.id for period in periods], whole)


def _rounds(seed_user, item, periods, whole=()):
    """``[(what it came to, what became of it)]`` of *item*'s rounds, read afresh."""
    db.session.expire_all()
    found = rounds_by_item(
        _asked(item, periods, whole), BalanceContext.build(seed_user["user"].id),
    )
    return [(one.came_to, one.state) for one in found.get(item.id, ())]


class TestWhatARoundCameTo:
    """What was spent, less what was carried in, plus what was carried on."""

    def test_is_what_was_spent_where_the_rest_went_back(self, seed_user, seed_periods_today):
        """$80.00 planned: $55.00, then $90.00 less a $5.00 refund."""
        gas = a_budget(seed_user, "Gas", "80.00")
        came_round(gas, seed_periods_today[0], "30.00", "25.00")
        came_round(gas, seed_periods_today[1], "90.00", "-5.00")

        assert _rounds(seed_user, gas, seed_periods_today) == [
            (Decimal("55.00"), _CAME), (Decimal("85.00"), _CAME),
        ]

    def test_counts_what_was_saved_for_the_next_as_this_ones(
        self, seed_user, seed_periods_today,
    ):
        """$50.00 each: 20 spent and 30 carried on is 50, and 80 spent with that 30 is 50."""
        hers = a_budget(seed_user, "Spending money", "50.00", **_KEEPS)
        came_round(hers, seed_periods_today[0], "20.00", closed=False)
        second = generate_row_of(hers, seed_periods_today[1])
        db.session.commit()
        press_carry_forward(seed_user, seed_periods_today[0], seed_periods_today[1])
        spend_on_payday(second, "80.00")
        press_carry_forward(seed_user, seed_periods_today[1], seed_periods_today[2])

        assert _rounds(seed_user, hers, seed_periods_today[:2]) == [
            (Decimal("50.00"), _CAME), (Decimal("50.00"), _CAME),
        ]

    def test_saved_whole_it_was_not_skipped(self, seed_user, seed_periods_today):
        """Nothing of $50.00 spent and all of it carried on: 50.00 came of it."""
        hers = a_budget(seed_user, "Spending money", "50.00", **_KEEPS)
        for period in seed_periods_today[:2]:
            came_round(hers, period, closed=False)
        press_carry_forward(seed_user, seed_periods_today[0], seed_periods_today[1])

        assert _rounds(seed_user, hers, seed_periods_today[:1]) == [(Decimal("50.00"), _CAME)]

    def test_holds_the_rows_made_for_what_it_left(self, seed_user, seed_periods_today):
        """$300.00 with $80.00 spent waits in paycheck 1, where $25.00 more goes: one round.

        Nothing repeats there, so Carry Forward makes a row for the $220.00.  Open, it is still
        to end; cancelled, its $220.00 was let go and the round came to what was spent.
        """
        clothes = a_budget(
            seed_user, "Clothes", "300.00", **_KEEPS, cadence=EVERY_N_PERIODS, interval_n=9,
            starts_on=seed_periods_today[0].start_date,
        )
        came_round(clothes, seed_periods_today[0], "80.00", closed=False)
        press_carry_forward(seed_user, seed_periods_today[0], seed_periods_today[1])
        [holding] = [
            row for row in clothes.transactions
            if row.pay_period_id == seed_periods_today[1].id
        ]
        found = rounds_by_item(
            _asked(clothes, seed_periods_today), BalanceContext.build(seed_user["user"].id),
        )[clothes.id]
        assert [(one.came_to, one.is_open, one.last_paycheck_id) for one in found] == [
            (Decimal("80.00"), True, seed_periods_today[1].id),
        ]

        cancelled(holding)

        assert _rounds(seed_user, clothes, seed_periods_today) == [(Decimal("80.00"), _CAME)]
        # Read from paycheck 1 on, the round began before: its row is no round of its own.
        assert _rounds(seed_user, clothes, seed_periods_today[1:]) == EMPTY_LIST

    def test_loses_what_was_carried_into_a_row_cancelled_since(
        self, seed_user, seed_periods_today,
    ):
        """The next round held this one's $30.00 and was cancelled, so 20 is all it came to."""
        hers = a_budget(seed_user, "Spending money", "50.00", **_KEEPS)
        came_round(hers, seed_periods_today[0], "20.00", closed=False)
        second = generate_row_of(hers, seed_periods_today[1])
        db.session.commit()
        press_carry_forward(seed_user, seed_periods_today[0], seed_periods_today[1])
        cancelled(second)

        assert _rounds(seed_user, hers, seed_periods_today) == [
            (Decimal("20.00"), _CAME), (Decimal("0"), _CANCELLED),
        ]


class TestWhatBecameOfIt:
    """Skipped, waited for, or come."""

    def test_each(self, seed_user, seed_periods_today):
        """Cancelled; closed with nothing bought; bought; open with nothing bought yet."""
        gas = a_budget(seed_user, "Gas", "80.00")
        cancelled(came_round(gas, seed_periods_today[0], closed=False))
        came_round(gas, seed_periods_today[1])
        came_round(gas, seed_periods_today[2], "10.00", closed=False)
        came_round(gas, seed_periods_today[3], closed=False)

        assert [state for _, state in _rounds(seed_user, gas, seed_periods_today)] == [
            _CANCELLED, _UNUSED, _CAME, _WAITING,
        ]

    def test_one_to_come_is_no_round_yet(self, seed_user, seed_periods_today):
        """Next paycheck's, cancelled already, says nothing until that paycheck begins."""
        gas = a_budget(seed_user, "Gas", "80.00")
        came_round(gas, seed_periods_today[3], "10.00")
        cancelled(came_round(gas, seed_periods_today[5], closed=False))

        assert _rounds(seed_user, gas, seed_periods_today) == [(Decimal("10.00"), _CAME)]

    def test_a_cancelled_one_beside_another_in_its_paycheck_is_none(
        self, seed_user, seed_periods_today,
    ):
        """A bill moved by hand beside the cancelled one it stands for came round once."""
        phone = a_budget(
            seed_user, "Phone", "40.00", left_over=LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
        )
        moved_by_the_owner(
            charged(phone, seed_periods_today[1], "40.00"), into=seed_periods_today[2],
        )
        cancelled(came_round(phone, seed_periods_today[2], closed=False))

        assert _rounds(seed_user, phone, seed_periods_today) == [(Decimal("40.00"), _CAME)]


class TestWhichRows:
    """Each occurrence once, whichever paycheck it is in."""

    def test_two_occurrences_in_one_paycheck_are_two(self, seed_user, seed_periods_today):
        """Paycheck 0's groceries moved into paycheck 1's beside its own."""
        food = a_budget(seed_user, "Food", "90.00")
        moved = came_round(food, seed_periods_today[0], "70.00")
        came_round(food, seed_periods_today[1], "95.00")
        moved_by_the_owner(moved, into=seed_periods_today[1])
        db.session.commit()

        assert _rounds(seed_user, food, seed_periods_today) == [
            (Decimal("70.00"), _CAME), (Decimal("95.00"), _CAME),
        ]

    def test_one_deleted_is_none(self, seed_user, seed_periods_today):
        """Paycheck 1's cancelled groceries, since deleted, are not one skipped."""
        food = a_budget(seed_user, "Food", "90.00")
        came_round(food, seed_periods_today[0], "70.00")
        cancelled(came_round(food, seed_periods_today[1], closed=False)).is_deleted = True
        db.session.commit()

        assert _rounds(seed_user, food, seed_periods_today) == [(Decimal("70.00"), _CAME)]

    def test_one_added_by_hand_is_a_round(self, seed_user, seed_periods_today):
        """It answers no occurrence and holds nobody's money."""
        phone = a_budget(
            seed_user, "Phone", "40.00", left_over=LeftoverAnswerEnum.UNPAID_UNTIL_PAID,
        )
        row = charged(phone, seed_periods_today[1], "41.00")
        row.occurs_on = row.place_in_line = None
        db.session.commit()

        assert _rounds(seed_user, phone, seed_periods_today) == [(Decimal("41.00"), _CAME)]

    def test_those_asked_for_and_every_one_of_what_comes_seldom(
        self, seed_user, seed_periods_today,
    ):
        """Asked of paycheck 3 alone it holds that one; asked of whole, all it has had."""
        food = a_budget(seed_user, "Food", "90.00")
        for period, spent in zip(seed_periods_today[:4:3], ("70.00", "95.00"), strict=True):
            came_round(food, period, spent)
        another = one_off_row_of(
            seed_periods_today[3], name="Food", amount="12.00", is_envelope=True,
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=food.transaction_type_id, category_id=food.category_id,
        )
        spend_on_payday(another, "12.00")

        assert _rounds(seed_user, food, seed_periods_today[3:4]) == [(Decimal("95.00"), _CAME)]
        assert _rounds(seed_user, food, seed_periods_today[3:4], whole=[food.id]) == [
            (Decimal("70.00"), _CAME), (Decimal("95.00"), _CAME),
        ]


@pytest.mark.parametrize("states, run", [
    ((), ()),
    ((_CANCELLED, _CAME), ()),
    ((_CAME, _CANCELLED), (_CANCELLED,)),
    ((_CANCELLED, _CAME, _UNUSED, _CANCELLED), (_UNUSED, _CANCELLED)),
    ((_CAME, _CANCELLED, _CANCELLED, _WAITING), (_CANCELLED, _CANCELLED)),
    ((_CANCELLED, _WAITING, _UNUSED), (_CANCELLED, _UNUSED)),
])
def test_which_in_a_row_were_skipped(states, run):
    """Up to now, one still open with nothing bought neither ending the run nor joining it."""
    assert skipped_in_a_row(states) == run


def test_a_transfer_cancelled_again_and_again(seed_user, seed_periods_today):
    """Sent in paycheck 0 and cancelled in 1, 2 and 3: three in a row, until one is sent."""
    savings = add_savings(seed_user, observed_on=seed_periods_today[0].start_date)
    saved = make_transfer_template(db.session, seed_user, savings)
    transferred(generate_transfer_of(saved, seed_periods_today[0]))
    for period in seed_periods_today[1:4]:
        transfer_cancelled(saved, period)

    def times():
        """How many in a row, read afresh."""
        db.session.expire_all()
        return len(transfers_skipped_in_a_row(
            _asked(saved, seed_periods_today), BalanceContext.build(seed_user["user"].id),
        )[saved.id])

    assert times() == 3

    now = generate_transfer_of(saved, seed_periods_today[4])
    db.session.commit()
    assert times() == 3

    transferred(now)
    db.session.commit()
    assert times() == 0
