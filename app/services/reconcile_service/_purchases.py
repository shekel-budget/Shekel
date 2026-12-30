"""
Shekel Budget App -- The PURCHASE arm of the outstanding set

One of the package's three arms (see :mod:`app.services.reconcile_service` for
what an arm is and why there are three): the purchases recorded against an
envelope that the bank has not been seen to have taken, and on a card the rows
Credit put there (ruling#5061).

**One rule says what a statement may still show, and the list and the save both
ask it** (:func:`_waiting`, step#6233).  That is the security property of the arm
and not a convenience: a record the panel does not OFFER can never be ticked by a
forged id, because the save reads the list again and keeps the ticks still on it.

**Its settle is the odd one of the three, and that is why it is first.**
A tick says two things of a purchase, the day the bank had taken it by and the
balance that had it, and moves no status, so this arm asks the writer of moved
money (:mod:`app.services.money_writer`) for both at once.  The transaction
and transfer arms settle through a status seam, so their writers dispatch to a
service verb per row (ruling **R-FA**).

**The save takes no lock of its own.**  Every signed-in save locks its owner
before it reads anything (:mod:`app.db_transaction`), so what :func:`_waiting`
answers here is what the writer writes over: a second tab waits, reads the
purchase as ticked, and changes nothing.  A card's save locked its ticked rows and
read them twice from 2026-11-07 (task#2958) until step#6233; every save already
locked its owner then, so the second lock guarded nothing a save could do.

Architecture (``CLAUDE.md``):
  - No Flask imports.  Plain data in, frozen dataclasses out.
  - All monetary arithmetic uses :class:`~decimal.Decimal`.
  - The writer mutates and does NOT commit -- the caller owns the session
    boundary.
"""

import logging

from app.extensions import db
from app.models.account import Account
from app.services import money_writer
from app.services.balance_at import BalanceContext, movements_on_top, unpaid
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.money_moved import Share, on_its_way, shares_of
from app.services.pay_calendar import DerivedPeriod
from app.services.reconcile_service import _rows
from app.services.reconcile_service._offers import (
    OfferKind,
    OutstandingGroup,
    OutstandingPurchase,
)
from app.utils.log_events import (
    BUSINESS,
    EVT_ENTRIES_SETTLED_DAY_RECORDED,
    log_event,
)

logger = logging.getLogger(__name__)


def _counted_on_top(
    statement: "_rows.Statement", ctx: BalanceContext,
) -> frozenset[int]:
    """Return the movements *statement*'s card counts on top of its balance, by id.

    What puts a row Credit put on the card on this list (ruling#5061): its
    payment, planned on another account, counts on top of the balance typed until its
    tick, and a refund planned elsewhere and Received into the card is one too.  The
    balance says which they are (``balance_at.movements_on_top``, task#5094), so
    the list offers what it counts.  None off a card, whose fold is not read for it.

    Args:
        statement: The statement being reconciled.
        ctx: The read pass, the panel's or the writer's own.

    Returns:
        Their ids (``money_moved.Side.id``).
    """
    if statement.card_books_open_on is None:
        return frozenset()
    return movements_on_top(
        db.session.get(Account, statement.account_id), ctx, statement.observed_on,
    )


def _waiting(
    statement: "_rows.Statement", ctx: BalanceContext,
) -> list[Share]:
    """Return what *statement* may show that nobody has said it did.

    The ONE rule of this arm, asked by the list (:func:`outstanding_purchases`)
    and again by its save (:func:`record_settled_days`).  Two things wait:

    * **a purchase on its way** (``money_moved.on_its_way``) made by the
      statement's day.  One made after it cannot be inside the balance, and
      ticking it would record a bank day before the purchase, which
      ``ck_transaction_entries_settled_not_before_purchase`` refuses;
    * **on a card, what its balance counts on top** and no statement has shown
      (:func:`_counted_on_top`), whatever day it has.  A row Credit put there is
      dated already, so a tick says which statement showed it.  One ticked since is
      out: a list drawn for one balance and saved after another was typed and
      ticked moves no tick.

    Whose they are is settled by what is asked.  The money is on THIS account, the
    account it moved through and not the one its envelope is filed on (rulings
    **R-CC15**, **R-BAL75**): a card swipe in a checking envelope is on the card's
    statement and never on checking's.  Its plan is in the budget the page is
    drawn for (the Decision on step#6233), as everywhere money that moved is read.
    And its plan is in a paycheck of the owner's calendar, which is what every
    heading is named from (:func:`_headed_by`): ANY of them, since a
    purchase made today against next paycheck's envelope is on this statement.
    Measured 2026-08-28: `$61.20` bought 2026-08-17 against an envelope of the
    paycheck opening 2026-08-27 is offered on the 2026-08-18 statement.

    The plan's STATE is not asked (step#6230): a purchase the balance counts is one
    the bank has still to be seen to take, whatever became of its plan, so leaving
    one out would hold money back with no tick to release it.

    Args:
        statement: The :class:`~._rows.Statement` being reconciled.
        ctx: The read pass its card is asked by; the save's is its own.

    Returns:
        One :class:`~app.services.money_moved.Share` each, oldest first by the day
        it happened and then as entered, which is the order a list shows.
    """
    waiting = {
        share.side.id: share
        for share in on_its_way(statement.account_id, statement.scenario_id)
        if share.happened.day <= statement.observed_on
    }
    waiting.update(
        (side_id, share)
        for side_id, share in shares_of(_counted_on_top(statement, ctx)).items()
        if share.side.balance_id is None
    )
    return sorted(
        (
            share for share in waiting.values()
            if share.plan.pay_period_id in statement.owned_period_ids
        ),
        key=lambda share: (share.happened.day, share.side.id),
    )


def outstanding_purchases(
    statement: "_rows.Statement", ctx: BalanceContext,
) -> list[OutstandingGroup]:
    """Return this arm's offers, a block for each plan the money was recorded for.

    Debit purchases made on or before *observed_on* whose posting day has never
    been recorded, so the projection is still holding their whole envelope
    budget back.  Ticking one is what tells the app the bank has taken the
    money (:func:`record_settled_days`).  On a card, the rows Credit put there with
    them, each the one offer under its own row (:func:`_counted_on_top`).

    **This is the question a stored ``is_cleared`` flag used to answer by
    guessing.**  The flag was written by a bulk UPDATE at every true-up over
    "every entry dated on or before the SERVER's today", so a purchase recorded
    after the true-up was never reconciled and one recorded before always was,
    whether or not the bank had taken either.  The list this returns is the
    same question asked of the user, who is holding the statement.

    **The seam is where the arms meet.**  Ordering the blocks and totalling the
    set are the same work whatever produced the offers, so they belong to
    :mod:`app.services.reconcile_service._assemble`; deciding what this account
    still owes in PURCHASES, and what a block of them is headed, is this arm's.
    The transaction arm answers a block of its own for the same plan, and the
    assembler makes the two one -- which is the whole reason the key here is the
    PARENT's id and not the entry's.

    Reads only (no writes, no commit).

    Args:
        statement: The :class:`~._rows.Statement` being reconciled, built
            ONCE by :func:`~._assemble.outstanding_set` and threaded to all
            three arms (pay-calendar plan step C4-a-2).  Its ``observed_on``
            is the civil day the balance was true for -- purchases made
            after it cannot be inside it and are not listed.
        ctx: The panel's read pass: what a card counts on top of its balance, and
            which paycheck an unpaid plan is in.

    Returns:
        One :class:`~app.services.reconcile_service.OutstandingGroup` a plan, its
        purchases oldest first and no tick of its own, by each plan's oldest
        outstanding purchase, the entry id breaking a same-day tie
        deterministically.
        Both orderings are the caller's contract and both come from
        :func:`_waiting`'s rather than from a second sort.  Empty for an
        account with nothing outstanding, which is THIS ARM's steady state for
        a user who reconciles at every true-up -- and is no longer the PANEL's,
        because plan step X-f2-c2 added an arm that offers source rows; see
        :func:`app.services.reconcile_service._transactions.outstanding_transactions`.
        No block is ever empty: a plan appears only because a purchase put it
        there.
    """
    # One pass, insertion-ordered: the FIRST time a plan is seen is its oldest
    # outstanding purchase, which is the block order the docstring promises.
    waiting: dict[int, list[Share]] = {}
    for share in _waiting(statement, ctx):
        waiting.setdefault(share.plan.id, []).append(share)
    return [
        OutstandingGroup(
            key=plan_id,
            name=shares[0].plan.name,
            period=_headed_by(shares[0], statement, ctx),
            purchases=tuple(_offer(share) for share in shares),
            settle=None,
            # Resolved by the assembler once the order is known.
            section=None,
        )
        for plan_id, shares in waiting.items()
    ]


def _headed_by(
    share: Share, statement: "_rows.Statement", ctx: BalanceContext,
) -> DerivedPeriod:
    """Return the paycheck a block of purchases is headed by.

    The one its plan is in while that is unpaid, where the grid draws it too.  A plan that
    is paid is in none, so its block names the paycheck the money counts in.

    Args:
        share: The oldest of the block's purchases.
        statement: The statement being reconciled.
        ctx: The panel's read pass.
    """
    item = unpaid(ctx).of(share.plan)
    if item is None:
        return share.counted_in(statement.calendar)
    return item.paychecks.now_in


def _offer(share: Share) -> OutstandingPurchase:
    """Return *share* as the panel's line: a purchase, or a row put on the card.

    **What it took OUT of the account**, so a refund reads negative and the list's
    total nets it: money back on a purchase, or a refund planned as money coming in
    and put on the card.

    Args:
        share: What waits (:func:`_waiting`).

    Returns:
        The :class:`~app.services.reconcile_service.OutstandingPurchase`.
    """
    if share.is_purchase:
        kind = OfferKind.ENVELOPE
    else:
        kind = OfferKind.DEPOSIT if share.plan.is_income else OfferKind.BILL
    return OutstandingPurchase(
        entry_id=share.side.id,
        purchased_on=share.happened.day,
        description=share.name,
        amount=-share.amount,
        kind=kind,
    )


def record_settled_days(
    statement: "_rows.Statement",
    entry_ids: "set[int]",
) -> int:
    """Record that *statement* showed *entry_ids*.

    This arm's writer: the user ticked these purchases off a statement, so each
    records WHICH statement showed it (``reconciled_by_id``, ruling **R-FL**), the
    day it had moved by, and what kind of day that is.

    **The day, off a card, is the statement's own, and an UPPER BOUND**: the
    purchase may have cleared a day or two earlier, and a user who wants the exact
    day edits the purchase.  Its basis says so (``asserted``, finding **N-332**);
    read as an observation, that bound cost 50 duplicate purchases worth
    ``$3,590.00`` before ``f633d46a``.  The link is no bound: it is the
    observation, and the clearing rule reads it first, since three days in
    production hold more than one assertion of Checking and no day could say which.

    **On a card each takes the day the card already counts it from**
    (:meth:`~._rows.Statement.settle_day_of`, task#2958), ``asserted`` too: the day
    it was made, or the day after the card's books opened where it was made by then
    (ruling#5060).  Stamped with the statement's day, $800 bought Jan 3 and ticked
    on the Jan 20 statement left the Jan 5 one, so Jan 27 paid $0.00 and Feb 27
    $800.00.  A row put on the card keeps the day it holds, so its tick changes the
    link alone (ruling#5061).

    **Every id is looked for in the list as it stands now** (:func:`_waiting`)
    rather than trusted.  The ids arrive from a form, so one belonging to another
    user or another account, a purchase made after the statement's day or one
    ticked since is not on it and is skipped: the "404 for both not-found and
    not-yours" posture of the ownership helpers, for a set.  The count returned is
    what changed, not what was asked for.

    Does NOT commit -- the caller owns the session boundary.

    Args:
        statement: The :class:`~._rows.Statement` being reconciled -- whose
            purchases these must be, which account, and which assertion.
            Its anchor id is what each ticked purchase records, and its
            ``observed_on`` the day each is recorded as having settled by, off
            a card.
        entry_ids: The entry ids the user ticked.  An empty set is a no-op.

    Returns:
        The number of entries actually stamped.

    Raises:
        ValidationError: When *statement*'s day is on or before the account's
            opening day (from
            :func:`app.services.cash_ledger.reject_movement_before_books_open`,
            plan step X-f3c-2b).  Refused whole rather than per entry: the day
            being stamped is the STATEMENT's, so either every tick lands inside
            the opening equity or none does.  On a card each purchase takes a
            day inside the books by construction
            (:meth:`~._rows.Statement.settle_day_of`), never past this one once
            it is itself inside them.
    """
    if not entry_ids:
        return 0
    account_id = statement.account_id
    observed_on = statement.observed_on
    # Asked of the statement's own day before its list is read (finding **N-378**): a
    # balance typed for the very day the books open would put every ticked purchase inside
    # the opening figure, and the refusal names that day whatever was ticked.
    reject_movement_before_books_open(account_id, observed_on)
    days = {
        share.side.id: statement.settle_day_of(share)
        for share in _waiting(
            statement, BalanceContext.build(statement.owner_id),
        )
        if share.side.id in entry_ids
    }
    if not days:
        return 0
    # The day first: a record names no balance while it has no day.
    money_writer.state_bank_day(days)
    recorded = len(money_writer.in_balance(days, statement.anchor.anchor_id))
    log_event(
        logger, logging.INFO,
        EVT_ENTRIES_SETTLED_DAY_RECORDED, BUSINESS,
        "Outstanding purchases confirmed against a bank statement",
        user_id=statement.owner_id,
        account_id=account_id,
        observed_on=observed_on.isoformat(),
        recorded_count=recorded,
        requested_count=len(entry_ids),
    )
    return recorded
