"""
Shekel Budget App -- Status Seam: the way back from paid, and whether it is open

A paid item's own facts are corrected in place, and its plan -- the amount,
paycheck and due date it was planned at -- stays locked until the payment is
undone (step#6229).  So a page that meets the lock tells the owner to undo
first, and it may say so only where the undo would be accepted.  This module is
the one answer to that, read by the two save doors' refusal
(:func:`locked_edit_refusal`) and by the paid item's own page,
which draws its Undo button only there (``routes._paid_panel``), so no page
sends the owner to an act another door then refuses.

Reads the row, its definition and the row its budget was carried into, and
writes nothing.  The refusals themselves are asked again by the seam's writer
(:func:`._seam.apply_status_change`; a transfer's by
``transfer_service.apply_status_to_all_three``), which is what holds them.  Three
refusals are this module's to raise: a row of a card's own item
(:func:`reject_reopening_a_card_item`), an undo pressed on an item that is
not paid (:func:`reject_an_undo_of_nothing`), and a paid amount corrected to $0.00
where undoing the payment is how to say that nothing moved
(:func:`reject_nothing_moved`).
"""

from collections.abc import Iterable
from enum import StrEnum
from typing import Optional

from app.exceptions import ValidationError
from app.models.ref import Status
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.card_item import CARD_ITEM_WORDS, item_kind_of_row
from app.services.money_moved import Share
from app.services.planned_rows_books import revert_refusal
from app.services.state_machine import PlanFact, edit_is_locked
from app.services.status_seam._record import (
    Settlement,
    card_put_on,
)
from app.services.status_seam._refusals import (
    StatusBearingRow,
    spent_carry_refusal,
)
from app.utils.balance_predicates import is_projected, settled_status_ids
from app.utils.money import ZERO


class UndoAct(StrEnum):
    """What taking a paid item back is called, each in the words of a sentence.

    A member IS its phrase, as it follows "to change it,"; :attr:`button` is
    the same act as its button says it, so a page's button and the refusal
    that sends the owner to it name one act.
    """

    PAYMENT = "undo the payment"
    DEPOSIT = "undo the deposit"
    REOPEN = "reopen the envelope"
    REOPEN_ITEM = "reopen it"

    @property
    def button(self) -> str:
        """The act's button, in the words the owner picked (ruling#6495)."""
        return {
            UndoAct.PAYMENT: "Undo payment",
            UndoAct.DEPOSIT: "Undo deposit",
            UndoAct.REOPEN: "Reopen",
            UndoAct.REOPEN_ITEM: "Reopen",
        }[self]


def undo_act(row: StatusBearingRow) -> UndoAct:
    """Return what taking *row* back from paid is called: "undo the payment", or its like.

    A paid row that holds a payment has it undone, a deposit's where the money
    came in.  An envelope closed from its purchases holds none, so it is
    reopened and its purchases stay (R-BAL375).  **What the row holds decides,
    never its tracking box**: an envelope closed at a typed figure holds a
    payment, and undoing it takes that away.

    **So is a bill closed when nothing was left to pay** (step#6239): it says the day it was
    closed though it holds payments, and those stay.

    Args:
        row: The settled row or transfer, what moved for a row loaded or
            loadable.

    Returns:
        The :class:`UndoAct`.
    """
    if isinstance(row, Transfer):
        return UndoAct.PAYMENT
    if not row.payments:
        if row.tracks_purchases or row.purchases:
            return UndoAct.REOPEN
    elif row.closed_on is not None:
        return UndoAct.REOPEN_ITEM
    return _undo_one(row)


def _undo_one(row: Transaction) -> UndoAct:
    """Return what taking back one payment of *row* is called.

    Args:
        row: The transaction.
    """
    return UndoAct.DEPOSIT if row.is_income else UndoAct.PAYMENT


def reject_an_undo_of_nothing(row: StatusBearingRow) -> None:
    """Refuse an undo pressed on an item that is not paid.

    A page drawn while the item was paid can press it after another tab undid
    or cancelled it.  Without this a cancelled item would come back Projected,
    the one move out of cancelled, through a button that said "Undo payment".

    Args:
        row: The row or transfer pressed.

    Raises:
        ValidationError: When *row* is not settled.  A 400.
    """
    if row.status_id not in settled_status_ids():
        raise ValidationError(
            f"{row.name or 'This transfer'} is {row.status.name.lower()}, so "
            "there is no payment to undo."
        )


def card_item_refusal(row: Transaction) -> Optional[str]:
    """Return why *row* stays paid as a row of a card's own item, or ``None`` for any other.

    An unpaid envelope holds back what is left of its budget, and a redemption
    raises what is left: $25.00 of cash back under a $0.00 row reopened would
    hold $25.00 back again, and the card would owe no less for cash back it has
    paid (step#1038).  A $29.00 fee the card gives back under its Fees item is
    the same (step#1247).  Nothing about the row needs it open: its category is
    filed while it is paid, and each entry under it is corrected or
    deleted there.

    Args:
        row: The settled row.

    Returns:
        The refusal, naming the row, or ``None``.
    """
    kind = item_kind_of_row(row)
    if kind is None:
        return None
    words = CARD_ITEM_WORDS[kind]
    return (
        f"{row.name} {words.lists} {words.money} your card has already "
        f"{words.done}, so it stays paid. To correct or remove a "
        f"{words.entry}, edit or delete it in the list under the row."
    )


def reject_reopening_a_card_item(row: Transaction, new_status_id: int) -> None:
    """Refuse to take a row of a card's own item out of paid (step#1038).

    :func:`card_item_refusal` says why and in what words.  Asked by the seam's
    writer ahead of any mutation, so every door that would undo a payment
    meets it; the popover's save alone asked it until task#6501.

    Args:
        row: The row whose status is about to change, not yet changed.
        new_status_id: The ``ref.statuses.id`` it is moving to.

    Raises:
        ValidationError: When *row* is a settled row of a card's own item
            leaving the settled band.  A 400.
    """
    if (
        row.status_id not in settled_status_ids()
        or new_status_id in settled_status_ids()
    ):
        return
    refusal = card_item_refusal(row)
    if refusal is not None:
        raise ValidationError(refusal)


def undo_refusal(row: StatusBearingRow) -> Optional[str]:
    """Return why *row*'s payment may not be undone, or ``None`` when it may.

    The three the doors hold, in the order they ask them: a row of a card's
    own item stays paid (:func:`card_item_refusal`), a repeating item due on or
    before its account's opening may not be planned as unpaid
    (``planned_rows_books.revert_refusal``, rulings **R-PC97** and
    **R-PC99**), and an envelope whose leftover was carried into one already
    paid waits for that one (:func:`~._refusals.spent_carry_refusal`,
    **ruling#3977**).  A transfer carries nothing and is no card's item.

    Args:
        row: The settled row or transfer.

    Returns:
        The first refusal's sentence, which names what to do where anything
        can be done, or ``None``.

    Raises:
        AmountUnresolvable: From :func:`~._refusals.spent_carry_refusal`.
        UnsupportedStateError: From :func:`~._refusals.spent_carry_refusal`.
    """
    if isinstance(row, Transfer):
        return revert_refusal(row)
    return (
        card_item_refusal(row) or revert_refusal(row) or spent_carry_refusal(row)
    )


def _why_not_zero(row: Transaction, payment: Share) -> Optional[tuple[str, str, str]]:
    """Return why *payment* cannot be corrected to $0.00, or ``None`` where it can.

    Three facts are the payment's alone, and $0.00 books no payment, so they would go with it.
    The fourth is that the row is open.

    **It is on a card from another account** (task#5095): with it gone the
    row's money is its own account's again.  Worked, checking at $1,000.00: an $80.00 row
    put on the Visa, corrected to $0.00 and then to $80.00, left checking $920.00 and the
    Visa owing $0.00, where the money went on the Visa (checking $1,000.00, the Visa owing
    $80.00).  A bill that lives on the card may still record $0.00: its next figure is the
    card's as before.

    **It is ticked in a balance he typed** (step#6236's Decision): money that
    balance already had cannot have been nothing.  Worked, checking opened with $1,000.00
    and $960.00 typed for Jan 5 with a $40.00 bill ticked in it, its bank line on Jan 7:
    corrected to $0.00 and then to $40.00, the bill was ticked in nothing, and the page said
    the bank had $40.00 less than the records.

    **The bill holds another payment** (step#6239): the money would come back and the bill
    stay paid, where taking a payment back opens it.  Worked, a $120.00 bill paid $70.00 and
    $50.00, the $50.00 corrected to $0.00: paid, and $50.00 of it owed to nobody.

    **The bill is not paid yet** (step#6239): $0.00 closes a paid one at nothing, and would
    leave an open one as if it had never been paid toward, which is what the undo says.

    step#1041 refuses $0.00 for every payment, and ends this.

    Args:
        row: The transaction.
        payment: The one of its payments being corrected.

    Returns:
        ``(where it is, what is so if no money moved, what to do if it did)``, each in the
        words of :func:`reject_nothing_moved`'s sentence.
    """
    card = card_put_on(row, payment)
    if card is not None:
        return f"is on {card.name}", "nothing went on the card", "something did, type what it cost"
    moved = ("no money moved", "it did, type what it was")
    if payment.side.balance_id is not None:
        return ("is ticked in a balance you typed", *moved)
    if len(row.payments) > 1:
        return (f"holds another {'deposit' if row.is_income else 'payment'}", *moved)
    if is_projected(row):
        return (f"is not {'received' if row.is_income else 'paid'} yet", *moved)
    return None


def reject_nothing_moved(
    row: Transaction, settlement: Optional[Settlement], payment: Optional[Share],
) -> None:
    """Refuse a record of $0.00 where :func:`_why_not_zero` says so, and say what to do.

    A payment that did not happen is taken back by the act that says so, in the words its
    button says (:func:`_undo_one`).  Where that act would be refused (:func:`undo_refusal`)
    the page draws no button for it, so the delete is named, with why.

    Args:
        row: The row being written, its status not yet changed, what moved for it
            loaded or loadable.
        settlement: The record this call writes, or ``None``.
        payment: The payment it corrects, or ``None``: a row holding none has none to lose.

    Raises:
        ValidationError: When *settlement* states $0.00 and it is refused.  A 400:
            reachable from the popover's "Amount paid" box.
        AmountUnresolvable: From :func:`undo_refusal`.
        UnsupportedStateError: From :func:`undo_refusal`.
    """
    if payment is None or settlement is None or settlement.amount != ZERO:
        return
    why = _why_not_zero(row, payment)
    if why is None:
        return
    where, nothing, something = why
    # What may keep a paid row from being opened keeps nothing from an open one.
    closed = None if is_projected(row) else undo_refusal(row)
    way = _undo_one(row) if closed is None else "delete the item"
    said = (
        f"{row.name} {where}, so its amount cannot be $0.00. "
        f"If {nothing}, {way}; if {something}."
    )
    raise ValidationError(said if closed is None else f"{said} It cannot be undone now. {closed}")


def locked_edit_refusal(
    row: StatusBearingRow, new_status: Optional[Status],
    edited: Iterable[PlanFact],
) -> Optional[str]:
    """Return what a save naming *edited* on *row* is told, or ``None`` when it may go on.

    The finalised-row lock's one refusal (``state_machine.edit_is_locked``),
    asked by the two save doors.  It names the facts the save tried to change
    and no other, because the way to change them is said beside them and holds
    for those alone: a repeating item's due date is its definition's, paid or
    not, and its door refuses that first.  A paid row is told to undo first
    where the undo would be accepted, and otherwise why it would not be
    (:func:`undo_refusal`); a cancelled one the same of its cancel
    (``planned_rows_books.revert_refusal``, the one refusal it can meet: it
    holds no payment and carried nothing).

    Args:
        row: The row or transfer being saved, its status loaded, before any
            field is written.
        new_status: The status the save asks for, or ``None`` when it changes
            none.
        edited: The plan's facts the save names, in the order they are said.

    Returns:
        The refusal, or ``None`` when none of *edited* is locked.

    Raises:
        AmountUnresolvable: From :func:`undo_refusal`.
        UnsupportedStateError: From :func:`undo_refusal`.
    """
    facts = [
        fact.value for fact in edited
        if edit_is_locked(row.status, new_status, fact)
    ]
    if not facts:
        return None
    named = facts[0] if len(facts) == 1 else (
        f"{', '.join(facts[:-1])} and {facts[-1]}"
    )
    them, are = ("it", "is") if len(facts) == 1 else ("them", "are")
    if row.status_id in settled_status_ids():
        way = undo_refusal(row) or f"To change {them}, {undo_act(row)} first."
    else:
        way = revert_refusal(row) or f"To change {them}, undo the cancel first."
    return (
        f"{row.name or 'This transfer'} is {row.status.name.lower()}, so its "
        f"{named} {are} "
        f"locked. {way}"
    )
