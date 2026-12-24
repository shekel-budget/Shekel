"""
Shekel Budget App -- Transaction route package: the Undo door.

Undo payment, Undo deposit and Reopen, the one button on a paid row's page
(step#6229, ruling#6495).  What pressing it means is
``transaction_service.undo_payment``; this is its HTTP shape.  A row on a
credit card had a door of its own ("Undo CC", ``.credit``) until task#6502.
"""

import logging

from flask import request
from flask_login import current_user
from sqlalchemy.orm.exc import StaleDataError

from app.exceptions import ValidationError
from app.extensions import db
from app.routes._render_helpers import render_transaction_cell
from app.routes._shown_lines import read_posted
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._helpers import (
    _error_transaction_response,
    _get_owned_transaction,
    _stale_transaction_response,
    _undo_payment_schema,
)
from app.routes.transactions._press import _refused_press
from app.services import transaction_service
from app.services.match_press import Press
from app.utils.auth_helpers import require_owner
from app.utils.error_fragments import flatten_schema_errors

logger = logging.getLogger(__name__)


@transactions_bp.route("/transactions/<int:txn_id>/undo-payment", methods=["POST"])
@require_owner
def undo_payment(txn_id):
    """Take a paid row back: its payment goes, and it waits to be paid again.

    **The button posts what its page showed**: the row's version, which moves
    with every correction of its payment, so a dialog naming an amount, a day
    or an account another tab has since corrected is refused with the 409
    conflict cell the page's Save gets; and the bank lines its dialog named
    (rulings **R-CC80** / **R-CC127**), where a difference redraws the page
    (**R-CC128**).

    Responds with ``gridRefresh``: the row is planned again, so its cell, its
    paycheck's totals and, for an envelope that carried money on, a later
    paycheck's row all change.
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    errors = _undo_payment_schema.validate(request.form)
    if errors:
        return _error_transaction_response(
            txn_id, flatten_schema_errors(errors), status=422,
        )
    data = _undo_payment_schema.load(request.form)
    posted = read_posted(data)
    if data["version_id"] != txn.version_id:
        logger.info(
            "Stale-page conflict on undo_payment id=%d (page=%d, current=%d)",
            txn_id, data["version_id"], txn.version_id,
        )
        return _stale_transaction_response(txn_id)
    try:
        with Press(posted.shown) as one_save:
            transaction_service.undo_payment(txn, press=one_save)
        db.session.commit()
    except StaleDataError:
        logger.info("Stale-data conflict on undo_payment id=%d", txn_id)
        return _stale_transaction_response(txn_id)
    except ValidationError as exc:
        return _refused_press(txn_id, exc, posted)
    logger.info(
        "user_id=%d undid the payment of transaction %d", current_user.id, txn_id,
    )
    response = render_transaction_cell(txn)
    return response, 200, {"HX-Trigger": "gridRefresh"}
