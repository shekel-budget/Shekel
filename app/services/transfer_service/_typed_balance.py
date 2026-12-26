"""
Shekel Budget App -- Transfer Service: TYPING A CARD'S BALANCE ASKS ABOUT ITS PAYMENTS

The save that stores a balance typed for a card asks, of each unpaid payment the balance
could hold, whether it is already in it (**ruling#6503**, **ruling#6516**):

    "You typed $800.00 owed for Jan 17.  Is the $300.00 payment "Pay off Capital One"
    (Jan 16) already in this balance?"

* **Yes** marks it Paid on both accounts on the day he gives (**ruling#6698**), and links
  the card's side to this balance: the balance showed it, so the card's "Has your bank
  taken these yet?" list does not ask about it again.  Where a balance typed for the
  paying account could hold it too, a Yes says whether it was already out of that one
  (**ruling#6763**, :mod:`._paying_balance`).
* **No** leaves it unpaid, still to leave the paying account, and names this balance
  (:attr:`~app.models.transfer.Transfer.after_balance_id`).  The next balance asks again.
* **Unanswered**, nothing is saved, the balance included (:class:`PaymentsUnanswered`).

**The example** (made up).  Checking holds $2,000.00 and an unpaid $200.00 is dated Jan 5.
$800.00 is typed for the card for Jan 10.  Yes: the $800.00 already counts it, the next
payoff asks $800.00 and checking ends at 2,000 - 200 - 800 = $1,000.00.  No: it comes off
after, the payoff asks 800 - 200 = $600.00 and checking ends at 2,000 - 200 - 600 =
$1,200.00.

**Who is asked about** (**ruling#7165**): each payment planned by the end of the paycheck
after the balance's (:mod:`._could_hold`) that he has not already said is outside this balance
or one after it.  A payment not in Jan 17's balance was not in Jan 10's either, so a balance
typed for an earlier day asks nothing about it and leaves that answer alone.

* One with **an amount of its own** is asked about at every balance.
* One **the card works out** only while what he types is less than the records come to, each
  Yes counted in: something brought the balance down that Shekel has not been told of.  They
  are asked about one at a time, oldest first.  $800.00 on the card, $500.00 of it the Jan 16
  payoff, sent, and $300.00 typed: his Yes to the $500.00 explains it all, and Jan 30's $300.00
  is never asked about.  :meth:`PaymentsAsked.asks` is the one rule, and the form's preview,
  the window and the save read it.

  The records leave out a purchase entered and not ticked as posted (**ruling#5060**).  So a
  payoff sent goes unasked here when what was bought since comes to as much: $800.00 sent,
  $850.00 bought and $850.00 typed is no less than the $800.00 the records come to.  The
  ticks are what tell it from purchases still to post (step#7183).

**One the card works out is named at what it asked before this balance**, and a Yes says how
much of it he sent.  $800.00 on the card, the whole of it sent and $0.00 typed: read after, the
payoff asks $0.00 and there is nothing to ask of.  So :func:`payments_asked` is called before
the balance is stored, and the save's recorder is handed what it answered.

The one question the payment's popup also asks is worded and stored by
:mod:`._balance_question`, whose parts this composes.  That module asks about the card's
LAST balance; this one about the balance being typed, which may be for an earlier day.

Flask-isolated; it flushes through the settle and does NOT commit.  The balance's save
(:func:`app.services.cash_anchor_service.apply_anchor_true_up`) owns the transaction, and
rolls back whatever a refusal here leaves half written.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import joinedload

from app.enums import MovementFigureSourceEnum
from app.exceptions import PageOutOfDate, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import transaction_service
from app.services.account_projection import is_revolving
from app.services.anchor_service import already_stands
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    CashAnchorFact,
    cash_anchor_facts,
    governing_anchor_on,
)
from app.services.money_moved import payment_of
from app.services.stated_figure import StatedFigure
from app.services.transfer_legs import (
    TransferLeg,
    cell_key,
    leg_of,
    planned_transfer_legs,
)
from app.services.transfer_service._balance_question import (
    AnswerRefused,
    BalanceAnswer,
    days_it_was_sent,
    key_after,
    read_spelled,
    record_yes,
    records_reach,
    spelled,
)
from app.services.transfer_service._card_dates import dated_from
from app.services.transfer_service._could_hold import (
    filled_in_day,
    has_an_amount_of_its_own,
    may_be_in,
)
from app.services.transfer_service._paying_balance import (
    PayingQuestion,
    last_balance_of,
    paying_answer,
    record_paying_answer,
    said_the_same,
)
from app.services.transfer_service._update import settle_transfer
from app.utils.balance_predicates import is_projected
from app.utils.money import ZERO

#: What a save is told while a payment it asks about has no answer.
_UNANSWERED = (
    "Nothing was saved. Say whether each payment is already in this balance."
)

#: What a save is told when a payment it answers for is no longer as the page showed it.
_CHANGED = (
    "Nothing was saved: this page was out of date. A payment it asked about has "
    "changed since."
)

#: What a Yes about a payment the card works out is told where it says no amount.
_NO_AMOUNT = (
    "Nothing was saved. Enter the amount you sent. It must be more than $0.00."
)

#: How :attr:`PaymentAsked.shown` spells a payment: its version, then its amount.
_SHOWN = re.compile(r"[0-9]+-[0-9]+\.[0-9]{2}")


@dataclass(frozen=True)
class PaymentAnswer:
    """What a person said of one payment as they typed the card's balance.

    Attributes:
        shown: The payment as the page showed it (:attr:`PaymentAsked.shown`): an answer
            about a $300.00 payment is none about a $500.00 one.
        already_in: Whether the balance typed already includes the payment.
        sent_on: The day it was sent, which a Yes marks it Paid on; ``None`` for a No.
        paying: What a Yes says of the paying account's last balance, or ``None`` where
            the page did not ask (:attr:`YesAsks.paying`).
        amount: What a Yes says was sent, or ``None`` where the page did not ask
            (:attr:`YesAsks.asks_amount`) or its box was blank.
    """

    shown: str
    already_in: bool
    sent_on: date | None = None
    paying: BalanceAnswer | None = None
    amount: Decimal | None = None

    @property
    def posted(self) -> str:
        """Return the answer as a form posts it.  The day and the amount are boxes."""
        return spelled(self.already_in, self.shown)

    @classmethod
    def read(cls, posted: str) -> "PaymentAnswer | None":
        """Return the answer *posted* spells, or ``None`` where it spells none.

        Args:
            posted: A form value.
        """
        said = read_spelled(posted)
        if said is None:
            return None
        already_in, shown = said
        if _SHOWN.fullmatch(shown) is None:
            return None
        return cls(shown=shown, already_in=already_in)


@dataclass(frozen=True)
class YesAsks:
    """What a Yes about one payment goes on to say.

    Attributes:
        sent_on: The day it is filled in with, the owner's to change.
        paying: The question about the paying account's last balance, for a day sent on
            or before that balance's; ``None`` where no balance typed could hold it.
        asks_amount: Whether it says how much was sent: the card works the payment out, so it
            has no amount of its own.  Filled in with :attr:`PaymentAsked.amount`.
    """

    sent_on: date
    paying: PayingQuestion | None
    asks_amount: bool


@dataclass(frozen=True)
class PaymentAsked:
    """One payment the balance's save asks about, as plain data.

    Read before the refusal rolls the save back, so a page can be drawn from it after.

    Attributes:
        transfer_id: The payment.
        version_id: Its version.
        name: Its name.
        amount: What marking it Paid would record, before the balance typed.
        dated: The day it is planned for.
        paid_from: The name of the account it leaves.
        yes: What a Yes goes on to say of it.
    """

    transfer_id: int
    version_id: int
    name: str
    amount: Decimal
    dated: date
    paid_from: str
    yes: YesAsks

    @property
    def shown(self) -> str:
        """Return the payment as this page shows it, which its answer carries back.

        Its version tells an edit of the payment itself, its day among them.  Its amount
        is said beside it: one kept on the payment's definition (a one-time payment made
        by the form, or a repeating one of a set price) changes there and leaves the
        version as it was.
        """
        return f"{self.version_id}-{self.amount:.2f}"

    def answer(self, already_in: bool) -> PaymentAnswer:
        """Return the answer the page posts for one of the two choices.

        Args:
            already_in: Which choice.
        """
        return PaymentAnswer(self.shown, already_in)

    def heard(self, answers: Mapping[int, PaymentAnswer]) -> PaymentAnswer | None:
        """Return what *answers* says of this payment as it is now, or ``None``.

        Args:
            answers: What was said, by transfer id.

        Returns:
            ``None`` too for an answer given before the payment last changed.
        """
        answer = answers.get(self.transfer_id)
        if answer is None or answer.shown != self.shown:
            return None
        return answer

    def sent(self, answer: PaymentAnswer) -> Decimal | None:
        """Return how much a Yes about this payment says was sent.

        Args:
            answer: The Yes.

        Returns:
            The payment's own amount, or the one he gave where the card works it out;
            ``None`` where he gave none, or none above ``$0.00``.
        """
        if not self.yes.asks_amount:
            return self.amount
        if answer.amount is None or answer.amount <= ZERO:
            return None
        return answer.amount


@dataclass(frozen=True)
class PaymentsAsked:
    """What a balance typed for a card asks before it is saved.

    Attributes:
        read_on: The day the balance is typed for, a blank box read as today.
        in_turn: Every payment it could ask about, in the order it asks: those with an
            amount of their own, oldest first, then those the card works out, oldest first.
        lower_by: How much less is owed by the balance typed than by the records, ``0.00``
            where it is no less.
    """

    read_on: date
    in_turn: "tuple[PaymentAsked, ...]"
    lower_by: Decimal

    def asks(self, answers: Mapping[int, PaymentAnswer]) -> "tuple[PaymentAsked, ...]":
        """Return the payments asked about once *answers* are given.

        One the card works out is asked about only once every payment before it is
        answered, and while the Yeses leave the balance typed lower than the records.  One
        already answered stays: what he said of it is heard.

        Args:
            answers: What was said so far, by transfer id.

        Returns:
            The payments, in the order of :attr:`in_turn`.  An answer it leads to may ask
            about one more.
        """
        asked = ()
        for payment in self.in_turn:
            if payment.yes.asks_amount and payment.heard(answers) is None:
                told = counted_in(asked, answers)
                if told is None or told >= self.lower_by:
                    continue
            asked = (*asked, payment)
        return asked


class PaymentsUnanswered(AnswerRefused):
    """A balance's save was refused over the payments it asks about; nothing is stored.

    Attributes:
        facts: What happened and what to do.
        asked: What the balance could ask about, and the balance it asks of.
        payments: The payments it asks about once the answers given are heard.  Empty
            where the only one asked about has since been paid, cancelled or moved.
        about: The one payment :attr:`facts` is of, where it is of one: the id an answer
            was refused for.  ``None`` where it is of them all.
    """

    def __init__(
        self, facts: str, asked: PaymentsAsked, payments: "tuple[PaymentAsked, ...]",
        about: int | None = None,
    ) -> None:
        """Keep what was asked beside the facts every refusal carries."""
        super().__init__(facts)
        self.asked = asked
        self.payments = payments
        self.about = about


def payments_asked(
    card: Account, read_on: date, balance: Decimal, records: Decimal, ctx: BalanceContext,
) -> PaymentsAsked:
    """Return what saving *balance* for *read_on* must ask, before it is stored.

    The form asks as it is typed, and the save asks before it stores the balance.  One that
    already stands for the day is asked about the payments it was never answered for, and
    about none the card works out: what such a payment asks comes from that balance now,
    and the save that stored it asked.

    Args:
        card: The account.  Any but a card is asked nothing.
        read_on: The day the balance is typed for.
        balance: The held balance typed.
        records: What the account's records come to on that day, held
            (:func:`app.services.balance_at.records_balance_at`).
        ctx: A read pass opened before the balance is stored.

    Returns:
        The :class:`PaymentsAsked`.
    """
    lower_by = max(balance - records, ZERO)
    if not is_revolving(card):
        return PaymentsAsked(read_on, (), lower_by)
    facts = cash_anchor_facts(card.id)
    since = [fact for fact in facts if fact.observed_on.civil > read_on]
    by_then = facts[:len(facts) - len(since)]
    stands = already_stands(governing_anchor_on(card.id, read_on), balance, read_on)
    typed = by_then[-1] if stands else CashAnchorFact.unsaved(card.id, read_on)
    could_hold = _as_asked(typed, _unanswered(card, [typed, *since], ctx), ctx)
    of_their_own = [payment for payment in could_hold if not payment.yes.asks_amount]
    worked_out = [] if stands else [
        payment for payment in could_hold
        # One that asked $0.00 had nothing to send.
        if payment.yes.asks_amount and payment.amount > ZERO
    ]
    return PaymentsAsked(read_on, (*of_their_own, *worked_out), lower_by)


def counted_in(
    payments: "tuple[PaymentAsked, ...]", answers: Mapping[int, PaymentAnswer],
) -> Decimal | None:
    """Return what *answers* adds to a card's records, or ``None`` while one is missing.

    A Yes says the balance typed holds the payment and no earlier one does, so the
    records come to that much more once it is saved.  $1,000.00 owed by the records and
    $200.00 answered Yes is $800.00 owed, which is what the saved balance is measured
    against.

    Args:
        payments: The payments asked about (:meth:`PaymentsAsked.asks`).
        answers: What was said so far, by transfer id.

    Returns:
        The amounts the Yeses say were sent, together; ``0.00`` with none asked about.
    """
    heard = [(payment, payment.heard(answers)) for payment in payments]
    if any(answer is None for _payment, answer in heard):
        return None
    sent = [payment.sent(answer) for payment, answer in heard if answer.already_in]
    return None if None in sent else sum(sent, ZERO)


def record_payment_answers(
    card: Account, asked: PaymentsAsked, answers: Mapping[int, PaymentAnswer],
) -> bool:
    """Record what was said of each payment a balance typed for a card asks about.

    Called by the balance's save once the balance stands in the session, new or the one
    already there.  Every answer is checked against the payments as they were asked about,
    in the same transaction, before the first is recorded.

    Args:
        card: The card.
        asked: What the save must ask (:func:`payments_asked`), worked out before the
            balance was stored.
        answers: What was said, by transfer id.

    Returns:
        Whether anything was recorded.  ``False`` where nothing was asked, and where
        every answer is one already stored: the same save sent twice.

    Raises:
        PaymentsUnanswered: A payment has no answer, one that has an answer changed since
            the page was drawn, or an answer cannot be so: its day is missing, after the
            balance's, or before what the owner's schedule or an account's records hold,
            it says no amount where it must, or a Yes says nothing of the paying account's
            last balance, which it must.
    """
    balance = [
        fact for fact in cash_anchor_facts(card.id)
        if fact.observed_on.civil == asked.read_on
    ][-1]
    payments = asked.asks(answers)
    ids = {payment.transfer_id for payment in asked.in_turn}
    changed = any(
        payment.transfer_id in answers and payment.heard(answers) is None
        for payment in asked.in_turn
    ) or not all(
        _already_recorded(card, balance, transfer_id, answer)
        for transfer_id, answer in answers.items() if transfer_id not in ids
    )
    if changed:
        raise PaymentsUnanswered(_CHANGED, asked, payments)
    if any(payment.transfer_id not in answers for payment in payments):
        raise PaymentsUnanswered(_UNANSWERED, asked, payments)
    for payment in payments:
        try:
            _record(payment, balance, answers[payment.transfer_id])
        except ValidationError as refused:
            raise PaymentsUnanswered(
                refused.facts if isinstance(refused, PageOutOfDate)
                else f"Nothing was saved. {refused}",
                asked, payments, about=payment.transfer_id,
            ) from refused
    return bool(payments)


def _unanswered(
    card: Account, since: Sequence[CashAnchorFact], ctx: BalanceContext,
) -> "list[TransferLeg]":
    """Return the card's side of each payment a balance could hold, oldest first.

    Args:
        card: The card.
        since: The balance and every one after it, in their one order.
        ctx: The read pass.

    Returns:
        The legs; none where the card's records start on the balance's day or later,
        since no Yes about it could be recorded.
    """
    balance = since[0]
    if not records_reach(card, balance.observed_on.civil):
        return []
    answered = {fact.anchor_id for fact in since}
    legs = [
        leg
        for leg in planned_transfer_legs(
            card.id, ctx.scenario_id, options=(joinedload(Transfer.pay_period),),
        )
        if leg.is_income
        and may_be_in(leg.transfer, balance.observed_on.civil, ctx.calendar())
        and leg.transfer.after_balance_id not in answered
    ]
    return sorted(legs, key=lambda leg: (dated_from(leg.transfer), leg.transfer.id))


def _as_asked(
    balance: CashAnchorFact, legs: "list[TransferLeg]", ctx: BalanceContext,
) -> "tuple[PaymentAsked, ...]":
    """Return *legs* as the plain data a page asks with, in their order.

    Each amount is what a Yes would record, the one the reconcile lists show
    (:func:`app.services.transaction_service.settle_amounts_by_key`).

    Args:
        balance: The balance typed.
        legs: The card's side of each payment asked about.
        ctx: The read pass that prices them.
    """
    if not legs:
        return ()
    calendar = ctx.calendar()
    worth = transaction_service.settle_amounts_by_key(legs, ctx.amounts())
    paying = {
        account.id: last_balance_of(account)
        for account in {leg.transfer.from_account for leg in legs}
    }
    return tuple(
        PaymentAsked(
            transfer_id=leg.transfer.id,
            version_id=leg.transfer.version_id,
            name=leg.transfer.name,
            amount=worth[cell_key(leg)],
            dated=dated_from(leg.transfer),
            paid_from=leg.transfer.from_account.name,
            yes=YesAsks(
                sent_on=filled_in_day(leg.transfer, balance, calendar),
                paying=paying[leg.transfer.from_account_id],
                asks_amount=not has_an_amount_of_its_own(leg.transfer),
            ),
        )
        for leg in legs
    )


def _already_recorded(
    card: Account, balance: CashAnchorFact, transfer_id: int, answer: PaymentAnswer,
) -> bool:
    """Return whether *answer* is what the records already say of a payment no longer asked.

    The same save sent twice: the first one stored it.

    Args:
        card: The card.
        balance: The balance typed, which the first save stored.
        transfer_id: The payment answered for, as the form posted it.
        answer: What was said.

    Returns:
        ``False`` for a payment that is not this card's, was deleted, or changed.
    """
    transfer = db.session.get(Transfer, transfer_id)
    if (
        transfer is None
        or transfer.is_deleted
        or transfer.to_account_id != card.id
    ):
        return False
    if not answer.already_in:
        return is_projected(transfer) and transfer.after_balance_id == balance.anchor_id
    payment = payment_of(leg_of(transfer, card.id))
    return (
        payment is not None
        and payment.side.balance_id == balance.anchor_id
        and payment.side.bank_day.civil == answer.sent_on
        and answer.amount in (None, payment.amount)
        and said_the_same(transfer, answer.paying)
    )


def _record(
    payment: PaymentAsked, balance: CashAnchorFact, answer: PaymentAnswer,
) -> None:
    """Store one answer: No names the balance, Yes marks the payment Paid and links it.

    A Yes stores what was said of the paying account's last balance with it, and of a
    payment the card works out, the amount he says he sent.  Settled without it, the
    payment would be recorded at what it asks once this balance stands: $0.00 where he
    sent the whole of it.

    Args:
        payment: The payment, as it was asked about.
        balance: The balance typed.
        answer: What was said of it.

    Raises:
        AnswerRefused: No amount is given where there must be one, and as
            :func:`~._balance_question.key_after`,
            :func:`~._balance_question.days_it_was_sent` and
            :func:`~._paying_balance.paying_answer`.
        PageOutOfDate: As :func:`~._paying_balance.paying_answer`.
        ValidationError: As :func:`~._balance_question.days_it_was_sent`.
    """
    transfer = db.session.get_one(Transfer, payment.transfer_id)
    said = BalanceAnswer(
        balance_id=balance.anchor_id,
        already_in=answer.already_in,
        sent_on=answer.sent_on,
        paying=answer.paying,
    )
    after_balance_id = key_after(transfer, balance, said)
    if not answer.already_in:
        transfer.after_balance_id = after_balance_id
        return
    amount = payment.sent(answer)
    if amount is None:
        raise AnswerRefused(_NO_AMOUNT)
    sent = days_it_was_sent(transfer, answer.sent_on)
    said_of_the_payer = paying_answer(transfer, said)
    transfer.after_balance_id = after_balance_id
    settle_transfer(
        transfer.id, transfer.user_id, side_days=sent,
        submitted=(
            StatedFigure(amount=amount, source=MovementFigureSourceEnum.TYPED)
            if payment.yes.asks_amount else None
        ),
    )
    record_yes(transfer, said)
    record_paying_answer(transfer, said_of_the_payer)
