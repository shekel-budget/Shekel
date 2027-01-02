"""
Shekel Budget App -- Transfer Service: WHAT A CARD'S BALANCES STILL HAVE TO ASK ABOUT

A card's balances typed lower than its records say a payment may have been sent that nobody
marked Paid (:func:`app.services.balance_at.unexplained_drop`, step#7183).  This says how much
of that he has not been asked about yet, for every place that asks about a payment the card
works out: the balance's own save and the card's page (:mod:`._typed_balance`), which ask
about each in turn, and every way of marking one Paid (:mod:`._balance_question`), which asks
about the payment he means (:func:`drop_asked_of`).

**A payment is asked only about the balances it could have been in**: from the first that
**ruling#7165** lets hold it, after any he said it is not in
(:func:`~._could_hold.first_that_could_hold`).  $630.00 lower on Jan 28 and $600.00 of it said
to be a payment leaves a refund's $30.00, which was never Feb 13's.  *That one was filled in with
the $30.00 on top of the $220.00 sent, and checking read $30.00 too low* (step#7183's review).

**A Yes explains as much as he says was sent**, and the rest is asked about while another
payment could be it.  With none, the card's page says what the balances typed since the latest
statement closed went down by (:func:`went_down`, **ruling#5786**), and no longer.

**A No** says only that this payment is not in it
(:attr:`~app.models.transfer.Transfer.after_balance_id`), so another payment planned is asked
about; with none left, something else brought the card down, and that closes it: it is kept
with the balance (:class:`~app.models.unexplained_drop_answer.UnexplainedDropAnswer`).
Nothing up to that balance is asked about again, whatever becomes of the payments he was asked
about.

**It is read back once each answer is stored** (:func:`close_if_answered`), so the row says
what the page would find, in whatever order and from whatever page the answers came: $600.00
unexplained, a $50.00 payment said to be in the balance and the $600.00 one not, leaves
$550.00 that no payment explains, whichever he said first.

**A No about a payment with an amount of its own closes nothing**: it is asked about at
every balance (**ruling#7165**), and so may be said before the ticks that show the drop.

Flask-isolated; it writes that one row and never commits.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.extensions import db
from app.models.account import Account
from app.models.transfer import Transfer
from app.models.unexplained_drop_answer import UnexplainedDropAnswer
from app.services.balance_at import (
    BalanceContext,
    UnexplainedDrop,
    set_by_the_bank,
    unexplained_drop,
    unpaid,
)
from app.services.cash_ledger import CashAnchorFact, cash_anchor_facts
from app.services.transfer_service._already_counted import (
    PaymentCounted,
    already_counted,
)
from app.services.transfer_service._card_dates import dated_from
from app.services.transfer_service._could_hold import (
    CardReach,
    first_that_could_hold,
    has_an_amount_of_its_own,
    unanswered_payments,
)
from app.services.unpaid_item import key_of
from app.utils.money import ZERO


@dataclass(frozen=True)
class DropAsked:
    """What a card's balances are lower by, as asked of one payment the card works out.

    Attributes:
        lower_by: How much lower they are than the records explain.
        carried: As :attr:`~app.services.balance_at.UnexplainedDrop.carried`.
        set_to_pay: What the payment asked before those balances, a guide to how much of it
            was this one.  ``$0.00`` where the records leave it nothing to pay.
        by_the_bank: What the last of those balances' day is set to by the bank's file, which
            :attr:`lower_by` is then measured from
            (:func:`~app.services.balance_at.set_by_the_bank`, step#7917); ``None`` where by
            the balance typed.
        counted: The payments already marked Paid that those balances hold
            (:mod:`._already_counted`): the rest of one can be what they are lower by.
    """

    lower_by: Decimal
    carried: bool
    set_to_pay: Decimal
    by_the_bank: Decimal | None
    counted: "tuple[PaymentCounted, ...]"

    @property
    def sent(self) -> Decimal:
        """Return how much a Yes is filled in with: the smaller figure that is not ``$0.00``."""
        if self.set_to_pay <= ZERO:
            return self.lower_by
        return min(self.lower_by, self.set_to_pay)


@dataclass(frozen=True)
class OpenDrops:
    """What a card's balances are lower by, of the payments that could be why.

    Attributes:
        whole: What the balances any of them could be in are lower by, or ``None``.
        by_payment: What those one payment could be in are, by transfer id, of each the card
            works out that had something to send.
    """

    whole: UnexplainedDrop | None
    by_payment: dict[int, UnexplainedDrop]


@dataclass(frozen=True)
class WentDown:
    """What a card's balances since a statement closed are lower by, with nobody to ask.

    Attributes:
        on: The day of the last of them.
        by: How much, above zero.
        counted: As :attr:`DropAsked.counted`.
    """

    on: date
    by: Decimal
    counted: "tuple[PaymentCounted, ...]"


def _answered_for(
    card: Account, balances: Sequence[CashAnchorFact], asking_again: int | None = None,
) -> int | None:
    """Return the last of *card*'s balances he has said no payment explains, by id.

    Args:
        card: The card.
        balances: Every balance typed for it, in their one order.
        asking_again: A balance whose own answer is left out, for the page of a payment he
            answered No about, which shows what he was asked; ``None`` for no balance.

    Returns:
        The balance, or ``None`` with none.
    """
    order = {fact.anchor_id: position for position, fact in enumerate(balances)}
    return max(
        balances_no_payment_explains(card.id) - {asking_again},
        key=order.__getitem__, default=None,
    )


def balances_no_payment_explains(account_id: int) -> frozenset[int]:
    """Return each balance of a card that he has said no payment explains, by id.

    Args:
        account_id: The card.  No other account keeps any.
    """
    return frozenset(anchor_id for anchor_id, in db.session.query(
        UnexplainedDropAnswer.anchor_id,
    ).filter(UnexplainedDropAnswer.account_id == account_id))


def open_drops(
    card: Account, transfers: "Sequence[Transfer]", ctx: BalanceContext,
) -> OpenDrops:
    """Return what the balances each of *transfers* could be in are lower by.

    Args:
        card: The card.
        transfers: Payments into it that its last balance could hold, and that he has not
            said are not in it (:func:`~._could_hold.unanswered_payments`).
        ctx: The read pass.

    Returns:
        The :class:`OpenDrops`.
    """
    balances = cash_anchor_facts(card.id)
    reach = CardReach.of(card.id, ctx.calendar())
    first = {
        transfer.id: first_that_could_hold(
            transfer, dated_from(transfer), balances, reach,
        )
        for transfer in transfers
    }
    answered = _answered_for(card, balances)
    drops = {
        since: unexplained_drop(card, ctx, answered, since=since)
        for since in set(first.values())
    }
    by_payment, counts_from = {}, set()
    for transfer in transfers:
        drop = drops[first[transfer.id]]
        if drop is None:
            continue
        if has_an_amount_of_its_own(transfer):
            counts_from.add(first[transfer.id])
        elif drop.asked_before.get(key_of(transfer), ZERO) > ZERO:
            by_payment[transfer.id] = drop
            counts_from.add(first[transfer.id])
    return OpenDrops(
        whole=next(
            (drops[fact.anchor_id] for fact in balances if fact.anchor_id in counts_from),
            None,
        ),
        by_payment=by_payment,
    )


def went_down(card: Account, closed_on: date, ctx: BalanceContext) -> WentDown | None:
    """Return what *card*'s balances typed since a statement closed are lower by.

    What its page says where there is no payment to ask about.

    Args:
        card: The card.
        closed_on: The day the statement closed.
        ctx: The read pass.

    Returns:
        The :class:`WentDown`; ``None`` where the records explain them, where he has said no
        payment does, and with none typed since.
    """
    balances = cash_anchor_facts(card.id)
    since = next(
        (fact.anchor_id for fact in balances if fact.observed_on.civil > closed_on), None,
    )
    if since is None:
        return None
    drop = unexplained_drop(card, ctx, _answered_for(card, balances), since=since)
    if drop is None:
        return None
    return WentDown(
        drop.on, drop.by, already_counted(card, ctx, drop.balances),
    )


def drop_asked_of(
    transfer: Transfer, last: CashAnchorFact, ctx: BalanceContext, *,
    planned_for: date | None = None,
) -> DropAsked | None:
    """Return what the card's balances are lower by, where *transfer* could be why.

    Each payment that could be is asked about itself, whichever he marks Paid: $500.00
    planned for Jan 16 and $800.00 for Jan 30, both sent and $0.00 typed, is $1,300.00
    unexplained, of which Paid on Jan 30's asks about $800.00.  That one recorded, it pays
    the oldest purchases first, so Jan 16's was set to pay nothing; it still asks, about the
    $500.00 left.

    Args:
        transfer: An unpaid payment into the card, planned where *last* could hold it.
        last: The card's last typed balance.
        ctx: The read pass.
        planned_for: The day a save is moving it to; ``None`` for the day it is planned for.

    Returns:
        The :class:`DropAsked`.  ``None`` where the payment has an amount of its own, and
        where nothing is unexplained or he has answered for it.
    """
    if has_an_amount_of_its_own(transfer):
        return None
    card = transfer.to_account
    asking_again = (
        last.anchor_id if transfer.after_balance_id == last.anchor_id else None
    )
    balances = cash_anchor_facts(card.id)
    since = first_that_could_hold(
        transfer, planned_for or dated_from(transfer), balances,
        CardReach.of(card.id, ctx.calendar()), asking_again=asking_again,
    )
    if since is None:
        return None
    drop = unexplained_drop(
        card, ctx, _answered_for(card, balances, asking_again), since=since,
    )
    if drop is None:
        return None
    return DropAsked(
        lower_by=drop.by, carried=drop.carried,
        set_to_pay=drop.asked_before.get(key_of(transfer), ZERO),
        by_the_bank=set_by_the_bank(card, ctx, last.observed_on.civil),
        counted=already_counted(card, ctx, drop.balances),
    )


def close_if_answered(card: Account, *, said_no: bool) -> None:
    """Record that no payment planned explains the rest, once he has said so of each.

    Read once an answer about *card*'s last balance is stored, in a pass of its own.  He has
    said so where he answered No about a payment the card works out and none is left to ask
    about; until then the rest is still asked about.

    Args:
        card: The card.
        said_no: Whether the answer just stored is such a No.  One given before counts
            while its payment is unpaid.
    """
    ctx = BalanceContext.build(card.user_id)
    balances = cash_anchor_facts(card.id)
    if unexplained_drop(card, ctx, _answered_for(card, balances)) is None:
        return
    last = balances[-1]
    left = [leg.transfer for leg in unanswered_payments(card, [last], ctx)]
    if any(has_an_amount_of_its_own(transfer) for transfer in left) or (
        open_drops(card, left, ctx).by_payment
    ):
        return
    if said_no or any(
        payment.after_balance_id == last.anchor_id
        and not has_an_amount_of_its_own(payment)
        for payment in (side.item.saved_row for side in unpaid(ctx).transfers_into(card.id))
    ):
        db.session.add(UnexplainedDropAnswer(
            account_id=card.id, anchor_id=last.anchor_id,
        ))


def forget_unread_drops(card: Account) -> None:
    """End what he said of a drop in balances *card*'s books no longer hold.

    What the card was opened with was typed again, and its balances start there
    (:mod:`._opening_retyped`).

    Args:
        card: The card.  No other account keeps any.
    """
    db.session.query(UnexplainedDropAnswer).filter(
        UnexplainedDropAnswer.account_id == card.id,
        UnexplainedDropAnswer.anchor_id.not_in(
            [fact.anchor_id for fact in cash_anchor_facts(card.id)],
        ),
    ).delete()


def a_payment_was_in(balance_id: int) -> None:
    """Take back that no payment explains a balance, since he says one was in it.

    What that payment does not explain is asked about again (:func:`close_if_answered`).

    Args:
        balance_id: The balance.
    """
    db.session.query(UnexplainedDropAnswer).filter_by(anchor_id=balance_id).delete()
