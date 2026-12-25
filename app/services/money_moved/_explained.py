"""Whether a bank line already explains money that was recorded, answered here alone.

An accepted match says which bank lines show which recorded money
(:class:`~app.models.statement_match.StatementMatch`).  Two questions are asked of
that far more often than for the match itself, and each has its one answer here
(the first Decision on step#6233):

* *is this money explained?*  Then no other line may be matched to it
  (:func:`explained`), and a transfer whose other side is explained keeps the
  figure that side's bank stated (:func:`other_sides_explained`);
* *is this line taken?*  Then the page has nothing left to ask about it
  (:func:`lines_explaining_money_on`).

**A match naming it is the whole test.**  A match always names a line and a
record both (ruling **R-CC54**), so neither question looks for the other half.

**The answer is never kept.**  An act changes it for the next one in the same
press, so each act asks again, and no :class:`~._share.Share` carries it.

WHICH match names a record or a line is about the act, not the money: undoing
one, listing what an import had matched and deleting a file read the match
itself.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable

from sqlalchemy import ColumnElement, func, or_, select

from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatchMember
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry

from ._share import Share


def explained(side_ids: Collection[int]) -> frozenset[int]:
    """Return which of the sides named a bank line explains.

    Args:
        side_ids: The sides (:attr:`~._share.Side.id`).

    Returns:
        Those of *side_ids* an accepted match names; empty, with no query, when
        none is asked about.
    """
    if not side_ids:
        return frozenset()
    return frozenset(
        db.session.scalars(
            select(StatementMatchMember.transaction_entry_id).where(
                StatementMatchMember.transaction_entry_id.in_(side_ids),
            )
        )
    )


def other_sides_explained(shares: Iterable[Share]) -> frozenset[int]:
    """Return which of *shares* are one side of a transfer whose OTHER side is explained.

    One statement for the whole set.  A purchase and a bill's payment moved
    through one account alone and have no other side, so neither is ever in the
    answer.

    Args:
        shares: The shares to ask about, of any kind.

    Returns:
        The side ids, among *shares*' own, whose transfer has a bank line matched
        on its other account; empty, with no query, when no share is a transfer's.
    """
    transfer_of = {
        share.side.id: share.plan.transfer.id
        for share in shares if not isinstance(share.plan, Transaction)
    }
    if not transfer_of:
        return frozenset()
    transfer_ids = set(transfer_of.values())
    explained_sides: dict[int, set[int]] = {}
    for side_id, transfer_id in db.session.execute(
        select(
            TransactionEntry.id,
            # A side's record names its transfer in exactly one of the two.
            func.coalesce(
                TransactionEntry.expense_transfer_id,
                TransactionEntry.income_transfer_id,
            ),
        )
        .join(
            StatementMatchMember,
            StatementMatchMember.transaction_entry_id == TransactionEntry.id,
        )
        .where(or_(
            TransactionEntry.expense_transfer_id.in_(transfer_ids),
            TransactionEntry.income_transfer_id.in_(transfer_ids),
        ))
    ):
        explained_sides.setdefault(transfer_id, set()).add(side_id)
    return frozenset(
        side_id for side_id, transfer_id in transfer_of.items()
        if explained_sides.get(transfer_id, set()) - {side_id}
    )


def lines_explaining_money_on(account_id: int) -> ColumnElement[bool]:
    """Return the clause selecting *account_id*'s bank lines that are already taken.

    A clause and not a list of ids, because its readers narrow a query of lines
    by it, most often to the lines it leaves out.

    Args:
        account_id: The account the lines are on.

    Returns:
        A SQLAlchemy boolean clause over
        :class:`~app.models.statement_import.BankStatementLine`, never ``NULL``.
    """
    return BankStatementLine.id.in_(
        select(StatementMatchMember.bank_statement_line_id).where(
            StatementMatchMember.account_id == account_id,
            StatementMatchMember.bank_statement_line_id.isnot(None),
        )
    )
