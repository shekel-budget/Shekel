"""A bank line is offered the owner's real budget's money and no what-if's.

A what-if budget holds copies of the owner's plans, and money recorded in one moved
in no bank (a Decision on step#6233).  Nothing in the app makes a second budget yet,
so these stage one by hand.

The checking and the savings account each hold one bank line, so their paychecks are
covered, and each budget holds the same six things: a purchase, a paid bill, a planned
bill, a transfer that went, a transfer planned, and a bill planned on savings.
"""

from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.scenario import Scenario
from tests._empty import EMPTY_TUPLE
from tests._events import bought, paid, transferred
from tests._test_helpers import create_transfer, one_off_row_of

# Pylint: ``shekel-private-module-import`` -- the plans the event package's own tests are
# made on.
# pylint: disable=shekel-private-module-import
from tests.test_events._plans import day_of, savings_of

from ._builders import a_bank_line, a_scope, an_import

#: What Checking's own page offers of one budget, and what it reads on Savings.
_ON_CHECKING = [
    Decimal("-95.00"), Decimal("-80.00"), Decimal("-60.00"), Decimal("-50.00"),
    Decimal("-40.00"),
]
_ON_SAVINGS = [Decimal("-30.00")]


def _six_things(seed_user, savings, scenario):
    """Put the six things the module names in *scenario*, each at a figure of its own."""
    def plan(name, amount, account, *, is_envelope=False):
        return one_off_row_of(
            seed_user["bootstrap_period"], name=name, amount=amount,
            user_id=seed_user["user"].id, account_id=account.id,
            scenario_id=scenario.id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            is_envelope=is_envelope,
        )

    checking, day = seed_user["account"], day_of(seed_user, 1)
    bought(plan("Groceries", "500.00", checking, is_envelope=True), Decimal("40.00"), day)
    paid(plan("Water", "80.00", checking), on=day)
    plan("Power", "95.00", checking)
    plan("Hotel", "30.00", savings)
    for amount, went in (("50.00", True), ("60.00", False)):
        transfer = create_transfer(
            seed_user, checking, savings, seed_user["bootstrap_period"],
            amount=Decimal(amount), scenario=scenario,
        )
        if went:
            transferred(transfer, on=day)


@pytest.mark.parametrize("budgets, offered, elsewhere", [
    ((), [], []),
    (("real",), _ON_CHECKING, _ON_SAVINGS),
    (("what-if",), [], []),
    (("real", "what-if"), _ON_CHECKING, _ON_SAVINGS),
])
def test_only_the_real_budgets_money_is_offered(seed_user, budgets, offered, elsewhere):
    """The same six things count where they are the real budget's, and only there."""
    savings = savings_of(seed_user)
    what_if = Scenario(user_id=seed_user["user"].id, name="What if", is_baseline=False)
    db.session.add(what_if)
    db.session.flush()
    for account in (seed_user["account"], savings):
        a_bank_line(
            seed_user, an_import(seed_user, account), amount="-1.00",
            posted_on=day_of(seed_user, 1),
        )
    for budget in budgets:
        _six_things(
            seed_user, savings, seed_user["scenario"] if budget == "real" else what_if,
        )
    db.session.commit()

    scope = a_scope(seed_user)

    assert sorted(row.cash_amount for row in scope.candidates.rows) == offered
    assert sorted(
        found.row.cash_amount for found in scope.other_accounts.rows
    ) == elsewhere
    assert scope.candidates.unpriceable == EMPTY_TUPLE
    assert scope.other_accounts.unpriceable_count == 0
