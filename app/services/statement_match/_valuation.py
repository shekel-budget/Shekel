"""What ONE candidate is WORTH, and when the app believes its money moved.

The VALUATION half of the offer set.  *The scope answers WHICH rows an act may
reach; this answers what one of them is WORTH, and the two must be asked at
different moments.*  :mod:`._candidates` decides which rows exist and may be
offered and asks the constructors here once per row; the write doors ask
:func:`repriced` once per act.

**One construction each for what is recorded and what is planned, because two
callers build a row and one of them writes money with it** (plan step
``bank_import:X-f6a-3c-2``): the offer set builds one for everything the account
holds, and the accept door builds again the few an act names, through the same
function, so what a row is worth and when its money moved come from one read on
both sides of the money gate.

* **Money already recorded** -- a purchase, a bill's payment or one side of a
  transfer -- is a :class:`~app.services.money_moved.Share`, and
  :func:`recorded_rows` is its one constructor (step#6233).  What it is worth,
  when the bank took it and what it is called are the reader's answers.
* **A plan** is a Projected row (:func:`transaction_candidate`) or a still-planned
  side of a transfer (:func:`~._leg_valuation.leg_candidate`), worth what
  settling it would book (:func:`~._settle_price.settle_prices`,
  **ruling#1983**).  A matcher that computed its own figure could offer a line
  against a number no door would book.

Services-boundary discipline (``CLAUDE.md`` Architecture): reads only, plain
data in, frozen dataclasses out, no Flask import, no clock read.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from decimal import Decimal
from typing import TYPE_CHECKING

from app.extensions import db
from app.models.transaction import Transaction
from app.services import cash_ledger
from app.services.money_moved import (
    Share,
    other_sides_explained,
    payments_of,
    shares_of,
)
from app.services.template_amount_service import is_tax_return_template
from app.services.transfer_legs import PlanItem, TransferLeg

from ._leg_valuation import leg_candidate, repriced_leg
from ._settle_price import settle_prices
from ._subjects import CandidateRow, RowKind

if TYPE_CHECKING:  # pragma: no cover -- annotations only
    from app.services.pay_calendar import PayCalendar


def transaction_candidate(
    txn: Transaction, calendar: "PayCalendar", amount: Decimal,
) -> "CandidateRow | None":
    """Return one planned bill, deposit or envelope as the candidate it is.

    Args:
        txn: The row.
        calendar: The pass's
            :class:`~app.services.pay_calendar.PayCalendar`, which the row's
            window is read from.
        amount: Its signed cash effect, already resolved
            (:func:`~._settle_price.settle_prices`) -- taken rather than computed
            here because the caller has to tell an UNPRICEABLE row (reported)
            from a zero-valued one (not offerable), and a constructor returning
            ``None`` for both could not.

    Returns:
        Its :class:`~._subjects.CandidateRow`, or ``None`` when the row is worth
        nothing or its pay period is not one this calendar carries -- neither
        is offerable, and neither is an error.
    """
    if not amount:
        return None
    # The row's PAY PERIOD is the whole of what the app asserts about when this
    # money moves, so both ends travel and the proposer bounds the row by the
    # span rather than by its opening day (finding **N-312**).
    period = calendar.period_by_id(txn.pay_period_id)
    if period is None:
        return None
    return CandidateRow(
        kind=RowKind.TRANSACTION,
        row_id=txn.id,
        name=txn.name,
        cash_amount=amount,
        bank_day=None,
        # One added by itself is no occurrence of its item, which may repeat (step#6532).
        definition_id=txn.template_id if txn.recurs else None,
        category_id=txn.category_id,
        is_envelope=txn.tracks_purchases,
        period=period,
        # Its date names the year it is filed in, wherever the row has been
        # carried since.
        open_year=(
            txn.occurs_on.year if is_tax_return_template(txn.template) else None
        ),
        # WHICH REVISION the screen is about to show (plan step
        # ``bank_import:X-f6d-3``, finding **N-336**): the offer set and the
        # accept door both build a candidate here, so the state a review is
        # checked against and the state it was taken against come from one read.
        version_id=txn.version_id,
    )


def _plan_row(
    plan: PlanItem, calendar: "PayCalendar", amount: Decimal,
) -> "CandidateRow | None":
    """Return *plan* as its candidate at *amount*, a bill's row or a transfer's side."""
    if isinstance(plan, TransferLeg):
        return leg_candidate(plan, calendar, amount)
    return transaction_candidate(plan, calendar, amount)


def recorded_rows(
    shares: Iterable[Share], calendar: "PayCalendar",
) -> "list[CandidateRow]":
    """Return money already recorded as the candidates it is, whatever it was for.

    The one constructor of a recorded row.  Each is its PLAN's candidate, taken
    onto the record: the paycheck, the category and what a transfer's side says
    of its other end are the plan's, and the figure, the bank's day and the
    identity a match names are the record's.

    Args:
        shares: What was recorded.
        calendar: The pass's :class:`~app.services.pay_calendar.PayCalendar`,
            which each row's paycheck is read from.

    Returns:
        One :class:`~._subjects.CandidateRow` per share, the oldest bank day
        first and money still on its way last, then by record: the proposals a
        screen shows must not depend on the order a query answered in.  Those
        worth nothing and those whose plan is in a paycheck the calendar does
        not carry are left out: neither is offerable, and neither is an error.
    """
    shares = list(shares)
    other_side_matched = other_sides_explained(shares)
    rows = []
    for share in shares:
        planned = _plan_row(share.plan, calendar, share.amount)
        if planned is not None:
            rows.append(_recorded(
                share, planned,
                other_side_matched=share.side.id in other_side_matched,
            ))
    return sorted(
        rows, key=lambda row: (row.bank_day is None, row.bank_day, row.row_id),
    )


def _recorded(
    share: Share, planned: CandidateRow, *, other_side_matched: bool,
) -> CandidateRow:
    """Return *planned*, a share's plan, as the money recorded for it.

    Two arms, because the page describes the two by different facts:

    * a PURCHASE has a name, a day and a version of its own, and says which
      envelope it is in;
    * a PAYMENT is what its bill or transfer is called, is expected in that
      plan's paycheck, and is dated through that plan's door.  Its version is
      its own plus its plan's, because the page shows the plan's name beside it
      (:attr:`~._subjects.CandidateRow.version_id`).

    Args:
        share: What was recorded.
        planned: Its plan's candidate, at the share's own figure.
        other_side_matched: Whether a bank line on the other account is matched
            to the other side of the transfer this is one side of.  **With no
            default**: ``False`` lets the bank's figure be written to the
            transfer (ruling#5258), so a caller that forgot to ask would let one
            statement overwrite what another already showed.

    Returns:
        The recorded row.
    """
    plan = share.plan
    row = replace(planned, row_id=share.side.id, bank_day=share.side.bank_day)
    if share.is_purchase:
        return replace(
            row,
            kind=RowKind.PURCHASE,
            name=f"{plan.name}: {share.name}",
            version_id=share.version,
            is_envelope=False,
            parent_id=plan.id,
            definition_id=None,
            envelope_definition_id=plan.template_id,
            # A purchase's budget clock is ONE day, so both ends of its window
            # are that day (ruling **R-FW**).
            purchased_on=share.happened.day,
        )
    row = replace(
        row, kind=RowKind.SETTLEMENT,
        version_id=share.version + planned.version_id,
    )
    if planned.transfer_id is not None:
        return replace(row, other_side_matched=other_side_matched)
    return replace(
        row,
        parent_id=plan.id,
        budgeted_on=(
            None if plan.account_id == share.side.account_id
            else plan.account.name
        ),
    )


def recorded_row(share: Share, calendar: "PayCalendar") -> CandidateRow:
    """Return a record an act has JUST made as the candidate its match names.

    :func:`recorded_rows` for the doors that build a record and match it in one
    act: a record made inside a pass is in no offer set derived before it.

    Args:
        share: The record, saved.
        calendar: The pass's calendar.

    Returns:
        Its :class:`~._subjects.CandidateRow`.

    Raises:
        RuntimeError: When it is worth nothing or its paycheck is not on the
            calendar: the act that made it had refused both, so this is a broken
            contract, and loud because money has moved by now and a designed
            refusal would say that nothing had.
    """
    rows = recorded_rows([share], calendar)
    if not rows:
        raise RuntimeError(
            f"The record {share.side.id} was made for a bank line and cannot be "
            f"matched to it: it moved {share.amount} for {share.plan!r}, and a "
            "row is offered only at a figure and in a paycheck this pass's "
            "calendar carries."
        )
    (row,) = rows
    return row


def payment_row(plan: PlanItem, calendar: "PayCalendar") -> CandidateRow:
    """Return the payment a settle has just recorded for *plan*, as its candidate.

    What a match names once its act has paid a planned bill or transfer: the
    money, never the plan (ruling **R-CC43**).

    **The newest a bill holds** (step#6239): it may have been paid in part before, and each
    settle records one more.  By the order they were recorded in, never by day, since a bank
    line can be older than a payment typed after it.

    Args:
        plan: The bill's row, or the side of the transfer on the pass's account.
        calendar: The pass's calendar.

    Returns:
        Its :class:`~._subjects.CandidateRow`.

    Raises:
        RuntimeError: When *plan* holds no payment, or one that is no candidate
            (:func:`recorded_row`).  A settle that books a figure always records
            one, and no plan worth nothing is offered, so either is a broken
            invariant.
    """
    payments = payments_of(plan)
    if not payments:
        raise RuntimeError(
            f"{plan!r} was settled for a bank line and holds no payment: a "
            "settle records one for every figure it books, and the page offers "
            "no plan whose settle books nothing."
        )
    return recorded_row(max(payments, key=lambda paid: paid.side.id), calendar)


def repriced(
    row: CandidateRow, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis", account_id: int,
) -> "CandidateRow | None":
    """Return *row* as it stands NOW, re-read and re-valued on *account_id*.

    **The figure is re-derived per act and never carried from the offer set.**
    One act can move another's figure through rows that are neither an envelope
    nor its own purchase: measured 2026-08-19, matching a `$25.00` purchase moved
    a sibling row from `$60.00` to `$50.00`, and the second match booked
    `$50.00` for a `-$60.00` bank line.  Listing such writes is a guard the next
    unlisted writer reopens; re-pricing is total.  An act names one to four rows,
    so it is cheap.

    Args:
        row: The candidate the scope offered.
        calendar: The pass's
            :class:`~app.services.pay_calendar.PayCalendar`.
        basis: The pass's
            :class:`~app.services.cash_ledger.AmountBasis` (plan step X-au-j).
            Sharing it does not weaken the re-derivation: it holds the owner's
            salary and loan DERIVATIONS, never a per-row answer, and no act here
            writes a salary profile, a payday or a loan parameter.  **A card's
            worked-out payment is the one exception** (task#2859): its price is
            read off the pass's memoized fold, so it stays what it was when the
            pass first folded the card, and what refuses a stale one is
            :func:`~._accept._reject_paid_otherwise`.  What one-time expenses took
            from the money set aside for them is read once a pass too
            (``cash_ledger._set_aside``), and no price here asks it: a row set
            aside for them settles at its own purchases.
        account_id: The pass's account (:class:`~._scope.ReviewScope`).  A record
            moved to another account since the page offered it answers ``None``,
            so the act naming it is refused rather than booked against money this
            account never moved.

    Returns:
        The row as it stands now, or ``None`` when it has gone, cannot be
        priced, is worth nothing, or is a plan that has been paid since: its
        payment is what a line can be matched to now (ruling **R-CC43**).  Each
        means the act naming it is refused rather than applied to a stale figure.
    """
    if row.kind.names_an_entry:
        here = [
            share for share in shares_of((row.row_id,)).values()
            if share.side.account_id == account_id
        ]
        return next(iter(recorded_rows(here, calendar)), None)
    if row.kind is RowKind.LEG:
        return repriced_leg(row, calendar, basis, account_id)
    return _repriced_transaction(row, calendar, basis)


def _repriced_transaction(
    row: CandidateRow, calendar: "PayCalendar",
    basis: "cash_ledger.AmountBasis",
) -> "CandidateRow | None":
    """Return :func:`repriced`'s arm for a planned row: ``None`` once it is paid."""
    txn = db.session.get(Transaction, row.row_id)
    if txn is None or txn.status.is_settled:
        return None
    amount = settle_prices([txn], basis)[txn.id]
    if amount is None:
        return None
    return transaction_candidate(txn, calendar, amount)
