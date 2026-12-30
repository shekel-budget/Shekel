"""What a bank line says of the money matched to it: its days, and how much.

A match says that this bank line is this money
(:class:`~app.models.statement_match.StatementMatch`).  While it stands, the bank's word is
read here, and what a side or a share itself stores is what somebody put down (step#7250).

**The day the bank took it** is the day the line posted.

**The day a purchase was bought** is his own unless the bank contradicts it, so the day the line
says the money was spent is read beside it (step#7252).  ``app.utils.bank_line_days.bought_day``
says which of them answers.

**The amount** is given to one share of each match, the one that takes what the others leave
(``StatementMatch.rest_share_id``): what the line comes to, less what the others moved.  A
$120.00 line that paid Hotel $70.00 and Parking gives Parking $50.00.  A share alone on its
line takes all of it.  The others say their own.

**Worked out in the SELECT that reads the side or the share**, as a bank line's merchant is
(``BankStatementLine.merchant_id``), so no page asks for it apart.  One held in memory keeps the
word it was loaded with: the two acts that join and free a line have it read again
(``money_writer._bank_line``).

**A transfer among the others** moved what its other account's line says, where it is alone on
that line, else what it stores.  Where that line is shared too, and a difference landed on the
transfer there, what it stores is not what it reads, and the share taking the rest here would
be out by that difference: a match is refused where any of its shares would not read as it was
reviewed (``statement_match._accept``).  And a match on that other account is not undone
while this one stands, where its line says another amount than the transfer stores
(``statement_match._release``).  So none stands that way.

**The direction of money is said here in SQL and in Python by**
:func:`app.services.money_moved.signed_by_type`: what the others moved has to be added up where
the line is.  ``tests/test_services/test_a_matched_record_reads_its_line.py`` holds the two
to one answer for each kind of share.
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
from app.models.financial_event import EventShare, EventSide
from app.models.statement_import import BankStatementLine, StatementLineSighting
from app.models.statement_match import StatementMatch
from app.models.transaction import Transaction

_LINES = BankStatementLine.__table__
_MATCHES = StatementMatch.__table__
_PLANS = Transaction.__table__
_SHARES = EventShare.__table__
_SIDES = EventSide.__table__
_SIGHTINGS = StatementLineSighting.__table__


def _direction(side: Alias, plan: Alias) -> ColumnElement:
    """Return ``1`` where money came in on *side* and ``-1`` where it went out.

    ``Transaction.is_income`` in SQL, and the end of a transfer the money reached.  The type's
    id is looked up as each statement runs, since the mapping is built before the reference
    tables can be read.

    Args:
        side: The account's side of the event.
        plan: The plan row the share is for, absent for a transfer's.
    """
    is_income = plan.c.transaction_type_id == bindparam(
        "income_type_id", type_=Integer,
        callable_=lambda: ref_cache.txn_type_id(TxnTypeEnum.INCOME),
    )
    return case((or_(is_income, side.c.to_transfer_id.isnot(None)), 1), else_=-1)


def _another_line(share: Alias, match: Alias) -> ScalarSelect:
    """Return how much *share* moved by another line it is alone on, or ``NULL``.

    A transfer's line on its other account.  ``NULL`` where there is none, or it is shared.

    Args:
        share: One of the shares of *match*.
        match: The match being added up.
    """
    other, beside = _MATCHES.alias(), _SIDES.alias()
    return (
        select(func.abs(_LINES.c.amount))
        .select_from(other.join(_LINES, _LINES.c.id == other.c.bank_line_id))
        .where(
            other.c.rest_share_id == share.c.id,
            other.c.id != match.c.id,
            # Said, since a table two queries out is not left out of this one's FROM unless told.
            ~exists().where(
                beside.c.match_id == other.c.id, beside.c.event_id != share.c.event_id,
            ).correlate(other, share),
        )
        .correlate(share, match)
        .scalar_subquery()
    )


def _others_moved(match: Alias) -> ColumnElement:
    """Return what the shares of *match* but its rest moved, signed; ``0`` where none is."""
    side, share, plan = _SIDES.alias(), _SHARES.alias(), _PLANS.alias()
    total = (
        select(func.sum(
            _direction(side, plan) * func.coalesce(_another_line(share, match), share.c.amount)
        ))
        .select_from(
            side.join(share, share.c.event_id == side.c.event_id)
            .outerjoin(plan, plan.c.id == share.c.transaction_id)
        )
        .where(side.c.match_id == match.c.id, share.c.id != match.c.rest_share_id)
        .correlate(match)
        .scalar_subquery()
    )
    return func.coalesce(total, 0)


def _line_amount() -> ScalarSelect:
    """Return what its line leaves for a share, in its plan's own direction, or ``NULL``.

    ``NULL`` for a share no match gives its rest to: one not matched, or one that says its own
    amount beside the share that takes the rest.

    A transfer's one share may take the rest of a line on each of its accounts.  The two say
    one amount, since a match that would make them differ is refused, and the ``max`` picks
    either.
    """
    match, side, plan = _MATCHES.alias(), _SIDES.alias(), _PLANS.alias()
    return (
        select(func.max(_direction(side, plan) * (_LINES.c.amount - _others_moved(match))))
        .select_from(
            match.join(_LINES, _LINES.c.id == match.c.bank_line_id)
            .join(side, and_(
                side.c.match_id == match.c.id, side.c.event_id == match.c.rest_event_id,
            ))
            .outerjoin(plan, plan.c.id == EventShare.transaction_id)
        )
        .where(match.c.rest_share_id == EventShare.id)
        .correlate(EventShare)
        .scalar_subquery()
    )


def _day_spent() -> ColumnElement:
    """Return the day a bank line says its money was spent: ``BankDays.sent_on``.

    The earliest any import of it states, never after it posted, else the day it posted.
    """
    stated = (
        select(func.min(_SIGHTINGS.c.transaction_on))
        .where(_SIGHTINGS.c.line_id == _LINES.c.id)
        .correlate(_LINES)
        .scalar_subquery()
    )
    return func.least(func.coalesce(stated, _LINES.c.posted_on), _LINES.c.posted_on)


def _of_its_line(day: ColumnElement) -> ScalarSelect:
    """Return *day* of the bank line matched to a side, ``NULL`` while there is none."""
    match = _MATCHES.alias()
    return (
        select(day)
        .select_from(match.join(_LINES, _LINES.c.id == match.c.bank_line_id))
        .where(match.c.id == EventSide.match_id)
        .correlate(EventSide)
        .scalar_subquery()
    )


# Here and not in the two classes' bodies, because each reads tables declared after it.
EventSide.map_its_line(day=_of_its_line(_LINES.c.posted_on), spent_on=_of_its_line(_day_spent()))
EventShare.map_its_line(_line_amount())
