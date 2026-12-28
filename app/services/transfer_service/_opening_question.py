"""
Shekel Budget App -- Transfer Service: WAS THIS MONEY IN THE BALANCE HE OPENED THE ACCOUNT WITH?

An account starts from the balance its owner typed when he added it.  Money moved into it or
out of it around that day was in that balance or was not, and no date says which: it is a
fact only he has (step#7251).  So the app asks, and never guesses:

    "You opened Savings with $1,000.00 on Oct 20.  Was this $200.00 already in that balance?"

**What guessing cost** (measured at 7d5274fa8).  The $200.00 was in the $1,000.00.  Paid
pressed that day was refused; pressed three days later, or matched to checking's line of the
next day, it was saved with nothing asked and savings read $1,200.00.

**The answer is kept against the balance the opening names**
(:attr:`~app.services.typed_balances.CashOpeningFact.balance_id`), by the two links every
typed balance has: a Yes is the balance the side's record was found in, a No the balance it
came after (``money_writer``).  So a bank line posted later ends neither.  A day somebody
gives the account's own side after its opening does answer it: that money was not in it.

**Each account answers for itself.**  Of $200.00 between two accounts opened the same day,
savings may have had it while checking had not let it go.

**Not asked:** of a loan, which starts at the amount borrowed and not at a balance he read;
of an opening that names no balance, since nobody typed one; nor of a card a payment goes into,
whose own question (:mod:`._balance_question`) may be about what it was opened with.  **The
account that pays a card is asked about**, whatever is said of the card: $300.00 already out of
the $700.00 checking was opened with came out of it a second time where the card asked nothing.

Flask-isolated; it never commits, and flushes only as
:func:`~._balance_answer.side_id_of` says.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.exceptions import PageOutOfDate
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import liability_sign, money_writer
from app.services.account_projection import is_revolving
from app.services.cash_ledger import account_opening_fact
from app.services.money_moved import Side, payment_of
from app.services.pay_calendar import PayCalendar, calendar_for
from app.services.settle_day import SettleDay
from app.services.transfer_legs import transfer_sides
from app.services.transfer_service._balance_answer import side_id_of
from app.services.transfer_service._balance_question import (
    AnswerRefused,
    AskedBeforePaid,
    BalanceAnswer,
    said_as,
)
from app.services.transfer_service._could_hold import could_be_in
from app.services.transfer_service._side_days import PairDays
from app.utils.balance_predicates import enters_settled_band, settled_status_ids
from app.utils.dates import display_today

#: What an answer about a balance the account no longer starts from is told.
ANOTHER_OPENING = (
    "Nothing was saved: this page was out of date. What the account was opened with has "
    "changed since it asked."
)


@dataclass(frozen=True)
class OpeningQuestion:
    """Whether one account's opening balance already had a transfer's money.

    Attributes:
        account_name: The account.
        arriving: Whether the money comes into it; ``False`` where it leaves.
        opened_on: The day the account was opened.
        opened_with: The balance as its own form holds it.
        balance_id: That balance, a ``budget.account_anchor_history`` row.
        already_counted: What he has said: the balance had the money, or had already let it
            go.  ``None`` where nobody has.
    """

    account_name: str
    arriving: bool
    opened_on: date
    opened_with: Decimal
    balance_id: int
    already_counted: bool | None

    def answer(self, already_counted: bool) -> BalanceAnswer:
        """Return the answer the page posts for one of the two choices.

        Args:
            already_counted: Which choice.
        """
        return BalanceAnswer(self.balance_id, already_counted)

    @property
    def asked_as(self) -> str:
        """Return what is asked, as part of a sentence saying that it was not answered."""
        verb = "in" if self.arriving else "out of"
        return (
            f"already {verb} the ${self.opened_with:,.2f} you opened {self.account_name} "
            f"with on {said_as(self.opened_on)}"
        )


class OpeningUnanswered(AskedBeforePaid):
    """Paid was pressed on a transfer an opening balance could hold, and nobody has said."""

    def __init__(self, questions: "Iterable[OpeningQuestion]") -> None:
        """Say which balance, or both.

        Args:
            questions: The unanswered questions, one or two.
        """
        asked = ", and whether it was ".join(question.asked_as for question in questions)
        super().__init__(f"Not marked Paid yet. Say whether this money was {asked}.")


@dataclass(frozen=True)
class _SideAsked:
    """One side of a transfer, as an act leaves it.

    Attributes:
        account: The account.
        arriving: Whether the money comes into it.
        side: What is recorded of it, or ``None`` for a transfer not paid.
        kept: The balance a transfer not paid says its money came after, or ``None``.
    """

    account: Account
    arriving: bool
    side: Side | None
    kept: int | None

    @property
    def dated_itself(self) -> bool:
        """Return whether somebody has given this side a day, which is then the answer."""
        return self.side is not None and self.side.bank_day.basis is not None

    def question(self) -> OpeningQuestion | None:
        """Return what could be asked of its account's opening, or ``None`` for nothing."""
        if self.account.account_type.has_amortization:
            return None
        opening = account_opening_fact(self.account.id)
        if opening.balance_id is None:
            return None
        return OpeningQuestion(
            account_name=self.account.name,
            arriving=self.arriving,
            opened_on=opening.opened_on,
            opened_with=liability_sign.shown_figure(
                self.account.account_type, opening.opening_equity,
            ),
            balance_id=opening.balance_id,
            # Money he found in a balance typed since, or not in one, was not in the first.
            already_counted=(
                None if self.found_in is None and self.came_after is None
                else self.found_in == opening.balance_id
            ),
        )

    @property
    def found_in(self) -> int | None:
        """Return the balance its record says had the money, or ``None``."""
        return None if self.side is None else self.side.balance_id

    @property
    def came_after(self) -> int | None:
        """Return the balance it says the money was not in, or ``None``."""
        return self.kept if self.side is None else self.side.after_balance_id


def opening_questions(
    transfer: Transfer, calendar: PayCalendar, *, planned_for: date,
    sent_on: date | None = None,
) -> tuple[OpeningQuestion, ...]:
    """Return the question each account of *transfer* raises about its opening balance.

    It is raised where the balance could hold the money: by a transfer planned by the end of
    the paycheck after the one the account was opened in, the one reach the app has for that
    (:func:`~._could_hold.could_be_in`, **ruling#7165**), and by one paid, or sent, on or before
    the day it was opened, however far on it was planned.  And by one he has answered this very
    question of, so that the page can say what he said.

    Args:
        transfer: The transfer.
        calendar: Its owner's pay calendar.
        planned_for: The day it is planned for, which a save may be changing.
        sent_on: The day a save says a payment into a card was sent, or ``None``.

    Returns:
        None, one or two, the account the money leaves first.  The card's is not among them for
        a payment into one.  None of a transfer closed at
        ``$0.00``, which moved no money for a balance to hold.
    """
    sides = _sides_of(transfer)
    if sides is None:
        return ()
    if is_revolving(transfer.to_account):
        sides = sides[:1]
    paid_on = _paid_on(transfer)
    if sent_on is not None:
        paid_on = min(paid_on, sent_on)
    raised = [(one, one.question()) for one in sides if not one.dated_itself]
    return tuple(
        question for side, question in raised
        if question is not None and (
            question.balance_id in (side.found_in, side.came_after)
            or could_be_in(planned_for, question.opened_on, calendar)
            or paid_on <= question.opened_on
        )
    )


def _sides_of(transfer: Transfer) -> tuple[_SideAsked, _SideAsked] | None:
    """Return *transfer*'s two sides, the account the money leaves first.

    ``None`` for one closed at ``$0.00``, which records neither.
    """
    leaving = arriving = None
    if transfer.status_id in settled_status_ids():
        payments = [payment_of(leg) for leg in transfer_sides(transfer)]
        if None in payments:
            return None
        leaving, arriving = (payment.side for payment in payments)
    return (
        _SideAsked(transfer.from_account, False, leaving, None),
        _SideAsked(transfer.to_account, True, arriving, transfer.after_balance_id),
    )


def _paid_on(transfer: Transfer) -> date:
    """Return the day *transfer* was paid, or today, when Paid would be pressed."""
    record = (
        transfer_sides(transfer)[0].record
        if transfer.status_id in settled_status_ids() else None
    )
    return display_today() if record is None else record.purchased_on


def heard_of_openings(
    transfer: Transfer, updates: "dict[str, object]", stated: PairDays, *, dated: date,
) -> tuple[BalanceAnswer, ...]:
    """Return what a save says of the openings its accounts started from that is news.

    Asked before the save's first write, so a refusal leaves the transfer untouched.  The
    popup of a paid transfer posts the answer it was drawn with on every save, which says
    nothing new, and a day given for the account in the same save is heard over it.

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields.  ``opening_answers`` is present where the door hears a
            person, and holds what he said, each answer naming its balance.
        stated: The days the save states, by side.
        dated: The day the save leaves the transfer planned for.

    Returns:
        The answers to record (:func:`record_opening_answers`), of a transfer the save
        leaves paid; none otherwise, since an unpaid one is in no balance.

    Raises:
        OpeningUnanswered: The save marks it Paid with a question nobody has answered.
        AnswerRefused: A Yes beside a day he gives the same account.
        PageOutOfDate: An answer about a balance the account no longer starts from.
    """
    if "opening_answers" not in updates:
        return ()
    status_id = updates.get("status_id", transfer.status_id)
    if status_id not in settled_status_ids():
        return ()
    said = {answer.balance_id: answer for answer in updates["opening_answers"]}
    heard, unanswered = [], []
    of_the_card = updates.get("balance_answer")
    questions = opening_questions(
        transfer, calendar_for(transfer.user_id), planned_for=dated,
        sent_on=None if of_the_card is None else of_the_card.sent_on,
    )
    for question in questions:
        answer = said.pop(question.balance_id, None)
        given = stated.income if question.arriving else stated.expense
        if given is not None:
            _refuse_a_yes_beside_a_day(question, answer, given)
        elif answer is not None and answer.already_in is not question.already_counted:
            heard.append(answer)
        elif question.already_counted is None:
            unanswered.append(question)
    if said:
        raise PageOutOfDate(ANOTHER_OPENING)
    if unanswered and enters_settled_band(transfer, status_id):
        raise OpeningUnanswered(unanswered)
    return tuple(heard)


def _refuse_a_yes_beside_a_day(
    question: OpeningQuestion, answer: BalanceAnswer | None, given: SettleDay,
) -> None:
    """Refuse a new Yes about an opening beside a day the same save gives that account.

    The day is after the opening, or it would be refused itself, so one of the two is wrong.

    Args:
        question: The question.
        answer: What he said of it, or ``None``.
        given: The day.

    Raises:
        AnswerRefused: As above.
    """
    if answer is None or not answer.already_in or question.already_counted:
        return
    raise AnswerRefused(
        f"Nothing was saved. Money dated {said_as(given.day)} on {question.account_name} was "
        f"not {question.asked_as}. Change that day, or answer No."
    )


def record_opening_answers(
    transfer: Transfer, heard: "Iterable[BalanceAnswer]",
) -> None:
    """Store what :func:`heard_of_openings` heard, on each account's own record.

    Args:
        transfer: The transfer, marked Paid and its records written.
        heard: The answers.  A ``$0.00`` close moved no money and keeps none.
    """
    said = {answer.balance_id: answer for answer in heard}
    if not said:
        return
    for leg in transfer_sides(transfer):
        answer = said.get(account_opening_fact(leg.account_id).balance_id)
        side_id = None if answer is None else side_id_of(leg)
        if side_id is None:
            continue
        money_writer.not_in_balance(
            side_id, None if answer.already_in else answer.balance_id,
        )
        if answer.already_in:
            money_writer.in_balance([side_id], answer.balance_id)
