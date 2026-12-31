"""
Shekel Budget App -- Transfer Service: the UNDO verb

"This transfer's payment did not happen, or is to be made again": the transfer
goes back to Projected, both sides' payment records go with it, and its settled
figure is released (step#6229).  The twin of ``transaction_service.undo_payment``,
and named for the reason :func:`~._update.settle_transfer` is: a door that means
only this says so, rather than assembling a ``status_id`` that an unpaid
transfer would accept too.

**What he said of a balance outlasts the payment** (:func:`said_not_in`): that its money was
not in one is true of the transfer paid or not, so an undo keeps it, and whoever offers an
undo as putting everything back asks first whether it was said since.

Flask-isolated: plain data in, no ``request`` / ``session`` imports.  Flushes;
does NOT commit.
"""

from typing import NamedTuple

from app import ref_cache
from app.enums import StatusEnum
from app.models.transfer import Transfer
from app.services.status_seam import reject_an_undo_of_nothing
from app.services.transfer_legs import transfer_sides
from app.services.transfer_service._open_drop import balances_no_payment_explains
from app.services.transfer_service._update import update_transfer
from app.services.transfer_service._validation import _get_transfer_or_raise


class SaidNotIn(NamedTuple):
    """What an owner has said No about, of a transfer and of the card it pays.

    Attributes:
        paying: The balance of the account it leaves that its money was still in, or ``None``.
        reached: The balance of the account it goes to that its money was not in, or ``None``.
        no_payment_explains: Each balance of that account he has said no payment explains.
    """

    paying: int | None
    reached: int | None
    no_payment_explains: frozenset[int]


def said_not_in(transfer: Transfer) -> SaidNotIn:
    """Return what has been said No about, which no undo of *transfer* takes back.

    Read where each answer is kept now, on the transfer until it is paid and on each side of
    its payment after (:attr:`~app.services.transfer_legs.TransferLeg.after_balance_id`), so
    one kept from before the payment reads the same on both sides of it.

    Args:
        transfer: The transfer, paid or not.
    """
    leaves, reaches = transfer_sides(transfer)
    return SaidNotIn(
        leaves.after_balance_id, reaches.after_balance_id,
        balances_no_payment_explains(transfer.to_account_id),
    )


def undo_transfer(transfer_id: int, user_id: int) -> Transfer:
    """Take a paid transfer back: both sides' payments go, and it waits to be paid again.

    **But for a card's payment from an earlier schedule**, which is left cancelled: the
    present schedule's asks for that money (:mod:`app.services.old_card_payment`).

    Args:
        transfer_id: The transfer pressed.
        user_id: The expected owner (defense-in-depth).

    Returns:
        The transfer, Projected or left cancelled, and flushed.

    Raises:
        NotFoundError: If the transfer does not exist, does not belong to
            *user_id*, or is soft-deleted.
        ValidationError: When it is not paid
            (``status_seam.reject_an_undo_of_nothing``), or when it may not be
            planned as unpaid (ruling **R-PC97**).
        MatchedToABankLine: When a bank line is matched to either side of it: undo the
            match first.
    """
    reject_an_undo_of_nothing(_get_transfer_or_raise(transfer_id, user_id))
    return update_transfer(
        transfer_id, user_id,
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
    )
