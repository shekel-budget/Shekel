"""
Shekel Budget App -- Status seam: the PAYMENT a settle of a row records.

A bill or a paycheck marked paid is recorded as money that moved (rulings **R-BAL39** and
**R-BAL41**): one payment, holding how much, the account it moved through and the day.  An
envelope closed from its purchases records none, since those say what moved, and so does
anything closed at ``$0.00``.  A transfer's is written by the seam's other arm
(:mod:`._side`), for both its sides at once.

**Why the seam, and not the settle verb.**  ``apply_status_change`` is the ONE writer of a
row's settlement record (plan step X-au-c3), reached by every settle door of a row and by the
settle verb (``transaction_service._settle.settle_transaction``).  A second call site in each
verb would be the maintenance contract rule 14 deletes, and a verb added later would inherit
the write with none of the seam's refusals.

**What is recorded for a settled row is its payment unless the row says when it was closed**
(:attr:`app.models.transaction.Transaction.holds_payments`, the sixth Decision on
step#6237).  So the day a row was closed is written by the act that knows whether it paid
(:func:`sync_payment`), and the payment a row holds is asked for BEFORE its status is written:
afterwards an undone row would seem to hold none.

**A payment is stored only while its row is paid** (step#6229, its first Decision, under
ruling#2030: "Undo payment" removes that payment and its figure and reopens the bill).  Leaving
the settled band says the money did not move, so it is taken off the books and the row records
nothing: the next Paid prices from the plan, on the row's own account.  A purchase is not the
row's payment and stays (ruling **R-BAL375**): an envelope closed from its purchases reopens
with them.

**Two acts take the payment off** (:func:`_undo_payment`, and a correction to ``$0.00``), each
through the ONE act that does (``money_writer.remove``, ruling **R-CC54**), which refuses one a
bank line is matched to (**ruling#563**).

**It books on the TENDER** (plan step ``credit_card:CC-5-3``, rulings **R-CC15** and
**R-CC42**): the account the :class:`~app.services.status_seam._record.Settlement` names when
the door named one -- the card, for a bill the owner charged to it -- else the seam's one
default, :func:`~._record.tender_account_id_of`.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask imports;
mutates in place and never commits; the caller owns the session boundary.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Optional

from app.extensions import db
from app.models.transaction import Transaction
from app.services import money_writer
from app.services.cash_ledger import (
    DefinitionRow,
    derived_amount_basis,
    tax_refund_estimated,
)
from app.services.settle_day import SettleDay
from app.services.status_seam._record import (
    Settlement,
    booked_tender_id,
)
from app.utils.log_events import BUSINESS, EVT_CREDIT_UNMARKED, log_event

logger = logging.getLogger(__name__)


def _pay(
    row: Transaction, held: list[int], settlement: Settlement, day: SettleDay,
) -> bool:
    """Record *row*'s payment, correct the one it holds, or take it away at ``$0.00``.

    **A ``$0.00`` settlement records NO payment**: a movement of nothing is not one
    (``ck_financial_event_shares_amount_real_nonzero``), so a correction to zero
    takes one off.  Reachable: a bill budgeted at ``$0.00`` marked paid, or a typed
    ``$0.00`` on the panel or the popover (both schemas admit it).

    **A settle records a NEW payment and a correction corrects the one the
    settled row holds**: its account, its figure, the plan's name as it reads now, and its
    day.  The id survives a correction, so
    a match or a log line that named it still names it.  A row that is not settled
    holds no payment (step#6229), so a settle never meets one.

    **And books it on the TENDER**: the account the record names when the door
    named one, else the seam's one default (:func:`~._record.booked_tender_id`) -- the row's
    own account for a settle, the payment's own for a correction naming none -- and only a
    NAMED tender moves a payment.  **It moves first, checked against the day the
    act leaves it with**, which the payment is given last: a payment dated before
    the card's opening is refused, and one corrected in one Save to the day after
    AND the card is not refused for the day it is leaving (the review of plan step
    ``CC-5-3``).

    **A payment made on a row that was paid with none starts clean** (step#6236): it is
    dated the day the act gives it and no typed balance is said to have it, as after
    an undo and a new Paid.  A bill's own tick is never lost so: a payment ticked in a
    balance is not corrected to ``$0.00`` (:func:`~._way_back.reject_nothing_moved`).
    **An envelope ticked closed on its purchases hands nothing on**, since closing it did
    not say the balance had its money: each purchase is ticked by itself.  Worked, a
    high-yield account opened with $1,000.00: an envelope closed on the $1,000.00 typed for
    Jan 5, its $40.00 purchase left unticked, then emptied and given $40.00, the bank's line
    Jan 7.  $960.00 from Jan 7; handed the tick, it read $1,000.00.

    **A new payment of a tax return's keeps what the return was estimated to come to**
    (:func:`_refund_estimated`, step#7648), and a correction leaves what it kept.  So a refund
    closed at ``$0.00`` and later given its real figure keeps one too.

    Args:
        row: The row, its status already written.
        held: The id of the payment it held before the act, or none.
        settlement: What moved and where, naming a figure.
        day: The day the act leaves the payment with.

    Returns:
        Whether the row holds a payment now.

    Raises:
        MatchedToABankLine: When a bank line is matched to the payment and this
            would change its figure, its account or its day, or take it away.
    """
    if not settlement.amount:
        _take_off(held)
        return False
    account_id = booked_tender_id(row, settlement.account_id)
    if not held:
        money_writer.record(
            row, [money_writer.NewSide(account_id, day)],
            # By the owner, whose row it is: the seam records it on their behalf.
            money_writer.NewEvent(
                settlement.amount, by_user_id=row.user_id, name=row.name,
                refund_estimated=_refund_estimated(row),
            ),
        )
        return True
    (payment_id,) = held
    money_writer.move_account(payment_id, account_id, day=day.day)
    money_writer.edit(payment_id, amount=settlement.amount, name=row.name)
    money_writer.state_bank_day({payment_id: day})
    return True


def _refund_estimated(row: Transaction) -> Decimal | None:
    """Return what the tax return *row* settles is estimated to come to, or ``None``.

    What the Taxes tab shows at this moment.  Nothing the act has written of the row changes
    it, and one save writes the row once, so what it reads flushes nothing.

    Args:
        row: The row being paid.

    Returns:
        The figure (:func:`~app.services.cash_ledger.tax_refund_estimated`); ``None`` for a row
        of anything but a tax return, which nothing is worked out for, and where the year cannot
        be worked out.
    """
    with db.session.no_autoflush:
        return tax_refund_estimated(
            DefinitionRow.of_record(row),
            lambda: derived_amount_basis(row.user_id, row.scenario_id),
        )


def _take_off(held: list[int]) -> None:
    """Take a row's payment off the books, where it held one.

    Args:
        held: Its id, or none.

    Raises:
        MatchedToABankLine: When a bank line is matched to it, before anything is taken.
    """
    if held:
        money_writer.remove(held)


def _undo_payment(
    row: Transaction, held: list[int], *, off_card_id: Optional[int],
) -> None:
    """Take *row*'s payment away: it left the settled band, so nothing moved.

    **Undo payment** (step#6229, ruling#2030), and every door that takes a row
    out of the band reaches it, whichever account the payment is on.  A row holding no
    payment -- an envelope closed from its purchases, a ``$0.00`` close -- has none to
    take, and its purchases are not touched.

    **A row taken off a credit card is logged here** (``credit_unmarked``,
    naming the card), the one place every such door reaches.

    Args:
        row: The transaction, its status and day already written.
        held: The id of the payment it held before the act, or none.
        off_card_id: The card the row was put on from another account
            (``status_seam.is_put_on_a_card``), or ``None``.

    Raises:
        MatchedToABankLine: When a bank line is matched to the payment.
    """
    _take_off(held)
    if off_card_id is None:
        return
    log_event(
        logger, logging.INFO, EVT_CREDIT_UNMARKED, BUSINESS,
        "Transaction taken off a credit card",
        user_id=row.user_id,
        transaction_id=row.id,
        card_account_id=off_card_id,
    )


def payment_ids(row: Transaction) -> list[int]:
    """Return the id of *row*'s payment, by which the writer is told of it, or nothing.

    Asked before an act writes the row's status, since the row's own state is what tells a
    payment from a purchase.

    A payment this same save made has none until it is flushed.  Only then is there a flush:
    a save that corrects a payment writes its row once.

    Args:
        row: The transaction.
    """
    sides = [side for share in row.payments for side in share.event.sides]
    if any(side.id is None for side in sides):
        db.session.flush()
    return [side.id for side in sides]


def record_clearing(row: Transaction, anchor_id: int) -> None:
    """Record WHICH typed balance already had *row*'s payment in it (ruling **R-FL**).

    For the reconcile panel's transaction arm, which writes the link AFTER the settle verb
    returns: the verb is shared with the grid's Mark Paid, which no balance has shown.

    **The payment is on the balance's account.**  The panel offers the rows planned on that
    account and its settle names no tender, so the seam books the payment there too, and
    ``fk_financial_event_sides_in_balance`` holds the link to it.  A row closed from its
    purchases, or at ``$0.00``, has no payment to link: its purchases are ticked by
    themselves, and nothing moved at ``$0.00``.

    Args:
        row: The settled transaction the balance showed.
        anchor_id: The ``account_anchor_history`` row that was being read.
    """
    money_writer.in_balance(payment_ids(row), anchor_id)


def sync_payment(
    row: Transaction,
    held: list[int],
    *,
    day: Optional[SettleDay],
    settlement: Optional[Settlement],
    off_card_id: Optional[int] = None,
) -> None:
    """Record what the act says of *row*'s payment, and when it was closed where it has none.

    Called by ``apply_status_change`` after it has written the row's status, and
    only for a move that starts or ends in the settled band
    (:func:`~app.utils.balance_predicates.touches_settled_band`, which the
    seam asks before it assigns the status).  Three cases, total over what the
    seam calls it for:

    * **out of the band** -- the payment is undone (:func:`_undo_payment`);
    * **in the band with a figure** -- the row is settling, or its figure or
      tender is corrected: one payment carries it (:func:`_pay`), or none at ``$0.00``;
    * **in the band with none** -- an envelope closing on its purchases, which records
      nothing more; a settle-day correction, whose day the
      payment takes; or an identity re-submit, whose day is the payment's own
      and moves nothing (``money_writer.state_bank_day``).

    **In the band, a row holding no payment says the day it was closed, and one holding a
    payment says none** (step#6236): that is what tells the two apart, so it is written by the
    act that has just decided it.

    **The day is the act's, never a copy the row holds** (step#6236, finding#1554):
    what a door stated, else what the payment already says.

    The seam refuses a record beside a non-settled status before it gets here
    (``reject_settlement_without_settled_status``), so *settlement* is
    ``None`` whenever *day* is.

    Args:
        row: The transaction the seam just wrote.
        held: The id of the payment it held before (:func:`payment_ids`), or none.
        day: The day the act leaves the row settled on, or ``None`` when it
            leaves the row out of the settled band.
        settlement: The record the seam was handed for this act, or ``None``.
        off_card_id: The card the row was put on from another
            account (``status_seam.is_put_on_a_card``), which the seam reads
            before it assigns the status: what an undo logs.

    Raises:
        MatchedToABankLine: When a bank line is matched to the payment and the
            act would change what the line says of it.
    """
    if day is None:
        _undo_payment(row, held, off_card_id=off_card_id)
        return
    pays = bool(held)
    if settlement is None:
        money_writer.state_bank_day(dict.fromkeys(held, day))
    elif settlement.amount is not None:
        pays = _pay(row, held, settlement, day)
    row.closed_on = None if pays else day.day
