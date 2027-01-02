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
    """Create a transfer out of the checking account that nobody gave a day.

    The Transfers page makes one so, its form asking for no day, and it is due on
    its paycheck's first day, as a one-off is (step#6536).  What checking sends is
    drawn as ``Transfer to <to_account_name>``, named for its other end.
    """
    savings = create_savings_account(
        seed_user, db_session, to_account_name, Decimal("500.00"),
    )
    xfer = create_transfer(
        seed_user, seed_user["account"], savings, period,
        amount=Decimal(str(amount)),
    )
    db_session.flush()
    assert xfer.stated_due_date is None
    return xfer


def _add_tracked_expense(db_session, seed_user, period, name, estimated):
    """Create an entry-tracked (is_envelope) projected expense.

    Thin wrapper over the shared ``create_envelope_txn`` builder that
    accepts a string ``estimated`` for call-site brevity.
    """
    return create_envelope_txn(
        seed_user, db_session, period, name, Decimal(str(estimated)),
    )
