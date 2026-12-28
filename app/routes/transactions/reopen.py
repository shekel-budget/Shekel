"""
Shekel Budget App -- Transaction route package: a companion's Undo.

The door that takes back an envelope a companion closed by mistake
(step#7082, ruling#7345).  The owner's own undo is the popup's, in the PATCH save
(:func:`~app.routes.transactions.mutations.update_transaction`), beside the boxes
it saves; a companion has no popup, so theirs is a press of its own on the card.
"""

import logging

from flask import request
from flask_login import current_user
from marshmallow import ValidationError as MarshmallowValidationError
from sqlalchemy.orm.exc import StaleDataError

from app.exceptions import ValidationError
from app.extensions import db
from app.routes._mobile_card import RenderTarget, render_mobile_card
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._helpers import (
    _deleted_row_change_refusal,
    _door_naming_a_gone_row,
    _error_transaction_response,
)
from app.schemas.validation import TransactionReopenSchema
from app.services import transaction_service
from app.utils.error_fragments import flatten_schema_errors

logger = logging.getLogger(__name__)

_reopen_schema = TransactionReopenSchema()


@transactions_bp.route("/transactions/<int:txn_id>/reopen", methods=["POST"])
@_door_naming_a_gone_row(_deleted_row_change_refusal)
def reopen(txn, target):
    """Reopen a closed envelope for the companion who closed it by mistake.

    **The companion's alone**: the owner of the row is answered 404, and so is
    anyone the row is not visible to, by the decorator's door.  Which envelopes are
    theirs to reopen, and in what words the rest are refused, is
    ``transaction_service.companion_reopen_refusal``'s.

    **The answer is the companion's card whatever the request asked for**: they
    are never drawn the grid's cell, nor the owner's buttons.  It carries no event, as
    their Mark Paid's does not (:func:`._helpers._mark_done_success_response`).

    A page out of date is told so and changes nothing: the card posts the
    ``version_id`` it was drawn at, and the version-pinned UPDATE catches a save
    that lands between the two.

    Args:
        txn: The row, live and visible to whoever asked.
        target: The surface the request named, read for its id prefix alone.

    Returns:
        A Flask response: the card, open again, or the card with why not.
    """
    if txn.user_id == current_user.id:
        return "Not found", 404
    card = RenderTarget("mobile_card", target.card_prefix, can_edit=False)
    txn_id, name = txn.id, txn.name
    out_of_date = (
        f"{name} was changed somewhere else after this page was opened, so "
        "nothing was undone. This is how it is now."
    )
    try:
        posted = _reopen_schema.load(request.form)
    except MarshmallowValidationError as exc:
        return _error_transaction_response(
            txn_id, flatten_schema_errors(exc.messages), card, status=422,
        )
    if posted["version_id"] != txn.version_id:
        return _error_transaction_response(txn_id, out_of_date, card, status=409)
    try:
        transaction_service.reopen_for_a_companion(txn)
        db.session.commit()
    except ValidationError as exc:
        return _error_transaction_response(txn_id, str(exc), card)
    except StaleDataError:
        logger.info("Stale-data conflict on reopen id=%d", txn_id)
        return _error_transaction_response(txn_id, out_of_date, card, status=409)
    logger.info("user_id=%d reopened transaction %d", current_user.id, txn_id)
    return render_mobile_card(
        txn, card_prefix=card.card_prefix, can_edit=card.can_edit,
    )
