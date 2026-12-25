"""What a bill, a deposit or one side of a transfer was paid, on one account."""

from decimal import Decimal

from app.models.transaction import Transaction
from app.services.money_moved import payment_of
from app.services.transfer_legs import TransferLeg


def paid_on(plan: Transaction | TransferLeg, account_id: int) -> Decimal:
    """Return the signed cash *plan*'s payment moved on *account_id*.

    Zero where it holds no payment, and where its payment moved through another account.
    """
    payment = payment_of(plan)
    if payment is None or payment.side.account_id != account_id:
        return Decimal("0.00")
    return payment.amount
