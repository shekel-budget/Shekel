"""Read what moved off the stored rows, and answer in the event model's words.

**The only reading of the money tables a test needs**, so the step that replaces them
(step#6237) rewrites this module and not its callers.

It is the package's own query and never the app's reader: the tests grade that reader, and a
producer is never its own oracle (``docs/plans/verification.md``, rule 2).  It selects
columns, not model objects, because an object already loaded in the session would answer with
what it held and not with what is stored.
"""

from collections import defaultdict
from collections.abc import Iterable

from sqlalchemy import Row, inspect, or_, select

from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum
from app.extensions import db
from app.models.account import Account
from app.models.ref import MovementFigureSource, SettledDayBasis
from app.models.statement_match import StatementMatch, StatementMatchMember
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer

from ._values import (
    BankDay,
    Event,
    HowKnown,
    Kind,
    Match,
    NotHeld,
    Plan,
    Record,
    Share,
    Side,
    WhoSaid,
)

#: The ``ref`` names, each to the event model's word for it.
_KNOWN = {
    SettledDayBasisEnum.OBSERVED.value: HowKnown.BANK,
    SettledDayBasisEnum.ASSERTED.value: HowKnown.BALANCE,
    SettledDayBasisEnum.ENTERED.value: HowKnown.OWNER,
    SettledDayBasisEnum.BORROWED.value: HowKnown.WORKED_OUT,
}
_SAID = {
    MovementFigureSourceEnum.RESOLVED.value: WhoSaid.PLAN,
    MovementFigureSourceEnum.TYPED.value: WhoSaid.OWNER,
    MovementFigureSourceEnum.OBSERVED.value: WhoSaid.BANK,
}

_PAID_ON = NotHeld(
    "the day stored for this payment is the one the owner gave it, not one the bank did: "
    "ask happened_on"
)
_BANK_ONLY = NotHeld(
    "the day stored is the bank's, written over the day it happened: ask the side's bank_day"
)
_NO_DAY = NotHeld("it was set back to open and holds no day")

_TRANSFERS = Transfer.__table__.c


def _stored(*where) -> list[Row]:
    """The stored rows *where* admits, oldest id first.

    The select names mapped columns, so the session flushes what it holds first: a row a
    test staged is read as every query in the test would read it.
    """
    return db.session.execute(
        select(
            TransactionEntry.id, TransactionEntry.version_id, TransactionEntry.description,
            TransactionEntry.owner_id, TransactionEntry.user_id, TransactionEntry.account_id,
            TransactionEntry.transaction_id, TransactionEntry.expense_transfer_id,
            TransactionEntry.income_transfer_id, TransactionEntry.covers_settlement,
            TransactionEntry.amount, TransactionEntry.purchased_on,
            TransactionEntry.settled_on, TransactionEntry.reconciled_by_id,
            SettledDayBasis.name.label("basis"), MovementFigureSource.name.label("source"),
        )
        .outerjoin(SettledDayBasis, SettledDayBasis.id == TransactionEntry.settled_day_basis_id)
        .outerjoin(
            MovementFigureSource, MovementFigureSource.id == TransactionEntry.figure_source_id,
        )
        .where(*where)
        .order_by(TransactionEntry.id)
    ).all()


def _bank_day(row: Row) -> BankDay | None:
    """The day *row* stores and how it is known, or ``None`` where it stores none."""
    return None if row.settled_on is None else BankDay(row.settled_on, _KNOWN[row.basis])


def _of_one_plan(row: Row) -> Event:
    """The purchase or the payment *row* stores."""
    held, happened_on = _bank_day(row), row.purchased_on
    if row.covers_settlement:
        if held is None:
            happened_on = _NO_DAY
        elif held.known is HowKnown.OWNER:
            held, happened_on = _PAID_ON, held.day
        else:
            happened_on = _BANK_ONLY
    return Event(
        record=Record(row.id, row.version_id, row.owner_id, row.user_id),
        kind=Kind.PAYMENT if row.covers_settlement else Kind.PURCHASE,
        description=row.description,
        sides=(Side(row.account_id, row.reconciled_by_id, held),),
        shares=(Share(Plan(row.transaction_id), row.amount, _SAID[row.source]),),
        held_happened_on=happened_on,
    )


def _of_a_transfer(transfer_id: int, rows: list[Row]) -> Event:
    """The transfer *rows* store, one row a side.

    The amount is the transfer's own column (rulings R-BAL365, R-BAL366): its sides' rows
    state none.
    """
    rows = sorted(rows, key=lambda row: row.expense_transfer_id is None)
    figure = db.session.execute(
        select(_TRANSFERS.settled_figure, MovementFigureSource.name)
        .select_from(Transfer.__table__)
        .outerjoin(
            MovementFigureSource,
            MovementFigureSource.id == _TRANSFERS.settled_figure_source_id,
        )
        .where(_TRANSFERS.id == transfer_id)
    ).one()
    sides = tuple(Side(row.account_id, row.reconciled_by_id, _bank_day(row)) for row in rows)
    left = sides[0].held_bank_day
    if left is None:
        happened_on = _NO_DAY
    elif all(side.held_bank_day.known is HowKnown.WORKED_OUT for side in sides):
        # The day the money left, and not a day the two share: a card counts a payment
        # sent late from its due date (ruling#4906).
        happened_on = left.day
    else:
        happened_on = _BANK_ONLY
    return Event(
        record=Record(None, None, rows[0].owner_id, rows[0].user_id),
        kind=Kind.TRANSFER,
        description=rows[0].description,
        sides=sides,
        shares=(Share(Plan(transfer_id, is_transfer=True), figure[0], _SAID[figure[1]]),),
        held_happened_on=happened_on,
    )


def _events(rows: Iterable[Row]) -> tuple[Event, ...]:
    """The events *rows* store, in the order of each one's first row."""
    found: dict[tuple[bool, int], list[Row]] = defaultdict(list)
    for row in rows:
        transfer_id = row.expense_transfer_id or row.income_transfer_id
        found[(True, transfer_id) if transfer_id else (False, row.id)].append(row)
    return tuple(
        _of_a_transfer(number, held) if is_transfer else _of_one_plan(held[0])
        for (is_transfer, number), held in found.items()
    )


def _on_plan(plan: Plan):
    """The clause that picks *plan*'s rows."""
    if plan.is_transfer:
        return or_(
            TransactionEntry.expense_transfer_id == plan.id,
            TransactionEntry.income_transfer_id == plan.id,
        )
    return TransactionEntry.transaction_id == plan.id


def _loaded_ids(plan: Transaction | Transfer) -> set[int] | None:
    """The ids of *plan*'s movements as the session has them loaded, or ``None``.

    ``None`` where any of its lists is not loaded, and for a plan no session holds, whose
    lists are of an earlier moment by nature.
    """
    lists = (
        ("expense_movements", "income_movements") if isinstance(plan, Transfer)
        else ("entries",)
    )
    state = inspect(plan)
    if state.session is None or state.unloaded.intersection(lists):
        return None
    return {movement.id for name in lists for movement in getattr(plan, name)}


def events_of(plan: Transaction | Transfer | Plan) -> tuple[Event, ...]:
    """Every event with a share of *plan*, in the order they were recorded.

    **Handed a row or a transfer whose movements the session has loaded, it fails when that
    list and the stored rows disagree.**  A test shares its session with the app, so a door
    that writes a movement and leaves the plan's list stale shows a page the wrong money in
    the same request; a check that read only the stored rows would pass over it
    (``entry_service.create_entry`` expires the list for that reason).

    Args:
        plan: The row, the transfer, or a :class:`~tests._events.Plan` naming one by id.

    Returns:
        The events, none where nothing moved.
    """
    if isinstance(plan, Plan):
        return _events(_stored(_on_plan(plan)))
    named = Plan(plan.id, is_transfer=isinstance(plan, Transfer))
    # Read first: the select flushes, so a movement staged on the list has its id below.
    rows = _stored(_on_plan(named))
    loaded, stored = _loaded_ids(plan), {row.id for row in rows}
    assert loaded is None or loaded == stored, (
        f"{named} has movements {sorted(loaded)} loaded in the session and "
        f"{sorted(stored)} stored: whatever wrote them left the plan's list stale"
    )
    return _events(rows)


def event_of(plan: Transaction | Transfer | Plan) -> Event:
    """The one event with a share of *plan*; fails on none and on several."""
    events = events_of(plan)
    assert len(events) == 1, f"expected one event on {plan}, found {len(events)}: {events}"
    return events[0]


def purchases_of(plan: Transaction | Plan) -> tuple[Event, ...]:
    """The purchases and refunds recorded under *plan*, less any payment of its own."""
    return tuple(event for event in events_of(plan) if event.kind is Kind.PURCHASE)


def payment_of(plan: Transaction | Plan) -> Event | None:
    """The payment that closed *plan*, or ``None``; fails on several."""
    payments = [event for event in events_of(plan) if event.kind is Kind.PAYMENT]
    assert len(payments) <= 1, f"expected at most one payment on {plan}, found {payments}"
    return payments[0] if payments else None


def event(ref: int) -> Event | None:
    """The purchase or payment the app names *ref*, as stored now, or ``None`` if it is gone."""
    found = _events(_stored(TransactionEntry.id == ref))
    assert all(one.ref == ref for one in found), (
        f"{ref} names one side of a transfer: read the transfer with event_of"
    )
    return found[0] if found else None


def all_events() -> tuple[Event, ...]:
    """Every event stored, whoever's it is, in the order they were recorded."""
    return _events(_stored())


def side_on(moved: Event, account: Account | int) -> Side:
    """The side of *moved* on *account*; fails where it has none."""
    account_id = account if isinstance(account, int) else account.id
    sides = [side for side in moved.sides if side.account_id == account_id]
    assert len(sides) == 1, f"expected one side on account {account_id}, found {moved.sides}"
    return sides[0]


def share_for(moved: Event, plan: Transaction | Transfer | Plan) -> Share:
    """The share of *moved* that was for *plan*; fails where it has none."""
    named = (
        plan if isinstance(plan, Plan)
        else Plan(plan.id, is_transfer=isinstance(plan, Transfer))
    )
    shares = [share for share in moved.shares if share.plan == named]
    assert len(shares) == 1, f"expected one share for {named}, found {moved.shares}"
    return shares[0]


def matches() -> tuple[Match, ...]:
    """Every match stored, whoever's it is, oldest first."""
    rows = db.session.execute(
        select(
            StatementMatch.id, StatementMatch.account_id, StatementMatch.filed_at_import,
            StatementMatchMember.bank_statement_line_id, TransactionEntry.id.label("entry_id"),
            TransactionEntry.expense_transfer_id, TransactionEntry.income_transfer_id,
        )
        .outerjoin(StatementMatchMember, StatementMatchMember.match_id == StatementMatch.id)
        .outerjoin(
            TransactionEntry, TransactionEntry.id == StatementMatchMember.transaction_entry_id,
        )
        .order_by(StatementMatch.id)
    ).all()
    acts: dict[int, list[Row]] = defaultdict(list)
    for row in rows:
        acts[row.id].append(row)
    return tuple(_match(members) for members in acts.values())


def _match(members: list[Row]) -> Match:
    """The match *members* store, one row a member."""
    transfers = {
        row.entry_id: row.expense_transfer_id or row.income_transfer_id for row in members
        if row.entry_id is not None
    }
    return Match(
        account_id=members[0].account_id,
        line_ids=frozenset(
            row.bank_statement_line_id for row in members
            if row.bank_statement_line_id is not None
        ),
        event_refs=frozenset(ref for ref, transfer in transfers.items() if transfer is None),
        transfer_ids=frozenset(filter(None, transfers.values())),
        filed_at_import=members[0].filed_at_import,
    )


def match_on(line_id: int) -> Match | None:
    """The match holding the bank line *line_id*, or ``None`` while it is unmatched."""
    found = [match for match in matches() if line_id in match.line_ids]
    assert len(found) <= 1, f"line {line_id} is in {len(found)} matches: {found}"
    return found[0] if found else None
