"""
Shekel Budget App -- The TRANSACTION arm of the outstanding set

One of the package's arms (see :mod:`app.services.reconcile_service` for what
an arm is and how many there are): the SOURCE ROWS a statement can still
settle -- an envelope's own close, and a bill -- as opposed to the purchase
entries recorded against one, or a transfer's leg.  It owns the three things
an arm owns, its SCOPE, its READ and its WRITE.

**Its scope, bound and loader are :mod:`._rows`', and that is finding N-225.**
The shared half lives once, and the reader and the writer here share it
literally through :func:`_load`, which is the security property.  What
stays here is what is genuinely this arm's: WHICH rows (``transfer_id IS
NULL``), what one is WORTH, and what a tick MEANS for it.

**It answers ONE scope: the rows planned on this account.**  A second listed a
row planned on another account whose payment had been made from this one and
then reopened (plan step ``credit_card:CC-5-4b``, ruling **R-CC44**, the
panel's "Paid from this account" section), because a revert kept that payment
here with no date.  An undo takes the payment away since step#6229, so no such
row exists and the section went with it.

**Its settle is a service verb, and that is the difference from the purchase
arm.**  A purchase settles by its day and its balance and moves no status, so that
arm asks ``money_writer`` for them.  A transaction settles through the status
seam and an amount rule (and a posting reconcile, until task#3097)
-- so this writer dispatches to
``transaction_service.settle_transaction`` per row, which is the verb the
grid's Mark Paid calls (ruling **R-FA**).  Two doors restating one money rule
is this arc's own root cause 1.

**Nothing here decides what a tick BOOKS, whether the panel may offer a box for
it, or whether a submitted figure is a CORRECTION.**  All three are the verb's,
published as ``transaction_service.settle_amounts_by_key`` and
``transaction_service.settles_from_entries``, and ANSWERED BY THE ACT for the
third: ``settle_transaction`` returns whether it booked a human's figure, so the
count and the write cannot disagree.  A panel showing a
figure the verb would not book, an input for a value the verb would refuse, or
a telemetry count of corrections the verb never made, are the same defect one
tier up.

Architecture (``CLAUDE.md``):
  - No Flask imports.  Plain data in, frozen dataclasses out.
  - All monetary arithmetic uses :class:`~decimal.Decimal`.
  - The writer mutates and does NOT commit -- the caller owns the session
    boundary.
"""

from collections.abc import Mapping
from decimal import Decimal
from functools import partial

from sqlalchemy.orm import selectinload

from app.models.transaction import Transaction
from app.services import cash_ledger, status_seam, transaction_service
from app.services.balance_at import BalanceContext, unpaid
from app.services.nothing_to_pay import has_nothing_to_pay
from app.services.reconcile_service import _rows
from app.services.reconcile_service._offers import (
    OutstandingGroup,
    OfferKind,
    OutstandingTransaction,
)
from app.utils.log_events import EVT_TRANSACTIONS_RECONCILED


def _cash_amount(txn: Transaction, booked: Decimal) -> "Decimal | None":
    """Return what the STATEMENT shows for *txn*, or ``None`` when it is *booked*.

    Finding **N-226**, widened by ruling **R-FM**.  An envelope settles at
    ``sum(entries)`` over EVERY entry it holds, and TWO kinds of those never
    leave checking at the tick (a third, a purchase the old CC flag marked,
    went at step#1034, which put each on the card: finding#2975):

    * a purchase whose money moved through ANOTHER account than the row's
      (plan step ``credit_card:CC-5-2``, ruling **R-CC15**) -- the card's
      statement shows it and the purchase arm offers it THERE; and
    * a purchase on this account that has ALREADY POSTED, whose cash left on
      its own recorded day and is already a movement of its own in the ledger
      (plan step X-f3b).

    So the figure a tick books and the figure the bank shows for it now are two
    different numbers for one row, and this screen is the one read beside a
    paper statement.

    **It prints both rather than changing what a tick books**, which is the
    only correct direction: ``actual_amount`` legitimately IS total spend, the
    cash ledger already leaves both terms out of this account (a purchase on
    another account is a movement THERE, and a dated purchase posts on its
    own day), and moving the booked figure would make
    the panel disagree with the grid and the analytics.

    Both terms are the cash ledger's own, taken as ONE published sum
    (``cash_ledger.off_statement_sum``) rather than as two additions restated
    here: one rule, one statement, so a change to what either means cannot
    leave the panel saying the old thing.  This is its one caller since the
    statement matcher's corrected figure dropped it (finding **BAL-523**).

    Args:
        txn: The row being offered, with its purchases loaded.
        booked: What a tick would book
            (``transaction_service.settle_amounts_by_key``).

    Returns:
        ``booked`` minus the purchases whose money moved through another
        account (plan step ``credit_card:CC-5-2``: a card swipe recorded in a
        checking envelope) and the already-posted purchases on this account,
        when the row holds any, else ``None`` -- which is every bill, every
        deposit and every envelope whose purchases are all on its own account
        and all outstanding.  The posted term was LIVE on 2 of production's 9
        posted purchases (`$45.85`) measured 2026-08-14.
    """
    not_on_this_statement = cash_ledger.off_statement_sum(txn)
    # What a bill's tick books is what is left of it, which none of those is in (step#6239).
    if not not_on_this_statement or not transaction_service.settles_from_entries(txn):
        return None
    return booked - not_on_this_statement


def _offer_kind(txn: Transaction) -> OfferKind:
    """Return the section tag this arm puts on *txn*'s offer.

    **The arm TAGS; nothing downstream derives** (see :class:`OfferKind` for
    the two defects deriving it caused, one of them a live mis-captioning of
    production's `$1,958.87` FSA reimbursement).

    Three arms of one rule, in this order:

    * INCOME is a ``DEPOSIT`` -- money arriving, which ruling **R-FD** counts
      apart from payments because a deposit and a bill do not sum to anything a
      reader wants.  Tested FIRST because an income row is never
      purchase-tracked anyway (both entry write doors are expense-only), so the
      order costs nothing and states the priority.
    * A purchase-tracked row is an ``ENVELOPE``, whether or not it currently
      holds anything.  Production's `Kayla's Spending Money` carries zero
      entries and is still an envelope; calling it a bill because it happens to
      be correctable was the renderer's proxy talking.
    * Everything else is a ``BILL``.

    Args:
        txn: The row being offered.

    Returns:
        Its :class:`OfferKind`.
    """
    if txn.is_income:
        return OfferKind.DEPOSIT
    if txn.tracks_purchases:
        return OfferKind.ENVELOPE
    return OfferKind.BILL


def _settle_one(
    txn: Transaction,
    submitted: Decimal | None,
    statement: _rows.Statement,
    *,
    shown: Mapping[int, Decimal],
) -> bool:
    """Settle one row through the grid's own verb; say if a human's figure won.

    The submitted figure is handed STRAIGHT to the verb: **this function holds
    no money rule at all**, and a first draft's two -- "read it only where the
    panel offered a box" and "only when it differs from what the row would
    otherwise book" -- were both the verb's, restated.  A review measured the
    first: deleting it left every test green, because ``settle_transaction``
    routes an entries-derived row to a branch that ignores ``actual_amount``
    outright.  A guard nothing can observe is not a guard, and two doors
    deciding one column's meaning separately is the shape this whole arc exists
    to remove.

    Args:
        txn: The row to settle, still Projected.
        submitted: The figure the panel's amount box posted, or ``None``.
        statement: The statement being reconciled; its day is what the settle
            records the money as having moved on, rather than the seam's
            default of the user's today -- and on the ``asserted`` basis, because
            what the owner asserted is a BALANCE for that day and the money was
            inside it (plan step **X-az**).  On a card a row it counts from its
            own date records that date, ``entered``
            (:meth:`~._rows.Statement.settle_day_of`, task#2958).  Its ACCOUNT
            is where the tick books, and the tick names no tender: every row
            offered here is planned on it, and an unpaid row's payment is
            written on the row's own account
            (``status_seam.tender_account_id_of``).
        shown: ``{row id: figure}``, what the list said each row's tick would book when it was
            drawn (:attr:`~._offers.OutstandingTransaction.amount`), as the page posted it.

    **It takes no press** (step#6229): a row it settles is unpaid, and its settle records a
    payment of its own, so it takes none out of a match.

    Returns:
        Whether the verb booked *submitted* as a correction -- **answered by the
        verb itself** (developer ruling, 2026-08-17), which is the shape
        ``transfer_service._settle.settle`` already had.  This asked
        ``transaction_service.is_correction`` separately (now private), and it
        re-resolved the row's amount to make its comparison, so one ticked row
        paid for the profile lookup, the loan resolve and the paycheck engine
        twice -- and the count and the write were two answers to one question
        (finding **N-231**), which is the shape they can no longer be.
    """
    if txn.id not in shown:
        raise transaction_service.shown_another_amount(txn)
    settled = transaction_service.settle_transaction(
        txn, submitted=submitted, settle_day=statement.settle_day_of(txn),
        shown=shown[txn.id],
    )
    # WHICH statement showed this row (ruling **R-FL**), recorded HERE rather
    # than inside ``settle_transaction`` -- and that placement is the rule.  The
    # verb is shared with the grid's Mark Paid, which settles a row without any
    # statement having shown it, so a link written there would record an
    # observation nobody made.  Ticking a row on this panel IS the observation.
    #
    # It follows the settle, which makes the payment the tick is of, and that one alone: one
    # paid toward the bill before is not in this balance for being ticked now (step#6239).
    # Off a card the day the settle was given is this balance's and has said so already; a
    # bill on a card gave its own date (``_rows.Statement.settle_day_of``).
    status_seam.record_clearing(settled.payment, statement.anchor.anchor_id)
    return settled.corrected


def _load(
    statement: _rows.Statement, ctx: BalanceContext, transaction_ids: "set[int] | None",
) -> "dict[int, Transaction]":
    """Return the rows of this arm's scope, keyed by the id a tick posts.

    The bills and income unpaid on this account (:func:`~._rows.outstanding_rows`).  A
    transfer settles
    through ``transfer_service.settle_transfer`` (the transfer paragraph of
    ``CLAUDE.md``'s Architecture): it is the transfer arm's
    (:mod:`._transfers`), which offers its LEG.

    ``template`` is loaded here and not in the shared loader because only this
    arm reads ``tracks_purchases``, which lazy-loads a template per row
    otherwise -- an N+1 on a list the user is about to read.

    Args:
        statement: The statement being reconciled.
        ctx: The read pass whose list of what is unpaid is asked.
        transaction_ids: The writer's narrowing to the ticked ids, or
            ``None`` for the reader's "everything in scope".

    Returns:
        ``{row id: row}``, in landing-day order.
    """
    return {
        txn.id: txn
        for txn in _rows.outstanding_rows(
            statement, ctx,
            load_options=(selectinload(Transaction.template),),
            transaction_ids=transaction_ids,
        )
    }


def arm_shown(shown: Mapping[int, Decimal]) -> _rows.Arm:
    """Return this arm for one save: what it loads, how a row settles, and its log event.

    **A save drawn against another figure is refused** (a Decision on step#6239).  The list
    draws a box for a bill and for an envelope nothing was bought from, and says no version.
    A purchase logged in that envelope before the save closed it on the purchase and dropped the
    figure typed; $70.00 recorded on a $120.00 bill would have been followed by $120.00 more.

    Args:
        shown: As :func:`_settle_one` takes it.  A ticked row it lacks is refused, since no
            page of today leaves one out.

    Returns:
        The arm.
    """
    return _rows.Arm(
        load=_load,
        settle=partial(_settle_one, shown=shown),
        event=EVT_TRANSACTIONS_RECONCILED,
    )


def outstanding_transactions(
    statement: _rows.Statement, ctx: BalanceContext,
) -> list[OutstandingGroup]:
    """Return this arm's offers, a block for each row.

    The source rows this account is still holding forward on the day the
    balance was asserted: an envelope whose own close has not been ticked, and
    a bill the projection is still carrying.  Ticking one records that the bank
    moved the money by that day
    (:func:`app.services.reconcile_service._rows.record_settled`).

    **Each block is keyed on the ROW, which is what lets the assembler
    union it with the purchase arm's** -- that arm keys its blocks on the same
    id, so an envelope with outstanding purchases AND an offerable close is ONE
    block carrying both, which is ruling **R-EW**'s shape.

    **A row with nothing to pay is not offered** (ruling#7018,
    :func:`~app.services.nothing_to_pay.has_nothing_to_pay`): the empty
    envelope a carry leaves when it was spent whole.  No statement shows it,
    and its tick posted a ``$0.00`` box, which refuses the whole save (ruling
    **R-CC125**).  An envelope whose purchases come to ``$0.00`` is offered,
    since closing it lets its plan go.  The save's scope is not narrowed by
    this: it is given ids and settles what is in scope
    (:func:`~._rows.record_settled`).

    Reads only (no writes, no commit).

    Args:
        statement: The :class:`~._rows.Statement` being reconciled -- whose
            calendar, which account, which assertion.  **Built ONCE by
            :func:`~._assemble.outstanding_set` and threaded**, rather than
            assembled here from three arguments: it gained the owner's calendar
            at pay-calendar plan step C4-a-2 (every offered row's span is
            derived from it), and three constructions of one value would be
            three chances to date one owner's rows against another's paydays.
            The same reason *ctx* below is threaded, one tier down.
        ctx: The PANEL's read pass, whose one
            :class:`~app.services.cash_ledger.AmountBasis` prices every offer
            (plan step X-au-j, finding **N-295**).  Every offer built its own until
            then, so K offered PAYCHECKS ran the paycheck engine K times over
            the owner's whole pay-period set -- which is finding **N-228** one
            tier up, named by ``amount_basis``'s own docstring.  The scope's
            rows are priced against it as ONE set
            (``transaction_service.settle_amounts_by_key``,
            step#4093), which loads what it prices first, where each offer
            asked the one-row form and lazy-loaded its definition's inputs.

    Returns:
        One :class:`~app.services.reconcile_service.OutstandingGroup` a row, headed
        by the paycheck the row is in and holding no purchase, by landing day then
        id.  Empty for an account holding nothing overdue --
        **which is NOT the steady state, and the purchase arm's twin of this
        sentence is now wrong about the panel as a whole.**  Replayed over all
        53 Checking assertion days on production, 46 would have carried at
        least one offer, because an envelope's close is offerable for the whole
        of its own period and only closing it clears it.  Finding **N-227**
        owns whether that bound is right.

    """
    rows = _load(statement, ctx, None)
    booked = transaction_service.settle_amounts_by_key(rows.values(), ctx.amounts())
    still_unpaid = unpaid(ctx)
    return [
        OutstandingGroup(
            key=txn_id,
            name=txn.name,
            period=still_unpaid.of(txn).paychecks.now_in,
            purchases=(),
            settle=_offer(statement, txn, booked[txn_id]),
            # Resolved by the assembler once the order is known.
            section=None,
        )
        for txn_id, txn in rows.items()
        if not has_nothing_to_pay(txn, booked[txn_id])
    ]


def _offer(
    statement: _rows.Statement, txn: Transaction, booked: Decimal,
) -> OutstandingTransaction:
    """Return the offer this arm makes for one row.

    Args:
        statement: The statement being reconciled; its calendar is what dates
            the offer (:func:`~._rows.attributed_on`).
        txn: A row in scope, with its purchases, ``pay_period`` and ``template``
            loaded.
        booked: What a tick on *txn* would book: its entry in
            ``transaction_service.settle_amounts_by_key`` of the scope's rows,
            asked ONCE per reader for the whole list (step#4093,
            ruling#4123: callers price a set) against the panel's basis
            (plan step X-au-j), where each offer asked the one-row form.

    Returns:
        Its :class:`OutstandingTransaction`.  ``amount`` is *booked*, passed to
        :func:`_cash_amount` rather than resolved twice: the two figures are
        the same number seen two ways, and asking the verb again would be a
        second answer to one money question.
    """
    return OutstandingTransaction(
        key=txn.id,
        attributed_on=_rows.attributed_on(statement, txn),
        amount=booked,
        cash_amount=_cash_amount(txn, booked),
        is_correctable=not transaction_service.settles_from_entries(txn),
        is_income=txn.is_income,
        kind=_offer_kind(txn),
    )
