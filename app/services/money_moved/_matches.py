"""Which match names a record, and the bank lines it says the record is.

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

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.extensions import db
from app.models.statement_import import BankStatementLine
from app.models.statement_match import StatementMatch, StatementMatchMember


@dataclass(frozen=True)
class NamedLine:
    """One bank line a match names, in the facts a page says it by.

    Attributes:
        line_id: The line's id.
        posted_on: The day the bank posted it.
        amount: Its signed figure as the bank states it, negative for money leaving the
            account.
    """

    line_id: int
    posted_on: date
    amount: Decimal


@dataclass(frozen=True)
class NamedMatch:
    """The match a record is in: its bank lines, and where it is undone.

    Attributes:
        match_id: The match, which its own Undo names.
        account_id: The account whose statement its lines are on: for a transfer's match, the
            side it says something of.
        filed_at_import: Whether an import made it with no press, which is the tab of the
            Reconcile page that lists it.
        lines: The bank lines it names, by the day the bank posted them, a day's as imported.
        others: How many records it names besides the one asked about.
    """

    match_id: int
    account_id: int
    filed_at_import: bool
    lines: tuple[NamedLine, ...]
    others: int


def matches_of(side_ids: Collection[int]) -> dict[int, NamedMatch]:
    """Return the match each of these records is in, for those that are in one.

    Args:
        side_ids: The records (:attr:`~._share.Side.id`).

    Returns:
        ``{record id: its match}``, with no entry for a record no line is matched to.  No
        query when none is asked about, and one when none is matched.
    """
    if not side_ids:
        return {}
    match_ids = dict(
        db.session.execute(
            select(StatementMatchMember.transaction_entry_id, StatementMatchMember.match_id)
            .where(StatementMatchMember.transaction_entry_id.in_(side_ids))
        ).tuples().all()
    )
    if not match_ids:
        return {}
    matches = db.session.scalars(
        select(StatementMatch)
        .where(StatementMatch.id.in_(set(match_ids.values())))
        .options(selectinload(StatementMatch.members))
    ).all()
    lines = _lines_of(matches)
    named = {
        match.id: NamedMatch(
            match_id=match.id,
            account_id=match.account_id,
            filed_at_import=match.filed_at_import,
            lines=tuple(sorted(
                (
                    lines[member.bank_statement_line_id] for member in match.members
                    if member.bank_statement_line_id is not None
                ),
                key=lambda line: (line.posted_on, line.line_id),
            )),
            others=sum(
                1 for member in match.members if member.transaction_entry_id is not None
            ) - 1,
        )
        for match in matches
    }
    return {side_id: named[match_id] for side_id, match_id in match_ids.items()}


def _lines_of(matches: Collection[StatementMatch]) -> dict[int, NamedLine]:
    """Return the bank lines *matches* name, by id, in one query.

    Args:
        matches: The matches, their members loaded.
    """
    line_ids = {
        member.bank_statement_line_id for match in matches for member in match.members
        if member.bank_statement_line_id is not None
    }
    return {
        line_id: NamedLine(line_id=line_id, posted_on=posted_on, amount=amount)
        for line_id, posted_on, amount in db.session.execute(
            select(
                BankStatementLine.id, BankStatementLine.posted_on, BankStatementLine.amount,
            ).where(BankStatementLine.id.in_(line_ids))
        )
    }
