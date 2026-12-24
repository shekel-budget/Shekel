"""
Shekel Budget App -- Transfer route package: the Undo door.

Undo payment, the button on a paid transfer's page (step#6229, ruling#6495).
What pressing it means is ``transfer_service.undo_transfer``; this is its HTTP
shape, the twin of :mod:`app.routes.transactions.undo`.
"""

import logging

from flask import request
from flask_login import current_user
from sqlalchemy.orm.exc import StaleDataError

from app.exceptions import ValidationError
from app.extensions import db
from app.routes._shown_lines import read_posted
from app.routes.transfers._bp import transfers_bp
from app.routes.transfers._helpers import (
    _error_transfer_response,
    _get_owned_transfer,
    _render_post_mutation_cell,
    _stale_transfer_response,
    _undo_payment_schema,
)
from app.routes.transfers.mutations import _refused
from app.services import transfer_service
from app.services.match_press import Press
from app.utils.auth_helpers import require_owner
from app.utils.error_fragments import flatten_schema_errors

logger = logging.getLogger(__name__)


@transfers_bp.route(
    "/transfers/instance/<int:xfer_id>/undo-payment", methods=["POST"],
)
@require_owner
def undo_payment(xfer_id):
    """Take a paid transfer back: both sides' payments go, and it waits to be paid again.

    **The button posts what its page showed**, as the transaction twin's does:
    the transfer's version, which moves with every correction of its figure or
    of either side's day, and the bank lines its dialog named.  It posts
    ``leg_account_id`` too when the page was opened from a grid cell, so the
    answer is that cell.
    """
    xfer = _get_owned_transfer(xfer_id)
    if xfer is None or xfer.is_deleted:
        return "Not found", 404
    errors = _undo_payment_schema.validate(request.form)
    if errors:
        return _error_transfer_response(
            xfer_id, flatten_schema_errors(errors), status=422,
        )
    data = _undo_payment_schema.load(request.form)
    posted = read_posted(data)
    if data["version_id"] != xfer.version_id:
        logger.info(
            "Stale-page conflict on undo_payment transfer id=%d "
            "(page=%d, current=%d)",
            xfer_id, data["version_id"], xfer.version_id,
        )
        return _stale_transfer_response(xfer_id), 409
    try:
        with Press(posted.shown) as one_save:
            transfer_service.undo_transfer(
                xfer_id, current_user.id, press=one_save,
            )
        db.session.commit()
    except StaleDataError:
        logger.info("Stale-data conflict on undo_payment transfer id=%d", xfer_id)
        return _stale_transfer_response(xfer_id), 409
    except ValidationError as exc:
        return _refused(xfer_id, exc, posted)
    logger.info(
        "user_id=%d undid the payment of transfer %d", current_user.id, xfer_id,
    )
    return _render_post_mutation_cell(
        xfer, leg_trigger="gridRefresh", cell_trigger="balanceChanged",
    )
