"""
Shekel Budget App -- Transaction route package: Credit's own door.

Credit puts a row on the credit card (``transaction_service.mark_as_credit``,
task#2929).  **Moved out of :mod:`.mutations` at task#3056**, a pure move,
because the press's own day and card would take that module (997 lines) past this
project's 1,000-line bound (ruling **balance:R-IR**: the session that breaks a
module splits it).  It is the C key's and the palette's press.  The popover's
Credit is the PATCH save's since step#5160, because it saves what is typed in it,
and so is its Undo CC, whose own door stood here until then.
"""

import logging

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.exceptions import ValidationError
from app.extensions import db
from app.routes._render_helpers import render_transaction_cell
from app.routes.transactions._bp import transactions_bp
from app.routes.transactions._helpers import (
    _INVALID_REFERENCE_MSG,
    _error_transaction_response,
    _get_owned_transaction,
    _stale_transaction_response,
)
from app.services import transaction_service
from app.services.match_press import NOTHING_SHOWN, Press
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
    card.  It names no bank line either, so it frees none: putting a reverted
    row's kept payment on the card takes it out of a match naming it, and that
    is refused (ruling **R-CC127**; only Mark Paid's one-click is silent,
    **R-CC56**).  The key and the palette open the popover on such a row
    (``transaction_service.credit_opens_the_popover_by_key``), so a press
    reaches that refusal from a page drawn before the match was made.
    """
    txn = _get_owned_transaction(txn_id)
    if txn is None:
        return "Not found", 404
    try:
        with Press(NOTHING_SHOWN) as one_save:
            transaction_service.mark_as_credit(txn, press=one_save)
        db.session.commit()
    except StaleDataError:
        logger.info("Stale-data conflict on mark_credit id=%d", txn_id)
        return _stale_transaction_response(txn_id)
    except IntegrityError:
        return _error_transaction_response(txn_id, _INVALID_REFERENCE_MSG)
    except ValidationError as exc:
        return _error_transaction_response(txn_id, str(exc))
    response = render_transaction_cell(txn)
    return response, 200, {"HX-Trigger": "gridRefresh"}
