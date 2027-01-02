"""
Shekel Budget App -- Transaction route package: Credit's own door.

Credit puts a row on the credit card (``transaction_service.mark_as_credit``,
task#2929); the Undo every paid row has takes it off again.  **Moved out of
:mod:`.mutations` at task#3056**, a pure move, because the press's own day and
card would take that module (997 lines) past this project's 1,000-line bound
(ruling **balance:R-IR**: the session that breaks a module splits it).  It is
the C key's and the palette's press.  The popover's Credit is the PATCH save's
since step#5160, because it saves what is typed in it.
"""

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.exceptions import ValidationError
from app.extensions import db
from app.routes._act_said import say_what_was_done
from app.routes._grid_cells import render_transaction_cell
from app.routes._render_helpers import fragment_of
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._helpers import (
    _INVALID_REFERENCE_MSG,
    _error_transaction_response,
    _get_owned_transaction,
    _stale_transaction_response,
)
from app.services import transaction_service
from app.services.item_receipt import ItemBefore, receipt_of
from app.utils.auth_helpers import require_owner

logger = logging.getLogger(__name__)


@transactions_bp.route("/transactions/<int:txn_id>/mark-credit", methods=["POST"])
@require_owner
def mark_credit(txn_id):
    """Put a row on the credit card: settle it with its money moved on the card.

    The HTTP shape of ``transaction_service.mark_as_credit``
    (task#2929, ruling#2887 / ruling#2888).
    The door is the owner's, so a companion's press is a 404.
    Optimistic locking (commit C-18 / F-010): ``StaleDataError`` -> 409.

    **The C key's and the palette's press, which post nothing**: the popover's
    Credit is a submit of its form, the PATCH door's (step#5160,
    :func:`~app.routes.transactions.mutations.update_transaction`).  So this one
    names no day and no card, and the verb reads the row's own day and its one
    card.  The key and the palette open the popover instead where the press
    needs an answer (``transaction_service.credit_opens_the_popover_by_key``).
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    before = ItemBefore.read(txn)
    try:
        transaction_service.mark_as_credit(txn)
        db.session.commit()
    except StaleDataError:
        logger.info("Stale-data conflict on mark_credit id=%d", txn_id)
        return _stale_transaction_response(txn_id)
    except IntegrityError:
        return _error_transaction_response(txn_id, _INVALID_REFERENCE_MSG)
    except ValidationError as exc:
        return _error_transaction_response(txn_id, str(exc))
    fragment = fragment_of(txn)
    return say_what_was_done(
        render_transaction_cell(txn, fragment), "gridRefresh",
        receipt_of(txn, before, fragment.standing), txn,
    )
