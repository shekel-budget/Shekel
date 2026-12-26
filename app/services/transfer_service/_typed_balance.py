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

**Who is asked about**: a payment whose amount the card does not work out, planned by the
end of the paycheck after the balance's (**ruling#7165**, :mod:`._could_hold`), that he has
not already said is outside this balance or one after it.  A payment not in Jan 17's balance
was not in Jan 10's either, so a balance typed for an earlier day asks nothing about it and
leaves that answer alone.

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
    """

    shown: str
    already_in: bool
    sent_on: date | None = None
    paying: BalanceAnswer | None = None

    @property
    def posted(self) -> str:
        """Return the answer as a form posts it.  The day is a box of its own."""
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
    """

    sent_on: date
    paying: PayingQuestion | None


@dataclass(frozen=True)
class PaymentAsked:
    """One payment the balance's save asks about, as plain data.

    Read before the refusal rolls the save back, so a page can be drawn from it after.

    Attributes:
        transfer_id: The payment.
        version_id: Its version.
        name: Its name.
        amount: What marking it Paid would record.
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


class PaymentsUnanswered(AnswerRefused):
    """A balance's save was refused over the payments it asks about; nothing is stored.

    Attributes:
        facts: What happened and what to do.
        read_on: The day the balance was typed for, a blank box read as today.
        payments: Every payment the save asks about, oldest first.  Empty where the only
            one asked about has since been paid, cancelled or moved.
        about: The one payment :attr:`facts` is of, where it is of one: the id an answer
            was refused for.  ``None`` where it is of them all.
    """

    def __init__(
        self, facts: str, read_on: date, payments: "tuple[PaymentAsked, ...]",
        about: int | None = None,
    ) -> None:
        """Keep the day and the payments beside the facts every refusal carries."""
        super().__init__(facts)
        self.read_on = read_on
        self.payments = payments
        self.about = about


def payments_asked(
    card: Account, read_on: date, balance: Decimal, ctx: BalanceContext,
) -> "tuple[PaymentAsked, ...]":
    """Return the payments saving *balance* for *read_on* would ask about, saving nothing.

    For the balance form as it is typed.  A balance that already stands for the day is
    asked about as the save asks: only what it was never answered for.

    Args:
        card: The account.  Any but a card is asked nothing.
        read_on: The day the balance is typed for.
        balance: The held balance typed.
        ctx: The route's read pass.

    Returns:
        The payments, oldest first.
    """
    if not is_revolving(card):
        return ()
    facts = cash_anchor_facts(card.id)
    since = [fact for fact in facts if fact.observed_on.civil > read_on]
    by_then = facts[:len(facts) - len(since)]
    typed = (
        by_then[-1]
        if already_stands(governing_anchor_on(card.id, read_on), balance, read_on)
        else CashAnchorFact.unsaved(card.id, read_on)
    )
    return _as_asked(typed, _unanswered(card, [typed, *since], ctx), ctx)


def counted_in(
    payments: "tuple[PaymentAsked, ...]", answers: Mapping[int, PaymentAnswer],
) -> Decimal | None:
    """Return what *answers* adds to a card's records, or ``None`` while one is missing.

    A Yes says the balance typed holds the payment and no earlier one does, so the
    records come to that much more once it is saved.  $1,000.00 owed by the records and
    $200.00 answered Yes is $800.00 owed, which is what the saved balance is measured
    against.

    Args:
        payments: The payments asked about.
        answers: What was said so far, by transfer id.

    Returns:
        The payments answered Yes together, ``0.00`` with none asked about.
    """
    heard = [(payment, payment.heard(answers)) for payment in payments]
    if any(answer is None for _payment, answer in heard):
        return None
    return sum(
        (payment.amount for payment, answer in heard if answer.already_in), ZERO,
    )


def record_payment_answers(
    card: Account, read_on: date, answers: Mapping[int, PaymentAnswer],
) -> bool:
    """Record what was said of each unpaid payment the balance typed for *read_on* could hold.

    Called by the balance's save once the balance stands in the session, new or the one
    already there.  Every answer is checked against the payments as they are now before
    the first is recorded.

    Args:
        card: The account the balance was typed for.  Any account but a card is asked
            nothing: the save's form refuses one whose kind changed while it was open.
        read_on: The day the balance was typed for.
        answers: What was said, by transfer id.

    Returns:
        Whether anything was recorded.  ``False`` where nothing was asked, and where
        every answer is one already stored: the same save sent twice.

    Raises:
        PaymentsUnanswered: A payment has no answer, one that has an answer changed since
            the page was drawn, or an answer cannot be so: its day is missing, after the
            balance's, or before what the owner's schedule or an account's records hold,
            or a Yes says nothing of the paying account's last balance, which it must.
    """
    if not is_revolving(card):
        return False
    facts = cash_anchor_facts(card.id)
    at = max(
        index for index, fact in enumerate(facts) if fact.observed_on.civil == read_on
    )
    balance = facts[at]
    # A pass of its own, read after the balance was staged.
    ctx = BalanceContext.build(card.user_id)
    asked = {
        leg.transfer.id: leg
        for leg in _unanswered(card, facts[at:], ctx)
    }
    payments = _as_asked(balance, list(asked.values()), ctx)
    changed = any(
        payment.transfer_id in answers and payment.heard(answers) is None
        for payment in payments
    ) or not all(
        _already_recorded(card, balance, transfer_id, answer)
        for transfer_id, answer in answers.items() if transfer_id not in asked
    )
    if changed:
        raise PaymentsUnanswered(_CHANGED, read_on, payments)
    if asked.keys() - answers.keys():
        raise PaymentsUnanswered(_UNANSWERED, read_on, payments)
    for transfer_id, leg in asked.items():
        try:
            _record(leg, balance, answers[transfer_id])
        except ValidationError as refused:
            raise PaymentsUnanswered(
                refused.facts if isinstance(refused, PageOutOfDate)
                else f"Nothing was saved. {refused}",
                read_on, payments, about=transfer_id,
            ) from refused
    return bool(asked)


def _unanswered(
    card: Account, since: Sequence[CashAnchorFact], ctx: BalanceContext,
) -> "list[TransferLeg]":
    """Return the card's side of each payment a balance must ask about, oldest first.

    Args:
        card: The card.
        since: The balance and every one after it, in their one order.
        ctx: The read pass.

    Returns:
        The legs; none where the card's records start on the balance's day or later,
        since no Yes about it could be recorded.
    """
    balance = since[0]
    # An owner with no scenario has no transfer: each names one.
    if ctx.scenario is None or not records_reach(card, balance.observed_on.civil):
        return []
    answered = {fact.anchor_id for fact in since}
    legs = [
        leg
        for leg in planned_transfer_legs(
            card.id, ctx.scenario.id, options=(joinedload(Transfer.pay_period),),
        )
        if leg.is_income
        and may_be_in(leg.transfer, balance.observed_on.civil, ctx.calendar())
        and has_an_amount_of_its_own(leg.transfer)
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
        and said_the_same(transfer, answer.paying)
    )


def _record(
    leg: TransferLeg, balance: CashAnchorFact, answer: PaymentAnswer,
) -> None:
    """Store one answer: No names the balance, Yes marks the payment Paid and links it.

    A Yes stores what was said of the paying account's last balance with it.

    Args:
        leg: The card's side of the payment.
        balance: The balance typed.
        answer: What was said of it.

    Raises:
        AnswerRefused: As :func:`~._balance_question.key_after`,
            :func:`~._balance_question.days_it_was_sent` and
            :func:`~._paying_balance.paying_answer`.
        PageOutOfDate: As :func:`~._paying_balance.paying_answer`.
        ValidationError: As :func:`~._balance_question.days_it_was_sent`.
    """
    transfer = leg.transfer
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
    sent = days_it_was_sent(transfer, answer.sent_on)
    said_of_the_payer = paying_answer(transfer, said)
    transfer.after_balance_id = after_balance_id
    settle_transfer(transfer.id, transfer.user_id, side_days=sent)
    record_yes(transfer, said)
    record_paying_answer(transfer, said_of_the_payer)
