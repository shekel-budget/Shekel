"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_dashboard_pulse.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from tests._test_helpers import (
    create_transfer,
    create_envelope_txn,
    create_savings_account,
)


_CURRENT_IDX = 5  # seed_periods index that contains the frozen today.


_TODAY = date(2026, 3, 20)


# ── Helpers ──────────────────────────────────────────────────────────


def _undated_transfer_out(db_session, seed_user, period, to_account_name, amount):
    """Create an UNDATED transfer out of the checking account.

    The pulse's "anytime this period" shelf exists for items with no due date.
    Every one-off is dated on its paycheck's start since plan step
    balance:X-bi-7b (R-BAL22) and the cutover (balance:X-bi-7d-2) dated
    production's 26 undated one-offs the same way, so what still feeds the
    shelf is an item NO definition prices: a transfer's expense leg (the
    unpaid-expense loader draws the expense leg of a projected transfer out of
    the set, the Gate B4b ruling) made without a due date, which the transfer
    form leaves optional.  The leg is named ``Transfer to <to_account_name>``
    off the transfer's endpoints.

    It returned the transfer's expense shadow row, guarded undated, until plan
    step balance:X-bi-6-4d-2 made a transfer one row (ruling R-BAL258); the
    guard reads the transfer's own due date now, the column the leg projects,
    and no caller read the return (ruling R-BAL167 class 4).
    """
    savings = create_savings_account(
        seed_user, db_session, to_account_name, Decimal("500.00"),
    )
    xfer = create_transfer(
        seed_user, seed_user["account"], savings, period,
        amount=Decimal(str(amount)),
    )
    db_session.flush()
    assert xfer.due_date is None
    return xfer


def _add_tracked_expense(db_session, seed_user, period, name, estimated):
    """Create an entry-tracked (is_envelope) projected expense.

    Thin wrapper over the shared ``create_envelope_txn`` builder that
    accepts a string ``estimated`` for call-site brevity.
    """
    return create_envelope_txn(
        seed_user, db_session, period, name, Decimal(str(estimated)),
    )
