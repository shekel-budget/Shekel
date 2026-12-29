"""What a bank line says of the money matched to it: its days, and how much.

A match says that these bank lines are these records of money that moved
(:class:`~app.models.statement_match.StatementMatch`).  While it stands, the bank's word is
read here, and what the record itself stores is what somebody put down (step#7250).

**The day the bank took it** is the day the line posted, the latest where a match names
several lines.

**The day a purchase was bought** is his own unless the bank contradicts it, so two more days
are read beside it (step#7252): the first the lines posted, and the day they say the money was
spent.  ``app.services.bank_line_days.bought_day`` says which of the three answers.

**The amount** is given to one record of each match, the one that takes what the others leave
(``StatementMatch.rest_entry_id``): what the lines come to, less what the others moved.  A
$120.00 line that paid Hotel $70.00 and Parking gives Parking $50.00.  A record alone on its
line takes all of it.  The others say their own.

**Worked out in the SELECT that reads the record**, as a bank line's merchant is
(``BankStatementLine.merchant_id``), so no page asks for it apart and a filter in SQL reads the
same expression as a value in Python.  A record held in memory keeps the word it was loaded
with: the two acts that join and free a line have it read again
(``money_writer._bank_line``).

**A transfer among the others** moved what its other account's line says, where it is alone on
that line, else what it stores.  Where that line is shared too, and a difference landed on the
transfer there, what it stores is not what it reads, and the record taking the rest here would
be out by that difference: a match is refused where any of its records would not read as it was
reviewed (``statement_match._accept``).  And a match on that other account is not undone
while this one stands, where its line says another amount than the transfer stores
(``statement_match._release``).  So none stands that way.

**The direction of money is said here in SQL and in Python by**
:func:`app.services.money_moved.signed_by_type`: what the others moved has to be added up where
the lines are.  ``tests/test_services/test_a_matched_record_reads_its_line.py`` holds the two
to one answer for each kind of record.
"""

from __future__ import annotations

from sqlalchemy import (
    Alias,
    ColumnElement,
    Integer,
    ScalarSelect,
    and_,
    bindparam,
    case,
    exists,
    func,
    or_,
    select,
)

from app import ref_cache
from app.enums import TxnTypeEnum
from app.models.statement_import import BankStatementLine, StatementLineSighting
from app.models.statement_match import StatementMatch, StatementMatchMember
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer

_LINES = BankStatementLine.__table__
_MATCHES = StatementMatch.__table__
_MEMBERS = StatementMatchMember.__table__
_PLANS = Transaction.__table__
_RECORDS = TransactionEntry.__table__
_SIGHTINGS = StatementLineSighting.__table__
_TRANSFERS = Transfer.__table__


def _direction(plan: Alias, *also_in: ColumnElement[bool]) -> ColumnElement:
    """Return ``1`` where money came in and ``-1`` where it went out.

    ``Transaction.is_income`` in SQL.  The type's id is looked up as each statement runs,
    since the mapping is built before the reference tables can be read.

    Args:
        plan: The plan row the money was for, absent for a transfer's side.
        *also_in: What else says it came in.
    """
    is_income = plan.c.transaction_type_id == bindparam(
        "income_type_id", type_=Integer,
        callable_=lambda: ref_cache.txn_type_id(TxnTypeEnum.INCOME),
    )
    return case((or_(is_income, *also_in), 1), else_=-1)


def _lines_come_to(member: Alias) -> ScalarSelect:
    """Return what the bank lines of *member*'s match add up to, signed as the bank has it."""
    shown = _MEMBERS.alias()
    return (
        select(func.sum(_LINES.c.amount))
        .select_from(shown.join(_LINES, _LINES.c.id == shown.c.bank_statement_line_id))
        .where(shown.c.match_id == member.c.match_id)
        .correlate(member)
        .scalar_subquery()
    )


def _other_accounts_line(record: Alias) -> ScalarSelect:
    """Return how much a transfer moved by the line it is alone on, on its other account.

    ``NULL`` where the other side is matched to none, or shares its line.

    Args:
        record: One side of the transfer.
    """
    side, naming, beside = _RECORDS.alias(), _MEMBERS.alias(), _MEMBERS.alias()
    return (
        select(func.abs(_lines_come_to(naming)))
        .select_from(side.join(naming, naming.c.transaction_entry_id == side.c.id))
        .where(
            or_(
                side.c.income_transfer_id == record.c.expense_transfer_id,
                side.c.expense_transfer_id == record.c.income_transfer_id,
            ),
            ~exists().where(
                beside.c.match_id == naming.c.match_id,
                beside.c.transaction_entry_id != side.c.id,
            ),
        )
        .correlate(record)
        .scalar_subquery()
    )


def _others_moved(member: Alias) -> ColumnElement:
    """Return what the other records of *member*'s match moved, signed; ``0`` where none is.

    Args:
        member: The membership of the record that takes the rest.
    """
    other, record = _MEMBERS.alias(), _RECORDS.alias()
    plan, transfer = _PLANS.alias(), _TRANSFERS.alias()
    moved = case(
        (record.c.transaction_id.isnot(None), record.c.amount),
        else_=func.coalesce(_other_accounts_line(record), transfer.c.settled_figure),
    )
    direction = _direction(plan, record.c.income_transfer_id.isnot(None))
    total = (
        select(func.sum(direction * moved))
        .select_from(
            other.join(record, record.c.id == other.c.transaction_entry_id)
            .outerjoin(plan, plan.c.id == record.c.transaction_id)
            .outerjoin(transfer, transfer.c.id == func.coalesce(
                record.c.expense_transfer_id, record.c.income_transfer_id,
            ))
        )
        .where(
            other.c.match_id == member.c.match_id,
            other.c.transaction_entry_id != member.c.transaction_entry_id,
        )
        .correlate(member)
        .scalar_subquery()
    )
    return func.coalesce(total, 0)


def _takes_the_rest(member: Alias, match: Alias) -> ColumnElement[bool]:
    """Return whether *member* is the record of *match* that takes what the others leave."""
    return and_(
        match.c.id == member.c.match_id,
        match.c.rest_entry_id == member.c.transaction_entry_id,
    )


def _day_spent() -> ColumnElement:
    """Return the day one bank line says its money was spent: ``bank_line_days.day_made``.

    The earliest any import of it states, else the day it posted.
    """
    stated = (
        select(func.min(_SIGHTINGS.c.transaction_on))
        .where(_SIGHTINGS.c.line_id == _LINES.c.id)
        .correlate(_LINES)
        .scalar_subquery()
    )
    return func.coalesce(stated, _LINES.c.posted_on)


def _of_its_lines(day: ColumnElement) -> ScalarSelect:
    """Return *day* over the bank lines matched to a record, ``NULL`` while there is none.

    Args:
        day: An aggregate over the lines.
    """
    naming, shown = _MEMBERS.alias(), _MEMBERS.alias()
    return (
        select(day)
        .select_from(
            naming.join(shown, shown.c.match_id == naming.c.match_id)
            .join(_LINES, _LINES.c.id == shown.c.bank_statement_line_id)
        )
        .where(naming.c.transaction_entry_id == TransactionEntry.id)
        .correlate(TransactionEntry)
        .scalar_subquery()
    )


def _line_amount() -> ScalarSelect:
    """Return what a match leaves for a plan row's record, in that plan's own direction.

    ``NULL`` for a record not matched, for one that says its own amount beside the one that
    takes the rest, and for a transfer's side, whose transfer holds the amount.
    """
    naming, match, plan = _MEMBERS.alias(), _MATCHES.alias(), _PLANS.alias()
    return (
        select(_direction(plan) * (_lines_come_to(naming) - _others_moved(naming)))
        .select_from(naming.join(match, _takes_the_rest(naming, match)))
        .where(
            naming.c.transaction_entry_id == TransactionEntry.id,
            plan.c.id == TransactionEntry.transaction_id,
        )
        .correlate(TransactionEntry)
        .scalar_subquery()
    )


def _line_amount_of_a_transfer() -> ScalarSelect:
    """Return what a match leaves for a transfer on either of its accounts, or ``NULL``.

    How much moved, with no direction: a transfer's amount is above zero and each side says
    which way.  Where both sides take the rest of a line the two say one amount, since a match
    that would make them differ is refused, and the ``max`` picks either.
    """
    side, naming, match = _RECORDS.alias(), _MEMBERS.alias(), _MATCHES.alias()
    return (
        select(func.max(func.abs(_lines_come_to(naming) - _others_moved(naming))))
        .select_from(
            side.join(naming, naming.c.transaction_entry_id == side.c.id)
            .join(match, _takes_the_rest(naming, match))
        )
        .where(or_(
            side.c.expense_transfer_id == Transfer.id, side.c.income_transfer_id == Transfer.id,
        ))
        .correlate(Transfer)
        .scalar_subquery()
    )


# Here and not in the two classes' bodies, because each reads tables declared after it.
TransactionEntry.map_its_line(
    day=_of_its_lines(func.max(_LINES.c.posted_on)),
    posted_first=_of_its_lines(func.min(_LINES.c.posted_on)),
    # Never after the last of them posted: ``bank_line_days.first_day_sent``.
    spent_on=_of_its_lines(
        func.least(func.min(_day_spent()), func.max(_LINES.c.posted_on)),
    ),
    amount=_line_amount(),
)
Transfer.map_its_line(_line_amount_of_a_transfer())
