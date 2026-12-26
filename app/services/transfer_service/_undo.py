"""
Shekel Budget App -- Transfer Service: the UNDO verb

"This transfer's payment did not happen, or is to be made again": the transfer
goes back to Projected, both sides' payment records go with it, and its settled
figure is released (step#6229).  The twin of ``transaction_service.undo_payment``,
and named for the reason :func:`~._update.settle_transfer` is: a door that means
only this says so, rather than assembling a ``status_id`` that an unpaid
transfer would accept too.

Flask-isolated: plain data in, no ``request`` / ``session`` imports.  Flushes;
does NOT commit.
"""

from app import ref_cache
from app.enums import StatusEnum
from app.models.transfer import Transfer
from app.services.match_press import Press
from app.services.status_seam import reject_an_undo_of_nothing
from app.services.transfer_service._update import update_transfer
from app.services.transfer_service._validation import _get_transfer_or_raise


def undo_transfer(
    transfer_id: int, user_id: int, *, press: Press | None = None,
) -> Transfer:
    """Take a paid transfer back: both sides' payments go, and it waits to be paid again.

    **But for a card's payment from an earlier schedule**, which is left cancelled: the
    present schedule's asks for that money (:mod:`app.services.old_card_payment`).

    Args:
        transfer_id: The transfer pressed.
        user_id: The expected owner (defense-in-depth).
        press: The save's :class:`~app.services.match_press.Press`, over the
            bank lines the transfer's page named.

    Returns:
        The transfer, Projected or left cancelled, and flushed.

    Raises:
        NotFoundError: If the transfer does not exist, does not belong to
            *user_id*, or is soft-deleted.
        ValidationError: When it is not paid
            (``status_seam.reject_an_undo_of_nothing``), when it may not be
            planned as unpaid (ruling **R-PC97**), or when the press would
            free other lines than its page named (ruling **R-CC127**).
    """
    reject_an_undo_of_nothing(_get_transfer_or_raise(transfer_id, user_id))
    return update_transfer(
        transfer_id, user_id, press=press,
        status_id=ref_cache.status_id(StatusEnum.PROJECTED),
    )
