"""What is left of a purchase added to a repeating row goes on saying what it said (step#6532).

An owner answers of each expense somebody added whether it comes out of the money set aside for
one-time ones, and whether his average counts it.  Carry Forward puts what is left of one in a
row of its own where its item has none in the next paycheck, and what is bought with that is
part of the same expense, so the row says the same.

``seed_periods_today`` puts today in paycheck 4 of 10: 0 to 3 have ended.  Clothes repeats every
ninth paycheck from the first, so its schedule writes none in those the cases carry into.
"""

from decimal import Decimal

import pytest

from app.enums import LeftoverAnswerEnum, OneTimeAnswerEnum
from app.extensions import db
from app.services.budget_check import SameName
from app.services.one_off import place_row_of
from app.services.one_time_answer import NOT_ASKED, OneTimeTerms, terms_of
from app.services.one_time_expenses import one_time_expenses_in
from tests._budgets import a_budget, came_round, line_of
from tests._cadences import EVERY_N_PERIODS
from tests._carried_envelopes import press_carry_forward, spend_on_payday
from tests._test_helpers import derived_span, generate_row_of, row_to_place

_ADDED_IN = 1


@pytest.fixture(name="clothes")
def _clothes(seed_user, seed_periods_today):
    """Clothes, $300.00 every ninth paycheck, what is left of it carrying over."""
    return a_budget(
        seed_user, "Clothes", "300.00", left_over=LeftoverAnswerEnum.CARRIES_OVER,
        cadence=EVERY_N_PERIODS, interval_n=9, starts_on=seed_periods_today[0].start_date,
    )


def _added(seed_user, item, period, answer):
    """$200.00 added to *item*'s row in *period*, saying *answer*, with $50.00 of it spent."""
    row = place_row_of(
        item, derived_span(period), row_to_place("200.00", terms=OneTimeTerms(answer)),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()
    spend_on_payday(row, "50.00")
    return row


def _row_in(item, period):
    """*item*'s one row in *period*."""
    [row] = [each for each in item.transactions if each.pay_period_id == period.id]
    return row


@pytest.mark.parametrize("answer, goes_on_saying", [
    # Its paycheck ended, so it goes on coming out of that one's money.
    (OneTimeAnswerEnum.COMES_OUT, _ADDED_IN),
    (OneTimeAnswerEnum.ON_TOP, None),
    (OneTimeAnswerEnum.LEFT_OUT, None),
])
def test_the_row_made_for_it_says_the_same(
    seed_user, seed_periods_today, clothes, answer, goes_on_saying,
):
    """The $150.00 left waits in the next paycheck, and again in the one after it."""
    _added(seed_user, clothes, seed_periods_today[_ADDED_IN], answer)
    says = OneTimeTerms(
        answer, None if goes_on_saying is None else seed_periods_today[goes_on_saying].id,
    )

    press_carry_forward(seed_user, *seed_periods_today[_ADDED_IN:_ADDED_IN + 2])
    waits = _row_in(clothes, seed_periods_today[_ADDED_IN + 1])
    assert terms_of(waits) == says

    spend_on_payday(waits, "100.00")
    press_carry_forward(seed_user, *seed_periods_today[_ADDED_IN + 1:_ADDED_IN + 3])
    assert terms_of(_row_in(clothes, seed_periods_today[_ADDED_IN + 2])) == says


def test_what_is_bought_with_it_is_a_one_time_expense(seed_user, seed_periods_today, clothes):
    """$50.00 and then $100.00 of it: both are in his average, and neither in Clothes' own.

    Clothes came round once by its schedule, to $90.00.
    """
    came_round(clothes, seed_periods_today[0], "90.00")
    added = _added(
        seed_user, clothes, seed_periods_today[_ADDED_IN], OneTimeAnswerEnum.COMES_OUT,
    )
    press_carry_forward(seed_user, *seed_periods_today[_ADDED_IN:_ADDED_IN + 2])
    waits = _row_in(clothes, seed_periods_today[_ADDED_IN + 1])
    spend_on_payday(waits, "100.00")

    of_the_first = [seed_periods_today[_ADDED_IN].id]
    assert one_time_expenses_in(of_the_first, seed_user["scenario"].id) == [added, waits]
    line = line_of(seed_user, "Clothes")
    assert line.average == Decimal("90.00")
    assert line.same_name == SameName(2, Decimal("150.00"))


def test_an_empty_one_moves_on_saying_it(seed_user, seed_periods_today, clothes):
    """One that holds nothing is moved to the next paycheck and not closed.

    It came out of its own paycheck's money, which has ended, so it says which one's.
    """
    empty = place_row_of(
        clothes, derived_span(seed_periods_today[_ADDED_IN]), row_to_place("0.00"),
        scenario_id=seed_user["scenario"].id,
    )
    db.session.commit()

    press_carry_forward(seed_user, *seed_periods_today[_ADDED_IN:_ADDED_IN + 2])

    assert empty.pay_period_id == seed_periods_today[_ADDED_IN + 1].id
    assert terms_of(empty) == OneTimeTerms(
        OneTimeAnswerEnum.COMES_OUT, seed_periods_today[_ADDED_IN].id,
    )


def test_what_its_schedule_set_aside_is_still_not_asked(seed_user, seed_periods_today, clothes):
    """Clothes' own $300.00, $80.00 of it spent: the $220.00 is that round's."""
    planned = generate_row_of(clothes, seed_periods_today[0])
    db.session.commit()
    spend_on_payday(planned, "80.00")

    press_carry_forward(seed_user, *seed_periods_today[:2])

    assert terms_of(_row_in(clothes, seed_periods_today[1])) == NOT_ASKED
