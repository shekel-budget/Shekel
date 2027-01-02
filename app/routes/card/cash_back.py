"""
Shekel Budget App -- Card route package: the card's cash back, drawn, redeemed and read.

Two doors, each a POST from the Cash back card on the card's own page
(``accounts/_card_rewards.html``):

* **Redeem** (step#1038, task#5577; ruling#5568: "The card owns one 'Cash
  back' item, and every redemption is an entry under it: an imported cash-back
  line lands there by itself, and a Redeem button adds one by hand"): an
  amount and the day it was redeemed.  The write and every refusal are
  :func:`app.services.card_cash_back.redeem_by_hand`'s: an entry under the
  card's Cash back item, dated that day.  Where the walk of the card's cash
  back does not cover it, it is recorded and the page says so (task#6168).  A
  form sent again records nothing more (task#6169).
* **A reading** (task#5578, ruling#5570: "a rewards balance read off the
  issuer's site is stored as a check beside the walk's figure, never a
  reset"): the figure the card company's site showed and its day.  The write
  and every refusal are
  :func:`app.services.card_cash_back_reading.record_reading`'s; it moves no
  figure.

Redirect-style POST handlers, flashing and returning to the card's own page
(:func:`~app.routes.card._helpers.back_to_card`), as the card's other doors
do.

**And the fragment that redraws its figures** (:func:`cash_back`, task#6141),
as the page's band and purchases have theirs: a purchase ticked posted on the
page earns its cash back that day.

Each is gated by :func:`~app.routes.card._helpers.load_configured_card_or_404`:
only a card with terms derives cash back, and only its page draws the card.
"""

from flask import Response, flash, redirect, render_template, request, url_for
from flask_login import current_user

from app.exceptions import ValidationError
from app.extensions import db
from app.routes._form_errors import load_form_or_redirect
from app.routes.card._bp import card_bp
from app.routes.card._helpers import (
    back_to_card,
    load_configured_card_or_404,
    refused,
)
from app.routes.card._page import cash_back_context
from app.schemas.validation import CashBackReadingSchema, CashBackRedemptionSchema
from app.services import card_cash_back, card_cash_back_reading
from app.services.balance_at import BalanceContext
from app.services.card_cash_back import RedeemedByHand
from app.services.card_statement_payment import DAY_IN_WORDS
from app.utils.auth_helpers import require_owner
from app.utils.money import money_text

_redemption_schema = CashBackRedemptionSchema()
_reading_schema = CashBackReadingSchema()


@card_bp.route("/accounts/<int:account_id>/card/cash-back")
@require_owner
def cash_back(account_id):
    """HTMX partial: redraw the Cash back card's figures on ``balanceChanged``.

    What the card has earned, the next automatic redemption and the check
    against the card company, from the builder the page uses
    (:func:`~app.routes.card._page.cash_back_context`).  The card's two forms
    are the page's, outside what this redraws, so none closes or loses what is
    typed in it.  404 as the POST doors below; non-HTMX requests go to the page
    itself, which is asked first, as the page's other fragments ask it.
    """
    if not request.headers.get("HX-Request"):
        return redirect(url_for("card.dashboard", account_id=account_id))
    account = load_configured_card_or_404(account_id)
    return render_template(
        "accounts/_card_rewards_figures.html",
        account=account,
        **cash_back_context(account, BalanceContext.build(current_user.id)),
    )


def _redeemed_in_words(card_name: str, redeemed: RedeemedByHand) -> str:
    """Say what a press of Redeem on the card *card_name* recorded, or had already.

    Both name the entry's own figure and day, so a form changed and sent again
    is answered with what stands and not with what it now says.

    Args:
        card_name: The card's name.
        redeemed: What the press came to.

    Returns:
        The sentence to flash.
    """
    paid_out = money_text(redeemed.entry.amount)
    day = redeemed.entry.happened.day.strftime(DAY_IN_WORDS)
    if redeemed.already_recorded:
        return (
            f"The {paid_out} cash back redemption on {card_name} for {day} was "
            f"already recorded from this form, so nothing more was recorded.  "
            f"To record another, press Redeem and fill in the form again."
        )
    return (
        f"Recorded a {paid_out} cash back redemption on {card_name} for {day}.  "
        f"It lowers what the card owes from that day.  When you import the "
        f"statement that shows it, its line is matched to this, or waits on the "
        f"Reconcile page for your Yes."
    )


@card_bp.route(
    "/accounts/<int:account_id>/card/cash-back/redeem", methods=["POST"],
)
@require_owner
def redeem_cash_back(account_id):
    """Record a redemption of the card's cash back that the owner made.

    404 for not-found, not-yours, not-a-card and a card with no terms alike
    (the gate).  The payload is loaded ONCE through
    :class:`~app.schemas.validation.CashBackRedemptionSchema` before any
    database work; a refusal of the service's rolls back and is flashed in
    its own sentence.

    **Two presses at once are one after the other** on the owner's write
    lock, which this request's writing transaction takes before it reads any
    of the owner's data (``app.db_transaction``, plan step ``balance:X-bn``),
    so the second is answered with the first's entry counted: where the two
    together are more than the card's cash back covers, its message says so.

    **The same form sent twice records one** (task#6169): it carries the
    one-time key it was drawn with, which its entry keeps.  The second press is
    answered in full, the shortfall included, because a browser shows a double
    click the last answer alone.
    """
    account = load_configured_card_or_404(account_id)
    back = back_to_card(account.id)
    data = load_form_or_redirect(_redemption_schema, back)
    if isinstance(data, Response):
        return data

    try:
        redeemed = card_cash_back.redeem_by_hand(
            account, BalanceContext.build(account.user_id),
            on=data["redeems_on"], amount=data["amount"],
            form_key=data["form_key"],
        )
    except ValidationError as exc:
        return refused(back, exc)
    # Both asked before the commit gives up the owner's write lock, so they
    # answer for this press and never for one waiting behind it.
    said = _redeemed_in_words(account.name, redeemed)
    short = card_cash_back.short_after_the_press(
        account, BalanceContext.build(account.user_id),
    )
    # The service logged the act (``cash_back_redeemed``), naming the entry.
    db.session.commit()
    flash(said, "info" if redeemed.already_recorded else "success")
    if short is not None:
        flash(short, "warning")
    return back.to_response()


@card_bp.route(
    "/accounts/<int:account_id>/card/cash-back/reading", methods=["POST"],
)
@require_owner
def record_cash_back_reading(account_id):
    """Record the card's cash back as the card company's site showed it on a day.

    404 for not-found, not-yours, not-a-card and a card with no terms alike
    (the gate).  The payload is loaded ONCE through
    :class:`~app.schemas.validation.CashBackReadingSchema` before any database
    work; a refusal of the service's rolls back and is flashed in its own
    sentence.  The page then sets the reading beside the figure this app
    works out for its day; the figure itself is not moved.
    """
    account = load_configured_card_or_404(account_id)
    back = back_to_card(account.id)
    data = load_form_or_redirect(_reading_schema, back)
    if isinstance(data, Response):
        return data

    try:
        card_cash_back_reading.record_reading(
            account, BalanceContext.build(account.user_id),
            on=data["read_on"], cash_back=data["cash_back"],
        )
    except ValidationError as exc:
        return refused(back, exc)
    # The service logged the act (``cash_back_read``), naming the row.
    db.session.commit()
    flash(
        f"Recorded {money_text(data['cash_back'])} as {account.name}'s cash "
        f"back on {data['read_on'].strftime(DAY_IN_WORDS)}, as the card "
        f"company's site showed it.  The Cash back card sets it beside what "
        f"this app works out for that day.",
        "success",
    )
    return back.to_response()
