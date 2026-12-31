"""Every item says which day its money moves, and a saved one and its schedule agree (step#1253).

:attr:`~app.services.unpaid_item.ItemDays.money_day`, which an item takes from its saved row
(:mod:`app.services.saved_money_day`) or, with none, from its definition's schedule
(:meth:`~app.services.recurrence.ResolvedRecurrence.money_day`).  What is pinned: which items a
closed bank moves, that the two ways of making an item give one day, and that nothing else an
item says changes with it.

**The schedule every case but one reads**, the ``seed_periods`` fixture: ten saved biweekly
paychecks from Friday, 2026-01-02, the last from May 8 to May 21.  **An item every month from Feb
1** is due on two Sundays, Feb 1 and Mar 1, and then on open days: Wednesday, Apr 1, and Friday,
May 1.  Past the saved paychecks its first due days are Monday, Jun 1, Wednesday, Jul 1 and
Saturday, Aug 1.
"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import (
    LeftoverAnswerEnum,
    PeriodPlacementEnum,
    RecurrenceUnitEnum,
    TxnTypeEnum,
)
from app.extensions import db
from app.services.balance_at import BalanceContext, unpaid
from app.services.balance_at._definition_walk import (
    WalkedPaychecks,
    unwritten_occurrences_each,
)
from app.services.pay_calendar import calendar_for
from app.services.recurrence import reauthor_rule, recurrence_spec
from app.services.recurring_definition import read_definition
from app.services.saved_money_day import money_day_of
from tests._cards import add_card
from tests._carried_envelopes import answer_from
from tests._empty import EMPTY_LIST
from tests._recurring_items import (
    empty_savings,
    fund_from,
    monthly_bill,
    monthly_transfer,
    recurring_item,
    row_answering,
)
from tests._test_helpers import (
    create_loan_account,
    create_transfer,
    LoanSpec,
    one_off_row_of,
    rebuild_calendar,
)
from tests.oracles.recurrence_baseline import EVERY_PERIOD
from tests.test_services.test_balance_at.agreement import disagreements

_FEB_1 = date(2026, 2, 1)
_MAR_1 = date(2026, 3, 1)

#: ``{the day it is due: the day its money moves}`` of the four saved months, by which way it goes.
_MOVES = {
    True: {
        _FEB_1: date(2026, 1, 30), _MAR_1: date(2026, 2, 27),
        date(2026, 4, 1): date(2026, 4, 1), date(2026, 5, 1): date(2026, 5, 1),
    },
    False: {
        _FEB_1: date(2026, 2, 2), _MAR_1: date(2026, 3, 2),
        date(2026, 4, 1): date(2026, 4, 1), date(2026, 5, 1): date(2026, 5, 1),
    },
}

#: What the same item says of the three months past the last saved paycheck.
_PAST_THE_SAVED = {
    True: [date(2026, 6, 1), date(2026, 7, 1), date(2026, 7, 31)],
    False: [date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 3)],
}


def _pass(seed_user):
    """Commit what the case wrote and return a new read pass over it, on the first payday."""
    db.session.commit()
    return BalanceContext.build(seed_user["user"].id, date(2026, 1, 2))


def _moves(seed_user):
    """``{the day each unpaid item is due: the day its money moves}``, once rows are compared.

    Every row nobody touched is first held to what its schedule says of it, the day its money
    moves among them.
    """
    ctx = _pass(seed_user)
    compared = disagreements(ctx)
    assert compared.disagreements == EMPTY_LIST
    return {item.days.due_date: item.days.money_day for item in unpaid(ctx).items}


def _past_the_saved(seed_user, definition):
    """The day the money moves of each of *definition*'s three items no paycheck is saved for."""
    ((*items,),) = unwritten_occurrences_each(
        [definition], _pass(seed_user),
        through=date(2026, 8, 31), paychecks=WalkedPaychecks.PROJECTED,
    )
    return [item.days.money_day for item in items]


def _loan(seed_user):
    """A loan whose payments fall on the 1st."""
    return create_loan_account(seed_user, db.session, LoanSpec(
        name="Van Loan", principal=Decimal("10000.00"), term=60,
        origination_date=date(2026, 1, 2), payment_day=1,
    ))


@pytest.mark.usefixtures("seed_periods")
class TestOneOnABankAccountWithADayOfItsOwn:
    """A closed bank moves it, the way its item says."""

    @pytest.mark.parametrize("before", [True, False])
    @pytest.mark.parametrize("kind", ["bill", "transfer", "loan payment"])
    def test_it_moves_the_way_it_goes_saved_or_not(self, seed_user, kind, before):
        """Its four saved months and the three after them."""
        if kind == "bill":
            item = monthly_bill(seed_user, seed_user["account"], _FEB_1)
        else:
            goes_to = empty_savings(seed_user) if kind == "transfer" else _loan(seed_user)
            item = monthly_transfer(seed_user, goes_to, _FEB_1)
        item.business_day_before = before
        assert _moves(seed_user) == _MOVES[before]
        assert _past_the_saved(seed_user, item) == _PAST_THE_SAVED[before]

    def test_nothing_else_it_says_changes_with_the_way_it_goes(self, seed_user):
        """Its key, due day, price's day, paycheck and accounts are as they were."""
        bill = monthly_bill(seed_user, seed_user["account"], _FEB_1)
        said = []
        for before in (False, True):
            bill.business_day_before = before
            said.append([
                (item.key, item.days[:3], item.paychecks, item.accounts)
                for item in unpaid(_pass(seed_user)).items
            ])
        assert said[0] == said[1]
        assert len(said[0]) == 4

    def test_one_its_owner_put_on_another_day_moves_from_that_day(self, seed_user):
        """February's, given Saturday, Feb 7 by hand, is taken on Monday, Feb 9."""
        bill = monthly_bill(seed_user, seed_user["account"], _FEB_1)
        row = row_answering(bill, _FEB_1)
        row.stated_due_date = date(2026, 2, 7)
        row.is_override = True
        assert money_day_of(row) == date(2026, 2, 9)

    def test_a_one_time_bill_with_a_day_goes_after(self, seed_user, seed_periods):
        """A gift due Saturday, Feb 14 is taken on Tuesday, Feb 17: Monday is Presidents' Day."""
        gift = one_off_row_of(
            seed_periods[3], name="Gift", amount="25.00", user_id=seed_user["user"].id,
            account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            due_date=date(2026, 2, 14),
        )
        assert _moves(seed_user) == {date(2026, 2, 14): date(2026, 2, 17)}
        gift.template.business_day_before = True
        assert _moves(seed_user) == {date(2026, 2, 14): date(2026, 2, 13)}

    def test_a_transfer_no_item_holds_goes_after(self, seed_user, seed_periods):
        """It has nothing to say otherwise; with no day either, it has no day its money moves."""
        savings = empty_savings(seed_user)
        dated = create_transfer(
            seed_user, seed_user["account"], savings, seed_periods[2], due_date=_FEB_1,
        )
        undated = create_transfer(seed_user, seed_user["account"], savings, seed_periods[3])
        db.session.commit()
        assert dated.template is None and undated.template is None
        assert money_day_of(dated) == date(2026, 2, 2)
        assert money_day_of(undated) is None


@pytest.mark.usefixtures("seed_periods")
class TestOneThatStays:
    """What no bank takes on one day keeps the day it is due, whichever way its item goes."""

    @pytest.mark.parametrize("before", [True, False])
    @pytest.mark.parametrize("make", [monthly_bill, monthly_transfer])
    def test_one_on_a_card_or_paying_one(self, seed_user, make, before):
        """A card counts it from its own date, saved or not."""
        item = make(seed_user, add_card(seed_user), _FEB_1)
        item.business_day_before = before
        assert _moves(seed_user) == {due: due for due in _MOVES[before]}
        assert _past_the_saved(seed_user, item) == [
            date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 1),
        ]

    def test_an_envelope_until_it_is_a_bill(self, seed_user, seed_periods):
        """Money set aside in Jan 30's paycheck, holding Feb 1, and a bill from Feb 27's on."""
        item = monthly_bill(seed_user, seed_user["account"], _FEB_1)
        item.leftover_answer_id = ref_cache.leftover_answer_id(LeftoverAnswerEnum.CARRIES_OVER)
        answer_from(item, LeftoverAnswerEnum.UNPAID_UNTIL_PAID, seed_periods[4])
        assert _moves(seed_user) == {**_MOVES[False], _FEB_1: _FEB_1}

    def test_one_funded_from_a_later_paycheck(self, seed_user):
        """It is due on that paycheck's first day, and moves when the payday does."""
        item = monthly_bill(seed_user, seed_user["account"], _FEB_1)
        fund_from(item, PeriodPlacementEnum.PERIOD_STARTING_ON_OR_AFTER)
        rows = unpaid(_pass(seed_user)).items
        assert [row.days.due_date for row in rows] == [
            date(2026, 2, 13), date(2026, 3, 13), date(2026, 4, 10), date(2026, 5, 8),
        ]
        assert _moves(seed_user) == {row.days.due_date: row.days.due_date for row in rows}


@pytest.mark.parametrize("kind", ["bill", "transfer"])
@pytest.mark.parametrize("before", [True, False])
def test_one_that_repeats_by_paycheck_stays_on_a_payday_the_bank_is_closed(
    seed_user, kind, before,
):
    """Paid each Monday from Jan 5, and two of the eight are bank holidays: Jan 19 and Feb 16.

    A bill every month from Jan 19 is due on the same closed day, and is taken on Friday, Jan 16
    or on Tuesday, Jan 20.
    """
    user_id = seed_user["user"].id
    rebuild_calendar(user_id, date(2025, 12, 29), 9, 7)
    every = recurring_item(seed_user, kind, EVERY_PERIOD, date(2026, 1, 5), "50.00")
    every.business_day_before = before
    paydays = [date(2026, 1, 5) + timedelta(days=7 * week) for week in range(8)]
    assert _moves(seed_user) == {payday: payday for payday in paydays}

    monthly = monthly_bill(seed_user, seed_user["account"], date(2026, 1, 19))
    monthly.business_day_before = before
    assert money_day_of(row_answering(monthly, date(2026, 1, 19))) == date(
        2026, 1, 16 if before else 20,
    )


def test_a_one_time_bill_with_no_day_stays_on_a_payday_the_bank_is_closed(seed_user):
    """In the paycheck of Monday, Jan 19, a bank holiday, it is due that day as none was given.

    Given Jan 19 as a day of its own, it is taken on Tuesday, Jan 20.
    """
    user_id = seed_user["user"].id
    paydays = rebuild_calendar(user_id, date(2025, 12, 29), 9, 7)
    gift = one_off_row_of(
        paydays[3], name="Gift", amount="25.00", user_id=user_id,
        account_id=seed_user["account"].id, scenario_id=seed_user["scenario"].id,
        transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
    )
    assert (gift.stated_due_date, gift.due_date) == (None, date(2026, 1, 19))
    assert _moves(seed_user) == {date(2026, 1, 19): date(2026, 1, 19)}
    gift.stated_due_date = date(2026, 1, 19)
    assert _moves(seed_user) == {date(2026, 1, 19): date(2026, 1, 20)}


@pytest.mark.usefixtures("seed_periods")
def test_a_bill_is_asked_of_the_terms_it_was_planned_under(seed_user):
    """Rent every month from Feb 1, then every paycheck from its second bill, Mar 13, on.

    February's, the first, was planned for a day of its own and still moves off Sunday, Feb 1.
    The second is dated by its paychecks now: its row, not yet put on the new date, stays on
    Sunday, Mar 1.
    """
    rent = monthly_bill(seed_user, seed_user["account"], _FEB_1)
    first, second = row_answering(rent, _FEB_1), row_answering(rent, _MAR_1)
    reauthor_rule(rent.recurrence_rule, replace(
        recurrence_spec(rent.recurrence_rule), unit=RecurrenceUnitEnum.PERIOD,
        starts_on=date(2026, 3, 13), starts_at_place=2,
    ), calendar_for(rent.user_id))
    ctx = _pass(seed_user)
    assert [money_day_of(first), money_day_of(second)] == [date(2026, 2, 2), _MAR_1]

    read = read_definition(rent, ctx)
    assert [read.resolved.money_day(placement) for placement in read.placements][:3] == [
        date(2026, 2, 2), date(2026, 3, 13), date(2026, 3, 27),
    ]
