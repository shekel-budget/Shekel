"""Which match names a record, and the bank line it says the record is.

A matched record's amount, day and account are the bank's until its match is undone, and it
is not removed either (**ruling#563**, refused in :mod:`app.services.money_writer`).  So
every page that draws one says which line it is matched to and leads to that match, where it
is undone (**ruling#7314**, **ruling#7558**), and each asks here.

A record is in one match at most, so the answer is by record.  A transfer has a record on each
of its accounts, each matched on its own account's statement or not at all.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from app.extensions import db
from app.models.financial_event import EventSide
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatch


@dataclass(frozen=True)
class NamedLine:
    """The bank line a match explains, in the facts a page says it by.

    Attributes:
        line_id: The line's id.
        posted_on: The day the bank posted it.
        spent_on: The day it says the money was spent, the day it posted where it states no
            other: nothing it explains was paid later (step#6537).
        amount: Its signed figure as the bank states it, negative for money leaving the
            account.
    """

    line_id: int
    posted_on: date
    spent_on: date
    amount: Decimal


@dataclass(frozen=True)
class NamedMatch:
    """The match a record is in: its bank line, and where it is undone.

    Attributes:
        match_id: The match, which its own Undo names.
        account_id: The account whose statement its line is on: for a transfer's match, the
            side it says something of.
        filed_at_import: Whether an import made it with no press, which is the tab of the
            Reconcile page that lists it.
        line: The bank line it explains.
        others: How many records it names besides the one asked about.
    """

    match_id: int
    account_id: int
    filed_at_import: bool
    line: NamedLine
    others: int


def matches_of(side_ids: Collection[int]) -> dict[int, NamedMatch]:
    """Return the match each of these records is in, for those that are in one.

    Args:
        side_ids: The records (:attr:`~._share.Side.id`).

    Returns:
        ``{record id: its match}``, with no entry for a record no line is matched to.  No
        query when none is asked about, and one for the rest.
    """
    if not side_ids:
        return {}
    beside = aliased(EventSide)
    others = (
        select(func.count(beside.id) - 1)
        .where(beside.match_id == StatementMatch.id)
        .correlate(StatementMatch)
        .scalar_subquery()
    )
    return {
        side.id: NamedMatch(
            match_id=match_id,
            account_id=account_id,
            filed_at_import=filed_at_import,
            line=NamedLine(
                line_id=line_id, posted_on=posted_on, spent_on=side.line_spent_on, amount=amount,
            ),
            others=sharing,
        )
        for (
            side, match_id, account_id, filed_at_import,
            line_id, posted_on, amount, sharing,
        ) in db.session.execute(
            select(
                EventSide,
                StatementMatch.id, StatementMatch.account_id, StatementMatch.filed_at_import,
                BankStatementLine.id, BankStatementLine.posted_on, BankStatementLine.amount,
                others,
            )
            .join(StatementMatch, StatementMatch.id == EventSide.match_id)
            .join(BankStatementLine, BankStatementLine.id == StatementMatch.bank_line_id)
            .where(EventSide.id.in_(side_ids))
        )
    }
