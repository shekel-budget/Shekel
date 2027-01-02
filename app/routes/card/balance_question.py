"""
Shekel Budget App -- Card route package: the question a card's last balance leaves open.

A payment sent early can come to light after the card's balance is saved: an import, or a
tick saved on the card's own page, shows a purchase had posted, and the balance is then
lower than the records come to.  The band asks about it in place of the line that the
balance went down (**ruling#7208**, "The question itself"), with the questions the window
over the balance's form asks (:mod:`app.routes.accounts.payment_questions`).

Its answer is recorded on the balance that stands
(:func:`app.services.cash_anchor_service.answer_for_the_last_balance`), which the box names.
"""

from flask import render_template, request, url_for
from flask.typing import ResponseReturnValue

from app.models.account import Account
from app.routes.accounts.payment_questions import (
    Place,
    questions_context,
    submitted_answers,
)
from app.routes.card._bp import card_bp
from app.routes.card._helpers import load_card_or_404
from app.services import cash_anchor_service
from app.services.balance_at import BalanceContext, set_by_the_bank
from app.services.cash_anchor_service import Told
from app.services.cash_ledger import governing_anchor
from app.services.liability_sign import worded_balance
from app.services.transfer_service import (
    PaymentCounted,
    PaymentsAsked,
    PaymentsUnanswered,
)
from app.utils.auth_helpers import require_owner
from app.utils.digit_strings import parse_row_id
from app.utils.error_fragments import designed_error

#: Where on the card's page the questions stand.  The cursor is left alone as the page opens.
_ON_THE_BAND = Place(control="card-question", opens_on_it=False)


def question_on_the_band(
    card: Account, asked: PaymentsAsked, ctx: BalanceContext,
    told: Told = Told(), refused: PaymentsUnanswered | None = None,
) -> dict:
    """Return what the band says of what *card*'s balances leave unexplained.

    Args:
        card: The card.
        asked: What its last balance leaves to ask.
        ctx: The read pass *asked* was read off.
        told: What he had answered, where a save was refused.
        refused: The refusal, or ``None``.

    Returns:
        The questions' own context, with ``typed``, the balance in the page's words;
        ``by_the_bank``, the same by the bank's file where its day goes by that
        (step#7917), else ``None``;
        ``balance_id``; and ``counted``, each payment counted already beside the address of
        its paycheck on the grid.
    """
    last = governing_anchor(card.id)
    by_the_bank = set_by_the_bank(card, ctx, last.observed_on)
    return {
        **questions_context(asked, told, refused, _ON_THE_BAND),
        "typed": worded_balance(card.account_type, last.balance),
        "by_the_bank": None if by_the_bank is None else (
            worded_balance(card.account_type, by_the_bank)
        ),
        "balance_id": last.anchor_id,
        "counted": with_their_paychecks(asked.counted, ctx),
    }


def with_their_paychecks(
    counted: "tuple[PaymentCounted, ...]", ctx: BalanceContext,
) -> "list[tuple[PaymentCounted, str | None]]":
    """Return *counted*, each beside the grid's address at its paycheck, or ``None``.

    Args:
        counted: The payments a card's balances hold already.
        ctx: The read pass.
    """
    return [(payment, _on_the_grid(payment, ctx)) for payment in counted]


def _on_the_grid(payment: PaymentCounted, ctx: BalanceContext) -> str | None:
    """Return the grid's address at *payment*'s paycheck, where its popup changes it.

    Args:
        payment: The payment.
        ctx: The read pass.

    Returns:
        The address, on the account it left; ``None`` where no saved paycheck holds the
        pass's day, which the grid counts from.
    """
    calendar = ctx.calendar()
    today_is_in = calendar.period_containing(ctx.as_of)
    if today_is_in is None:
        return None
    return url_for(
        "grid.index", account_id=payment.paid_from_id,
        offset=payment.paycheck.period_index - today_is_in.period_index,
    )


@card_bp.route("/accounts/<int:account_id>/card/balance-answer", methods=["POST"])
@require_owner
def answer_balance_question(account_id: int) -> ResponseReturnValue:
    """Record the answers given in the band, which every part of the page then follows.

    Returns:
        Nothing to draw, and ``balanceChanged``: the band draws itself again without the
        question, or with the next.  Refused, the box again with why, his answers kept.
        404 for not-found, not-yours and not-a-card alike.
    """
    card = load_card_or_404(account_id)
    told = Told(answers=submitted_answers(request.form))
    try:
        cash_anchor_service.answer_for_the_last_balance(
            card, parse_row_id(request.form.get("balance_id", "")), told.answers,
        )
    except PaymentsUnanswered as refused:
        return designed_error(
            render_template(
                "card/_band_question.html", account=card,
                asking=question_on_the_band(
                    card, refused.asked, BalanceContext.build(card.user_id), told, refused,
                ),
            ),
            400, retarget="#card-band-ask", reswap="outerHTML",
        )
    return "", 204, {"HX-Trigger": "balanceChanged"}
