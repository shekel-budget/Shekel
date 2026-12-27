"""
Shekel Budget App -- the window that asks about a card's unpaid payments

A card's balance is saved with an answer for each unpaid payment it could already hold
(**ruling#6503**, **ruling#6516**, **ruling#7165**).  The form asks nothing while it is
typed in: Enter sends it, the save says what it needs to know
(:class:`~app.services.transfer_service.PaymentsUnanswered`), and that is drawn here as a
window over the form (**ruling#6697**).

:mod:`app.routes.accounts.anchor` owns the save and :mod:`app.routes.accounts.difference`
the comparison beneath the questions; both read the answers through
:func:`submitted_answers`, so the comparison counts what the save would record.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from flask import render_template, url_for
from flask.typing import ResponseReturnValue

from app.models.account import Account
from app.services import liability_sign
from app.services.transfer_service import (
    PaymentAnswer,
    PaymentAsked,
    PaymentsUnanswered,
)
from app.utils.account_validation import _payment_answer_schema
from app.utils.digit_strings import parse_row_id
from app.utils.error_fragments import designed_error
from app.utils.money import ZERO

#: What the controls of one payment are named by, before its transfer id.
_ANSWER_PREFIX = "payment_answer-"
_DRAWN_PREFIX = "payment_asked-"
_DAY_PREFIX = "payment_sent_on-"
_AMOUNT_PREFIX = "payment_amount-"
_PAYING_PREFIX = "payment_paying-"


@dataclass(frozen=True)
class AmountBox:
    """How much was sent of a payment the card works out, as the window's box holds it.

    Attributes:
        value: The amount given, else the one it is filled in with
            (:attr:`~app.services.transfer_service.YesAsks.sent`).
        is_wrong: Whether the one given was refused: blank, or no more than ``$0.00``.
    """

    value: Decimal
    is_wrong: bool


@dataclass(frozen=True)
class PaymentQuestion:
    """One payment as the window asks about it.

    Attributes:
        payment: The payment.
        chosen: The answer given already, where the window is drawn again; ``None`` until
            there is one, and for one given before the payment last changed.
        sent_on: The day in the Yes's box: the one given, else the one filled in for him.
        amount: The Yes's box for how much was sent; ``None`` where the payment has an
            amount of its own.
        paying_chosen: What was said already of the paying account's balance, as
            :attr:`chosen` is; ``None`` too for one said of a balance typed since.
        error: Why the answer was refused, or ``None``.
        starts_here: Whether the cursor starts on it: the one the refusal is about, else
            the first still to be answered.
    """

    payment: PaymentAsked
    chosen: bool | None
    sent_on: date
    amount: AmountBox | None
    paying_chosen: bool | None
    error: str | None
    starts_here: bool

    @property
    def field(self) -> str:
        """Return the name its answer posts under."""
        return f"{_ANSWER_PREFIX}{self.payment.transfer_id}"

    @property
    def drawn_field(self) -> str:
        """Return the name of the box that says the window asks about it.

        Its answer cannot say so: a choice nobody has made posts nothing.
        """
        return f"{_DRAWN_PREFIX}{self.payment.transfer_id}"

    @property
    def day_field(self) -> str:
        """Return the name the day it was sent posts under."""
        return f"{_DAY_PREFIX}{self.payment.transfer_id}"

    @property
    def amount_field(self) -> str:
        """Return the name the amount sent posts under."""
        return f"{_AMOUNT_PREFIX}{self.payment.transfer_id}"

    @property
    def paying_field(self) -> str:
        """Return the name the answer about the paying account posts under."""
        return f"{_PAYING_PREFIX}{self.payment.transfer_id}"

    @property
    def control(self) -> str:
        """Return the prefix of its controls' ids."""
        return f"payment-question-{self.payment.transfer_id}"


def submitted_answers(form: Mapping[str, str]) -> dict[int, PaymentAnswer]:
    """Return what *form* says of each payment, by transfer id.

    A value that spells no answer is left out, and the save then asks again.

    Args:
        form: The window's form, or the query string its comparison is asked with.
    """
    answers = {}
    for field, posted in form.items():
        if not field.startswith(_ANSWER_PREFIX):
            continue
        transfer_id = parse_row_id(field.removeprefix(_ANSWER_PREFIX))
        if transfer_id is None:
            continue
        said = {
            "answer": posted,
            "sent_on": form.get(f"{_DAY_PREFIX}{transfer_id}", ""),
            "amount": form.get(f"{_AMOUNT_PREFIX}{transfer_id}", ""),
            "paying": form.get(f"{_PAYING_PREFIX}{transfer_id}", ""),
        }
        if not _payment_answer_schema.validate(said):
            answers[transfer_id] = _payment_answer_schema.load(said)
    return answers


def questions_drawn(form: Mapping[str, str]) -> frozenset[int]:
    """Return the payments the window *form* came from asks about, by transfer id.

    Args:
        form: The query string its comparison is asked with.
    """
    ids = (
        parse_row_id(field.removeprefix(_DRAWN_PREFIX))
        for field in form if field.startswith(_DRAWN_PREFIX)
    )
    return frozenset(transfer_id for transfer_id in ids if transfer_id is not None)


def payment_questions_response(
    account: Account, revert_context: str | None, balance: Decimal,
    refused: PaymentsUnanswered, given: Mapping[int, PaymentAnswer] | None,
) -> ResponseReturnValue:
    """Answer a card's save with the window that asks what it needs to know.

    The form's own save opens the window over the form, which is left as it was typed.
    The window's save draws the window again, with the refusal and the answers given.

    Args:
        account: The card.
        revert_context: The normalized token of the screen the form was opened from.
        balance: The held balance typed.
        refused: The save's refusal.
        given: The answers the window sent, or ``None`` where the form sent the save,
            which has asked nothing yet and so has nothing to be told.

    Returns:
        The designed 400.
    """
    context = {
        "account": account,
        "typed": liability_sign.worded_balance(account.account_type, balance),
        "figure": liability_sign.shown_figure(account.account_type, balance),
        "read_on": refused.asked.read_on,
        "lower_by": refused.asked.lower_by if refused.asked.lower_by > ZERO else None,
        "save_url": url_for(
            "accounts.true_up", account_id=account.id, revert=revert_context,
        ),
        "questions": _questions(refused, given or {}),
        "error": refused.facts if given is not None and refused.about is None else None,
    }
    if given is None:
        return designed_error(
            render_template("accounts/_payment_questions_modal.html", **context),
            400, reswap="none",
        )
    return designed_error(
        render_template("accounts/_payment_questions.html", **context),
        400, retarget="#payment-questions",
    )


def _questions(
    refused: PaymentsUnanswered, given: Mapping[int, PaymentAnswer],
) -> list[PaymentQuestion]:
    """Return each payment *refused* asks about as the window draws it.

    Args:
        refused: The save's refusal.
        given: The answers sent, by transfer id.
    """
    heard = [(payment, payment.heard(given)) for payment in refused.payments]
    needs_him = refused.about or next(
        (payment.transfer_id for payment, answer in heard if answer is None), None,
    )
    return [
        _question(
            payment, answer,
            error=refused.facts if refused.about == payment.transfer_id else None,
            starts_here=payment.transfer_id == needs_him,
        )
        for payment, answer in heard
    ]


def _question(
    payment: PaymentAsked, answer: PaymentAnswer | None, *,
    error: str | None, starts_here: bool,
) -> PaymentQuestion:
    """Return one payment as the window draws it, each box as he left it or filled in.

    Args:
        payment: The payment.
        answer: What was said of it, or ``None``.
        error: Why that was refused, or ``None``.
        starts_here: Whether the cursor starts on it.
    """
    chosen = paying_chosen = None
    sent_on, sent, is_wrong = payment.yes.sent_on, payment.yes.sent, False
    if answer is not None:
        chosen = answer.already_in
        sent_on = sent_on if answer.sent_on is None else answer.sent_on
        sent = sent if answer.amount is None else answer.amount
        is_wrong = answer.already_in and payment.sent(answer) is None
        if payment.yes.paying is not None:
            paying_chosen = payment.yes.paying.heard(answer.paying)
    return PaymentQuestion(
        payment=payment, chosen=chosen, sent_on=sent_on,
        amount=AmountBox(sent, is_wrong) if payment.yes.asks_amount else None,
        paying_chosen=paying_chosen, error=error, starts_here=starts_here,
    )
