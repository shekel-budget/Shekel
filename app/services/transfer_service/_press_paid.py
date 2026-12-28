"""
Shekel Budget App -- Transfer Service: the ONE-CLICK Paid

Paid pressed on the grid, the phone, the palette or the Transfers page: one press, with no page
to answer on.  So a transfer that a typed balance could hold is refused until its owner has been
asked, and the surface opens the popup that asks him (**ruling#6698**, step#7251).

A door that has heard him, or that knows from a statement, settles by
:func:`~._update.settle_transfer` instead.

Flask-isolated: plain data in, no ``request`` / ``session`` imports.  Flushes; does NOT commit.
"""

from app import ref_cache
from app.enums import StatusEnum
from app.services.transfer_service._update import _apply_transfer_updates


def press_paid(transfer_id: int, user_id: int) -> None:
    """Mark a transfer Paid today, for a person who has been asked nothing.

    One already paid is left as it is, as :func:`~._update.settle_transfer` leaves it.

    Args:
        transfer_id: The transfer pressed.
        user_id: The expected owner (defense-in-depth).

    Raises:
        AskedBeforePaid: A balance typed for its card, or the one an account of its was opened
            with, could hold the money and he has not said.
        NotFoundError: As :func:`~._update.settle_transfer`.
        ValidationError: As :func:`~._update.settle_transfer`.
    """
    _apply_transfer_updates(
        transfer_id, user_id, {
            "status_id": ref_cache.status_id(StatusEnum.DONE),
            "balance_answer": None,
            "opening_answers": (),
        }, settle_only=True,
    )
