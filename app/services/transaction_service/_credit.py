"""
Shekel Budget App -- Transaction Service: what pressing CREDIT means.

**Credit puts the row on the card** (ruling#2887 and ruling#2888, developer
2026-11-04; the trace on task#2890).  Credit stays as the way the owner says a
purchase went on the card, and what the card arc adds is the card itself: the
row's money moves ON the card from the row's own date, so the card owes it,
on that date's statement and due on that statement's due date, and checking
pays it later through the card's payoff row.  A Credit press is therefore the
settle verb with the card as its tender (:func:`._settle.settle_onto_card`,
the verb's entry for a card, gated by Credit's own act), on the row's own day,
and it writes no CC Payback row.  The payback was the
cheat's spelling of "checking pays this next paycheck" from before the card
was an account (``credit_workflow.mark_as_credit`` wrote one until this task),
and two spellings of one payment would pay the card twice.

**Stored as Paid with its movement on the card, drawn as Credit** (decided
under R-BAL207 in the trace, and graded there).  The movement's account is
the fact's one home: a row whose payment is on a card IS a purchase on the
card, whatever its status column says.  The alternative, a status Credit
holding the movement, lost the money: Credit was outside the settled band
every balance predicate reads, so the card's fold dropped the purchase and
read $800 short (review B, ``cash_ledger._cash_leg``), and teaching those
predicates a further settled status would state the fact twice.

**Undo payment takes the row off the card** (:mod:`._undo`; "Undo CC", a verb
of this module, until task#6502): the row is planned on its own account again,
so a later Paid leaves checking and a later Credit puts it back on the card.

**The press says its day and asks which card** (task#3056).  The
popover shows the day ``._card_day.credit_day`` gives and lets the owner type
the real one, and asks which card when the owner has two or more; it reads
``movement_account.credit_cards`` for the choice.  The day is a leaf of its own
since task#3234, because Paid onto a card dates a row by it too
(ruling#3225), and on a bill that lives on a card Credit means another
card (:func:`credit_offered`).

**The C key and the palette open the popover where the press needs what only it asks**
(task#3114, ruling#3112).  They post no card and no day, so with no card, or
two or more, they open the popover; on a bill that lives on the owner's only
card Credit is not offered, so they do nothing; on every other row they press
at once (:func:`credit_opens_the_popover_by_key`).
Which rows offer Credit at all is :func:`credit_offered`, read by the popover
and the cell alike.

**Credit is no status** since step#1034 put the old Credit rows on the card
(ruling#5552) and took it out of ``ref.statuses`` (ruling#5810), so the undo
that deleted such a row's CC Payback went with them.

Architecture: no Flask imports; reads the row, the owner's cards and the day
``._card_day`` gives; mutates through the settle verb only; does not commit.
"""

from __future__ import annotations

import logging
from collections.abc import Hashable, Iterable
from datetime import date

from app.exceptions import ValidationError
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.account_projection import is_revolving
from app.services.cash_ledger import reject_movement_before_books_open
from app.services.movement_account import OwnerAccounts, credit_cards, the_card
from app.services.settle_day import recorded_settle_day
from app.services.status_seam import (
    card_paid_on,
    covering_movement_of,
    settle_day_for_status,
)
from app.services.transaction_service._card_day import (
    credit_settle_day,
    past_the_opening,
)
from app.services.transaction_service._settle import settle_onto_card
from app.services.transaction_service._status_rules import settled_status_id
from app.services.transfer_legs import PlanItem, TransferLeg, cell_key
from app.utils.balance_predicates import is_projected
from app.utils.log_events import BUSINESS, EVT_CREDIT_MARKED, log_event

logger = logging.getLogger(__name__)


def mark_as_credit(
    txn: Transaction, *, card_account_id: int | None = None,
    day: date | None = None,
) -> None:
    """Put *txn* on a credit card: settle it with its money moved on the card.

    The row settles through the ONE settle verb with the card as its tender
    (:func:`._settle.settle_onto_card`: the card is gated here, by
    ``movement_account.the_card``, and not by "Paid from"'s gate, which
    refuses a card, task#3232), on the day the owner typed, else
    the day ``._card_day.credit_day`` gives it, so it records one covering movement
    on the card carrying the row's figure.

    Refused, before anything is written: an income row (nothing is bought
    with a paycheck), a row whose purchases are tracked (its purchases each
    name their own account, so Credit is per purchase), and a row that is
    not Projected (a stale press on a row another tab settled or cancelled).
    A row already on a card is a press already made, so a double click
    changes nothing, and one naming another card or day than the row records
    is refused, naming where to correct it (:func:`_reject_another_card_or_day`).
    A day the owner typed over the one the popover showed is bounded as every
    typed settle day is, by ``status_seam.settle_day_for_status``: not before
    the owner's schedule starts (ruling **R-EL**, a door rule the settle verb
    does not hold).  The day the popover showed, posted back untouched, is the
    press's own and is not bounded there, so a row dated before the schedule
    goes on the card on its date as an unnamed press puts it.  The settle verb
    adds its own refusals: a deleted row, a day that has not come (ruling
    **R-EJ**), a figure it cannot price.  A day on or before the card's books
    open (S11 of the trace) is refused here first, with the way past it
    (``._card_day.past_the_opening``).  A row whose settle
    records $0.00 is refused
    after it, because nothing moved on the card, so the row would be Paid
    and drawn so rather than Credit; the door's rollback undoes the settle.

    Args:
        txn: The row pressed, already proven the caller's by the door.  A
            companion's press never reaches here: the door is the owner's
            (review J).
        card_account_id: The card the owner named, or ``None`` when the press
            named none (``movement_account.the_card``).
        day: The day under the popover's "Money moved on" box
            (task#3056), or ``None`` when the press named none: then
            ``._card_day.credit_day``.  Entered either way, as the press is the
            owner's statement that the money went on the card.

    Raises:
        ValidationError: On the refusals above, or when no card or more than
            one could be the one meant (``movement_account.the_card``).  The settle
            verb's own refusals leave nothing written; the $0.00 one leaves
            the settle for the caller's rollback.
        NotFoundError: When *card_account_id* is not an account of the
            row's owner (one answer for "not found" and "not yours").
    """
    if txn.is_income:
        raise ValidationError("Cannot mark income as credit.")
    if txn.tracks_purchases:
        raise ValidationError(
            "This transaction uses individual purchase tracking. "
            "Mark individual entries as credit instead of the whole transaction."
        )
    card_on = card_paid_on(txn)
    if card_on is not None:
        _reject_another_card_or_day(txn, card_on, card_account_id, day)
        return
    if not is_projected(txn):
        raise ValidationError(
            f"Cannot mark a '{txn.status.name}' transaction as credit. "
            "Only projected transactions can be marked as credit."
        )
    card = the_card(txn, card_account_id, what=txn.name, again="press Credit")
    settle_day = credit_settle_day(txn)
    if day is not None and day != settle_day.day:
        settle_day = settle_day_for_status(
            txn.user_id, settled_status_id(txn), day, recorded_settle_day(txn),
        )
    reject_movement_before_books_open(
        card.id, settle_day.day,
        remedy=past_the_opening(txn, card, act="press Credit"),
    )
    settle_onto_card(txn, card, settle_day=settle_day)
    movement = covering_movement_of(txn)
    if movement is None:
        raise ValidationError(
            f"{txn.name} is $0.00, so there is nothing to put on the card: "
            "set what it cost, then press Credit again."
        )
    log_event(
        logger, logging.INFO, EVT_CREDIT_MARKED, BUSINESS,
        "Transaction put on a credit card",
        user_id=txn.user_id,
        transaction_id=txn.id,
        card_account_id=card.id,
        settled_on=txn.settled_on.isoformat(),
        amount=str(movement.amount),
    )


def _reject_another_card_or_day(
    txn: Transaction, card_on: Account, card_account_id: int | None,
    day: date | None,
) -> None:
    """Refuse a Credit press on a row already on a card that asks for something else.

    task#5095.  A press on a row already on the card changes
    nothing, which is right for the same press made twice, and answered a
    press naming the Amex on a row on the Visa the same way: 200, the row
    still on the Visa and nothing said.  A press naming no card and no day
    (the C key's) names nothing that differs.

    Only the card and day the row records are named in the sentence, never the
    posted card, which nothing here has checked is the owner's.

    Args:
        txn: The row pressed, Paid on *card_on*.
        card_on: The card its payment is on (``status_seam.card_paid_on``).
        card_account_id: The card the press named, or ``None``.
        day: The day the press named, or ``None``.

    Raises:
        ValidationError: When the press names another card than *card_on*, or
            another day than the payment's.  A 400 at the route.
    """
    if card_account_id in (None, card_on.id) and day in (None, txn.settled_on):
        return
    raise ValidationError(
        f"{txn.name} is already on {card_on.name}, dated "
        f"{txn.settled_on.isoformat()}. To put it on another card or another "
        'day, change "Paid from" or "Money moved on" on it.'
    )


def credit_offered(txn: Transaction, cards: tuple[Account, ...]) -> bool:
    """Return whether Credit is offered on *txn*: the popover's button, the C key, the palette.

    **The one predicate for "can this row be put on the card from the grid"**
    (task#3114): a Projected expense whose purchases are not
    tracked.  An income row buys nothing, a row tracking its purchases names
    each purchase's account instead (Credit is per purchase there), and a row
    that is not Projected is settled or cancelled.  Keyed on the STORED
    status, so a row already on the card (stored Paid, drawn Credit,
    task#3054) does not offer it.  :func:`mark_as_credit` refuses an income
    row, a row tracking its purchases and a row that is not Projected in words
    at the door, each with its own reason; a press on a row already on the
    card it lets through as changing nothing.  The
    popover's template and the cell's each spelled this predicate until this
    task; both now draw the route's answer.

    **Not on a bill that lives on the owner's only card**
    (task#3234, ruling#3225): Paid with its card picked records that it
    went on that card, so Credit there means ANOTHER card, and with none
    there is nothing for it to do (*cards* is empty:
    ``movement_account.credit_cards`` leaves out the row's own account).
    With no card at all a row on checking still offers it, drawn disabled
    beside the ask to add one.  A press on such a bill anyway is refused in
    words (``movement_account.the_card``).

    Args:
        txn: The row, its ``account`` loaded (a joined load).
        cards: What ``movement_account.credit_cards`` answered for it.

    Returns:
        ``True`` when Credit is offered.
    """
    return (
        txn.is_expense and is_projected(txn) and not txn.tracks_purchases
        and (len(cards) > 0 or not is_revolving(txn.account))
    )


def credit_opens_the_popover_by_key(
    items: Iterable[PlanItem], owner: OwnerAccounts,
) -> dict[Hashable, bool | None]:
    """Return what the C key and the palette's Credit do on each of *items*, by cell key.

    **The one answer to "press at once, or open the popover"**
    (task#3114, ruling#3112, Josh 2026-11-09: "Open the popover").  A
    press from the C key or the palette posts no card and no day, so the door
    reads the row's own day and its one card (``movement_account.the_card``).
    They open the popover where the press needs what only the popover asks:
    with no card it asks for one to be added, with two or more it asks which
    (``movement_account.credit_cards``).  On every other row they press at
    once, as the ruling says, a $0.00 row among them: the door refuses that
    press in words (:func:`mark_as_credit`), the sentence the popover prints
    beside its disabled Credit.

    The ruling named a third case, a press that unmatches a bank line.  Only a
    row set back to Projected with its payment kept made one, and an undo
    takes the payment away now (step#6229).

    **Both surfaces that draw the grid's cell publish this map** (the grid
    page and ``routes/_render_helpers.render_transaction_cell``), so a cell
    stamps the same answer on the page and in the fragment a click swaps in;
    the cell INDEXES it, so a surface that forgets to publish it raises rather
    than stamping no Credit (the rule ``due_captions`` states).

    Args:
        items: The items being drawn, rows and transfer sides.
        owner: The rows' OWNER's ``movement_account.OwnerAccounts``, as
            ``movement_account.credit_cards`` takes them.

    Returns:
        One entry per item, keyed by ``transfer_legs.cell_key``: ``None``
        where Credit is not offered (a transfer side, whose status machine has
        no Credit, or :func:`credit_offered` false); ``True`` where the C key
        and the palette open the popover; ``False`` where they put the row on
        the card at once.
    """
    answers: dict[Hashable, bool | None] = {}
    for item in items:
        key = cell_key(item)
        if isinstance(item, TransferLeg):
            answers[key] = None
            continue
        cards = credit_cards(item, owner)
        answers[key] = (
            len(cards) != 1 if credit_offered(item, cards) else None
        )
    return answers
