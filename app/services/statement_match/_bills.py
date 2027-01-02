"""Which paid bills another of the bank's charges could be part of (step#8039).

The bank takes a planned bill in two charges, and the first has paid it.  The second is found
here: a bill of the owner's that something was planned for, is Paid, was paid from the
statement's account, and whose every payment has its own bank line.

**Every payment first has its line.**  One that has none was typed, and this charge could be that
very money: a bill marked Paid at ``$200.00`` and the bank's ``$110.00`` beside it would come to
``$310.00``.  So the charge is matched to the payment, which is what a match is for.

**One reader for the page and the act.**  What a bill is refused for is
:meth:`PaidBill.refusal`'s alone, so a bill that is offered (:mod:`._short_bills`) or asked about
(:mod:`._same_name`) is one the act takes.

Services-boundary discipline (``CLAUDE.md`` Architecture): plain data in, a frozen dataclass out,
no Flask import.  It READS and never writes.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.financial_event import EventShare, EventSide
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction
from app.services import transaction_service
from app.services.cash_ledger import money_by_key_or_none
from app.services.money_moved import Share, explained, payments_of_each, recorded_load
from app.services.planned_and_spent import PlannedAndSpent

from ._creations import bill_token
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

        **Two of the bank's charges are near by the days the bank took them** (ruling#8048): the
        day the owner paid can be days before the first.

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
        if self.bill.is_placed and self.bill.estimated_amount == 0:
            # A charge filed before as something extra, under a bill's name (step#6532).
            return (
                f"Nothing was planned for {self.bill.name}, so this charge is no other part of "
                "it: add it as a purchase of its own."
            )
        if any(one.side.id not in self.explained for one in self.payments):
            return (
                f"{self.bill.name} has a payment your bank's lines have not shown yet, and this "
                "charge could be it.  Match the charge to that payment instead."
            )
        first, last = widened((posted_on, posted_on))
        if not any(
            first <= one.side.bank_day.civil <= last
            for one in self.payments if one.side.account_id == account_id
        ):
            return (
                f"{self.bill.name} was paid more than {DAY_WINDOW} days from this charge, so it "
                "is not taken as part of that bill."
            )
        return None


@dataclass(frozen=True)
class TakenBill:
    """One paid bill as a page names it: what was planned, what it was paid, and when.

    Attributes:
        transaction_id: The bill.
        name: What it is called.
        money: What it was planned at and what it has been paid, or ``None`` where nothing can
            work its plan out.
        last_taken_on: The day the bank last took some of it from the statement's account.
    """

    transaction_id: int
    name: str
    money: PlannedAndSpent | None
    last_taken_on: date

    @property
    def rest(self) -> Decimal:
        """Return what was left of it: zero where the bank took it all, or nobody can say."""
        return Decimal("0") if self.money is None else self.money.left

    @property
    def select_value(self) -> str:
        """Return what pressing its button sends, which is what the page's form is read for."""
        return bill_token(self.transaction_id)


def taken_bills(
    bills: Collection[PaidBill], scope: ReviewScope,
) -> list[tuple[PaidBill, TakenBill]]:
    """Return *bills*, each with what a page says of it, as a page lists them.

    Args:
        bills: Bills paid from the statement's account.
        scope: The pass, whose amounts they are measured by.

    Returns:
        Each with its :class:`TakenBill`, by name and then the newest first.
    """
    money = money_by_key_or_none([one.bill for one in bills], scope.basis)
    return sorted(
        (
            (one, TakenBill(
                transaction_id=one.bill.id, name=one.bill.name, money=money[one.bill.id],
                last_taken_on=max(
                    payment.side.bank_day.civil for payment in one.payments
                    if payment.side.account_id == scope.account_id
                ),
            ))
            for one in bills
        ),
        key=lambda pair: (
            pair[1].name.casefold(), -pair[1].last_taken_on.toordinal(), pair[1].transaction_id,
        ),
    )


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


def bills_paid_near(days: tuple[date, date], scope: ReviewScope) -> tuple[PaidBill, ...]:
    """Return the bills a bank line of this statement's account paid near *days*.

    **What a charge of those days could be part of, and no more than that**: near is what
    :meth:`PaidBill.refusal` calls near, and each charge is still asked about by it.

    Args:
        days: The first and the last day the bank took a charge asked about.
        scope: The pass.

    Returns:
        A :class:`PaidBill` for each, in no order.
    """
    first, last = widened(days)
    near = db.session.scalars(
        db.select(EventShare.transaction_id)
        .join(EventSide, EventSide.event_id == EventShare.event_id)
        .join(StatementMatch, StatementMatch.id == EventSide.match_id)
        .join(BankStatementLine, BankStatementLine.id == StatementMatch.bank_line_id)
        .where(
            EventSide.owner_id == scope.owner_id,
            EventSide.account_id == scope.account_id,
            EventShare.transaction_id.isnot(None),
            EventShare.is_purchase.is_(False),
            BankStatementLine.posted_on.between(first, last),
        )
        .distinct()
    ).all()
    return tuple(paid_bills(near, scope).values())
