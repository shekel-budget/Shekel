"""
Shekel Budget App -- the window over a card's balance form

After Enter on a card, one window asks what the balance typed already includes
(**ruling#7208**): the purchases to tick, then each unpaid payment the balance could hold.
Its one Save stores the balance, the ticks and the answers together, or nothing.

**The question turns on the ticks**: a purchase not ticked is on top of the balance typed
and can hide a payment sent.  So the window sends its ticks as he makes them, and the
question under the list is drawn again from what the save would ask
(:func:`balance_questions`, over
:func:`app.services.cash_anchor_service.what_a_card_is_asked`).

**A save it cannot take is said in the window**, which stays.  One about a payment draws the
questions again and leaves the list, whose ticks are the browser's.  One about a tick draws
the whole window again from what now stands, as an account's own list is
(:func:`app.routes.accounts.reconcile.refusal_words`).

:mod:`app.routes.accounts.anchor` owns the save.  Where nothing waits to be ticked or
answered no window opens, and Enter saves.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from flask import render_template, request, url_for
from flask.typing import ResponseReturnValue
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.datastructures import MultiDict

from app.exceptions import ValidationError
from app.models.account import Account
from app.routes.accounts._anchor_surfaces import normalize_revert_context
from app.routes.accounts._bp import accounts_bp
from app.routes.accounts._payment_questions import (
    questions_context,
    submitted_answers,
)
from app.routes.accounts.reconcile import (
    refusal_words,
    submitted_balance_answers,
    submitted_ticks,
)
from app.services import anchor_service, cash_anchor_service, liability_sign
from app.services.account_projection import is_revolving
from app.services.cash_anchor_service import CardHasToTell, Ticked, Told
from app.services.reconcile_service import Ticks
from app.services.transfer_service import PaymentsUnanswered
from app.utils.account_validation import _anchor_schema
from app.utils.auth_helpers import get_or_404, require_owner
from app.utils.error_fragments import designed_error, flatten_schema_errors

#: What the window's form, and the questions in it, are found by.
_WINDOW = "#card-balance-window"
_QUESTIONS = "#payment-questions"

#: The box the window posts where it showed him a list.
_LIST_SHOWN = "list_shown"


@dataclass(frozen=True)
class CardTyped:
    """A balance typed for a card, not saved yet.

    Attributes:
        card: The card.
        revert_context: The normalized token of the screen its form was opened from.
        balance: The held balance typed.
        observed_on: The day it was typed for, or ``None`` where the box was blank.
    """

    card: Account
    revert_context: str | None
    balance: Decimal
    observed_on: date | None


def told_in_the_window(form: MultiDict) -> Told:
    """Return everything the window's *form* says about the balance.

    It says whether it showed a list, since one with nothing ticked posts nothing of it.

    A payment already marked Paid that he unticked is posted as an account's own list posts
    it, naming a balance.  This one is not stored yet, so which it names is not read: it can
    only be the one typed.

    Args:
        form: The submitted form.

    Raises:
        ValidationError: As :func:`~app.routes.accounts.reconcile.submitted_ticks`.
    """
    answers = submitted_answers(form)
    if _LIST_SHOWN not in form:
        return Told(answers=answers)
    left_out = frozenset(
        transfer_id for transfer_id, answer in submitted_balance_answers(form).items()
        if not answer.already_in
    )
    return Told(Ticked(submitted_ticks(form), left_out), answers)


def opened_over_the_form(
    typed: CardTyped, has_to_tell: CardHasToTell,
) -> ResponseReturnValue:
    """Answer the form's save with the window, which opens over it and leaves it as typed.

    Args:
        typed: The balance.
        has_to_tell: What there is to tick and answer.

    Returns:
        The designed 400: nothing was saved.
    """
    return designed_error(
        render_template(
            "accounts/_card_window_modal.html", **_window_context(typed, has_to_tell),
        ),
        400, reswap="none",
    )


def asked_again(refused: PaymentsUnanswered, told: Told) -> ResponseReturnValue:
    """Answer the window's save with its questions, the refusal beside what it is about.

    Args:
        refused: The save's refusal.
        told: What the window sent.

    Returns:
        The designed 400, for the questions' own place in the window.
    """
    return designed_error(
        render_template(
            "accounts/_payment_questions.html",
            **questions_context(refused.asked, told, refused),
        ),
        400, retarget=_QUESTIONS, reswap="innerHTML",
    )


def drawn_again(
    typed: CardTyped, refused: ValidationError | StaleDataError,
) -> ResponseReturnValue:
    """Answer the window with itself from what now stands, over a tick that was refused.

    Args:
        typed: The balance.
        refused: The refusal.

    Returns:
        The designed 400, in the window's own place.

    Raises:
        ValidationError: The day itself can no longer be typed for, which only the form
            can say.
    """
    has_to_tell = cash_anchor_service.what_a_card_has_to_tell(
        typed.card, typed.balance, anchor_service.resolve_observation_day(
            typed.card.user_id, typed.observed_on,
        ),
    )
    return designed_error(
        render_template(
            "accounts/_card_window.html", error=refusal_words(refused),
            **_window_context(typed, has_to_tell),
        ),
        400, retarget=_WINDOW, reswap="outerHTML",
    )


def _window_context(typed: CardTyped, has_to_tell: CardHasToTell) -> dict:
    """Return what the window is drawn from as it opens, with nothing ticked or answered.

    Args:
        typed: The balance.
        has_to_tell: What there is to tick and answer.
    """
    card, asked = typed.card, has_to_tell.asked
    nothing_ticked = Ticked(Ticks(set(), set(), {}, set(), {}))
    where = {"account_id": card.id, "revert": typed.revert_context}
    return {
        "account": card,
        "typed": liability_sign.worded_balance(card.account_type, typed.balance),
        "figure": liability_sign.shown_figure(card.account_type, typed.balance),
        "reconciled_through": asked.read_on,
        "outstanding": has_to_tell.to_tick,
        "marked": has_to_tell.marked,
        "ticks_open_on": has_to_tell.ticks_open_on,
        "list_shown": _LIST_SHOWN if has_to_tell.lists_something else None,
        "on_a_card": True,
        "panel_id": "card-balance-list",
        "save_url": url_for("accounts.true_up", **where),
        "questions_url": url_for("accounts.balance_questions", **where),
        **questions_context(
            asked, Told(nothing_ticked if has_to_tell.lists_something else None),
        ),
    }


@accounts_bp.route(
    "/accounts/<int:account_id>/balance-questions", methods=["POST"],
)
@require_owner
def balance_questions(account_id: int) -> ResponseReturnValue:
    """HTMX partial: what the window asks about the card's payments, as he ticks.

    A POST for the ticks it carries, a statement's worth, and it stores nothing: it is the
    save, taken back (:func:`app.services.cash_anchor_service.what_a_card_is_asked`).
    """
    card = get_or_404(Account, account_id)
    if card is None or not is_revolving(card):
        return "Not found", 404
    errors = _anchor_schema.validate(request.form)
    if errors:
        return flatten_schema_errors(errors), 400
    data: Mapping = _anchor_schema.load(request.form)
    typed = CardTyped(
        card, normalize_revert_context(request.args.get("revert")),
        liability_sign.held_balance(
            card.account_type, Decimal(str(data["anchor_balance"])),
        ),
        data.get("observed_on"),
    )
    try:
        told = told_in_the_window(request.form)
        asked = cash_anchor_service.what_a_card_is_asked(
            card, typed.balance,
            anchor_service.resolve_observation_day(card.user_id, typed.observed_on),
            told.ticked,
        ).asked
    except (ValidationError, StaleDataError) as refused:
        return drawn_again(typed, refused)
    return render_template(
        "accounts/_payment_questions.html",
        **questions_context(asked, told),
    )
