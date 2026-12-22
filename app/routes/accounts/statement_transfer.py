"""
Shekel Budget App -- What a Transfer asks, for the account just picked

The Reconcile card's TRANSFER tab asks which of the owner's accounts the money
moved to or came from (step#5047, task#5274).  Two of the door's questions
turn on that account: the rows the line could already be, among them the
transfers with that account (ruling#5258, ruling#5461), and, where the money
went into a loan, which month it pays (ruling#5265).  So picking an account
asks the server for both, and this route draws them under the picker.

It is a module of its own because ``statement_reconcile`` is at the edge of its
line ceiling, as ``statement_held`` is ADD's twin.  It writes nothing.

Services boundary: this module owns the HTTP-shaped concerns -- ownership, form
parsing, the fragment -- and what is asked is
:func:`~app.services.statement_match.transfer_question`'s answer.
"""

from flask import abort, render_template, request
from flask_login import current_user

from app.exceptions import NotFoundError, ValidationError
from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._cash_page import load_cash_account_or_404
from app.schemas.validation.statement_reconcile import other_account_field
from app.services.balance_at import BalanceContext
from app.services.statement_match import (
    ReviewScope,
    review_set,
    transfer_question,
    transfer_waits,
)
from app.utils.auth_helpers import require_owner
from app.utils.digit_strings import parse_row_id
from app.utils.error_fragments import designed_error

#: The question, which the TRANSFER tab's ``rec-transfer-question`` element
#: holds and this route renders again.
_QUESTION = "accounts/_statement_reconcile_transfer.html"


# **POST-only deliberately**, for the reason the MATCH pane's route is
# (:func:`~.statement_reconcile.statement_reconcile_match`): it reads the card's
# own form, and a ``GET`` would enrol ``line_id`` in the ``url_map`` sweep of
# ``test_no_baseline_policy``.
@accounts_bp.route(
    "/accounts/<int:account_id>/statements/reconcile/line/<int:line_id>/transfer",
    methods=["POST"],
)
@require_owner
def statement_reconcile_transfer(account_id, line_id):
    """Answer what making one line a transfer with the account picked asks.

    It reads the account the card's own picker submits, under the name Apply
    reads it by (:func:`~app.schemas.validation.statement_reconcile
    .other_account_field`).  **No schema**: this route writes nothing, and
    the one value it reads is an id read the way every id on this page is
    (:func:`~app.utils.digit_strings.parse_row_id`).

    Args:
        account_id: The account being reconciled.
        line_id: The bank line whose card is open.

    Returns:
        The question, or nothing where no account is picked, at 200; or the
        door's own refusal of the account at 400, marked as a designed
        fragment so htmx swaps it.  A line this pass draws no Transfer pane
        for, or an account not the owner's, is a 404: the pass is one
        owner's one account, so someone else's line or account gets the
        same answer as one since explained.  **Which lines have no pane is
        the card's own answer** (:func:`~app.services.statement_match
        .transfer_waits`, task#5698): a line with no card, one the app
        suggests a row for, and one whose TRANSFER is shut for any other
        reason: its day, or no account a transfer could name.  It asked only
        the first two until then, so a line shut for its day drew a question
        at 200 that its door would refuse at Apply.
    """
    account = load_cash_account_or_404(account_id)
    # Only a route builds a read pass, and the scope takes it (task#2859): its
    # calendar and basis are the pass's, as the page that drew the pane had.
    scope = ReviewScope.build(BalanceContext.build(current_user.id), account.id)
    review = review_set(scope)
    subject = review.card_subject(line_id)
    if subject is None or transfer_waits(
        review, subject.line, subject.proposal,
    ) is not None:
        abort(404)
    picked = parse_row_id(request.form.get(other_account_field(line_id), ""))
    if picked is None:
        return render_template(_QUESTION, refusal=None, question=None)
    try:
        question = transfer_question(scope, review, subject.line, picked)
    except NotFoundError:
        abort(404)
    except ValidationError as refused:
        return designed_error(
            render_template(_QUESTION, refusal=str(refused), question=None),
            400,
        )
    return render_template(
        _QUESTION, refusal=None, line=subject.line, question=question,
    )
