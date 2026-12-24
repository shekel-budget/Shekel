"""Make money move as the owner does: one function an act, each through the app's own door.

A test that starts from "a $40.25 purchase the bank took on Jan 3" records it here, and
gets back the plain value :mod:`._read` reads for it.  The app writes the rows, so a test
starts from a state the app can make, and the step that replaces the money tables
(step#6237) changes the doors and not the tests.

:func:`planted` is the one writer that goes around a door, for a state no door makes.

Every act flushes and none commits.  A test ABOUT a door calls that door itself.
"""

from datetime import date
from decimal import Decimal

from app import ref_cache
from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services import transaction_service, transfer_service
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import governing_anchor
from app.services.entry_service import EntryDetails, create_entry
from app.services.pay_calendar import calendar_for
from app.services.reconcile_service import (
    ReconcileSubmission,
    Statement,
    record_reconciliation,
)
from app.services.statement_match import ReviewScope, accept_match
from app.utils.balance_predicates import settled_status_ids
from app.utils.dates import display_today
from tests._test_helpers import (
    an_entered_day,
    figure_source_columns,
    press_paid_on_transfer,
    settle_day_columns,
    typed,
)

# Pylint: ``shekel-private-module-import`` -- the one spelling of what the match page posts
# back for the rows it offers (``tests/_matched_payment.py`` imports it so too).
# pylint: disable=shekel-private-module-import
from tests.test_services.test_statement_match._builders import a_submission

from ._read import event, events_of, match_on
from ._values import Event, Kind, Match


def bought(  # pylint: disable=too-many-arguments
    envelope: Transaction, amount: Decimal, happened_on: date, *,
    account: Account | None = None, bank_day: date | None = None,
    description: str = "Purchase",
) -> Event:
    """Record a purchase under *envelope*, or a refund where *amount* is negative.

    Pylint: ``too-many-arguments`` (6/5) -- each is one thing the owner says about it.

    Args:
        envelope: The plan it is for, one that takes purchases.
        amount: What it cost.
        happened_on: The day it was made, today at the latest.
        account: The account it was paid from; the envelope's own by default.
        bank_day: The day the owner says the bank took it, or ``None`` while it has not.
            A day a bank line shows comes from :func:`matched`, and one taken from a
            balance from :func:`in_balance`.
        description: What it is called.

    Returns:
        The purchase.

    Raises:
        ValidationError: The door refuses it: see :func:`planted`.
    """
    recorded = create_entry(envelope.id, envelope.user_id, EntryDetails(
        figure=typed(amount), description=description, purchased_on=happened_on,
        settle_day=None if bank_day is None else an_entered_day(bank_day),
        account_id=None if account is None else account.id,
    ))
    return event(recorded.id)


def paid(
    plan: Transaction, *, on: date | None = None, amount: Decimal | None = None,
    account: Account | None = None,
) -> Event | None:
    """Press Paid on a bill, or Received on a paycheck.

    Args:
        plan: The open plan.
        on: The day the owner says it happened; ``None`` leaves the app's own, today.
        amount: What the owner says moved; ``None`` for what was planned.
        account: The account it was paid from; the plan's own by default.

    Returns:
        The payment.  ``None`` where closing the plan moved nothing: it closed at $0.00, or
        it is an envelope, whose purchases had already moved the money.
    """
    _require_open(plan)
    transaction_service.settle_transaction(
        plan, submitted=None if amount is None else typed(amount),
        settle_day=None if on is None else an_entered_day(on),
        tender_account_id=None if account is None else account.id,
    )
    return _closed_at(plan, amount)


def transferred(
    transfer: Transfer, *, on: date | None = None, amount: Decimal | None = None,
) -> Event | None:
    """Press Paid on a transfer.

    Args:
        transfer: The open transfer.
        on: The day Paid is pressed, today at the latest and by default.  It says nothing of
            either bank, and is the day the transfer happened, but for a payment that repeats
            on a card's due dates: pressed late, that one happened on its due date.
        amount: What the owner says moved; ``None`` for what was planned.

    Returns:
        The transfer, or ``None`` where it closed at $0.00.
    """
    assert on is None or on <= display_today(), f"nobody can press Paid on {on} yet"
    _require_open(transfer)
    press_paid_on_transfer(transfer, settled_amount=amount, settled_on=on)
    return _closed_at(transfer, amount)


def reopened(plan: Transaction | Transfer) -> Event | None:
    """Set a paid plan back to open.

    Args:
        plan: The bill, paycheck, envelope or transfer.

    Returns:
        What is kept of its payment, which today is all of it but its days; ``None`` where
        it had none.
    """
    projected = ref_cache.status_id(StatusEnum.PROJECTED)
    if isinstance(plan, Transfer):
        transfer_service.update_transfer(plan.id, plan.user_id, status_id=projected)
    else:
        transaction_service.apply_requested_status(plan, projected)
    return _what_closed(plan)


def matched(line: BankStatementLine, *what: Event | Transaction | Transfer) -> Match:
    """Say that a bank line is *what*, together.

    Each takes the line's day as the bank's.  An open plan is paid by it.

    Args:
        line: The bank line, for exactly what they come to.
        what: Each thing it is: an event, or a plan by itself where that is what the page
            offers.

    Returns:
        The match.
    """
    account = db.session.get(Account, line.account_id)
    scope = ReviewScope.build(BalanceContext.build(account.user_id), account.id)
    rows = [_row_behind(one) for one in what]
    accept_match(
        a_submission(
            scope, lines=[line],
            transactions=[row for row in rows if isinstance(row, Transaction)],
            entries=[row for row in rows if isinstance(row, TransactionEntry)],
            transfers=[row for row in rows if isinstance(row, Transfer)],
        ),
        scope,
    )
    return match_on(line.id)


def in_balance(
    balance: AccountAnchorHistory, what: Event | Transaction | Transfer,
) -> Event | None:
    """Tick *what* on the list a typed balance opens: its money was in that balance.

    Args:
        balance: The balance, the last one typed for its account: no list is drawn for an
            older one.
        what: A purchase the bank had not taken, or an open plan, which the tick pays.

    Returns:
        *what* as an event.  ``None`` where the tick closed an envelope, whose purchases had
        already moved the money.
    """
    latest = governing_anchor(balance.account_id)
    assert latest.anchor_id == balance.id, (
        f"balance {balance.id} is not the last typed for account {balance.account_id} "
        f"({latest.anchor_id} is), so the app draws no list for it"
    )
    ticks = {"entry_ids": set(), "transaction_ids": set(), "transfer_ids": set()}
    if isinstance(what, Event):
        ticks["entry_ids"].add(what.ref)
    elif isinstance(what, Transfer):
        ticks["transfer_ids"].add(what.id)
    else:
        ticks["transaction_ids"].add(what.id)
    owner_id = db.session.get(Account, balance.account_id).user_id
    landed = record_reconciliation(ReconcileSubmission(
        statement=Statement(calendar_for(owner_id), balance.account_id, latest),
        corrections={}, transfer_corrections={}, **ticks,
    ))
    assert landed == 1, f"the list for balance {balance.id} does not offer {what}"
    return event(what.ref) if isinstance(what, Event) else _what_closed(what)


def planted(  # pylint: disable=too-many-arguments
    plan: Transaction, amount: Decimal, happened_on: date, *, reason: str,
    account: Account | None = None, bank_day: date | None = None,
    description: str = "Purchase",
) -> Event:
    """Write a purchase the app's door refuses, straight into the tables.

    **The package's one bare writer, and it asks the door first**: where the door takes the
    purchase this fails, so no test skips the door's rules for a state the door makes.

    Pylint: ``too-many-arguments`` (7/5) -- :func:`bought`'s, and why it is not that.

    Args:
        plan: The plan it is for.
        amount: As :func:`bought`'s.
        happened_on: As :func:`bought`'s.
        reason: Why the test needs a state the app cannot make.
        account: As :func:`bought`'s.
        bank_day: As :func:`bought`'s.
        description: As :func:`bought`'s.

    Returns:
        The purchase.
    """
    assert reason.strip(), "say why the test needs a state the app cannot make"
    try:
        made = bought(
            plan, amount, happened_on, account=account, bank_day=bank_day,
            description=description,
        )
    except ValidationError:
        row = TransactionEntry(
            transaction_id=plan.id, owner_id=plan.user_id, user_id=plan.user_id,
            account_id=plan.account_id if account is None else account.id,
            amount=amount, description=description, purchased_on=happened_on,
            **settle_day_columns(bank_day), **figure_source_columns(),
        )
        db.session.add(row)
        db.session.flush()
        db.session.expire(plan, ["entries"])
        return event(row.id)
    raise AssertionError(
        f"the app's door takes this purchase, so record it with bought(): {made} "
        f"(planted because: {reason})"
    )


def _what_closed(plan: Transaction | Transfer) -> Event | None:
    """The payment that closed *plan*, or the transfer it was; ``None`` where none is kept."""
    closing = [one for one in events_of(plan) if one.kind is not Kind.PURCHASE]
    assert len(closing) <= 1, f"expected at most one payment on {plan}, found {closing}"
    return closing[0] if closing else None


def _require_open(plan: Transaction | Transfer) -> None:
    """Fail on a plan already paid, on which the app's Paid does nothing and says nothing."""
    assert plan.status_id not in settled_status_ids(), (
        f"{plan} is paid already, so pressing Paid would drop what was asked of it"
    )


def _closed_at(plan: Transaction | Transfer, amount: Decimal | None) -> Event | None:
    """What closed *plan*, once it is for the *amount* asked.

    An envelope closes at its purchases, and its door drops an amount without a word.
    """
    closing = _what_closed(plan)
    moved = Decimal("0.00") if closing is None else closing.amount
    assert amount in (None, moved), f"asked for {amount} on {plan}, and {moved} moved"
    return closing


def _row_behind(
    what: Event | Transaction | Transfer,
) -> TransactionEntry | Transaction | Transfer:
    """The stored row the match page offers *what* by."""
    if not isinstance(what, Event):
        return what
    if what.kind is Kind.PURCHASE:
        return db.session.get(TransactionEntry, what.ref)
    [share] = what.shares
    return db.session.get(Transfer if share.plan.is_transfer else Transaction, share.plan.id)
