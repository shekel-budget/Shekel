"""
Shekel Budget App -- What the books may already hold, for the envelope just picked

The Reconcile card's ADD tab lists the rows the owner wrote down that could be
the line it would record, and asks them to say it is a separate purchase
(ruling#5151).  A row on the statement's own account counts when it is in the
envelope the line would go in, so picking another envelope changes the list,
and this route is what the page asks for it again.

It is a module of its own because ``statement_reconcile`` is at the edge of its
line ceiling.  It writes nothing.

Services boundary: this module owns the HTTP-shaped concerns -- ownership, form
parsing, the fragment -- and which rows count is
:meth:`~app.services.statement_match.ReviewSet.held_if_added`'s answer.
"""

from flask import abort, render_template, request
from flask_login import current_user

from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._cash_page import load_cash_account_or_404
from app.routes.accounts._reconcile_query import read_creation
from app.services.balance_at import BalanceContext
from app.services.statement_match import AddTab, ReviewScope, review_set
from app.utils.auth_helpers import require_owner
from app.utils.error_fragments import designed_error

#: The held rows and the box that answers for them, which the page renders in
#: the ADD tab and this route renders again.
_HELD = "accounts/_statement_reconcile_held.html"


# **POST-only deliberately**, for the reason the MATCH pane's route is
# (:func:`~.statement_reconcile.statement_reconcile_match`): it reads the card's
# own form, and a ``GET`` would enrol ``line_id`` in the ``url_map`` sweep of
# ``test_no_baseline_policy``.
@accounts_bp.route(
    "/accounts/<int:account_id>/statements/reconcile/line/<int:line_id>/held",
    methods=["POST"],
)
@require_owner
def statement_reconcile_held(account_id, line_id):
    """Answer which rows the books may already hold one line as, if added there.

    It reads the body Apply would send for this card
    (:func:`~._reconcile_query.read_creation`), so the envelope asked about is
    the one a press would file into.

    Args:
        account_id: The account being reconciled.
        line_id: The bank line whose card is open.

    Returns:
        The list and its box, or nothing where no row could be this line, at
        200; or one refusal sentence at 400, marked as a designed fragment so
        htmx swaps it.  A line this pass would not let ADD file as a purchase
        is a 404: the pass is one owner's one account, so someone else's line
        gets the same answer as one that has since been explained.
    """
    account = load_cash_account_or_404(account_id)
    # Only a route builds a read pass, and the scope takes it (task#2859): its
    # calendar and basis are the pass's, so the rows priced here are priced as
    # the page that drew the card priced them.
    review = review_set(ReviewScope.build(
        BalanceContext.build(current_user.id), account.id,
    ))
    item = review.creatable_line(line_id)
    if item is None:
        abort(404)
    creation, refusal = read_creation(request.form, line_id)
    if refusal is not None:
        return designed_error(render_template(_HELD, refusal=refusal), 400)
    if creation is None:
        # Nowhere picked, so the only envelope left to ask about is the one
        # the merchant's rule names, which is what the page was drawn with.
        held, separate_from = item.already_held, frozenset()
    else:
        held = review.held_if_added(creation)
        separate_from = creation.separate_from
    return render_template(
        _HELD,
        refusal=None,
        line=item.line,
        add=AddTab.for_purchase(item),
        held=held,
        separate_from=separate_from,
    )
