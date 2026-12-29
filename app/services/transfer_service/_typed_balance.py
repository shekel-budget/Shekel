"""
Shekel Budget App -- Transfer Service: TYPING A CARD'S BALANCE ASKS ABOUT ITS PAYMENTS

The save that stores a balance typed for a card asks, of each payment the balance could hold
and does not by what the app knows, whether it is already in it (**ruling#6503**,
**ruling#6516**):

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

**One already marked Paid** is asked about where the balance is for a day before he pressed it
(:mod:`._paid_since`, **ruling#7331**).  Yes links the card's side to this balance and No names
it, and neither changes its amount or its days.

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
  (:func:`~._open_drop.open_drops`).  They are asked about one at a time, oldest first.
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
Yes says how much of it he sent, its box filled in with what those it could be in are lower by
(:func:`~._open_drop.open_drops`), or what the payment asked where that is less: $600.00 above,
of the $850.00 it was set to pay.  $30.00 refunded that Shekel does not have makes them $630.00
lower than the $600.00 it asked, and $600.00 is filled in.

**Such a payment is asked about on the card's last balance alone.**  A balance typed for an
earlier day may be taken back by a later one, and what is left to ask about waits on the card's
page (:func:`still_asked`): an import, or a tick saved there, can bring up a payment after the
balance it is in was saved.

The one question the payment's popup also asks is worded by :mod:`._balance_question` and
its answer stored by :mod:`._balance_answer`, whose parts this composes.  Those are about the
card's LAST balance; this is about the balance being typed, which may be for an earlier day.

Flask-isolated; it flushes through the settle and does NOT commit.  The balance's save
(:func:`app.services.cash_anchor_service.apply_anchor_true_up`) owns the transaction, and
rolls back whatever a refusal here leaves half written.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.enums import MovementFigureSourceEnum
from app.exceptions import PageOutOfDate, ValidationError
from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.services import transaction_service
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    CashAnchorFact,
    cash_anchor_facts,
)
from app.services.money_moved import payment_of
from app.services.stated_figure import StatedFigure
from app.services.transfer_legs import TransferLeg, cell_key, leg_of
from app.services.transfer_service._already_counted import (
    PaymentCounted,
    already_counted,
)
from app.services.transfer_service._balance_answer import (
    ANOTHER_BALANCE,
    NO_AMOUNT,
    days_it_was_sent,
    key_after,
    record_answer,
)
from app.services.transfer_service._balance_question import (
    AnswerAsShown,
    AnswerRefused,
    BalanceAnswer,
)
from app.services.transfer_service._card_dates import dated_from, say_it_is_not_in
from app.services.transfer_service._could_hold import (
    filled_in_day,
    has_an_amount_of_its_own,
    unanswered_payments,
)
from app.services.transfer_service._open_drop import open_drops
from app.services.transfer_service._paying_balance import (
    PayingQuestion,
    answer_to,
    opening_of_the_payer,
    paying_question,
    record_paying_answer,
    said_the_same,
)
from app.services.transfer_service._update import settle_transfer
from app.services.unpaid_item import key_of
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


@dataclass(frozen=True)
class PaymentAnswer(AnswerAsShown):
    """What a person said of one payment as they typed the card's balance.

    Attributes:
        shown: The payment as the page showed it (:attr:`PaymentAsked.shown`): an answer
            about a $300.00 payment is none about a $500.00 one.
        already_in: Whether the balance typed already includes the payment.
        sent_on: The day it was sent, which a Yes marks it Paid on; ``None`` for a No, and
            for a payment marked Paid already.
        paying: What a Yes says of the paying account's last balance, or ``None`` where
            the page did not ask (:attr:`YesAsks.paying`).
        amount: What a Yes says was sent, or ``None`` where the page did not ask
            (:attr:`YesAsks.asks_amount`) or its box was blank.
        opening: What it says of the balance the paying account was opened with, or ``None``
            where the page did not ask (:attr:`YesAsks.opening`).
    """

    #: :attr:`PaymentAsked.shown`: its version, then its amount.
    _SPELLING = re.compile(r"[0-9]+-[0-9]+\.[0-9]{2}")

    sent_on: date | None = None
    paying: BalanceAnswer | None = None
    amount: Decimal | None = None
    opening: BalanceAnswer | None = None


@dataclass(frozen=True)
class YesAsks:
    """What a Yes about one unpaid payment goes on to say.

    Attributes:
        sent_on: The day it is filled in with, the owner's to change.
        paying: The question about the paying account's last balance, for a day sent on or
            before that balance's, and under a No to *opening*; ``None`` where no balance typed
            since that account was opened could hold it.
        sent: How much its box says was sent, the owner's to change, where the card works the
            payment out: what the balances it could be in are lower by and no Yes before this
            one explains, never more than :attr:`PaymentAsked.amount`.  ``None`` where the
            payment has an amount of its own, which a Yes then records.
        opening: The question about the balance the paying account was opened with, for a day
            sent by then, which comes before *paying*; ``None`` for a payment not asked about
            it.
    """

    sent_on: date
    paying: PayingQuestion | None
    sent: Decimal | None
    opening: PayingQuestion | None = None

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
        yes: What a Yes goes on to say of it, or ``None`` for one marked Paid already, which
            keeps the amount and the days it has.
    """

    transfer_id: int
    version_id: int
    name: str
    amount: Decimal
    dated: date
    paid_from: str
    yes: YesAsks | None

    @property
    def asks_amount(self) -> bool:
        """Return whether a Yes says how much was sent (:attr:`YesAsks.asks_amount`)."""
        return self.yes is not None and self.yes.asks_amount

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
        shown = self.yes.sent if self.asks_amount else self.amount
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
        if not self.asks_amount:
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
        lower_by: How much lower the card's balances are than its records explain, of those
            any of :attr:`in_turn` could be in (:attr:`~._open_drop.OpenDrops.whole`);
            ``0.00`` where they are no lower, and for a day before the card's last balance.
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
            if payment.asks_amount:
                told = _counted_in(asked, answers)
                left = ZERO if told is None else self.lower_by - told
                if left <= ZERO:
                    continue
                payment = replace(payment, yes=replace(
                    payment.yes, sent=min(left, payment.yes.sent),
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
    return _asked_of([typed, *since], card, ctx)


def still_asked(card: Account, ctx: BalanceContext) -> PaymentsAsked | None:
    """Return what *card*'s last balance still leaves to ask, for a page to ask any day.

    The save's own question (:func:`payments_asked`), where something the balances are lower
    by is still unexplained.  A tick saved on the card's own page, or an imported line, can
    bring that up once the balance is saved.

    Args:
        card: The card.
        ctx: The read pass.

    Returns:
        The :class:`PaymentsAsked`; ``None`` where the records explain every balance a
        payment planned could be in, and where there is none to ask about.
    """
    asked = _asked_of([cash_anchor_facts(card.id)[-1]], card, ctx)
    return asked if asked.lower_by > ZERO else None


def _asked_of(
    since: Sequence[CashAnchorFact], card: Account, ctx: BalanceContext,
) -> PaymentsAsked:
    """Return what is asked of a balance typed for *card*.

    Args:
        since: The balance and every one after it, in their one order.
        card: The card.
        ctx: The read pass.

    Returns:
        The :class:`PaymentsAsked`; of one that is not the last, about the payments with an
        amount of their own alone.
    """
    legs = unanswered_payments(card, since, ctx)
    of_their_own = [leg for leg in legs if has_an_amount_of_its_own(leg.transfer)]
    worth = transaction_service.settle_amounts_by_key(of_their_own, ctx.amounts())
    asked = [(leg, worth[cell_key(leg)], None) for leg in of_their_own]
    drop = None
    if len(since) == 1:
        drops = open_drops(card, [leg.transfer for leg in legs], ctx)
        drop = drops.whole
        for leg in legs:
            its = drops.by_payment.get(leg.transfer.id)
            if its is not None:
                set_to_pay = its.asked_before[key_of(leg.transfer)]
                asked.append((leg, set_to_pay, min(its.by, set_to_pay)))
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


def _as_asked(
    balance: CashAnchorFact,
    legs: "list[tuple[TransferLeg, Decimal, Decimal | None]]",
    ctx: BalanceContext,
) -> "tuple[PaymentAsked, ...]":
    """Return *legs* as the plain data a page asks with, in their order.

    Args:
        balance: The balance typed.
        legs: The card's side of each payment asked about, with its
            :attr:`PaymentAsked.amount` and :attr:`YesAsks.sent`.
        ctx: The read pass.
    """
    calendar = ctx.calendar()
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
                paying=paying_question(leg.transfer),
                sent=sent,
                opening=opening_of_the_payer(leg.transfer),
            ) if is_projected(leg.transfer) else None,
        )
        for leg, amount, sent in legs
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
        return transfer.after_balance_id == balance.anchor_id
    payment = payment_of(leg_of(transfer, card.id))
    if payment is None or payment.side.balance_id != balance.anchor_id:
        return False
    # A Yes about one marked Paid already says no more than that.
    return answer.sent_on is None or (
        payment.side.bank_day.civil == answer.sent_on
        and answer.amount in (None, payment.amount)
        and said_the_same(transfer, answer.opening, answer.paying)
    )


def _record(
    payment: PaymentAsked, balance: CashAnchorFact, answer: PaymentAnswer,
) -> None:
    """Store one answer: No names the balance, Yes marks the payment Paid and links it.

    One marked Paid already is only linked.

    A Yes stores what was said of the paying account's balances with it, and of a
    payment the card works out, the amount he says he sent.  Settled without it, the
    payment would be recorded at what it asks once this balance stands: $0.00 where he
    sent the whole of it.

    Args:
        payment: The payment, as it was asked about.
        balance: The balance typed.
        answer: What was said of it.

    Raises:
        AnswerRefused: No amount is given where there must be one, and as
            :func:`~._balance_answer.key_after`,
            :func:`~._balance_answer.days_it_was_sent` and
            :func:`~._paying_balance.answer_to`.
        PageOutOfDate: As :func:`~._paying_balance.answer_to`.
        ValidationError: As :func:`~._balance_answer.days_it_was_sent`.
    """
    transfer = db.session.get_one(Transfer, payment.transfer_id)
    said = BalanceAnswer(
        balance_id=balance.anchor_id,
        already_in=answer.already_in,
        filled_in=payment.yes.sent if payment.asks_amount else None,
        sent_on=answer.sent_on,
        paying=answer.paying,
    )
    after_balance_id = key_after(transfer, balance, said)
    if not answer.already_in or payment.yes is None:
        say_it_is_not_in(transfer, after_balance_id)
        record_answer(transfer, said)
        return
    amount = payment.sent(answer)
    if amount is None:
        raise AnswerRefused(NO_AMOUNT)
    sent = days_it_was_sent(transfer, said)
    of_its_opening = answer_to(
        payment.yes.opening, transfer, replace(said, paying=answer.opening),
    )
    openings = () if of_its_opening is None else (of_its_opening,)
    asks_payer = payment.yes.paying is not None and payment.yes.paying.is_left_by(
        openings, answer.sent_on,
    )
    of_the_payer = (
        answer_to(payment.yes.paying, transfer, said) if asks_payer else None
    )
    transfer.after_balance_id = after_balance_id
    settle_transfer(
        transfer.id, transfer.user_id, side_days=sent,
        submitted=(
            StatedFigure(amount=amount, source=MovementFigureSourceEnum.TYPED)
            if payment.asks_amount else None
        ),
        # The settle's to hear: that account has no day by then to be given.
        opening_answers=openings,
    )
    record_answer(transfer, said)
    record_paying_answer(transfer, of_the_payer)
