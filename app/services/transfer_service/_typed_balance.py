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
* One **the card works out** only while the card's balances are lower than its records, each
  Yes counted in: something brought them down that Shekel has not been told of
  (:func:`~._open_drop.open_drop`).  They are asked about one at a time, oldest first.
  $800.00 on the card, $500.00 of it the Jan 16 payoff, sent, and $300.00 typed: his Yes to
  the $500.00 explains it all, and Jan 30's $300.00 is never asked about.
  :meth:`PaymentsAsked.asks` is the one rule, and the form's preview, the window and the save
  read it.

**It is read once the balance and what he ticked with it stand in the session** (step#7183,
**ruling#7208**).  A purchase entered and not ticked is on top of the balance typed
(**ruling#5060**), so until its tick it hides a payment sent: $200.00 on the card, $400.00
bought, all $600.00 sent, $250.00 bought and $250.00 typed is no less than the $200.00 the
records come to.  With both ticked they come to $850.00, and $600.00 is asked about.  *The save
asked before it stored the balance until then, and nothing asked about that payment.*

**One the card works out is named at what it asked before the balances that are lower**, and a
Yes says how much of it he sent, its box filled in with what they are lower by, or what the
payment asked where that is less: $600.00 above, of the $850.00 it was set to pay.  $30.00
refunded that Shekel does not have makes them $630.00 lower than the $600.00 it asked, and
$600.00 is filled in.

**Such a payment is asked about on the card's last balance alone.**  A balance typed for an
earlier day may be taken back by a later one, and what is left to ask about waits on the card's
page (:func:`still_asked`): an import, or a tick saved there, can bring up a payment after the
balance it is in was saved.

The one question the payment's popup also asks is worded and stored by
:mod:`._balance_question`, whose parts this composes.  That module asks about the card's
LAST balance; this one about the balance being typed, which may be for an earlier day.

Flask-isolated; it flushes through the settle and does NOT commit.  The balance's save
(:func:`app.services.cash_anchor_service.apply_anchor_true_up`) owns the transaction, and
rolls back whatever a refusal here leaves half written.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import joinedload

from app.enums import MovementFigureSourceEnum
from app.exceptions import PageOutOfDate, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import transaction_service
from app.services.balance_at import BalanceContext, UnexplainedDrop
from app.services.cash_ledger import CashAnchorFact, cash_anchor_facts
from app.services.money_moved import payment_of
from app.services.stated_figure import StatedFigure
from app.services.transfer_legs import (
    TransferLeg,
    cell_key,
    leg_of,
    planned_transfer_legs,
)
from app.services.transfer_service._already_counted import (
    PaymentCounted,
    already_counted,
)
from app.services.transfer_service._balance_question import (
    ANOTHER_BALANCE,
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
from app.services.transfer_service._open_drop import no_payment_explains, open_drop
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
        sent: How much its box says was sent, the owner's to change, where the card works the
            payment out: what the balances are lower by and no Yes before this one explains,
            never more than :attr:`PaymentAsked.amount`.  ``None`` where the payment has an
            amount of its own, which a Yes then records.
    """

    sent_on: date
    paying: PayingQuestion | None
    sent: Decimal | None

    @property
    def asks_amount(self) -> bool:
        """Return whether a Yes says how much was sent: the card works the payment out."""
        return self.sent is not None


@dataclass(frozen=True)
class PaymentAsked:
    """One payment the balance's save asks about, as plain data.

    Read before the refusal rolls the save back, so a page can be drawn from it after.

    Attributes:
        transfer_id: The payment.
        version_id: Its version.
        name: Its name.
        amount: What marking it Paid would record; of one the card works out, what it was
            set to pay before the balances that are lower.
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
        version as it was.  Of one the card works out it is the figure the page fills in,
        so a tick made after he answered asks him again: $350.00 lower is not the question
        $600.00 lower is.
        """
        shown = self.amount if self.yes.sent is None else self.yes.sent
        return f"{self.version_id}-{shown:.2f}"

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
    """What saving a balance typed for a card asks.

    Attributes:
        read_on: The day the balance is typed for, a blank box read as today.
        in_turn: Every payment it could ask about, in the order it asks: those with an
            amount of their own, oldest first, then those the card works out, oldest first.
        lower_by: How much lower the card's balances are than its records explain
            (:func:`~._open_drop.open_drop`), ``0.00`` where they are no lower, and for a day
            before the card's last balance.
        carried: Whether the balances typed before this one are part of that
            (:attr:`~app.services.balance_at.UnexplainedDrop.carried`), so this balance is
            not that much lower by itself.
        counted: The payments already marked Paid that those balances hold
            (:mod:`._already_counted`): the rest of one can be what they are lower by.
    """

    read_on: date
    in_turn: "tuple[PaymentAsked, ...]"
    lower_by: Decimal
    carried: bool
    counted: "tuple[PaymentCounted, ...]"

    def asks(self, answers: Mapping[int, PaymentAnswer]) -> "tuple[PaymentAsked, ...]":
        """Return the payments asked about once *answers* are given.

        One the card works out is asked about only once every payment before it is
        answered, and while the Yeses leave the balances lower than the records, its box
        filled in with what is left.

        Args:
            answers: What was said so far, by transfer id.

        Returns:
            The payments, in the order of :attr:`in_turn`.  An answer it leads to may ask
            about one more.
        """
        asked = ()
        for payment in self.in_turn:
            if payment.yes.asks_amount:
                told = _counted_in(asked, answers)
                left = ZERO if told is None else self.lower_by - told
                if left <= ZERO:
                    continue
                payment = replace(payment, yes=replace(
                    payment.yes, sent=min(left, payment.amount),
                ))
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


def payments_asked(card: Account, read_on: date, ctx: BalanceContext) -> PaymentsAsked:
    """Return what saving the balance typed for *card* for *read_on* must ask.

    Args:
        card: The card.
        read_on: The day the balance is typed for.
        ctx: A read pass opened once that balance, and what he ticked with it, stand in the
            session.

    Returns:
        The :class:`PaymentsAsked`.  A payment he has said is outside the balance is not in
        it, so a balance typed twice asks once.
    """
    facts = cash_anchor_facts(card.id)
    since = [fact for fact in facts if fact.observed_on.civil > read_on]
    typed = facts[len(facts) - len(since) - 1]
    return _asked_of([typed, *since], card, ctx, None if since else open_drop(card, ctx))


def still_asked(card: Account, ctx: BalanceContext) -> PaymentsAsked | None:
    """Return what *card*'s last balance still leaves to ask, for a page to ask any day.

    The save's own question (:func:`payments_asked`), where something the balances are lower
    by is still unexplained.  A tick saved on the card's own page, or an imported line, can
    bring that up once the balance is saved.

    Args:
        card: The card.
        ctx: The read pass.

    Returns:
        The :class:`PaymentsAsked`, its :meth:`~PaymentsAsked.asks` empty where no payment
        planned could explain it; ``None`` where the records explain every balance.
    """
    drop = open_drop(card, ctx)
    if drop is None:
        return None
    return _asked_of([cash_anchor_facts(card.id)[-1]], card, ctx, drop)


def _asked_of(
    since: Sequence[CashAnchorFact], card: Account, ctx: BalanceContext,
    drop: UnexplainedDrop | None,
) -> PaymentsAsked:
    """Return what is asked of a balance typed for *card*.

    Args:
        since: The balance and every one after it, in their one order.
        card: The card.
        ctx: The read pass.
        drop: What the card's balances leave unexplained, ``None`` with nothing, and for a
            balance that is not the last.
    """
    legs = _unanswered(card, since, ctx)
    of_their_own = [leg for leg in legs if has_an_amount_of_its_own(leg.transfer)]
    worth = transaction_service.settle_amounts_by_key(of_their_own, ctx.amounts())
    asked = [(leg, worth[cell_key(leg)]) for leg in of_their_own]
    if drop is not None:
        before = [(leg, drop.asked_before.get(leg.transfer.id, ZERO)) for leg in legs]
        # One that asked $0.00 had nothing to send.
        asked += [(leg, amount) for leg, amount in before if amount > ZERO]
    return PaymentsAsked(
        since[0].observed_on.civil, _as_asked(since[0], asked, ctx),
        lower_by=ZERO if drop is None else drop.by,
        carried=drop is not None and drop.carried,
        counted=() if drop is None else already_counted(
            card, ctx.scenario_id, drop.balances,
        ),
    )


def _counted_in(
    payments: "tuple[PaymentAsked, ...]", answers: Mapping[int, PaymentAnswer],
) -> Decimal | None:
    """Return what *answers* adds to a card's records, or ``None`` while one is missing.

    A Yes says the balance typed holds the payment and no earlier one does, so the
    records come to that much more once it is saved, and it explains that much of what the
    balance is lower by: $1,000.00 owed by the records and $200.00 answered Yes is $800.00.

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

    Every answer is checked against the payments as they were asked about, in the same
    transaction, before the first is recorded.

    Args:
        card: The card.
        asked: What the save must ask (:func:`payments_asked`).
        answers: What was said, by transfer id.

    Returns:
        Whether anything was recorded.  ``False`` where nothing was asked, and where
        every answer is one already stored: the same save sent twice.

    Raises:
        PaymentsUnanswered: A payment has no answer, one that has an answer changed since
            the page was drawn, the figure filled in for it included, or an answer cannot
            be so: its day is missing, after the
            balance's, or before what the owner's schedule or an account's records hold,
            it says no amount where it must, or a Yes says nothing of the paying account's
            last balance, which it must.
    """
    balance = [
        fact for fact in cash_anchor_facts(card.id)
        if fact.observed_on.civil == asked.read_on
    ][-1]
    payments = asked.asks(answers)
    heard = {
        payment.transfer_id for payment in payments if payment.heard(answers) is not None
    }
    ids = {payment.transfer_id for payment in asked.in_turn}
    # One no longer asked about is among them: what he answered before it explains it all.
    changed = bool(answers.keys() & ids - heard) or not all(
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
    # Every payment that could explain it has been asked about, so a No leaves something else.
    if asked.lower_by > _counted_in(payments, answers) and any(
        payment.yes.asks_amount and not answers[payment.transfer_id].already_in
        for payment in payments
    ):
        no_payment_explains(card, balance)
    return bool(payments)


def record_answers_left(
    card: Account, balance_id: int | None, answers: Mapping[int, PaymentAnswer],
    ctx: BalanceContext,
) -> bool:
    """Record what was said of the payments *card*'s last balance still leaves to ask.

    :func:`record_payment_answers`, of a balance saved before.  The page names the balance it
    asked about, and an answer about another is refused: he may have typed one since, for the
    same day.

    Args:
        card: The card.
        balance_id: The balance the page asked about, or ``None`` where it named none.
        answers: What was said, by transfer id.
        ctx: The read pass.

    Returns:
        As :func:`record_payment_answers`.

    Raises:
        PaymentsUnanswered: As :func:`record_payment_answers`, and where *balance_id* is not
            the card's last balance.
    """
    last = cash_anchor_facts(card.id)[-1]
    asked = still_asked(card, ctx) or PaymentsAsked(
        last.observed_on.civil, (), lower_by=ZERO, carried=False, counted=(),
    )
    if last.anchor_id != balance_id:
        raise PaymentsUnanswered(ANOTHER_BALANCE, asked, asked.asks({}))
    return record_payment_answers(card, asked, answers)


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
    balance: CashAnchorFact,
    legs: "list[tuple[TransferLeg, Decimal]]",
    ctx: BalanceContext,
) -> "tuple[PaymentAsked, ...]":
    """Return *legs* as the plain data a page asks with, in their order.

    Args:
        balance: The balance typed.
        legs: The card's side of each payment asked about, with its
            :attr:`PaymentAsked.amount`.
        ctx: The read pass.
    """
    calendar = ctx.calendar()
    paying = {
        account.id: last_balance_of(account)
        for account in {leg.transfer.from_account for leg, _amount in legs}
    }
    return tuple(
        PaymentAsked(
            transfer_id=leg.transfer.id,
            version_id=leg.transfer.version_id,
            name=leg.transfer.name,
            amount=amount,
            dated=dated_from(leg.transfer),
            paid_from=leg.transfer.from_account.name,
            yes=YesAsks(
                sent_on=filled_in_day(leg.transfer, balance, calendar),
                paying=paying[leg.transfer.from_account_id],
                # All of it, until :meth:`PaymentsAsked.asks` says how much is left.
                sent=None if has_an_amount_of_its_own(leg.transfer) else amount,
            ),
        )
        for leg, amount in legs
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
