"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_outstanding_difference.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from app.services import account_service, balance_at, outstanding_difference as service
from app.services.balance_at import BalanceContext
from tests._events import entered_at, event_of
from tests._test_helpers import (
    append_balance_assertion,
    create_account_of_type,
    create_settled_cash_transaction,
)
from tests.test_services.test_cash_fold._helpers import _instant


#: The seeded owner's Checking books open the day BEFORE its origination
#: assertion (``tests/_seed_owner_fixtures.py``: ``open_books_before_the_first_assertion``),
#: and that assertion is dated :data:`~tests._seed_owner_fixtures.SEED_USER_BOOTSTRAP_START`
#: at ``$1,000.00``.  Named here because every figure below is that opening plus
#: what the test itself records.
_SEED_OPENING = Decimal("1000.00")


_SEED_ASSERTED_ON = date(2024, 1, 5)


_SEED_BOOKS_OPEN_ON = date(2024, 1, 4)


_ZERO = Decimal("0.00")


def _difference(seed_user, account=None):
    """Return the outstanding difference for an account of the seeded owner."""
    return balance_at.cash_outstanding_difference(
        account or seed_user["account"],
        BalanceContext.build(seed_user["user"].id),
    )


def _settle(
    seed_user, period, amount, day, *, is_income=False, account=None,
):
    """Settle one ordinary cash row on *day* through the production door.

    Entered as the day starts, so no later than a balance :func:`_assert_balance` types for
    it, as every case here tells it: what is entered after one has matched is new spending,
    which ``test_a_check_that_matched_stays_matched.py`` grades.
    """
    row = create_settled_cash_transaction(
        seed_user, period, Decimal(str(amount)),
        is_income=is_income, settled_on=day, name=f"row {day}",
        account=account,
    )
    entered_at(event_of(row), _instant(day.year, day.month, day.day))
    return row


def _resolved(seed_user, account=None):
    """Return the whole instrument -- the figure AND the span verdict."""
    return service.outstanding_difference(
        account or seed_user["account"],
        BalanceContext.build(seed_user["user"].id),
    )


def _opened_on(seed_user, day, balance="500.00", name="Fresh"):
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


def _card_owing(seed_user, db, owed):
    """Create a Credit Card owing *owed*, its books open before every row here, flushed."""
    card = create_account_of_type(
        seed_user, db.session, "Credit Card", "Visa",
        anchor_balance=-Decimal(owed), observed_on=date(2026, 1, 2),
    )
    db.session.flush()
    return card


def _assert_balance(seed_user, db, balance, day, *, account=None):
    """Append one balance assertion on *day*, defaulting to the seeded account."""
    append_balance_assertion(
        db.session, account or seed_user["account"],
        Decimal(str(balance)), _instant(day.year, day.month, day.day),
    )
