"""
Shekel Budget App -- Transfer Service: IS A PAYMENT ALREADY IN THE BALANCE HE TYPED?

A card's typed balance is the figure its website showed, which drops as soon as he pays
(ruling#6700).  Whether a payment dated by then is in it is a fact only he has, so the
app asks, and never guesses, of a payment whose amount the card does not work out
(**ruling#5127**, **ruling#6503** and **ruling#6516**):

    "Is this payment already in the $800.00 you typed for Jan 17?"

A payment at the figure the card works out is not asked about.  Unpaid, its figure came
from that balance, so it is on top of it (ruling#4906), and one made each payday stays so
once it is marked paid.  One that repeats on the statement's due date does not: its date
then places it (step#6756).

**What either guess cost** (measured at 1acc8d187).  Checking $1,000.00, the card owes
$800.00, the Jan 16 payoff asks $800.00 and $300.00 is sent.  By hand the card is left
owing $500.00, Jan 30 asks $500.00 and checking ends at $200.00.  Balance first, read as
already in it: the card owed $800.00, Jan 30 asked $800.00 and checking read -$100.00.
Payment first ($500.00 typed), read as not in it: Jan 30 asked $200.00 and checking read
$500.00.

**An unpaid payment is in no typed balance**, so Yes marks it Paid, on both accounts, on
the day he says it was sent (**ruling#6698**, :func:`mark_as_sent`).  No leaves it unpaid,
still to leave the paying account.  Each door that hears a person says so by handing the
answer in, ``None`` where the person gave none:

* the balance's own save, which asks about every unpaid payment it could hold
  (:mod:`._typed_balance`);
* the payment's popup, where the question stands open until it is answered;
* a press of Paid on one nobody has been asked about, which is refused
  (:class:`AskedBeforePaid`) and opens the popup;
* the paying account's "Has your bank taken these yet?" list, beside the tick;
* the card's own list, whose tick is itself a Yes, and whose payments already marked paid
  are each drawn ticked, unticked being a No (**ruling#5128**).

A bank line matched to a payment asks beside it, on the Reconcile page (**ruling#6760**,
:mod:`._matched_line`), unless its day has already answered.

**Each answer is stored where it was given** (step#6768).  No names the balance on the
transfer (:attr:`~app.models.transfer.Transfer.after_balance_id`, task#5093), and every
reader already reads it.  Yes links the card's side of the payment to the balance
(:func:`record_yes`), and leaves an earlier balance's No.  Until step#6768 most doors stored
no Yes, and the bank's line, posted after the balance, took the payment off a second time.
A Yes only left standing as the page was drawn is not his word, and is not stored.
**The card's own line erases neither.**  It overrules a No by saying the payment was sent
before the balance's day, for as long as it is matched, and the clearing rule reads the two
together (:meth:`~app.services.cash_ledger.StatementCoverage.anchor_holding`).

**A paid payment is asked about while the balance could have it**, and while one does have
it whatever its days say (:func:`_could_be_in`), so an answer given before the bank's line
was matched can still be changed.  A day the app guessed is worked out here afresh, and can
part from the one stored until step#6237 stores none (finding#6793).  Undoing the payment
takes its records and figure away (step#6229) and leaves this key: it says what a balance
the owner typed held, which the undo does not change.

Flask-isolated; it writes one column and never commits, and flushes only as
:func:`side_id_of` says.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app import ref_cache
from app.enums import SettledDayBasisEnum, StatusEnum
from app.exceptions import PageOutOfDate
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import liability_sign, money_writer, status_seam
from app.services.account_projection import is_revolving
from app.services.cash_ledger import (
    AmountRule,
    CashAnchorFact,
    books_hold,
    cash_anchor_facts,
    coverage_for,
    required_books_start,
    transfer_amount_rule,
)
from app.services.money_moved import Side, payment_of
from app.services.pay_calendar import FiledRow, PayCalendar, calendar_for
from app.services.settle_day import SettleDay, is_evidence, recorded_settle_day
from app.services.transfer_legs import TransferLeg, transfer_sides
from app.services.transfer_service._card_dates import dated_from, named_balance
from app.services.transfer_service._side_days import PairDays, SideDay
from app.services.transfer_service._status import days_by_date
from app.utils.balance_predicates import (
    enters_settled_band,
    is_projected,
    settled_status_ids,
)
from app.utils.digit_strings import parse_row_id

_IN = "in"
_OUT = "out"
_JOIN = "-"


def spelled(already_in: bool, about: str) -> str:
    """Return an answer as a form posts it: ``in-12`` or ``out-12``.

    The one spelling, which :func:`read_spelled` reads back.

    Args:
        already_in: Whether the balance includes the payment.
        about: What the answer is about, which tells an answer to an older page: the
            balance's id where one payment is asked about, and the payment as it was
            shown where one balance is.
    """
    return f"{_IN if already_in else _OUT}{_JOIN}{about}"


def read_spelled(posted: str) -> "tuple[bool, str] | None":
    """Return ``(already in, about)`` as :func:`spelled` wrote it, or ``None``.

    Args:
        posted: A form value.
    """
    said, _, about = posted.partition(_JOIN)
    if said not in (_IN, _OUT) or not about:
        return None
    return said == _IN, about


@dataclass(frozen=True)
class BalanceAnswer:
    """What a person said: the payment is, or is not, in one typed balance.

    It names the balance the page asked about, so an answer given about a balance that
    is no longer the card's last is refused rather than read as one about the new one.

    Attributes:
        balance_id: The ``budget.account_anchor_history`` row the page named.
        already_in: Whether that balance already includes the payment.
        sent_on: The day an unpaid payment was sent, which a Yes marks it Paid on.
            ``None`` for a No, for a payment already paid, and on a list, whose
            statement dates the tick.
        paying: What a Yes says of the last balance typed for the paying account
            (**ruling#6763**, :mod:`._paying_balance`), which holds the payment where it
            was already out of it; ``None`` where the page did not ask.
    """

    balance_id: int
    already_in: bool
    sent_on: date | None = None
    paying: "BalanceAnswer | None" = None

    @property
    def posted(self) -> str:
        """Return the answer as a form posts it (:func:`spelled`).

        The day is a box of its own.
        """
        return spelled(self.already_in, str(self.balance_id))

    @classmethod
    def read(cls, posted: str) -> "BalanceAnswer | None":
        """Return the answer *posted* spells, or ``None`` where it spells none.

        Args:
            posted: A form value.

        Returns:
            The :class:`BalanceAnswer`, or ``None``.
        """
        said = read_spelled(posted)
        if said is None:
            return None
        already_in, about = said
        balance_id = parse_row_id(about)
        if balance_id is None:
            return None
        return cls(balance_id=balance_id, already_in=already_in)


@dataclass(frozen=True)
class BalanceQuestion:
    """The question for one payment: which balance, and what is known so far.

    Attributes:
        balance: The last balance typed for the card.
        already_in: The answer the page is drawn with.  A paid payment's is what the
            card counts now.  An unpaid one's is ``False`` where he said No, and ``None``
            where nobody has been asked: it is never drawn as Yes, since an unpaid
            payment is in no balance.
        decides: Whether the answer counts for something as the payment stands: it is
            paid, or its amount is not one the card works out.  Until then it is asked
            only of a person typing another amount.
        sent_on: The day a Yes is filled in with for an unpaid payment
            (:func:`filled_in_day`); ``None`` for a paid one, which has its days.
    """

    balance: CashAnchorFact
    already_in: bool | None
    decides: bool
    sent_on: date | None

    @property
    def owed(self) -> Decimal:
        """Return the balance as it was typed: what the card owes, positive.

        The one flip, :func:`app.services.liability_sign.owed`, which this spelled
        a second time until step#1035.
        """
        return liability_sign.owed(self.balance.anchor_balance)

    @property
    def holds_paid(self) -> bool:
        """Return whether Paid waits for an answer nobody has given."""
        return self.decides and self.already_in is None

    def answer(self, already_in: bool) -> BalanceAnswer:
        """Return the answer the page posts for one of the two choices.

        Args:
            already_in: Which choice.

        Returns:
            The :class:`BalanceAnswer`, naming :attr:`balance`.
        """
        return BalanceAnswer(self.balance.anchor_id, already_in)

    @property
    def unanswered(self) -> str:
        """Return what a save that needs the answer and has none is told."""
        return (
            "Nothing was saved. Say whether this payment is already in the balance "
            f"you typed for this card for {said_as(self.balance.observed_on.civil)}."
        )


#: What an answer about a balance that is no longer the card's last is told.
_ANOTHER_BALANCE = (
    "Nothing was saved: this page was out of date. The balance it asked about is no "
    "longer the last one typed for this card."
)

#: What a Yes about an unpaid payment is told without the day it was sent.
_SENT_ON_NO_DAY = (
    "Nothing was saved. Say which day the payment already in the balance was sent."
)

#: What a Yes is told beside a Status of Cancelled.
_SENT_AND_CANCELLED = (
    "Nothing was saved. A payment already in the balance you typed was sent, so it "
    "cannot be Cancelled as well. Change one of the two."
)

#: The fields of a save that say a person typed another amount.
_TYPES_AN_AMOUNT = frozenset({"amount_ownership", "definition_price", "figure"})


class AnswerRefused(PageOutOfDate):
    """A save was refused for what its answer lacks, or says that cannot be so.

    The popup is drawn again on the question with :attr:`facts` above it, which say
    what to do, and nothing was saved.
    """


class AskedBeforePaid(AnswerRefused):
    """Paid was pressed on a payment nobody has been asked about (**ruling#6698**).

    A door with no popup of its own opens it on the question.
    """

    def __init__(self) -> None:
        """Carry the one sentence every door says."""
        super().__init__(
            "Not marked Paid yet. Say whether this payment is already in the balance "
            "you typed for the card."
        )


def said_as(day: date) -> str:
    """Return *day* as the question names one: ``Jan 17``."""
    return f"{day:%b} {day.day}"


def balance_question(
    transfer: Transfer, calendar: PayCalendar,
) -> BalanceQuestion | None:
    """Return the question *transfer* raises, or ``None`` where the app need not ask.

    It is raised by any payment into a card that the card's last typed balance could
    hold: an unpaid one dated on or before that balance's day, a payment with no due
    date by its paycheck's first day, and a paid one its days put there.  Not by one the
    app knows to be after every balance, nor by one closed at ``$0.00``, which moved
    nothing, nor by one cancelled.  Nor of a balance typed for the day the card's records
    start, its first or the same day's put right: they start after that day, so no Yes
    about it could be recorded (:func:`records_reach`).

    Args:
        transfer: The transfer, as stored.
        calendar: Its owner's pay calendar.

    Returns:
        The :class:`BalanceQuestion`, or ``None``.
    """
    last = _balance_asked_about(transfer)
    if last is None:
        return None
    if transfer.status_id in settled_status_ids():
        if not _could_be_in(transfer, last):
            return None
        return BalanceQuestion(
            balance=last, already_in=a_balance_has(_on_the_card(transfer)),
            decides=True, sent_on=None,
        )
    if not may_be_in(transfer, last.observed_on.civil):
        return None
    return BalanceQuestion(
        balance=last,
        already_in=False if transfer.after_balance_id == last.anchor_id else None,
        decides=has_an_amount_of_its_own(transfer),
        sent_on=filled_in_day(transfer, last, calendar),
    )


def _balance_asked_about(transfer: Transfer) -> CashAnchorFact | None:
    """Return the last balance typed for *transfer*'s card, where one can be asked about.

    Args:
        transfer: The transfer.

    Returns:
        The balance; ``None`` where the transfer pays no card, or where the card's
        records start after that balance's day (:func:`records_reach`).
    """
    if not is_revolving(transfer.to_account):
        return None
    last = cash_anchor_facts(transfer.to_account_id)[-1]
    if not records_reach(transfer.to_account, last.observed_on.civil):
        return None
    return last


def may_be_in(transfer: Transfer, read_on: date) -> bool:
    """Return whether *transfer* is unpaid and dated by a balance read on *read_on*.

    Args:
        transfer: The transfer.
        read_on: The day the balance was typed for.

    Returns:
        ``True`` where the website's figure for that day could already count it.
    """
    return is_projected(transfer) and dated_from(transfer) <= read_on


def has_an_amount_of_its_own(transfer: Transfer) -> bool:
    """Return whether the card does not work out what *transfer* pays.

    A figure the card works out came from its balance, so the payment came after it
    (ruling#4906) and nobody is asked.

    Args:
        transfer: The transfer.

    Returns:
        ``True`` for an extra payment, a repeating one of a set price, and an automatic
        one with an amount typed over it.
    """
    return transfer_amount_rule(transfer) is not AmountRule.CARD_PAYMENT


def filled_in_day(
    transfer: Transfer, balance: CashAnchorFact, calendar: PayCalendar,
) -> date:
    """Return the day a Yes about an unpaid payment is filled in with, his to change.

    The payment's own date where its paycheck was still running on the balance's day,
    else the balance's day: $200.00 dated Dec 5 and sent Jan 8 is in the card's Jan 10
    balance, and recorded on Dec 5 it would be inside a checking balance typed on Dec
    31, which then reads $200.00 too high.  Never before an earlier balance he said it
    was not in.

    Args:
        transfer: The unpaid transfer.
        balance: The balance the question is about.
        calendar: The owner's pay calendar.

    Returns:
        The day, never after *balance*'s.
    """
    paycheck = calendar.require_period(FiledRow.for_row(transfer))
    if paycheck.end_date < balance.observed_on.civil:
        return balance.observed_on.civil
    day = dated_from(transfer)
    named = named_balance(transfer)
    if named is None or named.anchor_id == balance.anchor_id:
        return day
    return max(day, named.observed_on.civil)


def _could_be_in(transfer: Transfer, balance: CashAnchorFact) -> bool:
    """Return whether the card's last balance could have a paid payment in it.

    By its dates, whatever he said of it, or by the day the card's own line says it was
    sent: $200.00 sent on the day $800.00 was typed for, and posted the day after.  Or
    because a balance does have it, on his word, where the line says it was sent later.

    Args:
        transfer: A settled transfer.
        balance: The card's last balance.

    Returns:
        ``False`` for one after it, and for a ``$0.00`` close, which holds no record.
    """
    legs = transfer_sides(transfer)
    side = _on_the_card(transfer)
    if side is None:
        return False
    first_day = min(days_by_date(legs).income.day, side.in_balances_from)
    return first_day <= balance.observed_on.civil or a_balance_has(side)


def _on_the_card(transfer: Transfer) -> Side | None:
    """Return the card's side of *transfer*'s payment, ``None`` where it holds no record."""
    payment = payment_of(transfer_sides(transfer)[1])
    return None if payment is None else payment.side


def a_balance_has(side: Side) -> bool:
    """Return whether a balance typed for *side*'s account already has its money.

    The clearing rule's own answer, so what a page asks is what the balance counts.

    Args:
        side: A side the bank was seen to take.
    """
    return coverage_for(side.account_id).anchor_holding(side) is not None


def mark_as_sent(transfer: Transfer, updates: "dict[str, object]") -> None:
    """Turn a Yes about an unpaid payment into the Paid it means (**ruling#6698**).

    The balance holds the payment, so it was sent: the save marks it Paid with the day
    he gave on both accounts, a day he typed and so graded as one
    (:func:`~app.services.status_seam.settle_day_for_status`).  Asked before the save's
    days are read.

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields, mutated in place: the status becomes Paid and
            ``side_days`` states the day.

    Raises:
        AnswerRefused: The save also cancels the payment, gives no day, or gives one an
            account's records do not reach.
        ValidationError: The day is before the owner's schedule.
    """
    answer = updates.get("balance_answer")
    if answer is None or not answer.already_in or not is_projected(transfer):
        return
    if updates.get("status_id") == ref_cache.status_id(StatusEnum.CANCELLED):
        raise AnswerRefused(_SENT_AND_CANCELLED)
    updates["side_days"] = days_it_was_sent(transfer, answer.sent_on)
    updates["status_id"] = ref_cache.status_id(StatusEnum.DONE)


def days_it_was_sent(
    transfer: Transfer, sent_on: date | None,
) -> "tuple[SideDay, SideDay]":
    """Return the day a Yes records on both of an unpaid payment's accounts.

    Args:
        transfer: The unpaid transfer.
        sent_on: The day the owner gave, or ``None`` where the form had none.

    Returns:
        *sent_on* for the paying account and for the card, each a day a person typed.

    Raises:
        AnswerRefused: No day was given, or an account's records do not reach it.
        ValidationError: The day is before the owner's schedule.
    """
    if sent_on is None:
        raise AnswerRefused(_SENT_ON_NO_DAY)
    _refuse_a_day_not_recorded(transfer, sent_on)
    sent = status_seam.settle_day_for_status(
        transfer.user_id, ref_cache.status_id(StatusEnum.DONE), sent_on,
    )
    return (
        SideDay(transfer.from_account_id, sent),
        SideDay(transfer.to_account_id, sent),
    )


def _refuse_a_day_not_recorded(transfer: Transfer, day: date) -> None:
    """Refuse *day* where either account's records start on it or later, naming it.

    The paying account's first balance then leaves the payment out already, so the
    payment is to be cancelled: checking opened at $700.00 on Jan 19, after $300.00
    sent Jan 16, and the payment cancelled it ends at $200.00, right.

    Args:
        transfer: The unpaid transfer.
        day: The day the owner says it was sent.

    Raises:
        AnswerRefused: As above.
    """
    if not records_reach(transfer.from_account, day):
        raise AnswerRefused(
            f"Nothing was saved. The first balance of {transfer.from_account.name} "
            f"already leaves out a payment sent {said_as(day)}. Cancel this payment "
            "instead."
        )
    if not records_reach(transfer.to_account, day):
        started = required_books_start(transfer.to_account_id).opened_on
        raise AnswerRefused(
            f"Nothing was saved. The records of {transfer.to_account.name} start "
            f"after {said_as(started)}. Give a later day."
        )


def records_reach(account: Account, day: date) -> bool:
    """Return whether *account*'s records can hold money moved on *day*."""
    return books_hold(required_books_start(account.id).opened_on, day)


class SaidOfTheCard(NamedTuple):
    """What a save leaves a payment saying of the balances typed for its card.

    Attributes:
        after_balance_id: The last one it is not in, or ``None``: what the transfer's own
            key is to hold.
        yes: His Yes where this save gives it, or changes to it the answer the page was
            drawn with, stored once the payment's records are written
            (:func:`record_yes`).  ``None`` where it says nothing new.
    """

    after_balance_id: int | None
    yes: BalanceAnswer | None


def said_of_the_card(
    transfer: Transfer, updates: "dict[str, object]", stated: PairDays, *, dated: date,
) -> SaidOfTheCard:
    """Return what *transfer* says of its card's balances as this save's facts go down.

    Asked before the save's first write, so a refusal leaves the transfer untouched.
    An answer that CHANGES what the page was drawn with comes first; the popup posts that
    one on every save, which states nothing.  Then a day a person types for the card in
    this save, which puts the payment inside a balance typed for a later day; and
    otherwise what the transfer says already.  The bank's line changes nothing it says:
    the day the line states is read against it (step#6768).

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields.  ``balance_answer`` is present where the door hears
            a person (:func:`~._update.update_transfer`).
        stated: The days the save states, by side.
        dated: The day the save leaves the transfer planned for
            (:func:`~._card_dates.planned_day`), which it may be changing.  An answer is
            heard about the question the page drew, on the day it was drawn with; a Paid
            nobody answered is judged on this one.

    Returns:
        The :class:`SaidOfTheCard`.

    Raises:
        PageOutOfDate: As :func:`_refuse_unanswered` and :func:`_heard`.
        AnswerRefused: As :func:`_heard`; for a Yes beside a later day he types for the
            card; and for a No the card's own line has answered (:func:`_refuse_sent_before`).
    """
    yes = None
    if "balance_answer" in updates and is_revolving(transfer.to_account):
        question = balance_question(transfer, calendar_for(transfer.user_id))
        answer = updates["balance_answer"]
        if answer is None:
            _refuse_unanswered(transfer, question, updates, dated)
        else:
            after_balance_id = _heard(transfer, question, answer)
            if answer.already_in is not question.already_in:
                typed = _typed_for_the_card(transfer, stated)
                if answer.already_in:
                    _refuse_sent_after(question.balance, typed)
                    yes = answer
                elif typed is None:
                    _refuse_sent_before(question.balance, _on_the_card(transfer))
                if after_balance_id != transfer.after_balance_id:
                    return SaidOfTheCard(after_balance_id, yes)
    named = named_balance(transfer)
    if named is not None:
        typed = _typed_for_the_card(transfer, stated)
        if typed is not None and typed < named.observed_on.civil:
            return SaidOfTheCard(None, yes)
    return SaidOfTheCard(transfer.after_balance_id, yes)


def _typed_for_the_card(transfer: Transfer, stated: PairDays) -> date | None:
    """Return the day a person types for the card's side in a save, or ``None``.

    One typed for the card, or for the paying account while the card has no day of its
    own and so takes it (:func:`~._side_days.borrowed_day`).

    Args:
        transfer: The transfer, before any write.
        stated: The days the save states, by side.

    Returns:
        The day; ``None`` for a bank line's or a statement's, which nobody typed.
    """
    day = stated.income
    if day is None and not _has_a_day_of_its_own(transfer):
        day = stated.expense
    if day is None or day.basis is not SettledDayBasisEnum.ENTERED:
        return None
    return day.day


def record_balance_answer(
    transfer: Transfer, question: BalanceQuestion | None, answer: BalanceAnswer,
) -> None:
    """Store what a person said of *transfer* before it settles in the same act.

    A reconcile list's half: its tick settles by the verb, which reads the stored key.

    Args:
        transfer: The transfer, still unpaid.
        question: What :func:`balance_question` answers for it now.
        answer: What the person said.

    Raises:
        PageOutOfDate: As :func:`_heard`.
    """
    transfer.after_balance_id = _heard(transfer, question, answer)


def record_yes(transfer: Transfer, said: BalanceAnswer | None) -> None:
    """Store that a balance typed for the card already had *transfer*'s payment.

    On the card's side of the payment, so asked once its records are written.  The bank's
    line, matched later, says nothing against it, and a No or a later day he types ends it
    (``money_writer.state_bank_day``).

    Args:
        transfer: The payment, marked Paid.
        said: His answer.  ``None`` or a No links nothing: a No is the transfer's own key's.
    """
    if said is None or not said.already_in:
        return
    made = side_id_of(transfer_sides(transfer)[1])
    if made is not None:
        money_writer.in_balance([made], said.balance_id)


def side_id_of(leg: TransferLeg) -> int | None:
    """Return the id of *leg*'s record, by which the writer is told of it.

    One this same save made has none until it is flushed.  Only then is there a flush: a save
    that corrects a payment writes its transfer once.

    Args:
        leg: A side of a transfer marked Paid.

    Returns:
        The id, or ``None`` for a ``$0.00`` close, which moved nothing for a balance to hold.
    """
    # The record and not the reader's value, which can ask for the day a card's line says it
    # was sent: a query here would save the transfer half-made.
    if leg.record is None:
        return None
    if leg.record.id is None:
        db.session.flush()
    return leg.record.id


def day_after_its_balance(transfer: Transfer, day: SettleDay) -> SettleDay:
    """Return *day*, or the day of the balance *transfer* came after where that is later.

    What a tick on the card's own list records for a payment he said was not in an
    earlier balance: $200.00 dated Jan 5, not in Jan 10's balance and ticked on Jan
    17's, was sent after Jan 10's figure was read, so its own date cannot be its day.

    Args:
        transfer: The transfer, holding what he said.
        day: The day the tick states.

    Returns:
        The :class:`~app.services.settle_day.SettleDay`, on the same basis.
    """
    named = named_balance(transfer)
    if named is None or day.day >= named.observed_on.civil:
        return day
    return replace(day, day=named.observed_on.civil)


def days_a_statement_shows(
    transfer: Transfer, shown: SideDay,
    question: BalanceQuestion | None, answer: BalanceAnswer | None,
) -> "tuple[SideDay, ...]":
    """Return the days a statement's settle of *transfer* states: its own, rarely the card's.

    **The card's day beside the paying account's** is stated for one case.  The card's side
    keeps the payment's own date (**ruling#4906**), and a payment with no due date has none,
    so it would take the statement's day: a Yes about the card's Jan 17 balance, on
    checking's Jan 20 statement, would put it after the balance that holds it.

    Args:
        transfer: The payment.
        shown: The day the statement shows, on its own account.
        question: What the payment raises, or ``None``.
        answer: What the owner said, or ``None``.

    Returns:
        The stated days.
    """
    if (
        answer is None or not answer.already_in
        or shown.account_id == transfer.to_account_id
        or transfer.due_date is not None
        or shown.day.day <= question.balance.observed_on.civil
    ):
        return (shown,)
    return (shown, SideDay(
        transfer.to_account_id,
        SettleDay(day=question.sent_on, basis=SettledDayBasisEnum.ENTERED),
    ))


def _refuse_unanswered(
    transfer: Transfer, question: BalanceQuestion | None,
    updates: "dict[str, object]", dated: date,
) -> None:
    """Refuse a save that needs an answer nobody gave: Paid, or another amount typed.

    **Paid is judged on the day the save leaves the payment planned for** (step#6885).
    $200.00 planned for Jan 20 and $800.00 typed for Jan 17: given Jan 16 and marked Paid
    in one save it was recorded with nobody asked, where the same date saved first asks.
    The page such a save came from drew no question, so there is nowhere on it to answer,
    and it is told to save the date by itself.

    Args:
        transfer: The transfer, before any write.
        question: What :func:`balance_question` answered of it as stored, which is what
            the page drew.
        updates: The save's fields.
        dated: The day the save leaves it planned for.

    Raises:
        AskedBeforePaid: The save marks Paid a payment whose amount the card does not
            work out.
        AnswerRefused: It marks Paid one that only its new date or paycheck asks about,
            or types another amount.
    """
    types_an_amount = bool(_TYPES_AN_AMOUNT & updates.keys())
    if enters_settled_band(transfer, updates.get("status_id", transfer.status_id)):
        balance = _paid_must_ask_about(transfer, dated, types_an_amount=types_an_amount)
        if balance is None:
            return
        if question is None:
            raise AnswerRefused(_save_the_date_first(balance))
        if question.decides:
            raise AskedBeforePaid
    if question is None or question.already_in is not None:
        return
    if types_an_amount:
        raise AnswerRefused(question.unanswered)


def _paid_must_ask_about(
    transfer: Transfer, dated: date, *, types_an_amount: bool,
) -> CashAnchorFact | None:
    """Return the balance a Paid of *transfer* must ask about, or ``None``.

    Args:
        transfer: The transfer, before any write.
        dated: The day it is planned for once the save is written.
        types_an_amount: Whether the save types an amount, which is then the owner's and
            not the card's.

    Returns:
        The card's last typed balance where it could hold a payment planned for *dated*,
        nobody has said it does not, and the card does not work the amount out.  ``None``
        for a cancelled payment, which cannot be marked Paid and is refused for that.
    """
    balance = _balance_asked_about(transfer)
    if (
        balance is None
        or not is_projected(transfer)
        or dated > balance.observed_on.civil
        or transfer.after_balance_id == balance.anchor_id
        or not (types_an_amount or has_an_amount_of_its_own(transfer))
    ):
        return None
    return balance


def _save_the_date_first(balance: CashAnchorFact) -> str:
    """Return what a Paid is told whose new date or paycheck is what *balance* could hold.

    Args:
        balance: The card's last typed balance.
    """
    return (
        "Nothing was saved. Dated as you changed it, this payment may already be in the "
        f"balance you typed for this card for {said_as(balance.observed_on.civil)}. Save "
        "the change by itself, then press Paid."
    )


def _heard(
    transfer: Transfer, question: BalanceQuestion | None, answer: BalanceAnswer,
) -> int | None:
    """Return the ``after_balance_id`` *answer* leaves *transfer* with.

    Args:
        transfer: The transfer, before any write.
        question: What :func:`balance_question` answered.
        answer: What the person said.

    Returns:
        As :func:`key_after`.

    Raises:
        PageOutOfDate: The answer is about a balance that is not the card's last, or
            that the payment is after by its dates.
        AnswerRefused: As :func:`key_after`.
    """
    if question is None or question.balance.anchor_id != answer.balance_id:
        raise PageOutOfDate(_ANOTHER_BALANCE)
    return key_after(transfer, question.balance, answer)


def key_after(
    transfer: Transfer, balance: CashAnchorFact, answer: BalanceAnswer,
) -> int | None:
    """Return the ``after_balance_id`` an answer about *balance* leaves *transfer* with.

    Args:
        transfer: The transfer, before any write.
        balance: The balance *answer* names.
        answer: What the person said.

    Returns:
        The balance's id for "not in it".  For "already in it" what the transfer said
        before, unless that was this balance: a payment not in Jan 17's balance and in
        Jan 24's still says the first.

    Raises:
        AnswerRefused: The day given is after the balance's, whose figure could not
            have held it.
    """
    if not answer.already_in:
        return answer.balance_id
    _refuse_sent_after(balance, answer.sent_on)
    if transfer.after_balance_id == answer.balance_id:
        return None
    return transfer.after_balance_id


def _refuse_sent_after(balance: CashAnchorFact, sent_on: date | None) -> None:
    """Refuse a Yes about *balance* beside a day after it, which its figure cannot hold.

    Args:
        balance: The balance the Yes names.
        sent_on: The day he gives in the same save, or ``None`` where he gives none.

    Raises:
        AnswerRefused: *sent_on* is after *balance*'s day.
    """
    read_on = balance.observed_on.civil
    if sent_on is not None and sent_on > read_on:
        raise AnswerRefused(
            f"Nothing was saved. A payment sent {said_as(sent_on)} cannot be "
            f"in the balance you typed for {said_as(read_on)}. Give the day it was "
            "sent, or say it is not in it."
        )


def _refuse_sent_before(balance: CashAnchorFact, on_the_card: Side | None) -> None:
    """Refuse a No about *balance* where the card's own line says it was sent before its day.

    The balance has it by that line, so the answer would change nothing
    (:meth:`~app.services.cash_ledger.StatementCoverage.anchor_holding`).  The question
    still stands in the popup, since under its Yes is the one about the paying account.

    Args:
        balance: The balance the No names.
        on_the_card: The card's side of the payment, or ``None`` for one not marked paid.

    Raises:
        AnswerRefused: As above.
    """
    read_on = balance.observed_on.civil
    if on_the_card is None or on_the_card.sent_on is None:
        return
    if on_the_card.sent_on < read_on:
        raise AnswerRefused(
            "Nothing was saved. The card's own statement says this payment was sent "
            f"{said_as(on_the_card.sent_on)}, so the balance you typed for "
            f"{said_as(read_on)} already had it. If that line is not this payment, undo "
            "its match."
        )


def _has_a_day_of_its_own(transfer: Transfer) -> bool:
    """Return whether the card's own statement, or a person, gave the card's side its day.

    Args:
        transfer: The transfer.

    Returns:
        ``False`` where the card's side borrows its day or holds none.
    """
    record = transfer_sides(transfer)[1].record
    day = None if record is None else recorded_settle_day(record)
    return day is not None and is_evidence(day)
