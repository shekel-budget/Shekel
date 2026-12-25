"""What was recorded for one plan already in hand.

The loads next door start from an account or an owner.  This starts from a PLAN, a bill,
an envelope or a transfer, and answers which event paid it (:func:`payment_of`).

**It asks neither the plan's state** (step#6230) **nor whether the bank has taken the
money.**  No plan holds both a purchase and a payment (ruling **R-BAL78**), and a plan not
paid holds no payment.
"""

from __future__ import annotations

from app.services.transfer_legs import PlanItem

from ._read import _share
from ._share import Share


def payment_of(plan: PlanItem) -> Share | None:
    """Return the one payment recorded for *plan*, or ``None``.

    Args:
        plan: A plan row, or one leg of a transfer: a transfer's payment left one account
            and reached another, so each leg has its own.

    Returns:
        The payment, or ``None`` for a plan that is not paid, one closed at ``$0.00``
        (ruling **R-BAL82**) and an envelope closed from its purchases.

    Raises:
        ValueError: When the plan holds more than one, which the database refuses to store
            (``uq_transaction_entries_one_settlement_record`` and its two side twins).
    """
    payments = plan.covering_movements
    if not payments:
        return None
    (payment,) = payments
    return _share(payment, plan)
