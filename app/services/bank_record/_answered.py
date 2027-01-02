"""Which of an account's recorded bank lines an act has answered.

Every bank line ends on exactly one of MATCH, ADD, TRANSFER or SKIP (ruling
**bank_import:R-HP**), and two stores hold that: a match, which MATCH, ADD and TRANSFER
each leave, and a recorded skip.  Whether a match has is the one reader's clause
(:func:`app.services.money_moved.lines_explaining_money_on`); this holds the skip's, and
the one that joins them.

**Below the balance seam** (step#7917): a card's balance reads whether every line of a day
is answered before it goes by the bank's close of it, and the Reconcile inbox
(:mod:`app.services.statement_match`), which imports that seam, asks the same clause.
"""

from __future__ import annotations

from sqlalchemy import Select, and_, select
from sqlalchemy.sql.elements import ColumnElement

from app.models.statement_import import BankStatementLine
from app.models.statement_line_skip import StatementLineSkip
from app.services.money_moved import lines_explaining_money_on


def lines_skipped_on(account_id: int) -> "Select[tuple[int]]":
    """Return the query naming *account_id*'s lines a recorded skip answers.

    Ruling **bank_import:R-JG**.  **The owner deciding a line is explained by nothing is
    an ANSWER**, so a skipped line leaves the inbox exactly as a matched one does: a skip
    nothing reads is a line that comes back on the next visit.

    A skip names NO app row, so there is nothing for it to outlive: it stands until the
    owner undoes it, or until its own line goes (``fk_statement_line_skips_line_account``,
    ``ON DELETE CASCADE``).

    Args:
        account_id: The account.

    Returns:
        The query of skipped ``bank_statement_line_id`` values.
    """
    return select(StatementLineSkip.bank_statement_line_id).where(
        StatementLineSkip.account_id == account_id,
    )


def lines_not_answered_on(account_id: int) -> "ColumnElement[bool]":
    """Return the clause admitting only *account_id*'s lines no act has answered.

    **The one statement of ruling R-HP's "with none yet"**, so the review, the grid's
    badge and a card's balance cannot come to mean different things by it.  Two terms
    rather than one over a union, because the two acts are two facts: a reader looking for
    why a line is absent from the inbox is told which of them answered it.

    Args:
        account_id: The account.

    Returns:
        A SQLAlchemy clause over :class:`~app.models.statement_import.BankStatementLine`,
        ready to hand to ``filter``.
    """
    return and_(
        ~lines_explaining_money_on(account_id),
        BankStatementLine.id.notin_(lines_skipped_on(account_id)),
    )
