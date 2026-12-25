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
Settling a purchase writes THREE columns on ONE row (``settled_on``, the basis
that says what kind of day it is, and the statement it names) and moves no
status, so this arm's writer is a single bulk ``UPDATE``.  The transaction
and transfer arms settle through a status seam, so their writers dispatch to a
service verb per row (ruling **R-FA**).

**The save takes no lock of its own.**  Every signed-in save locks its owner
before it reads anything (:mod:`app.db_transaction`), so what :func:`_waiting`
answers here is what the ``UPDATE`` writes over: a second tab waits, reads the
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

from sqlalchemy import case

from app.extensions import db
from app.models.account import Account
from app.models.transaction_entry import TransactionEntry
from app.services.balance_at import BalanceContext, movements_on_top
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.money_moved import Share, on_its_way, shares_of
from app.services.reconcile_service import _rows
from app.services.reconcile_service._offers import OfferKind, OutstandingPurchase
from app.services.settle_day import SettleDay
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
    heading is named from (``_assemble._block_headings``): ANY of them, since a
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
) -> "dict[int, list[OutstandingPurchase]]":
    """Return this arm's offers, ``{parent transaction id: purchases}``.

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

    **It returns a MAP rather than the assembled blocks, and the seam is where
    the arms meet.**  Labelling a parent, ordering the blocks and totalling the
    set are the same work whatever produced the offers, so they belong to
    :mod:`app.services.reconcile_service._assemble`; deciding what this account
    still owes in PURCHASES is this arm's alone.  Plan steps X-f2-c2 and
    X-f2-c3 add a sibling arm each, returning their own offers against the same
    parent key, and the assembler unions them -- which is the whole reason the
    key here is the PARENT's id and not the entry's.

    Reads only (no writes, no commit).

    Args:
        statement: The :class:`~._rows.Statement` being reconciled, built
            ONCE by :func:`~._assemble.outstanding_set` and threaded to all
            three arms (pay-calendar plan step C4-a-2).  Its ``observed_on``
            is the civil day the balance was true for -- purchases made
            after it cannot be inside it and are not listed.
        ctx: The panel's read pass, asked on a card alone.

    Returns:
        ``{transaction_id: [OutstandingPurchase, ...]}``, INSERTION-ORDERED by
        each parent's oldest outstanding purchase and with each parent's list
        oldest first, the entry id breaking a same-day tie deterministically.
        Both orderings are the caller's contract and both come from
        :func:`_waiting`'s rather than from a second sort.  Empty for an
        account with nothing outstanding, which is THIS ARM's steady state for
        a user who reconciles at every true-up -- and is no longer the PANEL's,
        because plan step X-f2-c2 added an arm that offers source rows; see
        :func:`app.services.reconcile_service._transactions.outstanding_transactions`.
        No list is ever empty: a parent appears only because a purchase put it
        there.
    """
    # One pass, insertion-ordered: the FIRST time a parent is seen is its oldest
    # outstanding purchase, which is the block order the docstring promises.
    blocks: "dict[int, list[OutstandingPurchase]]" = {}
    for share in _waiting(statement, ctx):
        blocks.setdefault(share.plan.id, []).append(_offer(share))
    return blocks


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


def _write(days: dict[int, SettleDay], anchor_id: int) -> int:
    """Write each record's bank day, how it is known, and the statement that showed it.

    **ONE ``UPDATE`` of three columns, over ids this act has just read as waiting.**
    The pair of the day and its basis is written here rather than through
    ``settle_day_writer.record_settle_day`` because this arm writes a set and not a
    row; ``ck_transaction_entries_settle_day_basis_pairing`` refuses a statement
    that wrote one and not the other.

    **Then the session reads them again** (``populate_existing``): the ``UPDATE``
    leaves a row already loaded as it was, and :func:`_waiting` loaded every one, so
    without it a later reader of this request would find each still waiting.

    Args:
        days: ``{record id: the day a tick records for it}``, not empty.
        anchor_id: The statement's own assertion.

    Returns:
        How many were written.
    """
    written = (
        db.session.query(TransactionEntry)
        .filter(TransactionEntry.id.in_(days))
        .update(
            {
                TransactionEntry.settled_on: case(
                    {key: day.day for key, day in days.items()},
                    value=TransactionEntry.id,
                ),
                TransactionEntry.settled_day_basis_id: case(
                    {key: day.basis_id for key, day in days.items()},
                    value=TransactionEntry.id,
                ),
                TransactionEntry.reconciled_by_id: anchor_id,
            },
            synchronize_session=False,
        )
    )
    (
        db.session.query(TransactionEntry)
        .populate_existing()
        .filter(TransactionEntry.id.in_(days))
        .all()
    )
    return written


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
    (:meth:`~._rows.Statement.settle_day_of`, task#2958), ``entered``: the day it
    was made, or the day after the card's books opened where it was made by then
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
    # **The boundary the bulk UPDATE cannot inherit** (plan step X-f3c-2b, finding
    # **N-378**): every other writer of the day reaches it through
    # ``settle_day_writer.record_settle_day``, which asks this same function.
    # Reachable: a balance typed for the very day the books open would put every
    # ticked purchase inside the opening figure.  Asked once, of the statement's
    # day, and before anything is written; a card's own days are inside its books by
    # construction.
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
    recorded = _write(days, statement.anchor.anchor_id)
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
