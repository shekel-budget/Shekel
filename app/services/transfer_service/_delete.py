"""
Shekel Budget App -- Transfer Service: the DELETE verb

Removing a transfer for good.  Hiding one with its archived item is another act, which
takes nothing off the books (:func:`~app.services.transfer_service.hide_transfer`).

The ORDER inside is the whole of the module: every record the pair holds
goes off the books through the one removal act -- out of its matches, then
deleted -- and is flushed before the transfer goes, because the side keys are
NO ACTION and a transfer still holding a record refuses its own delete.

Flask-isolated like the rest of the package: plain data in, ORM rows out, no
``request`` / ``session`` imports.  Flushes; does NOT commit.
"""

import logging

from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.models.transfer import Transfer
from app.services import (
    money_writer,
    transfer_legs,
)
from app.services.deleted_occurrences import remember
from app.services.match_press import Press
from app.services.transfer_service._validation import _get_transfer_or_raise
from app.utils.log_events import (
    BUSINESS,
    EVT_TRANSFER_HARD_DELETED,
    log_event,
)

logger = logging.getLogger(__name__)


def delete_a_month(transfer_id: int, user_id: int) -> None:
    """Delete one month of a repeating transfer, which its item remembers (step#5217).

    The owner's own delete, and the twin of a repeating bill's
    (:func:`app.services.transaction_service.delete_transaction`): its sides' payments leave
    the books, no later save or paycheck plans the month again
    (:mod:`app.services.deleted_occurrences`), and the row goes.  Every other removal of a
    transfer, the maintain pass's among them, is :func:`delete_transfer`'s and records
    nothing.

    Args:
        transfer_id: The transfer, of an item that repeats and not hidden by its archive.
        user_id: The expected owner (defense-in-depth).

    Raises:
        NotFoundError: The transfer does not exist, is hidden, or is another owner's.
        ValidationError: See :func:`delete_transfer`; the caller's rollback takes the record
            back with the rest.
    """
    remember(_get_transfer_or_raise(transfer_id, user_id))
    delete_transfer(transfer_id, user_id)


def delete_transfer(transfer_id: int, user_id: int, *, press: Press | None = None) -> None:
    """Delete a transfer, its sides' payments with it.

    Args:
        transfer_id: The primary key of the transfer to delete, one its item's archive hid
            among them: an un-archive removes those not owed.
        user_id:     The expected owner (defense-in-depth).
        press:       The save's press over the bank lines the door's page
                     named before the delete, or ``None``
                     (rulings R-CC127, R-CC135, R-BAL229).  Every caller
                     passes the default, ``None``: no page captions this
                     delete, and they reach only a pair holding no payment
                     (ruling R-CC65), save a hand-built request to the
                     instance DELETE no template renders -- refused if it
                     would free a line.

    Raises:
        NotFoundError: If the transfer does not exist or does not
            belong to user_id.
    """
    xfer = _get_transfer_or_raise(transfer_id, user_id, allow_deleted=True)

    # ── Statement matches (developer ruling 2026-08-25, bank_import:X-gb) ──
    # A payment a bank line was matched to stops existing when its transfer
    # is deleted, so an act it was the last app row of is withdrawn and that
    # line is unexplained again.  Through the ONE act that takes a movement off
    # the books (plan step ``credit_card:CC-5-4a-3``, ruling **R-CC54**): both
    # sides' records out of their matches and deleted -- and FLUSHED before the
    # transfer goes.  Since plan step ``balance:X-bi-6-4d-2`` the records hang
    # off the TRANSFER by side keys that are NO ACTION (ruling **R-CC64**), so
    # a transfer still holding one REFUSES its own delete, and an order that
    # went wrong here would fail loud rather than cascade.  A matched record frees
    # its line only where the press NAMED it, else nothing saves (ruling
    # **R-BAL229**): no page captions this delete today, so a matched record
    # refuses it.
    #
    # **Which movements go is asked of ``transfer_legs``** (leaf
    # ``balance:X-bi-6-4d-1``): every record either side of the transfer
    # holds by its side key -- the scope the side keys, NO ACTION on delete,
    # would refuse the delete for -- through the one join.  In movement-id
    # order, so the act walks them deterministically.
    held = (
        transfer_legs.held_transfer_entries(Transfer.id == transfer_id)
        .order_by(TransactionEntry.id)
        .all()
    )
    money_writer.remove(
        [record.id for record in held], user_id,
        because=money_writer.LEFT_THE_BOOKS, press=press,
        # The transfer goes, so an act's record that it
        # made this transfer (task#5267) is not reported as kept.
        plans_leaving=[xfer],
    )
    db.session.flush()

    # The loan a deleted payment leaves owes it nothing: the loan's walk reads
    # its payment set as the transfers INTO it, as they stand, so the later
    # payments' splits and any true-up it moved are worked out again on the
    # next read.
    db.session.delete(xfer)
    db.session.flush()
    log_event(
        logger, logging.INFO, EVT_TRANSFER_HARD_DELETED, BUSINESS,
        "Transfer hard-deleted",
        user_id=user_id,
        transfer_id=transfer_id,
    )
