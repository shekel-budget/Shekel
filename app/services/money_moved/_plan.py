"""What was recorded for one plan already in hand: which events.

The loads next door start from an account or an owner.  These start from a PLAN, a bill, an
envelope or a transfer, and answer what was recorded for it: which purchases it holds
(:func:`purchases_of`), its one payment (:func:`payment_of`) and the two together
(:func:`recorded_for`).

**None of them asks the plan's state** (step#6230) **or whether the bank has taken the
money.**  No plan holds both a purchase and a payment (ruling **R-BAL78**), and a plan not
paid holds no payment.
"""

from __future__ import annotations

from sqlalchemy.orm import selectinload
from sqlalchemy.orm.interfaces import LoaderOption

from app.models.transaction import Transaction
from app.services.transfer_legs import PlanItem, PlanParent

from ._read import shares_for
from ._share import Share


def recorded_load() -> LoaderOption:
    """Return the option that loads what was recorded for each plan row a query selects.

    One statement for the whole set.  Without it every function here fetches it row by row.

    Returns:
        A ``selectinload`` option for a query over
        :class:`~app.models.transaction.Transaction`.
    """
    return selectinload(Transaction.entries)


def recorded_for(plan: Transaction) -> list[Share]:
    """Return everything recorded for *plan*: its purchases, or its one payment.

    Args:
        plan: The plan row.

    Returns:
        One :class:`~._share.Share` each, in the order a list shows
        (``TransactionEntry.listed_order``).
    """
    return shares_for([(entry, plan) for entry in plan.entries])


def purchases_of(plan: PlanItem | PlanParent) -> list[Share]:
    """Return the purchases recorded for *plan*, dated by the bank or not.

    Args:
        plan: A plan row; a transfer or one of its legs, which holds none.

    Returns:
        One :class:`~._share.Share` per purchase, by the day it was made and then the order
        it was recorded (``TransactionEntry.listed_order``), the order a list shows.
    """
    return shares_for([(entry, plan) for entry in plan.purchases])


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
    (share,) = shares_for(((payment, plan),))
    return share
