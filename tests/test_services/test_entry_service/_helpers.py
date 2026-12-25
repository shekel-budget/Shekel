"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_entry_service.py``, moved verbatim by ``tools/split``.
"""

from datetime import date
from decimal import Decimal

from tests._test_helpers import purchase_row


# ── Helper ────────────────────────────────────────────────────────


def _make_entry(transaction, amount="50.00", description="Kroger",
                purchased_on=date(2026, 1, 5), account=None):
    """Record a purchase and return its stored row.

    Used by tests that need a purchase to be there already.  *account* is the
    account its money moved on, the row's when ``None``: a card puts it ON the
    card.
    """
    return purchase_row(
        transaction, Decimal(amount), purchased_on, account=account, description=description,
    )


def _outstanding_debit(txn, amount="50.00", purchased_on=date(2026, 1, 5)):
    """Attach one debit purchase with NO recorded posting day.

    Kept here for ``test_a_settled_rows_purchases.py``'s
    helper-guard class when the outstanding-set tests
    moved to ``test_reconcile_service`` at plan step X-f2-c1: that class grades
    ``tests._test_helpers.mark_purchase_settled``, which is about a purchase
    with no settle day, and building one is all it needs from the reconcile
    subject.
    """
    return _make_entry(txn, amount=amount, description="Kroger", purchased_on=purchased_on)
