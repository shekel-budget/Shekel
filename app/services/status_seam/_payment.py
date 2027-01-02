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

**The payment says that it is one** (:attr:`app.models.financial_event.EventShare.is_purchase`,
a Decision on step#6239), and a row paid with none says the day it was closed.  That day is
written by the act that knows whether it paid (:func:`_close`).

**A bill can hold several payments** (step#6239).  A settle records one more, for what remained,
and touches none of the others; a correction and an undo are each about one of them
(:func:`~._record.payment_meant`), and the others stay as they were.

**A payment can be recorded without finishing the bill** (:func:`_record`, step#6239): the act
says which by the status it names, and the rest stays to come.

**And beside the one that finished it** (step#8039): a bill the bank took in two charges is Paid
by the first, and the second is one more payment of it.  Nothing else of the bill is written, so
taking that payment off again leaves it as it stood.

**Taking a payment back opens the row** (a Decision on step#6239, under
ruling#2030: "Undo payment" removes that payment and its figure and reopens the bill): the money
did not move, so the bill is not paid, and what it owes is to come again.  A purchase is not a
payment and stays (ruling **R-BAL375**): an envelope closed from its purchases reopens
with them.  So do the payments of a bill that was closed with nothing left to pay.

**A purchase takes the place of the amount an envelope was closed at**
(:func:`give_way_to_purchases`, ruling#7829): the envelope stays closed, on its purchases.

**Three acts take a payment off** (:func:`_take_off` for an undo and for that, and a correction
to ``$0.00``), each through the ONE act that does (``money_writer.remove``, ruling
**R-CC54**), which refuses one a bank line is matched to (**ruling#563**).

**It books on the TENDER** (plan step ``credit_card:CC-5-3``, rulings **R-CC15** and
**R-CC42**): the account the :class:`~app.services.status_seam._record.Settlement` names when
the door named one -- the card, for a bill the owner charged to it -- else the row's own for a
new payment, and the account it is on for one being corrected.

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
from app.services.money_moved import Share, payments_of
from app.services.settle_day import SettleDay
from app.services.status_seam._record import (
    Settlement,
    booked_tender_id,
    card_put_on,
    closed_at_one_amount,
    day_on_record,
)
from app.utils.balance_predicates import is_projected
from app.utils.log_events import BUSINESS, EVT_CREDIT_UNMARKED, log_event

logger = logging.getLogger(__name__)


def write_payment(
    row: Transaction, payment: Optional[Share], settlement: Optional[Settlement],
    day: Optional[SettleDay],
) -> Optional[money_writer.Recorded]:
    """Write what an act says of *row*'s money, once the row says what it is after it.

    Five cases, total over what the seam calls it for:

    * **no day** -- the money did not move: the payment the act is about is taken back
      (:func:`_take_off`), or none where the row was closed with none to take;
    * **about one the row holds** -- that one is corrected (:func:`_correct`), the row paid or
      open;
    * **about none, the row paid** -- it is settling, or was closed with none (:func:`_close`);
    * **about none, the row open** -- a payment of part of it (:func:`_record`, step#6239);
    * **a further one** (:attr:`~._record.Settlement.further`) -- a payment beside those the
      row holds, whatever it says it is (:func:`_record`, step#8039).

    The seam gives a day to every act that states a record, so *settlement* is ``None``
    whenever *day* is.

    Args:
        row: The transaction, its status already written.
        payment: The one the act is about (:func:`~._record.payment_meant`), or ``None``.
        settlement: The record the act states, or ``None``.
        day: The day the act leaves the money, or the closing, on; ``None`` where it says no
            money moved.

    Returns:
        The payment recorded, or ``None``.

    Raises:
        MatchedToABankLine: When a bank line is matched to *payment* and the act would change
            what the line says of it.
        ValidationError: When *day* is on or before the opening of the account it moved on.
    """
    if day is None:
        if payment is not None:
            _take_off(row, [payment])
        return None
    if payment is not None:
        _correct(row, payment, settlement, day)
        return None
    further = settlement is not None and settlement.further
    return (_record if further or is_projected(row) else _close)(row, settlement, day)


def _close(
    row: Transaction, settlement: Optional[Settlement], day: SettleDay,
) -> Optional[money_writer.Recorded]:
    """Close *row* on *day*: record the payment that finished it, or say the day it was closed.

    A row that is settling, or one closed with no payment that is given a figure, or another
    day, since.

    **A ``$0.00`` settlement records NO payment**: a movement of nothing is not one
    (``ck_financial_event_shares_amount_real_nonzero``).  Reachable: a bill budgeted at
    ``$0.00`` marked paid, one with nothing left to pay, or a typed
    ``$0.00`` on the panel or the popover (both schemas admit it).  So does one whose purchases
    state the figure.

    **In the band, a row no payment finished says the day it was closed, and one a payment
    finished says none** (step#6236): that payment's own day is the day.  What the row held
    before is not asked: a bill paid ``$120.00`` of ``$120.00`` and marked Paid later says the
    later day, and keeps its payment (a Decision on step#6239).

    **A payment made on a row that was closed with none starts clean** (step#6236): it is
    dated the day the act gives it and no typed balance is said to have it, as after
    an undo and a new Paid.  A bill's own tick is never lost so: a payment ticked in a
    balance is not corrected to ``$0.00`` (:func:`~._way_back.reject_nothing_moved`).
    **An envelope ticked closed on its purchases hands nothing on**, since closing it did
    not say the balance had its money: each purchase is ticked by itself.  Worked, a
    high-yield account opened with $1,000.00: an envelope closed on the $1,000.00 typed for
    Jan 5, its $40.00 purchase left unticked, then emptied and given $40.00, the bank's line
    Jan 7.  $960.00 from Jan 7; handed the tick, it read $1,000.00.

    Args:
        row: The row, its status already written.
        settlement: What moved and where; ``None`` for the day alone.
        day: The day it was closed, and how that is known.

    Returns:
        The payment recorded, or ``None``.

    Raises:
        ValidationError: When *day* is on or before the opening of the account it moved on.
    """
    if settlement is None or not settlement.amount:
        row.closed_on = day.day
        return None
    row.closed_on = None
    return _record(row, settlement, day)


def _record(row: Transaction, settlement: Settlement, day: SettleDay) -> money_writer.Recorded:
    """Record one payment of *row*, whether or not it is the one that finishes it.

    **A new payment of a tax return's keeps what the return was estimated to come to**
    (:func:`_refund_estimated`, step#7648), and a correction leaves what it kept.  So a refund
    closed at ``$0.00`` and later given its real figure keeps one too.

    Args:
        row: The row, its status already written.
        settlement: What moved and where, its figure not ``$0.00``.
        day: The day it moved, and how that is known.

    Returns:
        The payment recorded.

    Raises:
        ValidationError: When *day* is on or before the opening of the account it moved on.
    """
    return money_writer.record(
        row, [money_writer.NewSide(booked_tender_id(row, settlement.account_id), day)],
        # By the owner, whose row it is: the seam records it on their behalf.
        money_writer.NewEvent(
            settlement.amount, by_user_id=row.user_id, is_purchase=False, name=row.name,
            refund_estimated=_refund_estimated(row),
        ),
    )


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


def _correct(
    row: Transaction, payment: Share, settlement: Optional[Settlement], day: SettleDay,
) -> None:
    """Correct one payment *row* holds, paid or open: its day, its figure, its account.

    The id survives, so a match or a log line that named it still names it, and the plan's name
    is written as it reads now.

    **Only a NAMED tender moves a payment**, and it moves first, checked against the day the
    act leaves it with, which it is given last: a payment dated before
    the card's opening is refused, and one corrected in one Save to the day after
    AND the card is not refused for the day it is leaving (the review of plan step
    ``CC-5-3``).

    **Corrected to ``$0.00`` it goes**, and the row, which stays paid, says the day it was
    closed.  The day is written first: a paid row is never without both.
    :func:`~._way_back.reject_nothing_moved` has refused it already where that would lose
    something.

    Args:
        row: The row, its status already written.
        payment: The one corrected.
        settlement: What moved and where; ``None`` for the day alone.
        day: The day the act leaves the payment with.

    Raises:
        MatchedToABankLine: When a bank line is matched to the payment and this
            would change its figure, its account or its day, or take it away.
        ValidationError: When *day* is on or before its account's opening.
    """
    payment_id = payment.side.id
    if settlement is not None and settlement.amount is not None:
        if not settlement.amount:
            if row.closed_on is None:
                row.closed_on = day.day
            money_writer.remove([payment_id])
            return
        if settlement.account_id is not None:
            money_writer.move_account(payment_id, settlement.account_id, day=day.day)
        money_writer.edit(payment_id, amount=settlement.amount, name=row.name)
    money_writer.state_bank_day({payment_id: day})


def give_way_to_purchases(row: Transaction) -> None:
    """Take off the amount envelope *row* was closed at, for the first purchase about to join it.

    **The purchase takes the amount's place** (ruling#7829), and the envelope stays closed.
    Worked: Gas is closed at ``$80.00``, and ``$41.25`` at a pump is added since.  Gas is
    ``$41.25``, where ``$121.25`` would count one tank twice.  It says the day it was closed
    now, and that is the day the amount moved.

    **Nothing for a row that is open, or lists a purchase already**
    (:func:`~._record.closed_at_one_amount`): what it holds stays, and the purchase joins it.

    What goes with the amount is what goes with an undone one: the account it was paid from,
    since the purchase names its own, and a tick in a balance he typed.

    Args:
        row: The envelope, already proven to take a purchase, what moved for it loaded or
            loadable.

    Raises:
        MatchedToABankLine: When a bank line is matched to the amount.
    """
    if not closed_at_one_amount(row):
        return
    # The day first: a paid row is never without both.
    row.closed_on = day_on_record(row).day
    _take_off(row, payments_of(row))


def _take_off(row: Transaction, payments: list[Share]) -> None:
    """Take these payments of *row* off the books, whichever account each is on.

    What becomes of the row is the caller's, already written: open, for one undone
    (**Undo payment**, step#6229, ruling#2030, and every door that takes a row out of the
    band), since the money did not move.

    **A row taken off a credit card is logged here** (``credit_unmarked``,
    naming the card), the one place every such door reaches.

    Args:
        row: The transaction, its status and day already written.
        payments: The ones that go.

    Raises:
        MatchedToABankLine: When a bank line is matched to one of them.
    """
    off_cards = [card_put_on(row, payment) for payment in payments]
    money_writer.remove([payment.side.id for payment in payments])
    for card in off_cards:
        if card is not None:
            log_event(
                logger, logging.INFO, EVT_CREDIT_UNMARKED, BUSINESS,
                "Transaction taken off a credit card",
                user_id=row.user_id,
                transaction_id=row.id,
                card_account_id=card.id,
            )


def give_new_payments_ids(row: Transaction) -> None:
    """Save the payments of *row* this same save made, which have no id until then.

    An act names a payment by its id, and so does the writer that is told of it.  Only then is
    there a flush: a save that corrects a payment writes its row once.

    Args:
        row: The transaction.
    """
    if any(side.id is None for share in row.payments for side in share.event.sides):
        db.session.flush()


def record_clearing(payment: Optional[money_writer.Recorded], anchor_id: int) -> None:
    """Record WHICH typed balance already had a payment just recorded in it (ruling **R-FL**).

    For the reconcile panel's transaction arm, which writes the link AFTER the settle verb
    returns: the verb is shared with the grid's Mark Paid, which no balance has shown.

    **The new payment alone** (step#6239): a bill paid ``$70.00`` weeks ago and ticked now for
    the ``$50.00`` left was shown one payment in this balance, not two.

    **It is on the balance's account.**  The panel offers the rows planned on that
    account and its settle names no tender, so the seam books the payment there too, and
    ``fk_financial_event_sides_in_balance`` holds the link to it.  A row closed from its
    purchases, or at ``$0.00``, records no payment to link: its purchases are ticked by
    themselves, and nothing moved at ``$0.00``.

    Args:
        payment: What the settle recorded (``transaction_service.settle_transaction``), or
            ``None``.
        anchor_id: The ``account_anchor_history`` row that was being read.
    """
    if payment is None:
        return
    db.session.flush()
    money_writer.in_balance(payment.side_ids, anchor_id)
