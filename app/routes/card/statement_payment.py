"""
Shekel Budget App -- Card route package: a payment toward a statement.

Tasks plan#4119 and plan#4185 (rulings **plan#4116**, **plan#4117**,
**plan#4118**, **plan#4159** and **plan#4195**).  The card's page warns of each
statement the plan pays below its minimum, or in part, by its due date
(:mod:`app.routes.card._page` builds the warning,
``accounts/_card_statements_due.html`` draws it), and offers what to pay by
then.  Two doors:

* :func:`plan_statement_payment` -- ONE door, a POST from the warning, naming
  the statement by its due date and the owner's choice.  The write is
  :mod:`app.services.card_statement_payment`'s: the figures re-read from the
  door's own pass, each what pays its amount in full by the due date,
  compared with the ones the page drew, and the payment planned as a one-time
  transfer from the card payment's account into the card, dated the due date.
  Every refusal is a sentence, before any write.
* :func:`statements_due` -- the warning's region, redrawn on
  ``balanceChanged`` as every balance-derived card on the page is, so a
  true-up from the balance hero cannot leave it showing figures the door would
  then refuse.

A redirect-style POST handler, flashing and returning to the cash detail page
that hosts the warning (developer ruling **R-CC25**), as the card's other doors
do.
"""

import logging

from flask import Response, flash, redirect, render_template, request, url_for

from app.exceptions import ValidationError
from app.extensions import db
from app.routes._form_errors import load_form_or_redirect
from app.routes.card._bp import card_bp
from app.routes.card._helpers import (
    back_to_card,
    card_payment_or_404,
    load_card_or_404,
)
from app.routes.card._page import SHOWN_FIELDS, statements_due_context
from app.schemas.validation import StatementPaymentSchema
from app.services import card_statement_payment
from app.services.balance_at import BalanceContext
from app.utils.auth_helpers import require_owner

logger = logging.getLogger(__name__)

_statement_payment_schema = StatementPaymentSchema()


@card_bp.route(
    "/accounts/<int:account_id>/card/statement-payment", methods=["POST"],
)
@require_owner
def plan_statement_payment(account_id):
    """Plan the payment the owner chose toward one of the card's statements.

    Gated by :func:`~app.routes.card._helpers.load_card_or_404` (404 for
    not-found, not-yours and not-a-card alike), and a card with no payment is
    404 as well, as at the payment door: every door that brings a card into
    being makes its payment (task plan#2933), and the planned payment comes out
    of that payment's account.

    **Two presses at once are one after the other on the owner's write lock**
    (``card_statement_payment``'s module docstring), which this request's
    transaction took before it read anything of the owner's, so a second press
    waiting on the first reads the payment the first planned and is refused
    as stale.  A refusal rolls back, which ends the lock.
    """
    account = load_card_or_404(account_id)
    back = back_to_card(account.id)
    data = load_form_or_redirect(_statement_payment_schema, back)
    if isinstance(data, Response):
        return data
    settings = card_payment_or_404(account)
    ask = card_statement_payment.StatementPaymentAsk(
        due_on=data["due_on"],
        choice=data["choice"],
        typed=data["amount"],
        shown={mode: data[field] for mode, field in SHOWN_FIELDS.items()},
    )

    ctx = BalanceContext.build(account.user_id)
    try:
        amount = card_statement_payment.amount_to_plan(account, ctx, ask)
        xfer = card_statement_payment.plan_statement_payment(
            settings, ask.due_on, amount, ctx,
        )
    except ValidationError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return back.to_response()
    db.session.commit()
    logger.info(
        "Planned transfer %d toward card account %d's statement due %s",
        xfer.id, account.id, ask.due_on,
    )
    flash(
        f"Planned ${amount:,.2f} from {settings.template.from_account.name} "
        f"to {account.name}, due {ask.due_in_words}.",
        "success",
    )
    return back.to_response()


@card_bp.route("/accounts/<int:account_id>/card/statements-due")
@require_owner
def statements_due(account_id):
    """HTMX partial: redraw the card's statement warnings.

    The ``balanceChanged`` refresh target of the warning's region on the cash
    detail page, drawn from the same context builder the page uses
    (:func:`~app.routes.card._page.statements_due_context`), so the two cannot
    disagree.  Non-HTMX requests go to the page itself (the region is a
    fragment), as the band's refresh does.
    """
    if not request.headers.get("HX-Request"):
        return redirect(url_for("accounts.cash_detail", account_id=account_id))
    account = load_card_or_404(account_id)
    return render_template(
        "accounts/_card_statements_due.html",
        account=account,
        **statements_due_context(account, BalanceContext.build(account.user_id)),
    )
