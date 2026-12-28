"""
Shekel Budget App -- Transfer Service: WHAT AN ACCOUNT WAS OPENED WITH IS TYPED AGAIN

The figure he types is a new fact about the money around that day, so the save asks about it
again (step#7251), of each transfer marked Paid that the new balance could have had:

    "Is the $200.00 from Checking (Oct 20) already in the $800.00 you typed for Oct 20?"

**What he said of the old balance is shown and never carried over.**  Savings was opened with
$1,000.00 and he said the $200.00 was in it.  Corrected to $800.00 because it was not: carried
over, his Yes reads $800.00, where 800 + 200 = $1,000.00 is right.  Corrected to $900.00 because
of a typing slip: dropped, it reads 900 + 200 = $1,100.00, where $900.00 is right.

**A transfer not marked Paid is not asked about**: it is in no balance until it is, and Paid
asks then.

**Everything else that names a balance the account no longer reads is ended**
(:func:`app.services.money_writer.forget_unread`), since the balance would look for one that is
not there.

Flask-isolated; it flushes and does NOT commit.  The opening's own door
(:func:`app.services.opening_service.apply_opening_restatement`) rolls back what a refusal here
leaves half written.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import money_writer
from app.services.cash_ledger import account_opening_fact
from app.services.money_moved import every_transfer_on
from app.services.transfer_legs import preload_side_records
from app.services.transfer_service._balance_question import (
    AnswerAsShown,
    AnswerRefused,
)
from app.services.transfer_service._card_dates import dated_from
from app.services.transfer_service._open_drop import forget_unread_drops
from app.services.transfer_service._opening_question import (
    OpeningQuestion,
    asked_of_a_paid_one,
    record_opening_answers,
)
from app.utils.dates import day_with_year_if_not_this

_UNANSWERED = (
    "Nothing was saved. Say whether the new balance already counts each of these transfers."
)


@dataclass(frozen=True)
class RetypeAnswer(AnswerAsShown):
    """What a person said of one transfer as they typed the opening again.

    What it is about is the balance as the page showed it (:attr:`TransferAsked.shown`).
    """

    #: Its day, then its figure, which can be below zero.
    _SPELLING = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}--?[0-9]+\.[0-9]{2}")


@dataclass(frozen=True)
class TransferAsked:
    """One transfer the opening's save asks about, as plain data.

    Read before the refusal rolls the save back, so a page can be drawn from it after.

    Attributes:
        transfer_id: The transfer.
        name: Its name.
        amount: What was moved.
        dated: The day it was planned for.
        other_account: The name of the account at its other end.
        question: What is asked, about the balance being typed.
        said_before: What he had said of the balance the account was opened with until now, or
            ``None`` where nobody had.
    """

    transfer_id: int
    name: str
    amount: Decimal
    dated: date
    other_account: str
    question: OpeningQuestion
    said_before: bool | None

    @property
    def shown(self) -> str:
        """Return which balance an answer is about: its day and its figure.

        It has no id he could answer about until it is saved.  With another figure typed since
        he answered, or another day, he has not answered about this one.
        """
        return f"{self.question.opened_on.isoformat()}-{self.question.opened_with:.2f}"

    @property
    def dated_in_words(self) -> str:
        """Return its day as the question names it: ``Dec 24``, with a year not this one."""
        return day_with_year_if_not_this(self.dated)

    def answer(self, already_in: bool) -> RetypeAnswer:
        """Return the answer the page posts for one of the two choices.

        Args:
            already_in: Which choice.
        """
        return RetypeAnswer(self.shown, already_in)

    def heard(self, answers: Mapping[int, RetypeAnswer]) -> bool | None:
        """Return whether *answers* says this very balance had it, or ``None`` for nothing.

        Args:
            answers: What was said, by transfer id.
        """
        answer = answers.get(self.transfer_id)
        return answer.already_in if answer is not None and answer.shown == self.shown else None


class TransfersUnanswered(AnswerRefused):
    """An opening's save was refused over the transfers it asks about; nothing is stored.

    Attributes:
        transfers: Every transfer it asks about, the answered ones among them.
    """

    def __init__(self, transfers: "tuple[TransferAsked, ...]") -> None:
        """Keep what is asked beside the facts every refusal carries."""
        super().__init__(_UNANSWERED)
        self.transfers = transfers


def ask_again_of_the_opening(
    account: Account, opened_with_before: int | None, answers: Mapping[int, RetypeAnswer],
) -> None:
    """Hear what the balance just typed as *account*'s opening had, of each transfer it could.

    Asked once the new opening stands in the session, so that every rule reads the one that
    will be stored.

    Args:
        account: The account.
        opened_with_before: The balance its opening named until now, or ``None``.
        answers: What was said, by transfer id.  One about another figure, or about a transfer
            that is not asked about, is no answer to anything.

    Raises:
        TransfersUnanswered: Nobody has answered about one of them.
        ValidationError: As :func:`~._opening_question.asked_of_a_paid_one`.
    """
    opened_with = account_opening_fact(account.id).balance_id
    said = money_writer.forget_unread(account.id, opened_with)
    forget_unread_drops(account)
    asked = _transfers_asked(account, opened_with_before, said)
    heard = {one.transfer_id: one.heard(answers) for one in asked}
    if None in heard.values():
        raise TransfersUnanswered(asked)
    for one in asked:
        record_opening_answers(
            db.session.get_one(Transfer, one.transfer_id),
            [one.question.answer(heard[one.transfer_id])],
        )
    db.session.flush()


def _transfers_asked(
    account: Account, opened_with_before: int | None, said: Mapping[int, bool],
) -> "tuple[TransferAsked, ...]":
    """Return what *account*'s new opening asks, oldest transfer first.

    Args:
        account: The account.
        opened_with_before: As :func:`ask_again_of_the_opening`.
        said: What was forgotten (:func:`app.services.money_writer.forget_unread`).
    """
    shares = every_transfer_on(account.id)
    preload_side_records([share.plan.transfer for share in shares])
    asked = []
    for share in shares:
        transfer = share.plan.transfer
        said_before = said.get(transfer.id)
        if share.side.balance_id is not None and share.side.balance_id == opened_with_before:
            # The opening moved to an earlier day, and that balance is still one of his.
            said_before = True
        question = asked_of_a_paid_one(
            transfer, account, was_in=said.get(transfer.id, False),
        )
        if question is None:
            continue
        other = transfer.from_account if question.arriving else transfer.to_account
        asked.append(TransferAsked(
            transfer_id=transfer.id, name=transfer.name, amount=share.amount.copy_abs(),
            dated=dated_from(transfer), other_account=other.name, question=question,
            said_before=said_before,
        ))
    return tuple(sorted(asked, key=lambda one: (one.dated, one.transfer_id)))
