"""Make money move as the owner does: one function an act, each through the app's own door.

A test that starts from "a $40.25 purchase the bank took on Jan 3" records it here, and
gets back the plain value :mod:`._read` reads for it.  The app writes the rows, so a test
starts from a state the app can make.

:func:`planted` goes around a door, for a state no door makes, and :func:`entered_at` and
:func:`numbered` say what the database says by itself.

Every act flushes and none commits.  A test ABOUT a door calls that door itself.
"""

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import text

from app.exceptions import ValidationError
from app.extensions import db
from app.models.account import Account, AccountAnchorHistory
from app.models.statement_import import BankStatementLine
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.models.user import User
from app.services import money_writer, transaction_service
from app.services.account_projection import is_revolving
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import governing_anchor
from app.services.entry_service import EntryDetails, create_entry
from app.services.pay_calendar import calendar_for
from app.services.reconcile_service import (
    Statement,
    Ticks,
    record_reconciliation,
)
from app.services.scenario_resolver import require_baseline_scenario
from app.services.statement_match import (
    ReviewScope,
    UndoPlan,
    accept_match,
    release_match,
)
from app.services.transfer_service import BalanceAnswer
from app.utils.balance_predicates import settled_status_ids
from app.utils.dates import display_today
from tests._match_submission import a_submission
from tests._settle_days import (
    an_entered_day,
    press_paid_on_transfer,
    press_undo,
)
from tests._shown_amounts import shown_on
from tests._statement_rows import a_bank_line, an_import

from ._read import event, events_of, match_on, undone_by
from ._values import Event, Kind, Match


def bought(  # pylint: disable=too-many-arguments
    envelope: Transaction, amount: Decimal, happened_on: date, *,
    account: Account | None = None, bank_day: date | None = None,
    description: str = "Purchase", by: User | None = None,
) -> Event:
    """Record a purchase under *envelope*, or a refund where *amount* is negative.

    Pylint: ``too-many-arguments`` (7/5) -- each is one thing the owner says about it.

    Args:
        envelope: The plan it is for, one that takes purchases.
        amount: What it cost.
        happened_on: The day it was made, today at the latest.
        account: The account it was paid from; the envelope's own by default.  A card is
            ticked CC, the one way the app puts a purchase on one.
        bank_day: The day the owner says the bank took it, or ``None`` while it has not.
            A day a bank line shows comes from :func:`matched`, and one taken from a
            balance from :func:`in_balance`.
        description: What it is called.
        by: Who records it, a companion of the owner's; the owner by default.

    Returns:
        The purchase.

    Raises:
        ValidationError: The door refuses it: see :func:`planted`.
    """
    named = None if account is None else account.id
    ticked = named not in (None, envelope.account_id) and is_revolving(account)
    recorded = create_entry(envelope.id, envelope.user_id if by is None else by.id, EntryDetails(
        figure=amount, description=description, purchased_on=happened_on,
        settle_day=None if bank_day is None else an_entered_day(bank_day),
        on_card=ticked, card_account_id=named if ticked else None,
        account_id=None if ticked else named,
    ))
    return event(recorded.side.id)


def paid(
    plan: Transaction, *, on: date | None = None, amount: Decimal | None = None,
    account: Account | None = None,
) -> Event | None:
    """Press Paid on a bill, or Received on a paycheck.

    Args:
        plan: The open plan.
        on: The day the owner says it happened.  ``None`` leaves the app's own: today, or
            the bill's own date where it is paid on a card, if that has come.
        amount: What the owner says moved; ``None`` for what was planned.  The planned amount
            said again corrects nothing, so the app still puts it down to the plan.
        account: The account it was paid from; the plan's own by default.  The app refuses a
            card here: Credit puts a bill on one (``transaction_service.mark_as_credit``).

    Returns:
        The payment.  ``None`` where closing the plan moved nothing: it closed at $0.00, or
        it is an envelope, whose purchases had already moved the money.
    """
    _require_open(plan)
    transaction_service.settle_transaction(
        plan, submitted=amount,
        settle_day=None if on is None else an_entered_day(on),
        tender_account_id=None if account is None else account.id,
    )
    return _closed_as_asked(plan, on, amount, account)


def paid_in_part(
    plan: Transaction, amount: Decimal, *, on: date, account: Account | None = None,
) -> Event:
    """Record *amount* as a payment of an open *plan*, which stays open.

    Args:
        plan: The bill or deposit.
        amount: What was paid.
        on: The day the owner says the bank took it.
        account: The account it was paid from; the plan's own by default.  No page puts a part
            on a card, since Credit puts the whole bill there: one is staged by the writer.

    Returns:
        The payment.
    """
    if account is not None and is_revolving(account):
        recorded = money_writer.record(
            plan, (money_writer.NewSide(account.id, an_entered_day(on)),),
            money_writer.NewEvent(amount, plan.user_id, is_purchase=False, name=plan.name),
        )
    else:
        recorded = transaction_service.pay_in_part(
            plan, amount=amount, settle_day=an_entered_day(on),
            tender_account_id=None if account is None else account.id,
        )
    db.session.flush()
    return event(recorded.side_ids[0])


def transferred(
    transfer: Transfer, *, on: date | None = None, amount: Decimal | None = None,
) -> Event | None:
    """Press Paid on a transfer.

    Args:
        transfer: The open transfer.
        on: The day it happened, on which Paid is pressed: today at the latest and by default.
            It says nothing of either bank.  A payment that repeats on a card's due dates
            happened on its due date however late Paid is pressed, so no later day is taken.
        amount: As :func:`paid`'s.

    Returns:
        The transfer, or ``None`` where it closed at $0.00.
    """
    assert on is None or on <= display_today(), f"nobody can press Paid on {on} yet"
    _require_open(transfer)
    press_paid_on_transfer(transfer, settled_amount=amount, settled_on=on)
    return _closed_as_asked(transfer, on, amount)


def reopened(plan: Transaction | Transfer) -> None:
    """Press Undo, or Reopen, on a paid plan: its payment goes and it is open again.

    Nothing of the payment is kept (step#6229), so there is no event to hand back.  An
    envelope's purchases stay.

    Args:
        plan: The paid bill, paycheck, envelope or transfer.

    Raises:
        ValidationError: The door refuses it, a plan that is not paid and a payment a bank
            line is matched to among them (:func:`unmatched` first).
    """
    press_undo(plan)
    db.session.flush()


def taken_back(payment: Event) -> None:
    """Press Undo on one payment of a bill or a deposit: it goes, and the rest stay.

    :func:`reopened` is for a plan that holds one, or was closed with nothing to pay.

    Args:
        payment: The payment.

    Raises:
        ValidationError: As :func:`reopened`'s.
    """
    [share] = payment.shares
    transaction_service.undo_payment(db.session.get(Transaction, share.plan.id), payment.ref)
    db.session.flush()


def matched(
    line: BankStatementLine, *what: Event | Transaction | Transfer,
    difference: Decimal | None = None, already_in: BalanceAnswer | bool | None = None,
) -> Match:
    """Say that a bank line is *what*, together.

    Each takes the line's day as the bank's.  An open plan is paid by it.

    Args:
        line: The bank line, for exactly what they come to but for *difference*.
        what: Each thing it is: an event, or a plan by itself where that is what the page
            offers.
        difference: What the line says less what *what* comes to, signed as the line is,
            where the owner agreed to one: one thing alone takes the bank's amount.
        already_in: What the owner says of an open payment into a card: whether the last
            balance typed for the card already had it, or the whole answer where the page asks
            of the paying account too.  ``None`` where the page asks nothing.

    Returns:
        The match.
    """
    account = db.session.get(Account, line.account_id)
    scope = ReviewScope.build(BalanceContext.build(account.user_id), account.id)
    offered = [_as_offered(one) for one in what]
    transfers = [one for one in offered if isinstance(one, Transfer)]
    submitted = a_submission(
        scope, line=line,
        transactions=[one for one in offered if isinstance(one, Transaction)],
        entries=[one for one in offered if isinstance(one, Event)],
        transfers=transfers, residual=difference,
    )
    if already_in is not None:
        submitted = replace(submitted, answers={
            row.id: already_in if isinstance(already_in, BalanceAnswer) else BalanceAnswer(
                governing_anchor(row.to_account_id).anchor_id, already_in,
            )
            for row in transfers
        })
    accept_match(submitted, scope, filed_at_import=False)
    return match_on(line.id)


def shown(  # pylint: disable=too-many-arguments
    what: Event | Transaction | Transfer, amount: Decimal, on: date, *,
    account: Account | None = None, difference: Decimal | None = None,
    already_in: BalanceAnswer | bool | None = None,
) -> Match:
    """The bank showed *what*: a line for it on a statement of its own, matched to it.

    A line a test already has is :func:`matched`'s.

    Pylint: ``too-many-arguments`` (6/5) -- the line's own facts, and what the owner says as
    he matches it.

    Args:
        what: As :func:`matched`'s.
        amount: What the line says, signed: positive INTO the account.
        on: The day the bank posted it.
        account: Whose statement it is on.  A purchase's or a payment's own by default, and
            the account an open bill is planned on; a transfer has two, so it is said.
        difference: As :func:`matched`'s.
        already_in: As :func:`matched`'s.

    Returns:
        The match.
    """
    if account is None:
        assert not isinstance(what, Transfer), f"say which account's bank showed {what}"
        account = db.session.get(
            Account, what.side.account_id if isinstance(what, Event) else what.account_id,
        )
    owner = {"user": db.session.get(User, account.user_id), "account": account}
    line = a_bank_line(
        owner, an_import(owner), amount=amount, posted_on=on, description="THE BANK'S WORDS",
    )
    return matched(line, what, difference=difference, already_in=already_in)


def unmatched(match: Match) -> UndoPlan:
    """Press Undo on *match* on the match page: its bank line is free again.

    Args:
        match: The match, as :func:`matched` and :func:`~._read.match_on` say it.

    Returns:
        What the press did, as the app answers it.
    """
    account = db.session.get(Account, match.account_id)
    done = release_match(undone_by(match), account.user_id, account.id)
    db.session.flush()
    return done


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
    statement = Statement(
        calendar_for(owner_id), balance.account_id, latest,
        require_baseline_scenario(owner_id).id,
    )
    landed = record_reconciliation(statement, Ticks(
        corrections={}, transfer_corrections={},
        shown=shown_on(statement) if ticks["transaction_ids"] else {}, **ticks,
    ))
    assert landed == 1, f"the list for balance {balance.id} does not offer {what}"
    return event(what.ref) if isinstance(what, Event) else _what_closed(what)


def entered_at(what: Event, moment: datetime) -> Event:
    """Say *what* was put in the records at *moment*.

    The database stamps a record with its own clock, which no test holds, so a test about
    the ORDER he did things in says each moment itself.

    Args:
        what: What was recorded.
        moment: When, with its timezone.

    Returns:
        *what*, unchanged: when it was entered is no part of an event.
    """
    assert moment.tzinfo is not None, "say which timezone the moment is in"
    plan = what.shares[0].plan
    db.session.flush()
    stamped = db.session.execute(text(
        "UPDATE budget.financial_events SET created_at = :moment WHERE transfer_id = :plan"
        if plan.is_transfer else
        "UPDATE budget.financial_events SET created_at = :moment WHERE id = "
        "(SELECT event_id FROM budget.financial_event_sides WHERE id = :side)"
    ), {"moment": moment} | ({"plan": plan.id} if plan.is_transfer else {"side": what.ref}))
    assert stamped.rowcount == 1, f"nothing is recorded for {what}"
    db.session.expire_all()
    return what


def numbered(what: Event, ref: int) -> Event:
    """Give a purchase the id *ref*, which the database alone hands out.

    For a test that two things of one id are told apart, or that a list is put in order.

    Args:
        what: What was recorded.
        ref: The id a page then names it by.

    Returns:
        It, by that id.
    """
    db.session.flush()
    moved = db.session.execute(text(
        "UPDATE budget.financial_event_sides SET id = :ref WHERE id = :was"
    ), {"ref": ref, "was": what.ref})
    assert moved.rowcount == 1, f"nothing is recorded for {what}"
    db.session.expire_all()
    return event(ref)


def planted(  # pylint: disable=too-many-arguments
    plan: Transaction, amount: Decimal, happened_on: date, *, reason: str,
    account: Account | None = None, bank_day: date | None = None,
    description: str = "Purchase",
) -> Event:
    """Record a purchase the app's door refuses, by the writer beneath the door.

    **It asks the door first**: where the door takes the purchase this fails, so no test skips
    the door's rules for a state the door makes.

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
        recorded = money_writer.record(
            plan,
            (money_writer.NewSide(
                plan.account_id if account is None else account.id,
                None if bank_day is None else an_entered_day(bank_day),
            ),),
            money_writer.NewEvent(
                amount, plan.user_id, is_purchase=True, name=description, own_day=happened_on,
            ),
        )
        db.session.flush()
        return event(recorded.side_ids[0])
    raise AssertionError(
        f"the app's door takes this purchase, so record it with bought(): {made} "
        f"(planted because: {reason})"
    )


def _what_closed(plan: Transaction | Transfer) -> Event | None:
    """The payment that closed *plan*, or the transfer it was; ``None`` where there is none.

    The last recorded, where a bill was paid in several.  One that names the day it was closed
    was closed by none, whatever it holds.
    """
    if isinstance(plan, Transaction) and plan.closed_on is not None:
        return None
    closing = [one for one in events_of(plan) if one.kind is not Kind.PURCHASE]
    return closing[-1] if closing else None


def _is_paid(plan: Transaction | Transfer) -> bool:
    """Whether *plan* is Paid or Received."""
    return plan.status_id in settled_status_ids()


def _require_open(plan: Transaction | Transfer) -> None:
    """Fail on a plan already paid, on which the app's Paid does nothing and says nothing."""
    assert not _is_paid(plan), (
        f"{plan} is paid already, so pressing Paid would drop what was asked of it"
    )


def _closed_as_asked(
    plan: Transaction | Transfer, on: date | None, amount: Decimal | None,
    account: Account | None = None,
) -> Event | None:
    """What closed *plan*, once it is the day, the amount and the account asked for.

    The app drops each without a word somewhere: an envelope closes at its purchases, whatever
    amount and account it is handed; a plan closed at $0.00 is paid from no account, and a
    transfer closed so has no day; and a payment that repeats on a card's due dates takes its
    due date.
    """
    closing = _what_closed(plan)
    if closing is None:
        # A bill or an envelope closed with no payment keeps the day on its own row.
        day = None if isinstance(plan, Transfer) else plan.closed_on
        moved, through = Decimal("0.00"), None
    else:
        day, moved = closing.held_happened_on, closing.amount
        through = closing.sides[0].account_id
    asked = (on, amount, None if account is None else account.id)
    dropped = [
        f"{what} {said}, and it is {stored}"
        for what, said, stored in zip(("day", "amount", "account"), asked, (day, moved, through))
        if said not in (None, stored)
    ]
    assert not dropped, f"{plan} did not close as asked: {'; '.join(dropped)}"
    return closing


def _as_offered(what: Event | Transaction | Transfer) -> Event | Transaction | Transfer:
    """What the match page offers *what* as: money as itself, a transfer's side as its plan."""
    if not isinstance(what, Event) or what.kind is not Kind.TRANSFER:
        return what
    [share] = what.shares
    return db.session.get(Transfer, share.plan.id)
