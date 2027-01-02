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

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.sql.elements import ColumnElement

from app.extensions import db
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


@dataclass(frozen=True)
class AnswersByDay:
    """Which days of an account's bank lines are answered, and what some of them hold.

    Attributes:
        amounts: ``{day: what each of its lines moved}``, for the days asked about that
            have a line.
        not_answered_on: Every day holding a line no act has answered.
        not_matched_on: Every day holding a line no match has, a skipped one among them.
    """

    amounts: "dict[date, list[Decimal]]"
    not_answered_on: "frozenset[date]"
    not_matched_on: "frozenset[date]"

    def all_answered(self, *, after: date, through: date) -> bool:
        """Return whether every line past *after*, by *through*, is matched or skipped."""
        return not any(after < day <= through for day in self.not_answered_on)

    def all_matched(self, *, after: date, through: date) -> bool:
        """Return whether every line past *after*, by *through*, is matched to a record."""
        return not any(after < day <= through for day in self.not_matched_on)


def answers_by_day(account_id: int, days: "Collection[date]") -> AnswersByDay:
    """Return which days of *account_id*'s lines are answered, and the lines of *days*.

    What a card's balance asks before it goes by the bank's own balance of a day
    (``balance_at._closed_days``).

    Args:
        account_id: The account.
        days: The days whose lines' amounts are wanted.

    Returns:
        The :class:`AnswersByDay`.  One statement, over the lines of *days* and every line
        with no match.
    """
    rows = (
        db.session.query(
            BankStatementLine.posted_on,
            BankStatementLine.amount,
            lines_explaining_money_on(account_id),
            lines_not_answered_on(account_id),
        )
        .filter(
            BankStatementLine.account_id == account_id,
            or_(
                BankStatementLine.posted_on.in_(days),
                ~lines_explaining_money_on(account_id),
            ),
        )
        .all()
    )
    amounts: "dict[date, list[Decimal]]" = {}
    for day, amount, _matched, _not_answered in rows:
        if day in days:
            amounts.setdefault(day, []).append(amount)
    return AnswersByDay(
        amounts=amounts,
        not_answered_on=frozenset(
            day for day, _amount, _matched, not_answered in rows if not_answered
        ),
        not_matched_on=frozenset(
            day for day, _amount, matched, _not_answered in rows if not matched
        ),
    )
