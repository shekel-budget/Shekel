"""What a match already explains, asked the way every page and every door asks it."""

from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.services.money_moved import (
    explained,
    lines_explaining_money_on,
    payment_of,
)


def lines_explained_on(account_id: int) -> frozenset[int]:
    """Return the ids of *account_id*'s bank lines a match says are money it recorded."""
    return frozenset(db.session.scalars(
        db.select(BankStatementLine.id).where(
            BankStatementLine.account_id == account_id,
            lines_explaining_money_on(account_id),
        )
    ))


def payment_is_explained(txn: Transaction) -> bool:
    """Return whether a match names the payment *txn* holds, as the database has both.

    It holds one: a row nothing was paid for has nothing to be explained, so asking of one
    is a test that has lost its subject.
    """
    db.session.flush()
    db.session.refresh(txn)
    payment = payment_of(txn)
    assert payment is not None, f"{txn!r} holds no payment to ask about"
    return payment.side.id in explained({payment.side.id})
