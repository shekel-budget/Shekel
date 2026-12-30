"""
Shekel Budget App -- Transfer Service: WHAT HIS ANSWER ABOUT A PAYMENT DOES

:mod:`._balance_question` asks whether a payment into a card is already in the balance typed
for it.  This hears the answer: which save must have one (:func:`said_of_the_card`), what a
Yes makes of an unpaid payment (:func:`mark_as_sent`, **ruling#6698**), what each stores
(:func:`record_balance_answer`, :func:`record_answer`), and the days a Yes puts beside a
statement's (:func:`days_a_statement_shows`).

**A save works its question out once, before its first write** (:func:`save_asks`), so what
refuses it, what a Yes records and what is stored after all read one answer.

**A Yes about a payment the card works out says how much was sent** (:func:`amount_sent`,
step#7183): since the balance was typed the payment asks for what that balance left, not for
what he sent before it.  He says it in a box of the question's own, so another amount typed in
the payment's box beside it is refused where the two differ, never one taken over the other.

Flask-isolated; it writes one column of the transfer, and the balance's own answer through
:mod:`._open_drop`.  It never commits, and flushes only as :func:`side_id_of` says.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from app import ref_cache
from app.enums import SettledDayBasisEnum, StatusEnum
from app.exceptions import PageOutOfDate
from app.extensions import db
from app.models.transfer import Transfer
from app.services import money_writer, status_seam
from app.services.account_projection import is_revolving
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    CashAnchorFact,
    account_opening_fact,
    cash_anchor_facts,
)
from app.services.money_moved import Side, day_given
from app.services.settle_day import SettleDay
from app.services.transfer_legs import TransferLeg, transfer_sides
from app.services.transfer_service._balance_question import (
    AnswerRefused,
    AskedBeforePaid,
    BalanceAnswer,
    BalanceQuestion,
    balance_asked_about,
    balance_question,
    on_the_card,
    said_as,
)
from app.services.transfer_service._card_dates import came_after_id, named_balance
from app.services.transfer_service._could_hold import (
    CardReach,
    has_an_amount_of_its_own,
    records_reach,
)
from app.services.transfer_service._open_drop import (
    a_payment_was_in,
    close_if_answered,
    drop_asked_of,
)
from app.services.transfer_service._side_days import PairDays, SideDay
from app.utils.balance_predicates import enters_settled_band, is_projected
from app.utils.money import ZERO

#: What an answer about a balance that is no longer the card's last is told.
ANOTHER_BALANCE = (
    "Nothing was saved: this page was out of date. The balance it asked about is no "
    "longer the last one typed for this card."
)

#: What an answer is told where what the card's balances are lower by has changed since.
_ANOTHER_DROP = (
    "Nothing was saved: this page was out of date. What the card's balance is lower than "
    "your records by has changed since it asked."
)

#: What a Yes about a payment the card works out is told where it says no amount.
NO_AMOUNT = (
    "Nothing was saved. Enter the amount you sent. It must be more than $0.00."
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


@dataclass(frozen=True)
class SaveAsks:
    """What a save that hears a person asks, worked out once, before its first write.

    Attributes:
        question: What :func:`balance_question` answers of the payment as stored.
        ctx: The read pass it was asked in.
    """

    question: BalanceQuestion | None
    ctx: BalanceContext


def save_asks(
    transfer: Transfer, updates: "dict[str, object]",
) -> SaveAsks | None:
    """Return what a save of *transfer* asks, or ``None`` where it hears nobody or no card.

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields.  ``balance_answer`` is present where the door hears
            a person (:func:`~._update.update_transfer`).
    """
    if "balance_answer" not in updates or not is_revolving(transfer.to_account):
        return None
    ctx = BalanceContext.build(transfer.user_id)
    return SaveAsks(balance_question(transfer, ctx), ctx)


def mark_as_sent(
    transfer: Transfer, updates: "dict[str, object]", asks: SaveAsks | None,
) -> None:
    """Turn a Yes about an unpaid payment into the Paid it means (**ruling#6698**).

    The balance holds the payment, so it was sent: the save marks it Paid with the day
    he gave on both accounts, a day he typed and so graded as one
    (:func:`~app.services.status_seam.settle_day_for_status`).  Asked before the save's
    days are read.

    Args:
        transfer: The transfer, before any write.
        updates: The save's fields, mutated in place: the status becomes Paid,
            ``side_days`` states the day and, of a payment the card works out, ``figure``
            the amount he sent.
        asks: What :func:`save_asks` answers of the save.

    Raises:
        AnswerRefused: The save also cancels the payment, or as :func:`days_it_was_sent`
            and :func:`amount_sent`.
        ValidationError: The day is before the owner's schedule.
    """
    answer = updates.get("balance_answer")
    if answer is None or not answer.already_in or not is_projected(transfer):
        return
    if updates.get("status_id") == ref_cache.status_id(StatusEnum.CANCELLED):
        raise AnswerRefused(_SENT_AND_CANCELLED)
    question = None if asks is None else asks.question
    # An answer to an older page is refused as one, by :func:`said_of_the_card`.
    if question is not None and question.is_answered_by(answer):
        sent = amount_sent(question, answer, _typed_amount(updates))
        if sent is not None:
            updates["figure"] = sent
    updates["side_days"] = days_it_was_sent(transfer, answer)
    updates["status_id"] = ref_cache.status_id(StatusEnum.DONE)


def _typed_amount(updates: "dict[str, object]") -> Decimal | None:
    """Return the amount a save types over a payment, or ``None`` where it types none."""
    if "definition_price" in updates:
        return updates["definition_price"]
    ownership = updates.get("amount_ownership")
    return None if ownership is None else ownership.figure


def amount_sent(
    question: BalanceQuestion | None, answer: BalanceAnswer, typed: Decimal | None,
) -> Decimal | None:
    """Return the amount a Yes records for a payment the card works out.

    Without it the payment would be recorded at what it asks since the balance was typed:
    $250.00 where he sent $600.00.

    Args:
        question: What the payment raises, or ``None``.
        answer: What he said.
        typed: Another amount typed in the payment's own box in the same save, or ``None``.

    Returns:
        The amount he typed.  ``None`` for a No, and where the payment has an amount of
        its own.

    Raises:
        AnswerRefused: He gave no amount above ``$0.00``, or the two boxes say different
            ones, of which neither is taken over the other.
    """
    if question is None or question.drop is None or not answer.already_in:
        return None
    if answer.amount is None or answer.amount <= ZERO:
        raise AnswerRefused(NO_AMOUNT)
    if typed is not None and typed != answer.amount:
        raise AnswerRefused(
            f"Nothing was saved. The payment's amount says ${typed:,.2f} and the amount "
            f"you sent says ${answer.amount:,.2f}. Make them the same."
        )
    return answer.amount


def days_it_was_sent(
    transfer: Transfer, answer: BalanceAnswer,
) -> "tuple[SideDay, ...]":
    """Return the day a Yes records on each of an unpaid payment's accounts.

    **None on an account opened that day or later** (step#7251): no money can be dated by then,
    and what it was opened with is what the payment was in.  On the card the Yes itself says
    so, where the balance it names is that day's, its first or that one put right.  On the
    paying account the answer to its own question does (:mod:`._opening_question`).

    Args:
        transfer: The unpaid transfer.
        answer: The Yes, with the day the owner gave, or ``None`` where the form had none.

    Returns:
        The day for the paying account and for the card, each one a person typed; of a card
        opened by it, that its balance had the payment.

    Raises:
        AnswerRefused: No day was given, or an account was opened by it with a balance nothing
            could be recorded of.
        ValidationError: The day is before the owner's schedule.
    """
    if answer.sent_on is None:
        raise AnswerRefused(_SENT_ON_NO_DAY)
    _refuse_what_no_opening_answers(transfer, answer)
    sent = status_seam.settle_day_for_status(
        transfer.user_id, ref_cache.status_id(StatusEnum.DONE), answer.sent_on,
    )
    paying, card = transfer.from_account, transfer.to_account
    arrived = (
        SideDay(card.id, sent) if records_reach(card, answer.sent_on)
        else SideDay(card.id, None, in_a_balance=True)
    )
    if not records_reach(paying, answer.sent_on):
        return (arrived,)
    return (SideDay(paying.id, sent), arrived)


def _refuse_what_no_opening_answers(transfer: Transfer, answer: BalanceAnswer) -> None:
    """Refuse the day of a Yes that an account's opening is after and has no word on.

    An old opening of the paying account that names no balance leaves the payment out already,
    so the payment is to be cancelled: checking opened at $700.00 on Jan 19, after $300.00
    sent Jan 16, and the payment cancelled it ends at $700.00, right.  On the card, the balance
    the Yes names may be one typed for a day since it was opened.

    Args:
        transfer: The unpaid transfer.
        answer: The Yes, holding its day.

    Raises:
        AnswerRefused: As above.
    """
    paying, card = transfer.from_account, transfer.to_account
    if (
        not records_reach(paying, answer.sent_on)
        and account_opening_fact(paying.id).balance_id is None
    ):
        raise AnswerRefused(
            f"Nothing was saved. The first balance of {paying.name} already leaves out a "
            f"payment sent {said_as(answer.sent_on)}. Cancel this payment instead."
        )
    opening = account_opening_fact(card.id)
    if not records_reach(card, answer.sent_on) and any(
        fact.anchor_id == answer.balance_id and records_reach(card, fact.observed_on.civil)
        for fact in cash_anchor_facts(card.id)
    ):
        raise AnswerRefused(
            f"Nothing was saved. The records of {card.name} start after "
            f"{said_as(opening.opened_on)}. Give a later day."
        )


class SaidOfTheCard(NamedTuple):
    """What a save leaves a payment saying of the balances typed for its card.

    Attributes:
        after_balance_id: The last one it is not in, or ``None``: what is to be kept of it
            (:func:`~._card_dates.came_after_id`).
        told: His answer where this save gives it, or changes to it the answer the page was
            drawn with, and each about what the card's balances are lower by: stored once
            the payment's records are written (:func:`record_answer`).  ``None`` where it
            says nothing new.
    """

    after_balance_id: int | None
    told: BalanceAnswer | None


def said_of_the_card(
    transfer: Transfer, updates: "dict[str, object]", asks: SaveAsks | None,
    stated: PairDays, *, dated: date,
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
        updates: The save's fields.
        asks: What :func:`save_asks` answers of it.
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
    told = None
    if asks is not None:
        question, answer = asks.question, updates["balance_answer"]
        if answer is None:
            _refuse_unanswered(transfer, asks, updates, dated)
        else:
            after_balance_id = _heard(transfer, question, answer)
            changes = answer.already_in is not question.already_in
            if changes or question.drop is not None:
                told = answer
            if changes:
                typed = _typed_for_the_card(transfer, stated)
                if answer.already_in:
                    _refuse_sent_after(question.balance, typed)
                elif typed is None:
                    _refuse_sent_before(question.balance, on_the_card(transfer))
                if after_balance_id != came_after_id(transfer):
                    return SaidOfTheCard(after_balance_id, told)
    named = named_balance(transfer)
    if named is not None:
        typed = _typed_for_the_card(transfer, stated)
        if typed is not None and typed < named.observed_on.civil:
            return SaidOfTheCard(None, told)
    return SaidOfTheCard(came_after_id(transfer), told)


def _typed_for_the_card(transfer: Transfer, stated: PairDays) -> date | None:
    """Return the day a person types for the card's side in a save, or ``None``.

    One typed for the card, or for the paying account while the card has no day of its
    own and so moved on it (``money_moved.WorkingOut``).

    Args:
        transfer: The transfer, before any write.
        stated: The days the save states, by side.

    Returns:
        The day; ``None`` for a bank line's or a statement's, which nobody typed.
    """
    day = stated.income
    if day is None and not _has_a_day_of_its_own(transfer):
        day = stated.expense
    return day.day if day is not None and day.is_his else None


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


def record_answer(transfer: Transfer, said: BalanceAnswer | None) -> None:
    """Store what an answer about *transfer* leaves the balance it names saying.

    Asked once the payment's records are written, and its own key (:func:`_heard`).

    **A Yes links the balance** to the card's side of the payment.  The bank's line, matched
    later, says nothing against it, and a No or a later day he types ends it
    (``money_writer.state_bank_day``).  Whatever he had said of that balance with a No, that
    no payment explains it, no longer stands (:func:`~._open_drop.a_payment_was_in`).

    **Either can be the last word on what the card's balances are lower by**
    (:func:`~._open_drop.close_if_answered`).

    Args:
        transfer: The payment, marked Paid where he said Yes.
        said: His answer, or ``None`` for nothing new.
    """
    if said is None:
        return
    if said.already_in:
        a_payment_was_in(said.balance_id)
        made = side_id_of(transfer_sides(transfer)[1])
        if made is not None:
            money_writer.in_balance([made], said.balance_id)
    close_if_answered(
        transfer.to_account,
        said_no=not said.already_in and said.filled_in is not None,
    )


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

    **The card's day beside the paying account's** is stated where a Yes is about a balance
    the payment's own date does not put it in.  The card's side keeps that date
    (**ruling#4906**), so one planned after the balance would stand after the balance that
    holds it; and a payment with no due date has none and would take the statement's day:
    a Yes about the card's Jan 17 balance, on checking's Jan 20 statement.  **It is the
    balance's day, as a tick on the card's own list states it**, so the balance is what is
    stored and no day he never gave (step#7254).  About one typed the
    day the card was opened, that it had the payment is stated and no day.  **On the card's
    own statement the bank's day stands and the Yes goes beside it**: planned for Jan 30 and
    sent on the balance's Jan 28, it was put after the balance by its plan, over his word.

    Args:
        transfer: The payment.
        shown: The day the statement shows, on its own account.
        question: What the payment raises, or ``None``.
        answer: What the owner said, or ``None``.

    Returns:
        The stated days.
    """
    if answer is None or not answer.already_in:
        return (shown,)
    if shown.account_id == transfer.to_account_id:
        return (replace(shown, in_a_balance=True),)
    if not records_reach(transfer.to_account, question.balance.observed_on.civil):
        return (shown, SideDay(transfer.to_account_id, None, in_a_balance=True))
    own = shown.day.day if transfer.due_date is None else transfer.due_date
    if own <= question.balance.observed_on.civil:
        return (shown,)
    return (shown, SideDay(
        transfer.to_account_id,
        SettleDay(
            day=question.balance.observed_on.civil, basis=SettledDayBasisEnum.ASSERTED,
            balance_id=question.balance.anchor_id,
        ),
    ))


def _refuse_unanswered(
    transfer: Transfer, asks: SaveAsks, updates: "dict[str, object]", dated: date,
) -> None:
    """Refuse a save that needs an answer nobody gave: Paid, or another amount typed.

    **Paid is judged on the day the save leaves the payment planned for** (step#6885).
    $800.00 typed for Jan 17 and $200.00 planned for Feb 13, two paychecks on: given Jan 16
    and marked Paid in one save it was recorded with nobody asked, where the same date
    saved first asks.
    The page such a save came from drew no question, so there is nowhere on it to answer,
    and it is told to save the date by itself.

    Args:
        transfer: The transfer, before any write.
        asks: What :func:`save_asks` answers of it.  Its question, of the payment as stored,
            is what the page drew.
        updates: The save's fields.
        dated: The day the save leaves it planned for.

    Raises:
        AskedBeforePaid: The save marks Paid a payment the question stands open for
            (:attr:`BalanceQuestion.decides`).
        AnswerRefused: It marks Paid one that only its new date or paycheck asks about,
            or types another amount.
    """
    question = asks.question
    types_an_amount = bool(_TYPES_AN_AMOUNT & updates.keys())
    if enters_settled_band(transfer, updates.get("status_id", transfer.status_id)):
        balance = _paid_must_ask_about(
            transfer, asks, dated, types_an_amount=types_an_amount,
        )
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
    transfer: Transfer, asks: SaveAsks, dated: date, *, types_an_amount: bool,
) -> CashAnchorFact | None:
    """Return the balance a Paid of *transfer* must ask about, or ``None``.

    Args:
        transfer: The transfer, before any write.
        asks: What :func:`save_asks` answers of the save.
        dated: The day it is planned for once the save is written.
        types_an_amount: Whether the save types an amount, which is then the owner's and
            not the card's.

    Returns:
        The card's last typed balance where it could hold a payment planned for *dated*,
        nobody has said it does not, and either the card does not work the amount out or
        its balances are lower than its records.  ``None`` for a cancelled payment, which
        cannot be marked Paid and is refused for that.
    """
    balance = balance_asked_about(transfer)
    if (
        balance is None
        or not is_projected(transfer)
        or not CardReach.of(
            transfer.to_account_id, asks.ctx.calendar(),
        ).holds(balance, dated)
        or transfer.after_balance_id == balance.anchor_id
    ):
        return None
    if asks.question is not None:
        counts = asks.question.decides
    else:
        counts = (
            has_an_amount_of_its_own(transfer)
            or drop_asked_of(
                transfer, balance, asks.ctx, planned_for=dated,
            ) is not None
        )
    return balance if types_an_amount or counts else None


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
            that the payment is after by its dates, or what the card's balances are lower
            by has changed since the page asked.
        AnswerRefused: As :func:`key_after`.
    """
    if question is None or question.balance.anchor_id != answer.balance_id:
        raise PageOutOfDate(ANOTHER_BALANCE)
    if not question.is_answered_by(answer):
        raise PageOutOfDate(_ANOTHER_DROP)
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
    said_before = came_after_id(transfer)
    return None if said_before == answer.balance_id else said_before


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


def _refuse_sent_before(balance: CashAnchorFact, side: Side | None) -> None:
    """Refuse a No about *balance* where the card's own line says it was sent before its day.

    The balance has it by that line, so the answer would change nothing
    (:meth:`~app.services.cash_ledger.StatementCoverage.anchor_holding`).  The question
    still stands in the popup, since under its Yes is the one about the paying account.

    Args:
        balance: The balance the No names.
        side: The card's side of the payment, or ``None`` for one not marked paid.

    Raises:
        AnswerRefused: As above.
    """
    read_on = balance.observed_on.civil
    if side is None or side.sent_on is None:
        return
    if side.sent_on < read_on:
        raise AnswerRefused(
            "Nothing was saved. The card's own statement says this payment was sent "
            f"{said_as(side.sent_on)}, so the balance you typed for "
            f"{said_as(read_on)} already had it. If that line is not this payment, undo "
            "its match."
        )


def _has_a_day_of_its_own(transfer: Transfer) -> bool:
    """Return whether the card's own statement, or a person, gave the card's side its day.

    Args:
        transfer: The transfer.

    Returns:
        ``False`` where its day is worked out, and where it holds none.
    """
    record = transfer_sides(transfer)[1].record
    return record is not None and day_given(record) is not None
