"""
Shekel Budget App -- Card route package: redeeming the card's cash back by hand.

step#1038, task#5577 (ruling#5568: "The card owns one 'Cash back' item, and
every redemption is an entry under it: an imported cash-back line lands there
by itself, and a Redeem button adds one by hand").  ONE door, a POST from the
Cash back card on the cash detail page (``accounts/_card_rewards.html``): an
amount and the day the card credits it.  The write and every refusal are
:func:`app.services.card_cash_back.redeem_by_hand`'s: a row of the card's
Cash back item, planned on that day, refused where the walk of the card's
cash back says it does not cover it.

A redirect-style POST handler, flashing and returning to the cash detail page
that hosts the card (developer ruling **R-CC25**), as the card's other doors
do.  Gated by :func:`~app.routes.card._helpers.load_configured_card_or_404`:
only a card with terms derives cash back, and only its page draws the form.
"""

from flask import Response, flash

from app.exceptions import ValidationError
from app.extensions import db
from app.routes._form_errors import load_form_or_redirect
from app.routes.card._bp import card_bp
from app.routes.card._helpers import (
    back_to_card,
    load_configured_card_or_404,
    refused,
)
from app.schemas.validation import CashBackRedemptionSchema
from app.services import card_cash_back
from app.services.balance_at import BalanceContext
from app.services.card_statement_payment import DAY_IN_WORDS
from app.utils.auth_helpers import require_owner

_redemption_schema = CashBackRedemptionSchema()


@card_bp.route(
    "/accounts/<int:account_id>/card/cash-back/redeem", methods=["POST"],
)
@require_owner
def redeem_cash_back(account_id):
    """Plan a redemption of the card's cash back that the owner asks for.

    404 for not-found, not-yours, not-a-card and a card with no terms alike
    (the gate).  The payload is loaded ONCE through
    :class:`~app.schemas.validation.CashBackRedemptionSchema` before any
    database work; a refusal of the service's rolls back and is flashed in
    its own sentence.

    **Two presses at once are one after the other** on the owner's write
    lock, which this request's writing transaction takes before it reads any
    of the owner's data (``app.db_transaction``, plan step ``balance:X-bn``),
    so the second walks the cash back with the first's row counted, and is
    refused where the two together are more than the card holds.
    """
    account = load_configured_card_or_404(account_id)
    back = back_to_card(account.id)
    data = load_form_or_redirect(_redemption_schema, back)
    if isinstance(data, Response):
        return data

    try:
        card_cash_back.redeem_by_hand(
            account, BalanceContext.build(account.user_id),
            on=data["redeems_on"], amount=data["amount"],
        )
    except ValidationError as exc:
        return refused(back, exc)
    # The service logged the act (``cash_back_redeemed``), naming the row.
    db.session.commit()
    flash(
        f"Planned a ${data['amount']:,.2f} cash back redemption on "
        f"{account.name} for {data['redeems_on'].strftime(DAY_IN_WORDS)}.  "
        f"It lowers what the card owes from that day.  Mark it received once "
        f"the card credits it, or import the statement that shows it.",
        "success",
    )
    return back.to_response()
