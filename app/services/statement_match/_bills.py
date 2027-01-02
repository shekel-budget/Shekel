"""Which paid bills another of the bank's charges could be part of (step#8039).

The bank takes a planned bill in two charges, and the first has paid it.  The second is found
here: a bill of the owner's that is Paid, was paid from the statement's account, and whose every
payment has its own bank line.

**Every payment first has its line.**  One that has none was typed, and this charge could be that
very money: a bill marked Paid at ``$200.00`` and the bank's ``$110.00`` beside it would come to
``$310.00``.  So the charge is matched to the payment, which is what a match is for.

**One reader for the page and the act.**  What a bill is refused for is
:meth:`PaidBill.refusal`'s alone, so a bill that is offered is one the act takes.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a frozen dataclass out,
no Flask import.  It READS and never writes.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.money_moved import Share, explained, payments_of_each, recorded_load

from ._pairing import DAY_WINDOW, widened
from ._scope import ReviewScope


@dataclass(frozen=True)
class PaidBill:
    """One bill and what it was paid with, as the books hold them now.

    Attributes:
        bill: The bill's row.
        payments: What it was paid with, by the day each was made.
        explained: The payments a bank line is matched to (``money_moved.Side.id``).
    """

    bill: Transaction
    payments: tuple[Share, ...]
    explained: frozenset[int]

    def refusal(self, account_id: int, posted_on: date) -> str | None:
        """Return why a charge is no other part of this bill, or ``None`` where it can be.

        Args:
            account_id: The statement's account, which took the charge.
            posted_on: The day it did.

        Returns:
            The sentence.
        """
        refusal = transaction_service.further_payment_refusal(
            self.bill, self.payments, account_id,
        )
        if refusal is not None:
            return refusal
        if any(one.side.id not in self.explained for one in self.payments):
            return (
                f"{self.bill.name} has a payment your bank's lines have not shown yet, and this "
                "charge could be it.  Match the charge to that payment instead."
            )
        first, last = widened((posted_on, posted_on))
        if not any(
            first <= one.happened.day <= last
            for one in self.payments if one.side.account_id == account_id
        ):
            return (
                f"{self.bill.name} was paid more than {DAY_WINDOW} days from this charge, so it "
                "is not taken as part of that bill."
            )
        return None


def paid_bills(bill_ids: Collection[int], scope: ReviewScope) -> dict[int, PaidBill]:
    """Return the owner's rows among *bill_ids*, each with what it was paid with.

    **Only what this pass can reach**: the owner's own, in the budget the review is of, in a
    paycheck of theirs, and not deleted.  Any other id is left out, as one that names nothing is.

    Args:
        bill_ids: The rows asked about, as a page submitted them or a caller found them.
        scope: The pass: whose bills, and in which budget.

    Returns:
        ``{row id: its PaidBill}``.
    """
    bills = (
        db.session.query(Transaction)
        .options(joinedload(Transaction.template), recorded_load())
        .filter(
            Transaction.id.in_(bill_ids),
            Transaction.user_id == scope.owner_id,
            Transaction.scenario_id == scope.ctx.scenario_id,
            Transaction.is_deleted.is_(False),
            Transaction.pay_period_id.in_(scope.calendar.saved_by_id().keys()),
        )
        .all()
    )
    paid_with = payments_of_each(bills)
    lined = explained([one.side.id for payments in paid_with for one in payments])
    return {
        bill.id: PaidBill(bill=bill, payments=tuple(payments), explained=lined)
        for bill, payments in zip(bills, paid_with, strict=True)
    }
