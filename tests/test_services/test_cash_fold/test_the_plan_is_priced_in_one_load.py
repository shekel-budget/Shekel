"""The fold prices its plan in one load: a plan ten times the size costs the same statements.

Plan step plan#4541 (ruling plan#4568): the fold asks the amount model's plan
door (``cash_ledger.planned_deltas``) once for its whole plan, and the door
loads what its figures read before it prices, so the fold's loaders apply no
option and pricing runs no query.  The door's own controls are in
``tests/test_services/test_amount_source/test_the_door_loads_what_it_prices.py``;
this is the same property read off the whole fold, where a rule that fetched
an input per item would issue statements in proportion to the plan.

**Its rows have no recurring definition, and that is the control's scope.**
The fold's past-horizon estimate walks each definition, and asks which rows
claim its occurrences in a statement per definition (step plan#4573, found
by this control): a plan of envelopes, one definition each, would measure
that walk beside the door.
"""

import gc
import re
from datetime import date
from decimal import Decimal

from app.extensions import db as _db
from app.services.balance_at._cash_fold import assembled_fold, balances_at
from tests._test_helpers import (
    add_entry,
    add_txn,
    capture_sql_statements,
    create_savings_account,
    create_transfer,
    read_pass,
)

from ._helpers import _instant, _opened_at

#: The reader's now: the plan's every row is still to come or clamped to the
#: day after it, which moves where a row lands and not what it loads.
_AS_OF = date(2026, 1, 1)

#: A day after the last seeded period ends (2026-05-21), so the read counts
#: every item of the plan.
_READ_ON = date(2026, 6, 1)

#: Each period's expense estimate, its one un-dated debit purchase, its
#: paycheck and its transfer to savings.
_ESTIMATE = "100.00"
_PURCHASE = Decimal("10.00")
_PAYCHECK = "2000.00"
_SAVED = Decimal("50.00")

_WHERE = re.compile(r"\bWHERE\b")


def _plan_in(seed_user, period, savings):
    """Add one period's plan: an expense with a purchase in flight, a paycheck, a transfer.

    Every kind of item the plan door prices: an expense whose reservation
    reads its entries, the purchase as a movement in flight, an income row,
    and a transfer's leaving leg, none from a definition.  Per period the
    account moves by ``+2000.00 - 50.00 - 100.00 = +1850.00``: the expense
    reserves ``max(100.00 - 10.00, 0) = 90.00`` and its purchase is
    ``10.00`` more in flight.
    """
    expense = add_txn(
        _db.session, seed_user, period, "Groceries", _ESTIMATE,
        category_key="Groceries",
    )
    add_entry(_db.session, seed_user, expense, _PURCHASE, date(2026, 1, 2))
    add_txn(
        _db.session, seed_user, period, "Paycheck", _PAYCHECK,
        is_income=True, category_key="Salary",
    )
    create_transfer(
        seed_user, _db.session, from_account=seed_user["account"],
        to_account=savings, period=period, amount=_SAVED,
    )


def _fold_read(account, scenario):
    """Return what folding *account* reads, and its balance on :data:`_READ_ON`.

    The commit expires every object, and collecting the garbage empties the
    identity map of every one the test does not hold (it keeps weak
    references): the plan's rows, so the fold reads
    them from nothing, and the test's held objects are the same in every
    measurement.  The read pass is built outside the capture, so the
    statements are the fold's own.  Each is kept up to its ``WHERE``: the
    ``IN`` list after it grows with the plan, which is the one difference
    this control allows.
    """
    _db.session.commit()
    gc.collect()
    ctx = read_pass(account, scenario, _AS_OF)
    balances, statements = capture_sql_statements(
        lambda: balances_at(assembled_fold(account, ctx), [_READ_ON]),
    )
    reads = [_WHERE.split(text, maxsplit=1)[0] for text, _params in statements]
    return reads, balances[_READ_ON]


class TestTheFoldPricesItsPlanInOneLoad:
    """A fold over ten periods' plan issues the statements one period's does."""

    def test_ten_periods_of_plan_cost_the_statements_one_does(
        self, db, seed_user, seed_periods,
    ):
        """One period's plan, then ten: the same statements, and every item counted.

        Hand-computed: the books open at $1,000.00, and each period's plan
        moves the account by +$1,850.00 (:func:`_plan_in`), so one period
        reads ``1000.00 + 1850.00 = 2850.00`` and ten read
        ``1000.00 + 10 * 1850.00 = 19500.00``.  The balances are what show the
        statements were measured over a plan the fold priced, rather than
        over one it never read.
        """
        account, scenario = seed_user["account"], seed_user["scenario"]
        _opened_at(account, _instant(2026, 1, 1))
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        _plan_in(seed_user, seed_periods[0], savings)
        one, one_balance = _fold_read(account, scenario)

        for period in seed_periods[1:]:
            _plan_in(seed_user, period, savings)
        ten, ten_balance = _fold_read(account, scenario)

        assert one == ten
        assert any("budget.transaction_entries" in read for read in one), one
        assert (one_balance, ten_balance) == (
            Decimal("2850.00"), Decimal("19500.00"),
        )
