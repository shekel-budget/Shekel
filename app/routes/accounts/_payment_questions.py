"""
Shekel Budget App -- the questions about a card's unpaid payments

A card's balance is saved with an answer for each unpaid payment it could already hold
(**ruling#6503**, **ruling#6516**, **ruling#7165**).  This draws those questions, each box
as he left it or filled in, and reads the answers a page posts.  The window they stand in is
:mod:`app.routes.accounts._card_window`'s.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.cash_anchor_service import Told
from app.services.transfer_service import (
    PaymentAnswer,
    PaymentAsked,
    PaymentsAsked,
    PaymentsUnanswered,
)
from app.utils.account_validation import _payment_answer_schema
from app.utils.digit_strings import parse_row_id
from app.utils.money import ZERO

#: What the controls of one payment are named by, before its transfer id.
_ANSWER_PREFIX = "payment_answer-"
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
        form: The window's form.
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


def questions_context(
    asked: PaymentsAsked, told: Told, refused: PaymentsUnanswered | None = None,
) -> dict:
    """Return what ``accounts/_payment_questions.html`` draws once *told* is said.

    **The cursor starts on the first left to answer** where nothing stands before it, and
    after a refusal.  Under a list it stays where he is ticking.

    Args:
        asked: What the save asks, what *told* ticks counted in.
        told: What was said so far.  Its ticks are ``None`` where no list stands above.
        refused: The save's refusal, where that is what draws them, or ``None``.

    Returns:
        The template context.
    """
    given, listed = told.answers, told.ticked is not None
    payments = asked.asks(given)
    about = None if refused is None else refused.about
    needs_him = about or next(
        (payment.transfer_id for payment in payments if payment.heard(given) is None), None,
    )
    return {
        "questions": [
            _question(
                payment, payment.heard(given),
                error=refused.facts if about == payment.transfer_id else None,
                starts_here=(refused is not None or not listed)
                and payment.transfer_id == needs_him,
            )
            for payment in payments
        ],
        "read_on": asked.read_on,
        "lower_by": asked.lower_by if asked.lower_by > ZERO else None,
        "carried": asked.carried,
        "listed": listed,
        "ticked": listed and told.ticked.ticks.count > 0,
        "questions_error": refused.facts if refused is not None and about is None else None,
    }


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
