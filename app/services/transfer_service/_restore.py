"""
Shekel Budget App -- Transfer Service: the HIDE and RESTORE verbs

What archiving a repeating transfer does to one of its unpaid transfers, and the inverse
(step#5217).  **Neither moves money**: only a settled transfer holds a payment (step#6229),
and an archive hides none of those.  A month its owner deletes is another act, which leaves
a record on the item and no row (:func:`~app.services.transfer_service.delete_a_month`).

The restore refuses before it moves (:func:`assert_restorable`, ruling **R-DR**), so one
onto an archived account leaves the transfer untouched rather than half-restored.

Flask-isolated like the rest of the package: plain data in, ORM rows out, no
``request`` / ``session`` imports.  Flushes; does NOT commit.
"""

import logging
from collections.abc import Mapping

from app.extensions import db
from app.models.transfer import Transfer
from app.services.transfer_service._endpoints import (
    _apply_endpoint_move,
    _resolve_endpoints,
)
from app.services.transfer_service._goal_sides import write_goals
from app.services.transfer_service._validation import (
    _get_transfer_or_raise,
    assert_restorable,
)
from app.utils.log_events import (
    BUSINESS,
    EVT_TRANSFER_RESTORED,
    EVT_TRANSFER_SOFT_DELETED,
    log_event,
)

logger = logging.getLogger(__name__)


def hide_transfer(transfer_id: int, user_id: int) -> Transfer:
    """Hide one unpaid transfer with its archived item: no balance or page reads it.

    Args:
        transfer_id: The transfer, unpaid and of a repeating transfer being archived.  The
            database refuses to hide one that holds a payment
            (``fk_financial_events_transfer_not_deleted``).
        user_id: The expected owner (defense-in-depth).

    Returns:
        The hidden transfer, flushed.

    Raises:
        NotFoundError: The transfer does not exist, is hidden already, or is another
            owner's.
    """
    xfer = _get_transfer_or_raise(transfer_id, user_id)
    xfer.is_deleted = True
    db.session.flush()
    log_event(
        logger, logging.INFO, EVT_TRANSFER_SOFT_DELETED, BUSINESS,
        "Transfer hidden with its archived item",
        user_id=user_id,
        transfer_id=transfer_id,
    )
    return xfer


def restore_transfer(transfer_id, user_id):
    """Bring back a transfer its item's archive hid: the inverse of :func:`hide_transfer`.

    It comes back as it was hidden, an unpaid plan on the accounts it is on.

    Idempotent: calling on an already-active transfer is a no-op.

    Args:
        transfer_id: The primary key of the transfer to restore.
        user_id:     The expected owner (defense-in-depth).

    Returns:
        The restored (or already-active) Transfer object.

    Raises:
        NotFoundError: If the transfer does not exist or does not
            belong to user_id.
        ValidationError: If either the source or destination account has
            been archived (``is_active = False``) since the transfer was
            hidden (F-164).  Reactivate the account before restoring.
    """
    # Must allow a hidden transfer since that is the expected input.
    xfer = _get_transfer_or_raise(transfer_id, user_id, allow_deleted=True)

    # Idempotent: if the transfer is already active, return unchanged.
    if not xfer.is_deleted:
        logger.debug(
            "restore_transfer called on active transfer %d; no-op.",
            transfer_id,
        )
        return xfer

    # ── Refuse before anything moves (X-aj1) ────────────────────────
    # Archived endpoints (F-164); the twin count and type pairing went with
    # the twins at plan step ``balance:X-bi-6-4d-2``.  Run BEFORE
    # the un-delete, which is a change from the code this replaced:
    # that version flipped ``is_deleted`` first and then hand-restored it on
    # each failing branch, so the rollback was written out three times and the
    # fourth check would have had to remember it too.
    assert_restorable(xfer, user_id)

    xfer.is_deleted = False

    # The door's own flush, kept when the stored ledger's re-syncs that
    # followed it went (task#3075): the module flushes, so the
    # un-delete's constraints raise inside this call rather than at whichever
    # later statement or commit happens to flush it.  The worked-out ledger
    # reads the restored transfer as it stands, so nothing follows.
    db.session.flush()

    log_event(
        logger, logging.INFO, EVT_TRANSFER_RESTORED, BUSINESS,
        "Transfer restored with its item",
        user_id=user_id,
        transfer_id=transfer_id,
    )
    return xfer


def put_a_hidden_one_on(xfer: Transfer, where: Mapping[str, object]) -> None:
    """Put hidden *xfer* where it will come back, before it is asked whether it does.

    A transfer its item's archive hid comes back on the accounts the item is on by then
    (step#5218, **ruling#5375**), and whether it comes back at all is asked of the
    books of the accounts it will sit on, which are read off the row.
    :func:`~app.services.transfer_service.update_transfer` treats a hidden transfer as
    absent, so this is the one writer that moves one.  The move is refused for what any
    other is (``_endpoints._resolve_endpoints``).

    Args:
        xfer: The hidden transfer, of a definition that repeats.  Written through the ORM
            under its version counter; nothing is flushed here.
        where: The columns to write, by name: the accounts it goes to
            (``from_account_id``, ``to_account_id``), the goals of each it is for
            (``from_goal_split_id``, ``to_goal_split_id``) and its days there
            (``due_date``, ``on_card_from``).  One left out stands.

    Raises:
        NotFoundError: An account is not its owner's.
        ValidationError: See ``_endpoints._resolve_endpoints``.
        ValueError: *xfer* is paid.  An archive hides none.
    """
    _apply_endpoint_move(xfer, _resolve_endpoints(xfer, xfer.user_id, dict(where)))
    write_goals(xfer, where)
    if "due_date" in where:
        xfer.stated_due_date = where["due_date"]
    if "on_card_from" in where:
        xfer.on_card_from = where["on_card_from"]
