"""
Shekel Budget App -- the questions about a card's payments

A card's balance is saved with an answer for each payment it could already hold, unpaid
(**ruling#6503**, **ruling#6516**, **ruling#7165**) or marked Paid since (**ruling#7331**).
This draws those questions, each box as he left it or filled in, and reads the answers a page
posts.  They stand in the window
over the balance's form (:mod:`app.routes.accounts._card_window`), and on the card's own page
where one comes up once the balance is saved (:mod:`app.routes.card.balance_question`).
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
    YesAsks,
)
from app.utils.account_validation import _payment_answer_schema
from app.utils.digit_strings import parse_row_id
from app.utils.money import ZERO

#: What the controls of one payment are named by, before its transfer id.
_ANSWER_PREFIX = "payment_answer-"
_DAY_PREFIX = "payment_sent_on-"
_AMOUNT_PREFIX = "payment_amount-"
_OPENING_PREFIX = "payment_opening-"
_PAYING_PREFIX = "payment_paying-"


@dataclass(frozen=True)
class Place:
    """Where on a page the questions stand.

    Attributes:
        control: What the ids of their controls begin with.  Each place's own, since the
            window opens over the card's page, which can be asking about the same payment.
        opens_on_it: Whether the cursor starts on the first question as they are drawn, and
            not only once a save is refused.
    """

    control: str
    opens_on_it: bool


#: The window over a card's balance form, with no list to tick above them.
IN_THE_WINDOW = Place(control="payment-question", opens_on_it=True)


@dataclass(frozen=True)
class AmountBox:
    """How much was sent of a payment the card works out, as the page's box holds it.

    Attributes:
        value: The amount given, else the one it is filled in with
            (:attr:`~app.services.transfer_service.YesAsks.sent`).
        is_wrong: Whether the one given was refused: blank, or no more than ``$0.00``.
    """

    value: Decimal
    is_wrong: bool


@dataclass(frozen=True)
class YesBoxes:
    """What stands in the boxes a Yes about one payment opens.

    Attributes:
        sent_on: The day: the one given, else the one filled in for him.
        amount: How much was sent; ``None`` where the payment has an amount of its own.
        opening_chosen: What was said already of the balance the paying account was opened
            with; ``None`` until there is an answer, and for one about another balance.
        paying_chosen: The same of the last balance typed for that account.
    """

    sent_on: date
    amount: AmountBox | None
    opening_chosen: bool | None
    paying_chosen: bool | None


@dataclass(frozen=True)
class PaymentQuestion:
    """One payment as the page asks about it.

    Attributes:
        payment: The payment.
        control: The prefix of its controls' ids.
        chosen: The answer given already, where the question is drawn again; ``None`` until
            there is one, and for one given before the payment last changed.
        yes: What stands in the boxes its Yes opens; ``None`` where it opens none, the payment
            marked Paid already.
        error: Why the answer was refused, or ``None``.
        starts_here: Whether the cursor starts on it: the one the refusal is about, else
            the first still to be answered.
    """

    payment: PaymentAsked
    control: str
    chosen: bool | None
    yes: YesBoxes | None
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
    def opening_field(self) -> str:
        """Return the name the answer about the paying account's opening posts under."""
        return f"{_OPENING_PREFIX}{self.payment.transfer_id}"

    @property
    def paying_field(self) -> str:
        """Return the name the answer about that account's last balance posts under."""
        return f"{_PAYING_PREFIX}{self.payment.transfer_id}"


def submitted_answers(form: Mapping[str, str]) -> dict[int, PaymentAnswer]:
    """Return what *form* says of each payment, by transfer id.

    A value that spells no answer is left out, and the save then asks again.

    Args:
        form: The submitted form.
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
            "opening": form.get(f"{_OPENING_PREFIX}{transfer_id}", ""),
            "paying": form.get(f"{_PAYING_PREFIX}{transfer_id}", ""),
        }
        if not _payment_answer_schema.validate(said):
            answers[transfer_id] = _payment_answer_schema.load(said)
    return answers


def questions_context(
    asked: PaymentsAsked, told: Told, refused: PaymentsUnanswered | None = None,
    place: Place = IN_THE_WINDOW,
) -> dict:
    """Return what ``accounts/_payment_questions.html`` draws once *told* is said.

    **The cursor starts on the first left to answer** after a refusal, and as the window
    opens with nothing to tick.  Under a list it stays where he is ticking.

    Args:
        asked: What the save asks, what *told* ticks counted in.
        told: What was said so far.  Its ticks are ``None`` where no list stands above.
        refused: The save's refusal, where that is what draws them, or ``None``.
        place: Where they stand.

    Returns:
        The template context.
    """
    given, listed = told.answers, told.ticked is not None
    takes_the_cursor = refused is not None or (place.opens_on_it and not listed)
    payments = asked.asks(given)
    about = None if refused is None else refused.about
    needs_him = about or next(
        (payment.transfer_id for payment in payments if payment.heard(given) is None), None,
    )
    return {
        "questions": [
            _question(
                payment, payment.heard(given),
                control=f"{place.control}-{payment.transfer_id}",
                error=refused.facts if about == payment.transfer_id else None,
                starts_here=takes_the_cursor and payment.transfer_id == needs_him,
            )
            for payment in payments
        ],
        "read_on": asked.read_on,
        "lower_by": asked.lower_by if asked.lower_by > ZERO else None,
        "carried": asked.carried,
        "counted": [(payment, None) for payment in asked.counted],
        "listed": listed,
        "ticked": listed and told.ticked.ticks.count > 0,
        "questions_error": refused.facts if refused is not None and about is None else None,
    }


def _question(
    payment: PaymentAsked, answer: PaymentAnswer | None, *,
    control: str, error: str | None, starts_here: bool,
) -> PaymentQuestion:
    """Return one payment as the page draws it, each box as he left it or filled in.

    Args:
        payment: The payment.
        answer: What was said of it, or ``None``.
        control: The prefix of its controls' ids.
        error: Why that was refused, or ``None``.
        starts_here: Whether the cursor starts on it.
    """
    return PaymentQuestion(
        payment=payment, control=control,
        chosen=None if answer is None else answer.already_in,
        yes=None if payment.yes is None else _yes_boxes(payment, payment.yes, answer),
        error=error, starts_here=starts_here,
    )


def _yes_boxes(
    payment: PaymentAsked, asks: YesAsks, answer: PaymentAnswer | None,
) -> YesBoxes:
    """Return what stands in the boxes a Yes about an unpaid payment opens.

    Args:
        payment: The payment.
        asks: What its Yes goes on to say.
        answer: What was said of it, or ``None``.
    """
    said = PaymentAnswer(payment.shown, False) if answer is None else answer
    sent = asks.sent if said.amount is None else said.amount
    is_wrong = said.already_in and payment.sent(said) is None
    return YesBoxes(
        sent_on=asks.sent_on if said.sent_on is None else said.sent_on,
        amount=AmountBox(sent, is_wrong) if payment.asks_amount else None,
        opening_chosen=None if asks.opening is None else asks.opening.heard(said.opening),
        paying_chosen=None if asks.paying is None else asks.paying.heard(said.paying),
    )
