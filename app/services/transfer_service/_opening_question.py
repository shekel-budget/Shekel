"""
Shekel Budget App -- Transfer Service: WAS THIS MONEY IN THE BALANCE HE OPENED THE ACCOUNT WITH?

An account starts from the balance its owner typed when he added it.  Money moved into it or
out of it around that day was in that balance or was not, and no date says which: it is a
fact only he has (step#7251).  So the app asks, and never guesses (**ruling#7408**):

    "Is this transfer already in the $1,000.00 you opened Savings with on Oct 20?"

**What guessing cost** (measured at 7d5274fa8).  The $200.00 was in the $1,000.00.  Paid
pressed that day was refused; pressed three days later, or matched to checking's line of the
next day, it was saved with nothing asked and savings read $1,200.00.

**The answer is kept against the balance the opening names**
(:attr:`~app.services.typed_balances.CashOpeningFact.balance_id`), by the two links every
typed balance has: a Yes is the balance the side's record was found in, a No the balance it
came after (``money_writer``).  So a bank line posted later ends neither.

**Only a day he types for the account itself answers for him** (step#7251's Decision).  A day
its bank gives says when the bank was done with the money, and a line can post, or a list of
what the bank has taken can first show it, days after the figure he opened the account with
already had it.

**Asked before it is Paid as well** (**ruling#7409**), and only Paid waits for the answer.  A
Yes says the money moved, so it marks the transfer Paid (:func:`mark_as_moved`); a No is kept on
the transfer until Paid makes a record to keep it on (:func:`record_opening_answers`).

**Asked of a transfer planned by the day the account opened** (:mod:`._opening_reach`,
**ruling#7410**), and of any he has answered about.  A paid one planned later, by the end of the
next paycheck, says on its own page that it counts on top, for him to change
(:func:`opening_questions`, **ruling#7411**).

**Each account answers for itself.**  Of $200.00 between two accounts opened the same day,
savings may have had it while checking had not let it go.

**So a matched line and a tick on an account's list ask of both accounts**
(:func:`openings_left_to_ask`), the one whose bank it is as well.

**Typing the opening again asks again** (:mod:`._opening_retyped`): the new figure is a new
fact, and what he said of the old one is no answer about it.

**Not asked:** of a loan, which starts at the amount borrowed and not at a balance he read;
of an opening that names no balance, since nobody typed one; nor of a card a payment goes into,
whose own question (:mod:`._balance_question`) may be about what it was opened with.  **The
account that pays a card is asked about**, whatever is said of the card: $300.00 already out of
the $700.00 checking was opened with came out of it a second time where the card asked nothing.

Flask-isolated; it never commits, and flushes only as
:func:`~._balance_answer.side_id_of` says.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, or_

from app import ref_cache
from app.enums import SettledDayBasisEnum, StatusEnum
from app.exceptions import PageOutOfDate, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import liability_sign, money_writer
from app.services.account_projection import is_revolving
from app.services.cash_ledger import account_opening_fact
from app.services.money_moved import Side, every_transfer_on, payments_of
from app.services.pay_calendar import PayCalendar
from app.services.settle_day import SettleDay
from app.services.transfer_legs import preload_side_records, side_legs, transfer_sides
from app.services.transfer_service._balance_answer import side_id_of
from app.services.transfer_service._balance_question import (
    AnswerRefused,
    AskedBeforePaid,
    BalanceAnswer,
    said_as,
)
from app.services.transfer_service._card_dates import dated_from, say_the_plan_is_not_in
from app.services.transfer_service._could_hold import could_be_in
from app.services.transfer_service._opening_reach import (
    asked_of_the_opening,
    reject_one_planned_later,
)
from app.services.transfer_service._side_days import PairDays
from app.utils.balance_predicates import (
    enters_settled_band,
    is_projected_clause,
    settled_status_ids,
)
from app.utils.dates import day_with_year_if_not_this

#: What an answer about a balance the account no longer starts from is told.
ANOTHER_OPENING = (
    "Nothing was saved: this page was out of date. What the account was opened with has "
    "changed since it asked."
)

#: What a Yes is told beside a Cancelled in the same save.
_MOVED_AND_CANCELLED = (
    "Nothing was saved. Money that was already counted has moved, so this transfer cannot be "
    "cancelled. Answer No to cancel it."
)


@dataclass(frozen=True)
class OpeningQuestion:
    """Whether one account's opening balance already had a transfer's money.

    Attributes:
        account: The account.
        arriving: Whether the money comes into it; ``False`` where it leaves.
        opened_on: The day the account was opened.
        opened_with: The balance as its own form holds it.
        balance_id: That balance, a ``budget.account_anchor_history`` row.
        already_counted: What he has said: the balance had the money, or had already let it
            go.  ``None`` where nobody has.
        is_asked: Whether the app asks it, or he has answered it.  ``False`` where it only
            says what counts now.
    """

    account: Account
    arriving: bool
    opened_on: date
    opened_with: Decimal
    balance_id: int
    already_counted: bool | None
    is_asked: bool

    @property
    def waits(self) -> bool:
        """Return whether it is asked and nobody has answered."""
        return self.is_asked and self.already_counted is None

    def answer(self, already_counted: bool) -> BalanceAnswer:
        """Return the answer the page posts for one of the two choices.

        Args:
            already_counted: Which choice.
        """
        return BalanceAnswer(self.balance_id, already_counted)

    @property
    def opened_on_in_words(self) -> str:
        """Return the day as the question names it: ``Dec 24``, with a year not this one."""
        return day_with_year_if_not_this(self.opened_on)

    @property
    def asked_as(self) -> str:
        """Return what is asked, as part of a sentence saying that it was not answered."""
        verb = "in" if self.arriving else "out of"
        return (
            f"already {verb} the ${self.opened_with:,.2f} you opened {self.account.name} "
            f"with on {self.opened_on_in_words}"
        )


class OpeningUnanswered(AskedBeforePaid):
    """A save needs to know whether an opening balance had its money, and nobody has said.

    Attributes:
        questions: What is unanswered.  The page draws these, since a day given in the save can
            raise one that the transfer as it is stored does not.
    """

    def __init__(
        self, questions: "Iterable[OpeningQuestion]", *, marks_paid: bool = True,
    ) -> None:
        """Say which balance, or both.

        Args:
            questions: The unanswered questions, one or two.
            marks_paid: Whether the save would have marked the transfer Paid; ``False`` for one
                paid already, whose day it gives.
        """
        self.questions = tuple(questions)
        lead = "Not marked Paid yet." if marks_paid else "Nothing was saved."
        super().__init__(f"{lead} {_say_whether(self.questions)}")


def _say_whether(questions: "Iterable[OpeningQuestion]") -> str:
    """Return the sentence asking for the answer to each of *questions*."""
    asked = ", and whether it was ".join(question.asked_as for question in questions)
    return f"Say whether this money was {asked}."


@dataclass(frozen=True)
class _SideAsked:
    """One side of a transfer, as an act leaves it.

    Attributes:
        account: The account.
        arriving: Whether the money comes into it.
        side: What is recorded of it, or ``None`` for a transfer not paid.
        kept: The balance the transfer itself says the money was not in, or ``None``.
    """

    account: Account
    arriving: bool
    side: Side | None
    kept: int | None

    @property
    def dated_by_him(self) -> bool:
        """Return whether he typed this side's day, which is then the answer."""
        return (
            self.side is not None
            and self.side.bank_day.basis is SettledDayBasisEnum.ENTERED
        )

    def question(self, planned_for: date) -> OpeningQuestion | None:
        """Return what could be asked of its account's opening, or ``None`` for nothing.

        Args:
            planned_for: The day the transfer is planned for.
        """
        if self.account.account_type.has_amortization:
            return None
        opening = account_opening_fact(self.account.id)
        if opening.balance_id is None:
            return None
        return OpeningQuestion(
            account=self.account,
            arriving=self.arriving,
            opened_on=opening.opened_on,
            opened_with=liability_sign.shown_figure(
                self.account.account_type, opening.opening_equity,
            ),
            balance_id=opening.balance_id,
            already_counted=self._was_in(opening.balance_id),
            is_asked=(
                asked_of_the_opening(planned_for, opening.opened_on)
                or opening.balance_id in (self.found_in, self.came_after)
            ),
        )

    def _was_in(self, opened_with: int) -> bool | None:
        """Return what he has said of the balance *opened_with*, or ``None`` for nothing.

        That a balance typed since had the money says nothing of this one, which may have had
        it first.  That such a one had not got it does: this one had not either.
        """
        if self.found_in == opened_with:
            return True
        return None if self.came_after is None else False

    def left_open(self, planned_for: date) -> OpeningQuestion | None:
        """Return :meth:`question` unless a day he typed for this side is the answer.

        A Yes stands over its bank's later line, so it is said and may be changed still.

        Args:
            planned_for: As :meth:`question`.
        """
        question = self.question(planned_for)
        if question is None or (self.dated_by_him and not question.already_counted):
            return None
        return question

    @property
    def found_in(self) -> int | None:
        """Return the balance its record says had the money, or ``None``."""
        return None if self.side is None else self.side.balance_id

    @property
    def came_after(self) -> int | None:
        """Return the balance it says the money was not in, or ``None``."""
        return self.kept if self.side is None else self.side.after_balance_id


def opening_questions(
    transfer: Transfer, calendar: PayCalendar,
) -> tuple[OpeningQuestion, ...]:
    """Return what *transfer*'s own page says or asks of each account's opening balance.

    Args:
        transfer: The transfer, as stored.
        calendar: Its owner's pay calendar.

    Returns:
        None, one or two, the account the money leaves first.  Each it is asked about, and of
        one marked Paid each whose opening balance could have had it all the same: planned by
        the end of the paycheck after the one the account was opened in, the one reach the app
        has for that (:func:`~._could_hold.could_be_in`).  Never a card's for a payment into
        one.  None of a transfer closed at ``$0.00``, which moved no money for a balance to
        hold.
    """
    planned_for = dated_from(transfer)
    is_paid = transfer.status_id in settled_status_ids()
    return tuple(
        question for question in _left_open(transfer, planned_for)
        if question.is_asked or (
            is_paid and could_be_in(planned_for, question.opened_on, calendar)
        )
    )


def _left_open(transfer: Transfer, planned_for: date) -> tuple[OpeningQuestion, ...]:
    """Return what could be asked of each account's opening, asked or not.

    Args:
        transfer: The transfer.
        planned_for: The day it is planned for, which a save may be changing.
    """
    return tuple(
        question for side in _sides_asked(transfer)
        if (question := side.left_open(planned_for)) is not None
    )


def opening_asked_of_the_payer(
    transfer: Transfer, *, dated: date | None = None,
) -> OpeningQuestion | None:
    """Return what *transfer* asks, or was answered, of the opening of the account it leaves.

    Args:
        transfer: The transfer, as stored.
        dated: The day a save leaves it planned for, or ``None`` where it moves no date.
    """
    planned_for = dated_from(transfer) if dated is None else dated
    return next((
        question for question in _left_open(transfer, planned_for)
        if question.is_asked and not question.arriving
    ), None)


def asked_of_a_paid_one(
    transfer: Transfer, account: Account, *, was_in: bool,
) -> OpeningQuestion | None:
    """Return what *account*'s opening, just typed again, asks of a transfer marked Paid.

    By the rule every other door has, of a card a payment went into as well: a card's own
    question is put as the payment is marked Paid, and this one is.  **What says nothing about
    the new balance is no answer here**: that a balance typed since had the money, or that the
    old opening did.  One that had not got it says the new one, of the same day or earlier, had
    not either.

    Args:
        transfer: A transfer with a record on *account*.
        account: The account, its opening naming the balance just typed.
        was_in: Whether he had said a balance the account no longer reads had the money.  It is
            asked about then whatever day it has.

    Returns:
        The question, answered by nobody, or ``None``.

    Raises:
        ValidationError: It is planned after the day the account now opens, and had moved by it
            (:func:`~._opening_reach.reject_one_planned_later`).
    """
    side = next((
        side for side in _both_sides(transfer) if side.account.id == account.id
    ), None)
    question = None if side is None else side.question(dated_from(transfer))
    if question is None or side.came_after is not None:
        return None
    if not was_in:
        if side.dated_by_him:
            return None
        if not question.is_asked:
            reject_one_planned_later(transfer, account, side.side.bank_day.civil)
            return None
    return replace(question, already_counted=None)


def openings_left_to_ask(
    transfer: Transfer, *, dated: date | None = None,
) -> tuple[OpeningQuestion, ...]:
    """Return what a day a bank gives for either account leaves to ask of the openings.

    Args:
        transfer: The transfer, as stored.
        dated: The day the act leaves it planned for, or ``None`` where it moves no date.

    Returns:
        None, one or two, the account the money leaves first, answered by nobody yet.  Never
        one about a card a payment goes into.
    """
    planned_for = dated_from(transfer) if dated is None else dated
    return tuple(
        question for question in _left_open(transfer, planned_for) if question.waits
    )


def hear_what_was_left(
    questions: "tuple[OpeningQuestion, ...]", said: "Iterable[BalanceAnswer]", *, ends: str,
) -> tuple[BalanceAnswer, ...]:
    """Return the answers a bank's line needs, as the settle takes them, or refuse the line.

    A press may record several lines, and each that lacks nothing is, so the refusal speaks for
    its own line and asks for no reload: the line comes back open on the question.

    Args:
        questions: What :func:`openings_left_to_ask` or :func:`opening_asked_of_a_line` left.
        said: What the page posted, each answer naming its balance.
        ends: The sentence the refusal ends with.

    Returns:
        One answer a question, none where nothing is asked.

    Raises:
        ValidationError: One of them is not answered, or an answer is about a balance the
            account no longer starts from.
    """
    answers = {answer.balance_id: answer for answer in said}
    unanswered = [
        question for question in questions if question.balance_id not in answers
    ]
    if not unanswered:
        return tuple(answers[question.balance_id] for question in questions)
    if len(answers) > len(questions) - len(unanswered):
        names = " or ".join(question.account.name for question in unanswered)
        raise ValidationError(
            f"This page was out of date: what {names} was opened with has "
            f"changed since it was drawn. {ends}"
        )
    raise ValidationError(f"{_say_whether(unanswered)} {ends}")


def opening_asked_of_a_line(
    account: Account, posted_on: date, *, arriving: bool,
) -> OpeningQuestion | None:
    """Return what a line of another account's statement asks of *account*'s opening.

    For money no transfer holds yet, which the line is about to be made (step#5047).

    Args:
        account: The account at the other end of the line's money.
        posted_on: The line's day, which the transfer will be planned for.
        arriving: Whether the money comes into *account*.

    Returns:
        The question, or ``None``: the line is dated after the account was opened, nobody typed
        a balance, or it is a loan's, or a card's the money goes into.
    """
    if arriving and is_revolving(account):
        return None
    question = _SideAsked(account, arriving, None, None).question(posted_on)
    return question if question is not None and question.is_asked else None


def an_opening_lacked_a_transfer(account: Account) -> bool:
    """Return whether he has said the balance *account* was opened with had not got a transfer.

    Its edit page says so then of what may be dated by that day (step#7251).  That a balance
    typed since had not got one says it of the opening too, where the transfer was planned by
    the day it opened.

    Args:
        account: The account.
    """
    paid = [
        share.plan.transfer for share in every_transfer_on(account.id)
        if share.side.after_balance_id is not None
    ]
    preload_side_records(paid)
    planned = db.session.query(Transfer).filter(
        Transfer.is_deleted.is_(False),
        is_projected_clause(Transfer),
        or_(
            and_(
                Transfer.from_account_id == account.id,
                Transfer.paying_after_balance_id.isnot(None),
            ),
            and_(
                Transfer.to_account_id == account.id,
                Transfer.after_balance_id.isnot(None),
            ),
        ),
    ).all()
    return any(
        question.is_asked and question.already_counted is False
        for transfer in paid + planned for side in _both_sides(transfer)
        if side.account.id == account.id
        and (question := side.question(dated_from(transfer))) is not None
    )


def _sides_asked(transfer: Transfer) -> tuple[_SideAsked, ...]:
    """Return the sides of *transfer* asked about, the account the money leaves first.

    Not a card's a payment goes into, which has its own question.
    """
    sides = _both_sides(transfer)
    return sides[:1] if is_revolving(transfer.to_account) else sides


def _both_sides(transfer: Transfer) -> tuple[_SideAsked, ...]:
    """Return both sides of *transfer*, the account the money leaves first.

    None of one closed at ``$0.00``, which records neither.  A reader of a paid one loads its
    records first (:func:`~app.services.transfer_legs.preload_side_records`), else each side's
    is a query.
    """
    leaving = arriving = None
    if transfer.status_id in settled_status_ids():
        payments = payments_of(side_legs(transfer))
        if None in payments:
            return ()
        leaving, arriving = (payment.side for payment in payments)
    return (
        _SideAsked(
            transfer.from_account, False, leaving, transfer.paying_after_balance_id,
        ),
        _SideAsked(transfer.to_account, True, arriving, transfer.after_balance_id),
    )


def mark_as_moved(transfer: Transfer, updates: "dict[str, object]") -> None:
    """Turn a Yes about a transfer not paid into the Paid it means (this step's Decision).

    The $200.00 was already in the $1,000.00 savings was opened with, so it had moved.  Kept
    on a transfer still to come it would be counted twice, $1,200.00.  A payment into a card
    is marked Paid by a Yes about the card in the same way
    (:func:`~._balance_answer.mark_as_sent`).

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields, mutated in place: the status becomes Paid, which the
            save refuses of a cancelled one.

    Raises:
        AnswerRefused: The save also cancels the transfer.
    """
    if transfer.status_id in settled_status_ids() or not any(
        answer.already_in for answer in updates.get("opening_answers", ())
    ):
        return
    if updates.get("status_id") == ref_cache.status_id(StatusEnum.CANCELLED):
        raise AnswerRefused(_MOVED_AND_CANCELLED)
    updates["status_id"] = ref_cache.status_id(StatusEnum.DONE)


def heard_of_openings(
    transfer: Transfer, updates: "dict[str, object]", stated: PairDays, *, dated: date,
) -> tuple[BalanceAnswer, ...]:
    """Return what a save says of the openings its accounts started from that is news.

    Asked before the save's first write, so a refusal leaves the transfer untouched.  The
    popup of a paid transfer posts the answer it was drawn with on every save, which says
    nothing new, and a day typed for the account in the same save is heard over it.

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields.  ``opening_answers`` holds what he said, each answer naming
            its balance, and is left out by a save with nothing said.
        stated: The days the save states, by side.
        dated: The day the save leaves the transfer planned for.

    Returns:
        The answers to record (:func:`record_opening_answers`).

    Raises:
        OpeningUnanswered: The save marks it Paid, or gives a paid one a day for one of its
            accounts, with a question nobody has answered.
        AnswerRefused: A Yes beside a day he types for the same account.
        PageOutOfDate: An answer about a balance the account no longer starts from.
    """
    said = {
        answer.balance_id: answer for answer in updates.get("opening_answers", ())
    }
    marks_paid = enters_settled_band(
        transfer, updates.get("status_id", transfer.status_id),
    )
    must_know = marks_paid or stated.states_a_day
    if not said and not must_know:
        return ()
    heard, unanswered = [], []
    for question in _left_open(transfer, dated):
        answer = said.pop(question.balance_id, None)
        given = stated.income if question.arriving else stated.expense
        if given is not None and given.basis is SettledDayBasisEnum.ENTERED:
            _refuse_a_yes_beside_a_day(question, answer, given)
        elif answer is not None and answer.already_in is not question.already_counted:
            heard.append(answer)
        elif question.waits:
            unanswered.append(question)
    if said:
        raise PageOutOfDate(ANOTHER_OPENING)
    if unanswered and must_know:
        raise OpeningUnanswered(unanswered, marks_paid=marks_paid)
    return tuple(heard)


def _refuse_a_yes_beside_a_day(
    question: OpeningQuestion, answer: BalanceAnswer | None, given: SettleDay,
) -> None:
    """Refuse a new Yes about an opening beside a day he types for that account.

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
        f"Nothing was saved. Money dated {said_as(given.day)} on {question.account.name} was "
        f"not {question.asked_as}. Change that day, or answer No."
    )


def record_opening_answers(
    transfer: Transfer, heard: "Iterable[BalanceAnswer]",
) -> None:
    """Store what :func:`heard_of_openings` heard, on each account's own record.

    On the transfer while it has none, where it can only be a No (:func:`mark_as_moved`).

    Args:
        transfer: The transfer, the save's status and records written.
        heard: The answers.  A ``$0.00`` close moved no money and keeps none.
    """
    said = {answer.balance_id: answer for answer in heard}
    if not said:
        return
    for leg in transfer_sides(transfer):
        answer = said.get(account_opening_fact(leg.account_id).balance_id)
        side_id = None if answer is None else side_id_of(leg)
        if side_id is None:
            if answer is not None and transfer.status_id not in settled_status_ids():
                say_the_plan_is_not_in(leg, answer.balance_id)
            continue
        money_writer.not_in_balance(
            side_id, None if answer.already_in else answer.balance_id,
        )
        if answer.already_in:
            money_writer.in_balance([side_id], answer.balance_id)
