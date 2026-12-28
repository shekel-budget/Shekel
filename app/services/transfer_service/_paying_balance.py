"""
Shekel Budget App -- Transfer Service: HAD CHECKING'S BANK TAKEN A PAYMENT YET?

A card's website drops as soon as a payment is sent, and the paying account's bank can take
the money days later.  So a payment already in the card's balance may still have been inside
the balance typed for the account that paid it, and under a Yes the app asks
(**ruling#6763**):

    "Was it already out of the $2,000.00 you typed for Checking?"

**The example** (made up).  Checking's records hold $2,000.00.  On Jan 13 $200.00 is sent to
the card, then $2,000.00 is typed for checking and $800.00 for the card, and he answers Yes.
Checking holds 2,000 - 200 = $1,800.00 either way, a balance typed for it being a check
(ruling#5020, step#1226); the answer says what the $2,000.00 is compared with.  Already out:
the $1,800.00, so $200.00 is unexplained.  Not yet: the $2,000.00 it still held, so nothing is.
An account its typed balance SETS takes the answer into its balance: $2,000.00, or $1,800.00.

**A day cannot hold the answer**: a balance closes its own day, and with both typed on the
day he sent it, the next day is in the future, which Paid refuses.  So No names the balance on
the payment's own record of that account
(:attr:`~app.models.transaction_entry.TransactionEntry.after_balance_id`), and only a balance
typed later holds the money.  **Yes links the record to the balance** (step#6768), which then
holds it whatever day the account's own line posts: $2,000.00 typed for checking for Jan 17,
the $200.00 already out of it, and checking's line of Jan 18 matched, is still compared with
the $1,800.00.

**The balance asked about is the last typed for the account**, and only where the payment was
sent on or before its day: one sent after it was plainly not out of it.

**A payment planned by the day the account was opened is asked about that opening first**,
whatever he says of the card (:mod:`._opening_question`, step#7251), and about the last balance
under a No to it.  Already out of the $700.00 checking opened with, it was out of every balance
typed since, so a Yes leaves nothing to ask.  The window a card's balance opens has no question of
the opening's beside it, so its own Yes asks that too (:func:`opening_of_the_payer`).

Flask-isolated; it never commits, and flushes only as
:func:`~._balance_answer.side_id_of` says.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.enums import SettledDayBasisEnum
from app.exceptions import PageOutOfDate
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import liability_sign, money_writer
from app.services.cash_ledger import CashAnchorFact, cash_anchor_facts
from app.services.money_moved import payment_of
from app.services.transfer_legs import transfer_sides
from app.services.transfer_service._balance_answer import side_id_of
from app.services.transfer_service._balance_question import (
    AnswerRefused,
    BalanceAnswer,
    a_balance_has,
    said_as,
)
from app.services.transfer_service._could_hold import records_reach
from app.services.transfer_service._opening_question import (
    ANOTHER_OPENING,
    OpeningQuestion,
    opening_asked_of_the_payer,
)
from app.utils.balance_predicates import is_projected, settled_status_ids


@dataclass(frozen=True)
class PayingQuestion:
    """Whether a payment was already out of a balance typed for the account paying it.

    The last one, or in a card's window the one it was opened with as well.

    Attributes:
        account_name: The paying account.
        typed: That balance as its own form holds it.
        balance: The balance.
        already_out: The answer the page is drawn with: what the account counts now for a
            payment marked Paid, ``None`` for one that is not.
        after: What the account was opened with, where that is asked about first, or ``None``.
        opening: The question about what the account was opened with, where *balance* is that,
            which is then asked in its words (ruling#7408), or ``None``.
    """

    account_name: str
    typed: Decimal
    balance: CashAnchorFact
    already_out: bool | None
    after: OpeningQuestion | None = None
    opening: OpeningQuestion | None = None

    def is_left_by(self, openings: "Iterable[BalanceAnswer]", sent_on: date | None) -> bool:
        """Return whether what is said of the opening leaves this to ask.

        Args:
            openings: What the page said of openings, this account's or another's.
            sent_on: The day a Yes says it was sent, or ``None`` where it says none.

        Returns:
            ``False`` for one already out of the opening, and while nobody has said, unless it
            was sent after the account was opened.
        """
        if self.after is None:
            return True
        said = next((
            answer.already_in for answer in openings
            if answer.balance_id == self.after.balance_id
        ), self.after.already_counted)
        if said is None:
            return sent_on is not None and sent_on > self.after.opened_on
        return not said

    def asks_of(self, sent_on: date) -> bool:
        """Return whether a payment sent on *sent_on* could be in or out of the balance.

        Args:
            sent_on: The day it was sent.
        """
        return sent_on <= self.balance.observed_on.civil

    def answer(self, already_out: bool) -> BalanceAnswer:
        """Return the answer the page posts for one of the two choices.

        Args:
            already_out: Which choice.  The balance counts a payment it is already out of.
        """
        return BalanceAnswer(self.balance.anchor_id, already_out)

    def heard(self, said: BalanceAnswer | None) -> bool | None:
        """Return what *said* says of this balance, or ``None`` where it says nothing of it.

        Args:
            said: What a page posted, which may be about an older balance.
        """
        if said is None or said.balance_id != self.balance.anchor_id:
            return None
        return said.already_in

    @property
    def unanswered(self) -> str:
        """Return what a save that needs the answer and has none is told."""
        if self.opening is not None:
            return f"Nothing was saved. Say whether this payment was {self.opening.asked_as}."
        return (
            "Nothing was saved. Say whether this payment was already out of the balance "
            f"you typed for {self.account_name} for {said_as(self.balance.observed_on.civil)}."
        )

    @property
    def out_of_date(self) -> str:
        """Return what an answer about an older balance is told."""
        if self.opening is not None:
            return ANOTHER_OPENING
        return (
            "Nothing was saved: this page was out of date. The balance it asked about is "
            f"no longer the last one typed for {self.account_name}."
        )


def paying_question(
    transfer: Transfer, *, dated: date | None = None,
) -> PayingQuestion | None:
    """Return the question a Yes about *transfer* goes on to ask, or ``None`` for none.

    Args:
        transfer: A payment into a card.
        dated: The day a save leaves it planned for, or ``None`` where it moves no date.

    Returns:
        The :class:`PayingQuestion`.  ``None`` where no balance typed for the paying account
        since it was opened could hold the payment, or he has said it was already out of what
        the account was opened with, and for one marked Paid whose own day settles it: closed
        at ``$0.00``, dated before that balance by the bank's own line, whose day says the bank
        had taken it, or dated after it, unless he said it was already out of it.
    """
    question = _left_by_its_opening(transfer, dated)
    if question is None or transfer.status_id not in settled_status_ids():
        return question
    payment = payment_of(transfer_sides(transfer)[0])
    if payment is None:
        return None
    side = payment.side
    if not (question.asks_of(side.bank_day.civil) or a_balance_has(side)):
        return None
    read_on = question.balance.observed_on.civil
    if (
        side.bank_day.basis is SettledDayBasisEnum.OBSERVED
        and side.bank_day.civil < read_on
    ):
        return None
    return replace(
        question, already_out=side.after_balance_id != question.balance.anchor_id,
    )


def _left_by_its_opening(
    transfer: Transfer, dated: date | None,
) -> PayingQuestion | None:
    """Return the question about the last balance typed for the account *transfer* leaves.

    Args:
        transfer: A payment into a card.
        dated: As :func:`paying_question`.

    Returns:
        With what is asked first of the account's opening, if anything is; ``None`` where he
        has said the payment was already out of that, or no later balance could hold it.
    """
    question = last_balance_of(transfer.from_account)
    if question is None:
        return None
    opening = opening_asked_of_the_payer(transfer, dated=dated)
    if opening is not None and opening.already_counted:
        return None
    return replace(question, after=opening)


def opening_of_the_payer(transfer: Transfer) -> PayingQuestion | None:
    """Return what a card's own window asks of the opening of the account paying it.

    Args:
        transfer: An unpaid payment into the card.

    Returns:
        ``None`` where the payment is not asked about it.
    """
    opening = opening_asked_of_the_payer(transfer)
    if opening is None:
        return None
    account = transfer.from_account
    return replace(_asked_of(account, cash_anchor_facts(account.id)[0]), opening=opening)


def last_balance_of(account: Account) -> PayingQuestion | None:
    """Return the question about the last balance typed for *account*, nobody asked yet.

    Args:
        account: The account a payment is sent from.

    Returns:
        ``None`` where none is typed, or its records start on that balance's day or later
        and so hold no payment made by then.
    """
    facts = cash_anchor_facts(account.id)
    if not facts or not records_reach(account, facts[-1].observed_on.civil):
        return None
    return _asked_of(account, facts[-1])


def _asked_of(account: Account, balance: CashAnchorFact) -> PayingQuestion:
    """Return the question about *balance*, typed for *account*, with nothing said yet."""
    return PayingQuestion(
        account_name=account.name,
        typed=liability_sign.shown_figure(
            account.account_type, balance.anchor_balance,
        ),
        balance=balance,
        already_out=None,
    )


def paying_answer(
    transfer: Transfer, answer: BalanceAnswer | None,
    openings: "Iterable[BalanceAnswer]" = (), *, dated: date | None = None,
) -> BalanceAnswer | None:
    """Return what a save says of the paying account that its record does not say already.

    Asked before the save's first write, so a refusal leaves the payment untouched, and an
    answer that changes nothing is told from one that does: the popup of a paid payment
    posts the one it was drawn with on every save.

    Args:
        transfer: The payment, before any write.
        answer: What the save says of the card's balance, holding what it says of this one.
        openings: What it says of the balances its accounts were opened with.
        dated: The day it leaves the payment planned for.

    Returns:
        The answer to record (:func:`record_paying_answer`), or ``None`` where the save says
        nothing new: a No about the card, which asks nothing more, a payment sent after the
        balance or already out of what the account was opened with, or an answer the record
        already gives.

    Raises:
        AnswerRefused: An unpaid payment's Yes says nothing of a balance it must.
        PageOutOfDate: The answer is about a balance that is not the account's last.
    """
    if answer is None or not answer.already_in:
        return None
    question = paying_question(transfer, dated=dated)
    if question is None or not question.is_left_by(openings, answer.sent_on):
        return None
    return answer_to(question, transfer, answer)


def answer_to(
    question: PayingQuestion | None, transfer: Transfer, answer: BalanceAnswer,
) -> BalanceAnswer | None:
    """Return what a Yes says of the balance *question* asked about, where that is news.

    Args:
        question: What was asked of the paying account, or ``None`` for nothing.
        transfer: The payment, before any write.
        answer: The Yes about the card's balance.

    Returns:
        As :func:`paying_answer`.

    Raises:
        AnswerRefused: As :func:`paying_answer`.
        PageOutOfDate: As :func:`paying_answer`.
    """
    unpaid = is_projected(transfer)
    if question is None or (unpaid and not question.asks_of(answer.sent_on)):
        return None
    if answer.paying is None:
        if unpaid:
            raise AnswerRefused(question.unanswered)
        return None
    said = question.heard(answer.paying)
    if said is None:
        raise PageOutOfDate(question.out_of_date)
    return None if said == question.already_out else answer.paying


def record_paying_answer(transfer: Transfer, said: BalanceAnswer | None) -> None:
    """Store on the paying side's record what :func:`paying_answer` heard.

    After the save's days are written, so an answer changed beside a day wins over it, and
    after what it says of the opening, which stands beside a Yes: not out of the $700.00
    checking opened with, and out of the one typed two days on.

    Args:
        transfer: The payment, marked Paid.
        said: The answer, or ``None`` for nothing new.
    """
    if said is None:
        return
    paying = side_id_of(transfer_sides(transfer)[0])
    if paying is None:
        return
    if not said.already_in:
        money_writer.not_in_balance(paying, said.balance_id)
        return
    # Asked about, the opening was answered No, or this would not have been.
    opening = opening_asked_of_the_payer(transfer)
    money_writer.not_in_balance(paying, None if opening is None else opening.balance_id)
    money_writer.in_balance([paying], said.balance_id)


def said_the_same(
    transfer: Transfer, opening: BalanceAnswer | None, said: BalanceAnswer | None,
) -> bool:
    """Return whether *transfer*'s record already says of the paying account what was said.

    Args:
        transfer: A payment marked Paid.
        opening: The answer about what the account was opened with, or ``None``.
        said: The one about the last balance typed for it, or ``None`` where none was needed.
    """
    payment = payment_of(transfer_sides(transfer)[0])
    if payment is None:
        return False
    side = payment.side
    if opening is not None and opening.already_in:
        return side.balance_id == opening.balance_id
    if said is None:
        return side.after_balance_id == (None if opening is None else opening.balance_id)
    stored = side.balance_id if said.already_in else side.after_balance_id
    return stored == said.balance_id
