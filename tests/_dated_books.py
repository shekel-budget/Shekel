"""An account whose books a test dates day by day: when they open, what was paid on a day, and
the balance typed for one.
"""

from decimal import Decimal

from app.extensions import db
from app.services import account_service
from tests._events import entered_at, event_of
from tests._settle_days import display_instant
from tests._test_helpers import append_balance_assertion, create_settled_cash_transaction


def a_row_settled_on(seed_user, period, amount, day, **row):
    """Settle one ordinary cash row on *day* through the production door.

    *row* is what else :func:`~tests._test_helpers.create_settled_cash_transaction` is told of
    it: ``account``, the seeded one by default, and ``is_income``.

    Entered as the day starts, so no later than a balance :func:`a_balance_typed_on` types for
    it, as every case here tells it: what is entered after one has matched is new spending,
    which ``test_a_check_that_matched_stays_matched.py`` grades.
    """
    row = create_settled_cash_transaction(
        seed_user, period, Decimal(str(amount)),
        settled_on=day, name=f"row {day}", **row,
    )
    entered_at(event_of(row), display_instant(day.year, day.month, day.day))
    return row


def an_account_opened_on(seed_user, day, balance="500.00", name="Fresh"):
    """Create an account whose books open ON *day*, the production shape.

    ``create_account`` writes the opening record and the origination assertion
    for one day from one typed figure, so the returned account's books open on
    *day* and its span therefore starts the day after.  Deliberately NOT
    ``create_account_of_type``, which then restates the books BACKWARD to
    before every day a fixture could date -- useful elsewhere and the opposite
    of what a case controlling the span's first day needs.
    """
    account = account_service.create_account(
        account_service.AccountSpec(
            user_id=seed_user["user"].id,
            account_type_id=seed_user["account"].account_type_id,
            name=name,
            anchor_balance=Decimal(balance),
            observed_on=day,
        ),
    )
    return account


def a_balance_typed_on(seed_user, balance, day, *, account=None):
    """Append one balance assertion on *day*, defaulting to the seeded account."""
    append_balance_assertion(
        db.session, account or seed_user["account"],
        Decimal(str(balance)), display_instant(day.year, day.month, day.day),
    )
