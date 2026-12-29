"""Read what moved off the stored rows, and answer in the event model's words.

**The only reading of the money tables a test needs**, so the step that replaces them
(step#6237) rewrites this module and not its callers.

It is the package's own query and never the app's reader: the tests grade that reader, and a
producer is never its own oracle (``docs/plans/verification.md``, rule 2).  It selects
columns, not model objects, because an object already loaded in the session would answer with
what it held and not with what is stored.

**While a bank line is matched, the bank's word is read off the line** (:func:`_as_shown`,
step#7252's Decision): what a record stores is what was put down, which a match leaves as it
is and an undo shows again.  Worked out here in Python, where the app does it in SQL.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import Row, func, inspect, or_, select, text

from app import ref_cache
from app.enums import MovementFigureSourceEnum, SettledDayBasisEnum, TxnTypeEnum
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.account_opening import AccountOpening
from app.models.ref import AccountType, MovementFigureSource, SettledDayBasis
from app.models.statement_import import BankStatementLine, StatementLineSighting
from app.models.statement_match import (
    StatementMatch,
    StatementMatchCreation,
    StatementMatchMember,
)
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer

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
    WhoSaid,
)

#: The ``ref`` names, each to the event model's word for it.
_KNOWN = {
    SettledDayBasisEnum.OBSERVED.value: HowKnown.BANK,
    SettledDayBasisEnum.ASSERTED.value: HowKnown.BALANCE,
    SettledDayBasisEnum.ENTERED.value: HowKnown.OWNER,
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
    "the day stored is the bank's, and no day it happened is kept beside it: "
    "ask the side's bank_day"
)

_TRANSFERS = Transfer.__table__.c

#: The stored columns an event is read off.
_COLUMNS = (
    "id", "version_id", "description", "owner_id", "user_id", "account_id", "transaction_id",
    "expense_transfer_id", "income_transfer_id", "covers_settlement", "amount", "purchased_on",
    "settled_on", "settled_day_basis_id", "figure_source_id", "reconciled_by_id",
    "after_balance_id",
)

#: What :func:`_stored` looks up beside them.
_LOOKED_UP = ("basis", "source", "on_a_card", "on_a_loan")


def _stored(*where) -> list[Row]:
    """The stored rows *where* admits, oldest id first.

    The select names mapped columns, so the session flushes what it holds first: a row a
    test staged is read as every query in the test would read it.
    """
    return db.session.execute(
        select(
            *(getattr(TransactionEntry, name) for name in _COLUMNS),
            SettledDayBasis.name.label("basis"), MovementFigureSource.name.label("source"),
            AccountType.has_revolving_credit.label("on_a_card"),
            AccountType.has_amortization.label("on_a_loan"),
        )
        .join(Account, Account.id == TransactionEntry.account_id)
        .join(AccountType, AccountType.id == Account.account_type_id)
        .outerjoin(SettledDayBasis, SettledDayBasis.id == TransactionEntry.settled_day_basis_id)
        .outerjoin(
            MovementFigureSource, MovementFigureSource.id == TransactionEntry.figure_source_id,
        )
        .where(*where)
        .order_by(TransactionEntry.id)
    ).all()


def _reject_days_that_disagree(row: Row) -> None:
    """Fail where the days *row* stores contradict each other.

    A bill's payment's one day is stored twice (ruling R-BAL39), and no reading says so, so a
    defect that moved one copy alone is caught here.  A transfer's side may keep an earlier day
    beside it, the one it was paid on.
    """
    if row.settled_on is None:
        assert row.basis is None, f"{row.id} says how a day it does not store is known"
        return
    assert (
        not row.covers_settlement or row.purchased_on == row.settled_on
        or (row.transaction_id is None and row.purchased_on < row.settled_on)
    ), (
        f"payment {row.id} stores two days, {row.purchased_on} and {row.settled_on}, "
        "where the app writes one"
    )


def _lines_by_match() -> dict[int, list[SimpleNamespace]]:
    """The bank lines of every match: each one's amount, its posting day and the day it was made.

    The day it was made is the earliest any import of it states, else the day it posted.
    """
    stated = dict(db.session.execute(
        select(StatementLineSighting.line_id, func.min(StatementLineSighting.transaction_on))
        .group_by(StatementLineSighting.line_id)
    ).all())
    lines: dict[int, list[SimpleNamespace]] = defaultdict(list)
    for match_id, line_id, posted_on, amount in db.session.execute(
        select(
            StatementMatchMember.match_id, BankStatementLine.id, BankStatementLine.posted_on,
            BankStatementLine.amount,
        ).join(
            BankStatementLine,
            BankStatementLine.id == StatementMatchMember.bank_statement_line_id,
        )
    ):
        lines[match_id].append(SimpleNamespace(
            posted_on=posted_on, amount=amount, made_on=stated.get(line_id) or posted_on,
        ))
    return lines


def _matched_records() -> dict[int, list[Row]]:
    """The records every match names, each with what it was put down at and which way it went."""
    named: dict[int, list[Row]] = defaultdict(list)
    for row in db.session.execute(
        select(
            StatementMatchMember.match_id, TransactionEntry.id, TransactionEntry.amount,
            TransactionEntry.expense_transfer_id, TransactionEntry.income_transfer_id,
            Transaction.transaction_type_id, _TRANSFERS.settled_figure,
            (StatementMatch.rest_entry_id == TransactionEntry.id).label("takes_the_rest"),
        )
        .join(TransactionEntry, TransactionEntry.id == StatementMatchMember.transaction_entry_id)
        .join(StatementMatch, StatementMatch.id == StatementMatchMember.match_id)
        .outerjoin(Transaction, Transaction.id == TransactionEntry.transaction_id)
        .outerjoin(Transfer, or_(
            _TRANSFERS.id == TransactionEntry.expense_transfer_id,
            _TRANSFERS.id == TransactionEntry.income_transfer_id,
        ))
    ):
        named[row.match_id].append(row)
    return named


def _way(row: Row) -> int:
    """``1`` where the money *row* records came into its account, and ``-1`` where it left."""
    came_in = row.income_transfer_id is not None or (
        row.transaction_type_id == ref_cache.txn_type_id(TxnTypeEnum.INCOME)
    )
    return 1 if came_in else -1


def _amounts_by_the_bank(
    lines: dict[int, list], named: dict[int, list[Row]],
) -> tuple[dict[int, Decimal], dict[int, Decimal]]:
    """What the lines leave for the record of each match that takes the rest of them.

    That is the lines less what the match's others moved, each as it was put down.  A
    transfer among those others moved what the line on its other account says, where it is
    alone on that one.  A match a test wrote with no line in it says nothing.

    Returns:
        The amount by record, for a purchase's or a payment's, and by transfer.
    """
    total = {match_id: sum(line.amount for line in held) for match_id, held in lines.items()}
    alone = {
        row.expense_transfer_id or row.income_transfer_id: abs(total[match_id])
        for match_id, rows in named.items() if len(rows) == 1 and match_id in total
        for row in rows if row.transaction_type_id is None
    }
    of_records, of_transfers = {}, {}
    for match_id, rows in named.items():
        if match_id not in total:
            continue
        [rest] = [row for row in rows if row.takes_the_rest]
        left = total[match_id] - sum(
            _way(row) * (
                row.amount if row.transaction_type_id is not None
                else alone.get(
                    row.expense_transfer_id or row.income_transfer_id, row.settled_figure,
                )
            )
            for row in rows if row is not rest
        )
        if rest.transaction_type_id is None:
            of_transfers[rest.expense_transfer_id or rest.income_transfer_id] = abs(left)
        else:
            of_records[rest.id] = _way(rest) * left
    return of_records, of_transfers


def _as_shown(rows: Iterable[Row]) -> list[SimpleNamespace]:
    """*rows* as they are to be read: each stored one, with its bank line's word over it.

    A matched record's bank day is the last its lines posted.  A purchase was bought on the
    day the owner put down, unless the first of them posted before it: then on the day they
    say it was made, never after the last of them posted.
    """
    lines, named = _lines_by_match(), _matched_records()
    of_records, of_transfers = _amounts_by_the_bank(lines, named)
    match_of = {row.id: match_id for match_id, held in named.items() for row in held}
    shown = []
    for row in rows:
        _reject_days_that_disagree(row)
        said = {}
        its_lines = lines.get(match_of.get(row.id))
        if its_lines:
            last = max(line.posted_on for line in its_lines)
            said = {"settled_on": last, "basis": SettledDayBasisEnum.OBSERVED.value}
            if row.covers_settlement and row.transaction_id is not None:
                said["purchased_on"] = last
            elif row.transaction_id is not None and row.purchased_on > min(
                line.posted_on for line in its_lines
            ):
                said["purchased_on"] = min(last, *(line.made_on for line in its_lines))
        said["by_the_bank"] = of_records.get(
            row.id, of_transfers.get(row.expense_transfer_id or row.income_transfer_id),
        )
        stored = {name: getattr(row, name) for name in (*_COLUMNS, *_LOOKED_UP)}
        shown.append(SimpleNamespace(**{**stored, **said}))
    return shown


def _share_of(plan: Plan, put_down: Decimal, source: str, by_the_bank: Decimal | None) -> Share:
    """The one share of an event, at the bank's amount and by its word where that is another."""
    if by_the_bank is None or by_the_bank == put_down:
        return Share(plan, put_down, _SAID[source])
    return Share(plan, by_the_bank, WhoSaid.BANK)


def _bank_day(row: SimpleNamespace) -> BankDay | None:
    """The day *row* has and how it is known, or ``None`` where it has none."""
    if row.settled_on is None:
        return None
    known = _KNOWN[row.basis]
    if (
        row.covers_settlement and row.on_a_card
        and known is HowKnown.OWNER and row.reconciled_by_id is not None
    ):
        # A payment ticked on a card's list stores its own date as the owner's, beside the
        # balance that held it, and a Yes that marks one Paid stores the day he gave the
        # same way (step#6768).  Nothing stored tells the two apart, so the balance is how
        # that day is known (event_model.md 4.2, row 3).  A purchase's tick says so itself
        # (step#6891), so on one the owner's word is a posting day he typed (row 2), as it
        # is off a card.
        known = HowKnown.BALANCE
    return BankDay(row.settled_on, known)


def _of_one_plan(row: SimpleNamespace) -> Event:
    """The purchase or the payment *row* stores."""
    held, happened_on = _bank_day(row), row.purchased_on
    if row.covers_settlement:
        if held.known is HowKnown.OWNER:
            held, happened_on = _PAID_ON, held.day
        else:
            happened_on = _BANK_ONLY
    return Event(
        record=Record(row.id, row.version_id, row.owner_id, row.user_id),
        kind=Kind.PAYMENT if row.covers_settlement else Kind.PURCHASE,
        description=row.description,
        sides=(Side(row.account_id, row.reconciled_by_id, held),),
        shares=(_share_of(Plan(row.transaction_id), row.amount, row.source, row.by_the_bank),),
        held_happened_on=happened_on,
    )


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


def _opened_holding(row: SimpleNamespace) -> date | None:
    """The day the account of *row* opened, where what it opened with had the money already."""
    if row.reconciled_by_id is None or db.session.execute(
        select(AccountOpening.balance_id)
        .where(AccountOpening.account_id == row.account_id)
        .order_by(AccountOpening.id.desc()).limit(1)
    ).scalar_one() != row.reconciled_by_id:
        return None
    return _opened_on(row.account_id)


def _day_nobody_said(
    silent: SimpleNamespace, other: SimpleNamespace, paid_on: date, due: date | None,
    not_in: int | None,
) -> BankDay:
    """The day of a transfer's side that stores none, worked out from what does.

    Written from the rule and never from the app's reader of it, which it grades.  On every
    account but a loan it is never before the day the account opened (step#7251's Decision).
    Money either account opened with had left the one and reached the other by that day
    (step#7251's Decision, "the other account counts it from that day too").

    Args:
        silent: The side.
        other: The transfer's other side.
        paid_on: The day the transfer was paid.
        due: The payment's own date, or ``None``.
        not_in: The balance typed for this side's account that the money was not in, which
            it never counts before, whoever dated the other side (step#7251's Decision).
    """
    left_on = paid_on if other.settled_on is None else other.settled_on
    typed = other.basis == SettledDayBasisEnum.ENTERED.value
    for held_from in map(_opened_holding, (silent, other)):
        if held_from is not None:
            left_on = min(left_on, held_from)
    if silent.on_a_card and not typed:
        left_on = _kept_on_a_card(silent.account_id, due, left_on, paid_on, not_in)
    if not silent.on_a_loan:
        left_on = max(left_on, _opened_on(silent.account_id))
    if not_in is not None:
        left_on = max(left_on, _typed_for(not_in))
    return BankDay(left_on, HowKnown.WORKED_OUT)


def _of_a_transfer(transfer_id: int, rows: list[SimpleNamespace]) -> Event:
    """The transfer *rows* store, one row a side.

    The amount is the transfer's own column (rulings R-BAL365, R-BAL366): its sides' rows
    state none.  So is the balance the money had not reached; the one it had not left is on
    the row of the side it left (step#6528).
    """
    rows = sorted(rows, key=lambda row: row.expense_transfer_id is None)
    assert [row.expense_transfer_id for row in rows] == [transfer_id, None], (
        f"transfer {transfer_id} is stored with the sides {rows}, not one on each account"
    )
    stored = db.session.execute(
        select(
            _TRANSFERS.settled_figure, _TRANSFERS.after_balance_id, Transfer.due_date,
            MovementFigureSource.name.label("source"),
        )
        .select_from(Transfer)
        .outerjoin(
            MovementFigureSource,
            MovementFigureSource.id == _TRANSFERS.settled_figure_source_id,
        )
        .where(_TRANSFERS.id == transfer_id)
    ).one()
    paying, arriving = rows
    sides = (
        Side(
            paying.account_id, paying.reconciled_by_id,
            _bank_day(paying) or _day_nobody_said(
                paying, arriving, paying.purchased_on, stored.due_date,
                paying.after_balance_id,
            ),
            after_balance_id=paying.after_balance_id,
        ),
        Side(
            arriving.account_id, arriving.reconciled_by_id,
            _bank_day(arriving) or _day_nobody_said(
                arriving, paying, paying.purchased_on, stored.due_date,
                stored.after_balance_id,
            ),
            after_balance_id=stored.after_balance_id,
        ),
    )
    if all(side.held_bank_day.known is HowKnown.WORKED_OUT for side in sides):
        # The day the money left, and not a day the two share: a card counts a payment
        # sent late from its due date (ruling#4906).
        happened_on = sides[0].held_bank_day.day
    else:
        happened_on = _BANK_ONLY
    return Event(
        record=Record(None, None, rows[0].owner_id, rows[0].user_id),
        kind=Kind.TRANSFER,
        description=rows[0].description,
        sides=sides,
        shares=(_share_of(
            Plan(transfer_id, is_transfer=True), stored.settled_figure, stored.source,
            rows[0].by_the_bank,
        ),),
        held_happened_on=happened_on,
    )


def _events(rows: Iterable[Row]) -> tuple[Event, ...]:
    """The events *rows* store, in the order of each one's first row."""
    found: dict[tuple[bool, int], list[SimpleNamespace]] = defaultdict(list)
    for row in _as_shown(rows):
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


def _named(plan: Transaction | Transfer | Plan) -> Plan:
    """*plan* by its id; fails on a row not saved yet, which has none to be found by."""
    named = (
        plan if isinstance(plan, Plan)
        else Plan(plan.id, is_transfer=isinstance(plan, Transfer))
    )
    assert named.id is not None, f"{plan} is not saved, so no event can be found by it"
    return named


def _differences(
    loaded: dict[int, dict], stored: dict[int, Row], columns: Iterable[str],
) -> list[str]:
    """Each of *columns* a loaded movement holds another value of than is stored, in words."""
    return [
        f"movement {number}'s {column} is {held[column]} loaded and "
        f"{getattr(stored[number], column)} stored"
        for number, held in loaded.items() for column in columns
        if column in held and held[column] != getattr(stored[number], column)
    ]


def _an_older_writer_dates_each_side() -> bool:
    """Whether the database gives a side its day as it is written, behind every session.

    Only on one a migration's case has stepped down below step#7250
    (``_test_helpers._step_downs.store_a_day_on_each_side``).
    """
    return db.session.execute(text(
        "SELECT 1 FROM pg_trigger WHERE tgname = 'store_an_older_writers_day'"
    )).scalar() is not None


def _reject_stale_lists(plan: Transaction | Transfer, stored: dict[int, Row]) -> None:
    """Fail where the session has *plan*'s movements loaded and *stored* says otherwise.

    Which movements there are, and every column an event is read off: a bulk update is known
    to a loaded movement only if it is read again.

    A plan no session holds is passed over, since its lists are of an earlier moment by
    nature, and so is a list not loaded.
    """
    state = inspect(plan)
    if state.session is None:
        return
    links = (
        {"expense_movements": "expense_transfer_id", "income_movements": "income_transfer_id"}
        if isinstance(plan, Transfer) else {"entries": "transaction_id"}
    )
    for name in links.keys() - state.unloaded:
        loaded = {
            inspect(movement).identity[0]: inspect(movement).dict
            for movement in getattr(plan, name)
        }
        there = {number for number, row in stored.items() if getattr(row, links[name])}
        assert loaded.keys() == there, (
            f"{plan} has movements {sorted(loaded)} loaded in the session and "
            f"{sorted(there)} stored: whatever wrote them left the plan's list stale"
        )
        stale = _differences(loaded, stored, _COLUMNS)
        if stale and _an_older_writer_dates_each_side():
            stale = _differences(
                loaded, stored,
                set(_COLUMNS) - {"settled_on", "purchased_on", "settled_day_basis_id"},
            )
        assert not stale, f"whatever wrote them left {plan}'s list stale: {'; '.join(stale)}"


def events_of(plan: Transaction | Transfer | Plan) -> tuple[Event, ...]:
    """Every event with a share of *plan*, in the order they were recorded.

    **Handed a row or a transfer whose movements the session has loaded, it fails when they
    and the stored rows disagree.**  A test shares its session with the app, so a door that
    writes a movement and leaves the plan's list stale shows a page the wrong money in the
    same request; a check that read only the stored rows would pass over it
    (``entry_service.create_entry`` expires the list for that reason).

    Args:
        plan: The row, the transfer, or a :class:`~tests._events.Plan` naming one by id.

    Returns:
        The events, none where nothing moved.
    """
    rows = _stored(_on_plan(_named(plan)))
    if not isinstance(plan, Plan):
        _reject_stale_lists(plan, {row.id: row for row in rows})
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


def payment_of(plan: Transaction | Plan) -> Event | None:
    """The payment that closed *plan*, or ``None``; fails on several."""
    payments = [one for one in _events_of_a_row(plan) if one.kind is Kind.PAYMENT]
    assert len(payments) <= 1, f"expected at most one payment on {plan}, found {payments}"
    return payments[0] if payments else None


def event(ref: int) -> Event | None:
    """The purchase or payment the app names *ref*, as stored now, or ``None`` if it is gone."""
    assert ref is not None, "a transfer has no ref: read it with event_of"
    rows = _stored(TransactionEntry.id == ref)
    assert all(row.transaction_id is not None for row in rows), (
        f"{ref} names one side of a transfer: read the transfer with event_of"
    )
    return _of_one_plan(_as_shown(rows)[0]) if rows else None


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
    return next((match for match in matches() if line_id in match.line_ids), None)


def undone_by(match: Match) -> int:
    """What a page's Undo of *match* names it by, for a test that presses the page's own."""
    return db.session.execute(
        select(StatementMatchMember.match_id).distinct()
        .where(StatementMatchMember.bank_statement_line_id.in_(match.line_ids))
    ).scalar_one()


def takes_the_rest(line_id: int) -> Event | None:
    """The one of a match's events that is the line *line_id* less the others.

    Args:
        line_id: A matched bank line.

    Returns:
        The event, or ``None`` where the match says none is.
    """
    stored = db.session.execute(
        select(
            TransactionEntry.id, TransactionEntry.expense_transfer_id,
            TransactionEntry.income_transfer_id,
        )
        .join(StatementMatch, StatementMatch.rest_entry_id == TransactionEntry.id)
        .join(StatementMatchMember, StatementMatchMember.match_id == StatementMatch.id)
        .where(StatementMatchMember.bank_statement_line_id == line_id)
    ).one_or_none()
    if stored is None:
        return None
    transfer_id = stored.expense_transfer_id or stored.income_transfer_id
    if transfer_id is None:
        return event(stored.id)
    return event_of(db.session.get(Transfer, transfer_id))


def all_made() -> tuple[Made, ...]:
    """Every record of what a match created, whoever's it is, oldest first."""
    lines: dict[int, set[int]] = defaultdict(set)
    for match_id, line_id in db.session.execute(
        select(StatementMatchMember.match_id, StatementMatchMember.bank_statement_line_id)
        .where(StatementMatchMember.bank_statement_line_id.is_not(None))
    ):
        lines[match_id].add(line_id)
    created = StatementMatchCreation.__table__.c
    return tuple(
        Made(
            line_ids=frozenset(lines[row.match_id]),
            account_id=row.account_id,
            owner_id=row.user_id,
            what=_what_was_made(row),
            by_hand_at=row.changed_by_hand_at,
        )
        for row in db.session.execute(select(*created).order_by(created.id))
    )


def _what_was_made(row: Row) -> Plan | int:
    """What the record *row* names, which is exactly one thing."""
    if row.transfer_id is not None:
        return Plan(row.transfer_id, is_transfer=True)
    if row.transaction_id is not None:
        return Plan(row.transaction_id)
    return row.transaction_entry_id


def made_by(line_id: int) -> tuple[Made, ...]:
    """What the match holding the bank line *line_id* has a record of creating, oldest first."""
    return tuple(made for made in all_made() if line_id in made.line_ids)
