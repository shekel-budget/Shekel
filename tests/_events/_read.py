"""Read what moved off the stored rows, and answer in the event model's words.

**The only reading of the money tables a test needs**: what a test says of money that moved
names no table and no column.

It is the package's own query and never the app's reader: the tests grade that reader, and a
producer is never its own oracle (``docs/plans/verification.md``, rule 2).  It selects
columns, not model objects, because an object already loaded in the session would answer with
what it held and not with what is stored.

**While a bank line is matched, the bank's word is read off the line** (step#7252's Decision):
what is stored of the money is what somebody put down, which a match leaves as it is and an
undo shows again.  Worked out here in Python, where the app does it in SQL.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Row, func, inspect, select

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.account_opening import AccountOpening
from app.models.financial_event import EventShare, EventSide, FinancialEvent
from app.models.ref import AccountType
from app.models.statement_import import BankStatementLine, StatementLineSighting
from app.models.statement_match import StatementMatch, StatementMatchCreation
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.rule_day import taken_on_its_due_date

from ._values import (
    BankDay,
    Event,
    HowKnown,
    Kind,
    Made,
    Match,
    NotHeld,
    Plan,
    Record,
    Share,
    Side,
)

_PAID_ON = NotHeld(
    "the day stored for this payment is the one the owner gave it, not one the bank did: "
    "ask happened_on"
)

#: What is stored of an event, of its one share and of each of its sides, by the names a loaded
#: object holds them under: a reading compares the two (:func:`_reject_stale_lists`).
_OF_AN_EVENT = (
    "version_id", "description", "owner_id", "recorded_by_id", "occurred_on",
)
_OF_A_SIDE = (
    "account_id", "match_id", "stated_bank_day", "in_balance_id", "after_balance_id",
)
_OF_A_SHARE = ("transaction_id", "amount", "is_purchase")


def _days_lines_were_made():
    """The day each bank line says its money was spent, where any import of it states one."""
    return (
        select(
            StatementLineSighting.line_id,
            func.min(StatementLineSighting.transaction_on).label("made_on"),
        )
        .group_by(StatementLineSighting.line_id)
        .subquery()
    )


def _stored(*where) -> list[Row]:
    """What is stored of each side *where* admits, its event's and its share's beside it.

    In the order they were recorded.  The select names mapped columns, so the session flushes
    what it holds first: a row a test staged is read as every query in the test would read it.
    """
    made = _days_lines_were_made()
    return db.session.execute(
        select(
            EventSide.id, EventSide.event_id, EventSide.from_transfer_id,
            EventSide.to_transfer_id, EventShare.id.label("share_id"),
            *(getattr(FinancialEvent, name) for name in _OF_AN_EVENT),
            *(getattr(EventSide, name) for name in _OF_A_SIDE),
            *(getattr(EventShare, name) for name in _OF_A_SHARE),
            AccountType.has_revolving_credit.label("on_a_card"),
            AccountType.has_amortization.label("on_a_loan"),
            BankStatementLine.posted_on,
            func.coalesce(made.c.made_on, BankStatementLine.posted_on).label("made_on"),
        )
        .join(FinancialEvent, FinancialEvent.id == EventSide.event_id)
        .join(EventShare, EventShare.event_id == EventSide.event_id)
        .join(Account, Account.id == EventSide.account_id)
        .join(AccountType, AccountType.id == Account.account_type_id)
        .outerjoin(StatementMatch, StatementMatch.id == EventSide.match_id)
        .outerjoin(BankStatementLine, BankStatementLine.id == StatementMatch.bank_line_id)
        .outerjoin(made, made.c.line_id == BankStatementLine.id)
        .where(*where)
        .order_by(EventSide.id)
    ).all()


def _amounts_by_the_bank() -> dict[int, Decimal]:
    """What each matched line leaves for the share that takes the rest of it, by the share.

    That is the line less what the match's others moved, each as it was put down.  A
    transfer among those others moved what the line on its other account says, where it is
    alone on that one.
    """
    named: dict[int, list[Row]] = defaultdict(list)
    for row in db.session.execute(
        select(
            StatementMatch.id, EventShare.id.label("share_id"), EventShare.amount,
            EventSide.to_transfer_id, EventSide.transfer_id, Transaction.transaction_type_id,
            BankStatementLine.amount.label("line_amount"),
            (StatementMatch.rest_share_id == EventShare.id).label("takes_the_rest"),
        )
        .join(BankStatementLine, BankStatementLine.id == StatementMatch.bank_line_id)
        .join(EventSide, EventSide.match_id == StatementMatch.id)
        .join(EventShare, EventShare.event_id == EventSide.event_id)
        .outerjoin(Transaction, Transaction.id == EventShare.transaction_id)
    ):
        named[row.id].append(row)
    alone = {
        rows[0].share_id: abs(rows[0].line_amount)
        for rows in named.values() if len(rows) == 1 and rows[0].transfer_id is not None
    }
    left_for = {}
    for rows in named.values():
        [rest] = [row for row in rows if row.takes_the_rest]
        left = rest.line_amount - sum(
            _way(row) * alone.get(row.share_id, row.amount) for row in rows if row is not rest
        )
        left_for[rest.share_id] = _way(rest) * left
    return left_for


def _way(row: Row) -> int:
    """``1`` where the money *row* records came into its account, and ``-1`` where it left."""
    came_in = row.to_transfer_id is not None or (
        row.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.INCOME)
    )
    return 1 if came_in else -1


def _said(row: Row) -> BankDay | None:
    """The day a bank line, or the owner, gives the money *row* moved, or ``None``."""
    if row.posted_on is not None:
        return BankDay(row.posted_on, HowKnown.BANK)
    if row.stated_bank_day is not None:
        return BankDay(row.stated_bank_day, HowKnown.OWNER)
    return None


def _spent_on(row: Row) -> date | None:
    """The day the bank line of *row* says its money was spent, never after it posted, if any."""
    return None if row.posted_on is None else min(row.made_on, row.posted_on)


def _bank_day(row: Row) -> BankDay | None:
    """The day of a purchase or a payment and how it is known, or ``None`` where it has none.

    A tick gives the balance's day, and on a card the item's own date: a purchase's the day it
    was made, or the card's first day where that is before the card opened.
    """
    said = _said(row)
    if said is not None or row.in_balance_id is None:
        return said
    day = _typed_for(row.in_balance_id)
    if row.on_a_card and row.occurred_on is not None:
        day = max(row.occurred_on, _first_day_of(row.account_id))
    return BankDay(day, HowKnown.BALANCE)


def _bought_on(row: Row, bank_day: BankDay | None) -> date:
    """The day a purchase was made.

    The day the owner put down, unless its bank line posted before it: then the day the line
    says it was made, never after the line posted.
    """
    if row.posted_on is None:
        return bank_day.day if row.occurred_on is None else row.occurred_on
    if row.occurred_on is None or row.occurred_on > row.posted_on:
        return _spent_on(row)
    return row.occurred_on


def _of_one_plan(row: Row, by_the_bank: dict[int, Decimal]) -> Event:
    """The purchase or the payment *row* stores.

    A payment marked paid has one day, stored as both of its days until step#6238, and no
    reading says so: a defect that moved one copy alone is caught here.  But a date the app
    filled in on a card is stored as the account's day alone, and still is once the payment is
    moved off the card (the Decisions on step#6537).
    """
    held = _bank_day(row)
    if row.is_purchase:
        happened_on = _bought_on(row, held)
    else:
        happened_on = min(
            filter(None, (row.occurred_on, _spent_on(row))), default=held.day,
        )
        if held.known is HowKnown.OWNER:
            held = _of_one_day(row)
    return Event(
        record=Record(row.id, row.version_id, row.owner_id, row.recorded_by_id),
        kind=Kind.PURCHASE if row.is_purchase else Kind.PAYMENT,
        description=row.description,
        sides=(Side(row.account_id, row.in_balance_id, held),),
        shares=(_share_of(Plan(row.transaction_id), row, by_the_bank),),
        happened_on=happened_on,
    )


def _of_one_day(payment: Row) -> BankDay | NotHeld:
    """What a payment no line and no balance dates says of the bank's day."""
    if payment.occurred_on is None:
        return BankDay(payment.stated_bank_day, HowKnown.FILLED_IN)
    assert payment.occurred_on == payment.stated_bank_day, (
        f"payment {payment.id} stores two days, {payment.occurred_on} and "
        f"{payment.stated_bank_day}, where the app writes one"
    )
    return _PAID_ON


def _share_of(plan: Plan, row: Row, by_the_bank: dict[int, Decimal]) -> Share:
    """The one share of an event: what its bank line leaves for it, else what was put down."""
    return Share(plan, by_the_bank.get(row.share_id, row.amount))


def _typed_for(balance_id: int) -> date:
    """The day the balance *balance_id* was typed for."""
    return db.session.execute(
        select(AccountAnchorHistory.observed_on).where(AccountAnchorHistory.id == balance_id)
    ).scalar_one()


def _opened_on(account_id: int) -> date:
    """The day the books of *account_id*, no loan, opened."""
    return db.session.execute(
        select(func.coalesce(AccountOpening.opened_on, AccountAnchorHistory.observed_on))
        .outerjoin(
            AccountAnchorHistory, AccountAnchorHistory.id == AccountOpening.balance_id,
        )
        .where(AccountOpening.account_id == account_id)
        .order_by(AccountOpening.id.desc()).limit(1)
    ).scalar_one()


def _first_day_of(account_id: int) -> date:
    """The first day the books of *account_id*, no loan, can hold money: after they opened."""
    return _opened_on(account_id) + timedelta(days=1)


def _kept_on_a_card(
    account_id: int, due: date | None, left_on: date, paid_on: date, not_in: int | None,
) -> date:
    """The day a card nobody asked counts a payment from (event_model.md 4.2, row 6).

    Args:
        account_id: The card.
        due: The payment's own date, or ``None``.
        left_on: The day the money left the other account.
        paid_on: The day the transfer was paid.
        not_in: The balance typed for the card that the payment was not in, or ``None``.
    """
    if due is not None and due <= _opened_on(account_id):
        due = None  # The card's books hold nothing that early.
    if not_in is None:
        return left_on if due is None else min(due, left_on)
    typed = db.session.execute(
        select(AccountAnchorHistory.id, AccountAnchorHistory.observed_on)
        .where(
            AccountAnchorHistory.account_id == account_id,
            AccountAnchorHistory.statement_import_id.is_(None),  # A bank file's is no typed one.
        )
        .order_by(
            AccountAnchorHistory.observed_on, AccountAnchorHistory.created_at,
            AccountAnchorHistory.id,
        )
    ).all()
    place = [row.id for row in typed].index(not_in)
    after = typed[place].observed_on
    if due is None:
        return max(left_on, after)
    if due > after:
        return max(min(due, left_on), after)
    # Its own date is inside the balance it was not in, so it says nothing.  The next one typed
    # has the payment where it was paid by that day, though the other bank took it later.
    following = next((row.observed_on for row in typed[place + 1:]), None)
    if following is not None and paid_on <= following < left_on:
        return after
    return max(left_on, after)


def _is_in_its_opening(row: Row) -> bool:
    """Whether *row* says that what its account opened with had the money already."""
    return row.in_balance_id is not None and db.session.execute(
        select(AccountOpening.balance_id)
        .where(AccountOpening.account_id == row.account_id)
        .order_by(AccountOpening.id.desc()).limit(1)
    ).scalar_one_or_none() == row.in_balance_id


def _ticked_on(row: Row, due: date | None) -> date | None:
    """The day a tick on one account says a transfer had moved by, or ``None``.

    The balance's day, and on the card's own list the payment's own date where that is by then
    (ruling#3046), never before a balance it was not in.  None for the balance the account
    opened with, which had the money before anything could be recorded.
    """
    if row.in_balance_id is None or _is_in_its_opening(row):
        return None
    had_by = _typed_for(row.in_balance_id)
    if (
        row.on_a_card and row.to_transfer_id is not None and due is not None
        and _opened_on(row.account_id) < due <= had_by
    ):
        return due if row.after_balance_id is None else max(due, _typed_for(row.after_balance_id))
    return had_by


def _given(row: Row, pair: tuple[Row, Row], due: date | None) -> BankDay | None:
    """The day somebody gave one side of a transfer, or ``None`` where it is worked out.

    A tick gives one only where nothing else says when the money moved: no day it was sent, and
    no line or day on either account.  Then it had moved by the earlier of the two ticks, though
    on neither account before its own books opened.
    """
    said = _said(row)
    if said is not None or row.occurred_on is not None or any(map(_said, pair)):
        return said
    if _ticked_on(row, due) is None:
        return None
    day = min(filter(None, (_ticked_on(one, due) for one in pair)))
    if not row.on_a_loan:
        day = max(day, _first_day_of(row.account_id))
    return BankDay(day, HowKnown.BALANCE)


def _paid_on(
    transfer: Transfer, left: Row, given: tuple[BankDay | None, BankDay | None],
) -> date:
    """The day a transfer was paid: as somebody said it, else as its accounts show it.

    Never after the line of the account it left says the money was spent (the Decisions on
    step#6537).  A payment a card company takes by itself was taken on its due date, where that
    is by the day an account shows it (ruling#2889).

    Args:
        transfer: The transfer.
        left: The side its money left by.
        given: The day given for each side, that one first.
    """
    spent_on = _spent_on(left)
    if left.occurred_on is not None:
        return left.occurred_on if spent_on is None else min(left.occurred_on, spent_on)
    paying, arriving = given
    shown = (paying or arriving).day if spent_on is None else spent_on
    if transfer.due_date is not None and taken_on_its_due_date(transfer):
        return min(transfer.due_date, shown)
    return shown


def _day_nobody_said(
    silent: Row, other: tuple[Row, BankDay | None], paid_on: date, due: date | None,
) -> BankDay:
    """The day of a transfer's side that nobody gave one, worked out from what was said.

    Written from the rule and never from the app's reader of it, which it grades.  On every
    account but a loan it is never before the day the account opened (step#7251's Decision).
    Money that either account opened with had left the one and reached the other by that day
    (step#7251's Decision), and so had money in a balance typed since for this account.  One
    typed since for the other says it only where neither a line nor its owner dates that
    account (step#7254's Decision, ruling#6763).  Nor does it count before a balance the money
    was not in, whoever dated the other side.

    Args:
        silent: The side.
        other: The transfer's other side, and the day given for it.
        paid_on: The day the transfer was paid.
        due: The payment's own date, or ``None``.
    """
    beside, day = other
    left_on = paid_on if day is None else day.day
    for row in (silent, beside):
        if row.in_balance_id is None:
            continue
        if _is_in_its_opening(row):
            left_on = min(left_on, _opened_on(row.account_id))
        elif row is silent or day is None or day.known is HowKnown.BALANCE:
            left_on = min(left_on, _typed_for(row.in_balance_id))
    not_in = silent.after_balance_id
    if silent.on_a_card and (day is None or day.known is not HowKnown.OWNER):
        left_on = _kept_on_a_card(silent.account_id, due, left_on, paid_on, not_in)
    if not silent.on_a_loan:
        left_on = max(left_on, _opened_on(silent.account_id))
    if not_in is not None:
        left_on = max(left_on, _typed_for(not_in))
    return BankDay(left_on, HowKnown.WORKED_OUT)


def _of_a_transfer(rows: list[Row], by_the_bank: dict[int, Decimal]) -> Event:
    """The transfer *rows* store, one row a side: the account the money left comes first."""
    rows = sorted(rows, key=lambda row: row.from_transfer_id is None)
    transfer_id = rows[0].from_transfer_id
    assert [row.to_transfer_id for row in rows] == [None, transfer_id], (
        f"transfer {transfer_id} is stored with the sides {rows}, not one on each account"
    )
    paying, arriving = rows
    transfer = db.session.get_one(Transfer, transfer_id)
    due = transfer.due_date
    given = tuple(_given(row, (paying, arriving), due) for row in rows)
    paid_on = _paid_on(transfer, paying, given)
    sides = tuple(
        Side(
            row.account_id, row.in_balance_id,
            day or _day_nobody_said(row, other, paid_on, due),
            after_balance_id=row.after_balance_id,
        )
        for row, day, other in zip(rows, given, ((arriving, given[1]), (paying, given[0])))
    )
    return Event(
        record=Record(None, None, paying.owner_id, paying.recorded_by_id),
        kind=Kind.TRANSFER,
        description=transfer.name,
        sides=sides,
        shares=(_share_of(Plan(transfer_id, is_transfer=True), paying, by_the_bank),),
        # Not the day the two sides share: a card counts a payment sent late from its due date
        # (ruling#4906).  And the money was sent by the day it left.
        happened_on=min(paid_on, sides[0].held_bank_day.day),
    )


def _events(rows: Iterable[Row]) -> tuple[Event, ...]:
    """The events *rows* store, in the order of each one's first side."""
    found: dict[int, list[Row]] = defaultdict(list)
    for row in rows:
        found[row.event_id].append(row)
    by_the_bank = _amounts_by_the_bank()
    return tuple(
        _of_one_plan(held[0], by_the_bank) if held[0].transaction_id is not None
        else _of_a_transfer(held, by_the_bank)
        for held in found.values()
    )


def _on_plan(plan: Plan):
    """The clause that picks *plan*'s rows."""
    if plan.is_transfer:
        return FinancialEvent.transfer_id == plan.id
    return EventShare.transaction_id == plan.id


def _named(plan: Transaction | Transfer | Plan) -> Plan:
    """*plan* by its id; fails on a row not saved yet, which has none to be found by."""
    named = (
        plan if isinstance(plan, Plan)
        else Plan(plan.id, is_transfer=isinstance(plan, Transfer))
    )
    assert named.id is not None, f"{plan} is not saved, so no event can be found by it"
    return named


def _held_and_stored(held, stored: dict) -> list[str]:
    """Each value a loaded object holds that is not the one stored, in words.

    Args:
        held: The object, read for what it has loaded alone.
        stored: ``{the name it holds a value under: what is stored}``.
    """
    loaded = inspect(held).dict
    return [
        f"{held}'s {name} is {loaded[name]} loaded and {value} stored"
        for name, value in stored.items() if name in loaded and loaded[name] != value
    ]


def _loaded_events(plan: Transaction | Transfer) -> list[FinancialEvent] | None:
    """The events the session has loaded for *plan*; ``None`` where it has loaded no list.

    A plan no session holds is passed over, since its list is of an earlier moment by nature.
    """
    state = inspect(plan)
    held_as = "event" if isinstance(plan, Transfer) else "shares"
    if state.session is None or held_as in state.unloaded:
        return None
    if isinstance(plan, Transfer):
        return [] if plan.event is None else [plan.event]
    return [share.event for share in plan.shares]


def _reject_stale_lists(plan: Transaction | Transfer, rows: list[Row]) -> None:
    """Fail where the session has *plan*'s money loaded and *rows* say otherwise.

    Which events there are, and every value one is read off, its bank line's word among them: a
    bulk update is known to a loaded object only if it is read again.
    """
    held = _loaded_events(plan)
    if held is None:
        return
    there = {row.event_id for row in rows}
    assert {event.id for event in held} == there and len(held) == len(there), (
        f"{plan} has events {[event.id for event in held]} loaded in the session and "
        f"{sorted(there)} stored: whatever wrote them left the plan's list stale"
    )
    by_the_bank = _amounts_by_the_bank()
    of_event = {row.event_id: row for row in rows}
    of_side = {row.id: row for row in rows}
    stale = []
    for one in held:
        row = of_event[one.id]
        stale += _held_and_stored(one, {name: getattr(row, name) for name in _OF_AN_EVENT})
        for side in one.sides:
            on_it = of_side[side.id]
            stale += _held_and_stored(side, {
                **{name: getattr(on_it, name) for name in _OF_A_SIDE},
                "_EventSide__line_day": on_it.posted_on,
                "_EventSide__line_spent_on": _spent_on(on_it),
            })
        for share in one.shares:
            stale += _held_and_stored(share, {
                **{name: getattr(row, name) for name in _OF_A_SHARE},
                "_EventShare__line_amount": by_the_bank.get(share.id),
            })
    assert not stale, f"whatever wrote them left {plan}'s list stale: {'; '.join(stale)}"


def events_of(plan: Transaction | Transfer | Plan) -> tuple[Event, ...]:
    """Every event with a share of *plan*, in the order they were recorded.

    **Handed a row or a transfer whose money the session has loaded, it fails when that and
    the stored rows disagree.**  A test shares its session with the app, so a door that
    writes money and leaves the plan's list stale shows a page the wrong money in the
    same request; a check that read only the stored rows would pass over it
    (``entry_service.create_entry`` expires the list for that reason).

    Args:
        plan: The row, the transfer, or a :class:`~tests._events.Plan` naming one by id.

    Returns:
        The events, none where nothing moved.
    """
    rows = _stored(_on_plan(_named(plan)))
    if not isinstance(plan, Plan):
        _reject_stale_lists(plan, rows)
    return _events(rows)


def event_of(plan: Transaction | Transfer | Plan) -> Event:
    """The one event with a share of *plan*; fails on none and on several."""
    events = events_of(plan)
    assert len(events) == 1, f"expected one event on {plan}, found {len(events)}: {events}"
    return events[0]


def _events_of_a_row(plan: Transaction | Plan) -> tuple[Event, ...]:
    """The events on *plan*, which holds purchases and a payment as a transfer does not."""
    assert not _named(plan).is_transfer, (
        f"{plan} is a transfer, which is one event of its own: read it with event_of"
    )
    return events_of(plan)


def purchases_of(plan: Transaction | Plan) -> tuple[Event, ...]:
    """The purchases and refunds recorded under *plan*, less any payment of its own."""
    return tuple(one for one in _events_of_a_row(plan) if one.kind is Kind.PURCHASE)


def payments_of(plan: Transaction | Plan) -> tuple[Event, ...]:
    """The payments recorded for *plan*, in the order they were, less any purchase under it."""
    return tuple(one for one in _events_of_a_row(plan) if one.kind is Kind.PAYMENT)


def payment_of(plan: Transaction | Plan) -> Event | None:
    """The payment that closed *plan*, or ``None``; fails on several."""
    payments = payments_of(plan)
    assert len(payments) <= 1, f"expected at most one payment on {plan}, found {payments}"
    return payments[0] if payments else None


def event(ref: int) -> Event | None:
    """The purchase or payment the app names *ref*, as stored now, or ``None`` if it is gone."""
    assert ref is not None, "a transfer has no ref: read it with event_of"
    rows = _stored(EventSide.id == ref)
    assert all(row.transaction_id is not None for row in rows), (
        f"{ref} names one side of a transfer: read the transfer with event_of"
    )
    return _events(rows)[0] if rows else None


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
    named = _named(plan)
    shares = [share for share in moved.shares if share.plan == named]
    assert len(shares) == 1, f"expected one share for {named}, found {moved.shares}"
    return shares[0]


def matches() -> tuple[Match, ...]:
    """Every match stored, whoever's it is, oldest first."""
    rows = db.session.execute(
        select(
            StatementMatch.id, StatementMatch.account_id, StatementMatch.filed_at_import,
            StatementMatch.bank_line_id, EventSide.id.label("side_id"), EventSide.transfer_id,
        )
        .outerjoin(EventSide, EventSide.match_id == StatementMatch.id)
        .order_by(StatementMatch.id)
    ).all()
    acts: dict[int, list[Row]] = defaultdict(list)
    for row in rows:
        acts[row.id].append(row)
    return tuple(_match(named) for named in acts.values())


def _match(named: list[Row]) -> Match:
    """The match *named* store, one row a side it explains."""
    return Match(
        account_id=named[0].account_id,
        line_ids=frozenset({named[0].bank_line_id}),
        event_refs=frozenset(
            row.side_id for row in named
            if row.side_id is not None and row.transfer_id is None
        ),
        transfer_ids=frozenset(
            row.transfer_id for row in named if row.transfer_id is not None
        ),
        filed_at_import=named[0].filed_at_import,
    )


def match_on(line_id: int) -> Match | None:
    """The match holding the bank line *line_id*, or ``None`` while it is unmatched."""
    return next((match for match in matches() if line_id in match.line_ids), None)


def undone_by(match: Match) -> int:
    """What a page's Undo of *match* names it by, for a test that presses the page's own."""
    return db.session.execute(
        select(StatementMatch.id).where(StatementMatch.bank_line_id.in_(match.line_ids))
    ).scalar_one()


def takes_the_rest(line_id: int) -> Event | None:
    """The one of a match's events that is the line *line_id* less the others.

    Args:
        line_id: A matched bank line.

    Returns:
        The event, or ``None`` where no match names the line.
    """
    event_id = db.session.execute(
        select(StatementMatch.rest_event_id).where(StatementMatch.bank_line_id == line_id)
    ).scalar_one_or_none()
    if event_id is None:
        return None
    [taker] = _events(_stored(EventSide.event_id == event_id))
    return taker


def all_made() -> tuple[Made, ...]:
    """Every record of what a match created, whoever's it is, oldest first."""
    created = StatementMatchCreation.__table__.c
    return tuple(
        Made(
            line_ids=frozenset({row.bank_line_id}),
            account_id=row.account_id,
            owner_id=row.user_id,
            what=_what_was_made(row),
            by_hand_at=row.changed_by_hand_at,
        )
        for row in db.session.execute(
            select(*created, StatementMatch.bank_line_id, EventSide.id.label("purchase_side_id"))
            .join(StatementMatch, StatementMatch.id == created.match_id)
            .outerjoin(EventSide, EventSide.event_id == created.event_id)
            .order_by(created.id)
        )
    )


def _what_was_made(row: Row) -> Plan | int:
    """What the record *row* names, which is exactly one thing."""
    if row.transfer_id is not None:
        return Plan(row.transfer_id, is_transfer=True)
    if row.transaction_id is not None:
        return Plan(row.transaction_id)
    return row.purchase_side_id


def made_by(line_id: int) -> tuple[Made, ...]:
    """What the match holding the bank line *line_id* has a record of creating, oldest first."""
    return tuple(made for made in all_made() if line_id in made.line_ids)
