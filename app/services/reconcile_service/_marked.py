"""
Shekel Budget App -- The card's list: PAYMENTS ALREADY MARKED PAID

A balance typed for a card holds every payment marked paid and dated on or before it, but for
one said not to be in an earlier balance and marked paid after this one's day: that one the
save asks about instead (ruling#7331, ``transfer_service._paid_since``).
A card's website can lag: a payment marked paid on Jan 16 may not be in
the balance it shows on Jan 17, and nothing said so to the app.  So the "Has your bank
taken these yet?" list that opens when a balance is typed for a card also shows the
payments that balance is the first to hold, each already ticked (**ruling#5128**,
developer 2026-12-21):

    "If the website doesn't show the payment yet, you untick it: Jan 30 asks for $0
    and checking reads $200.  If it does show it, you do nothing."

**What it cost** (measured 2026-12-21).  Checking $1,000.00, the card owes $800.00 and
the Jan 16 payoff is marked paid for it.  $800.00 is typed for Jan 17, the payment not
in it: the card went on owing $800.00, Jan 30 asked $800.00 and checking read -$600.00.

**The answer is kept on the card's side of the payment**
(:attr:`~app.models.financial_event.EventSide.after_balance_id`): unticked, the payment came
after this balance, and only a later one can hold it.  So a balance typed next shows
it again, ticked.  Left ticked nothing is written, because the balance holds it by its
date already.

**Which payments.**  Those whose first balance is one typed for this day, so a payment
an earlier balance held is not asked about again, and a second balance typed for the
same day asks again.  A payment the card itself showed is not listed: one matched to the
card's own bank line.  Nor is one he has said this balance has and on which day, by a tick
on this list or a Yes that marked it Paid (step#6768).  One marked Paid from the paying
account, and answered Yes there or in its popup, stays, ticked.  An unpaid one
is in no balance (ruling#6698): a tick marks it Paid, and says this balance holds it.

Architecture (``CLAUDE.md``): no Flask import; the writer mutates and does NOT commit.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.enums import SettledDayBasisEnum
from app.exceptions import PageOutOfDate
from app.services import cash_ledger, transfer_service
from app.services.money_moved import Share, reached_by_transfer
from app.services.reconcile_service._offers import BALANCE_ANSWER_PREFIX
from app.services.reconcile_service._rows import Statement
from app.services.transfer_legs import side_legs
from app.services.transfer_service import BalanceAnswer

#: What a save unticking a payment this list no longer shows is told.
_NOT_LISTED = (
    "Nothing was saved: this page was out of date. A payment you unticked is no "
    "longer one this balance holds."
)


@dataclass(frozen=True)
class MarkedPayment:
    """A payment into a card, already marked paid, that the balance typed holds.

    **ruling#5128**: the card's list shows it ticked, and unticked it comes off
    what the card owes after that balance.

    Attributes:
        transfer_id: The transfer.
        name: The card's side's label ("Transfer from Checking").
        counted_on: The day the card counts it from.
        amount: What was paid.
        balance_id: The balance the list is of.
    """

    transfer_id: int
    name: str
    counted_on: date
    amount: Decimal
    balance_id: int

    @property
    def answer_field(self) -> str:
        """Return the form field its tick posts under, a box and the value behind it."""
        return f"{BALANCE_ANSWER_PREFIX}{self.transfer_id}"

    @property
    def ticked(self) -> BalanceAnswer:
        """Return what the tick says: the balance holds the payment."""
        return BalanceAnswer(self.balance_id, already_in=True)

    @property
    def unticked(self) -> BalanceAnswer:
        """Return what its absence says: the balance does not."""
        return BalanceAnswer(self.balance_id, already_in=False)


@dataclass(frozen=True)
class MarkedPayments:
    """The payments into a card already marked paid, by what its last balance says of them.

    Beside :class:`~._offers.OutstandingSet` and never in it: their money has moved, so a
    statement has nothing of theirs left to settle and no tally counts them.

    Attributes:
        held: Those the balance is the first to hold, oldest first: what the list
            shows, each ticked.
        left_out: What those known not to be in it come to, ``0.00`` with none.  The
            list says so and offers no tick: once the card's website shows such a
            payment, a tick here would count it in a balance that never held it.
    """

    held: "tuple[MarkedPayment, ...]" = ()
    left_out: Decimal = Decimal("0.00")


def marked_payments(statement: Statement) -> MarkedPayments:
    """Return the payments into this card already marked paid, by its last balance.

    Args:
        statement: The statement being reconciled.

    Returns:
        The :class:`MarkedPayments`, none off a card.
    """
    if statement.card_books_open_on is None:
        return MarkedPayments()
    coverage = cash_ledger.coverage_for(statement.account_id)
    held, left_out = [], Decimal("0.00")
    for payment in _not_shown_by_the_card(statement):
        if payment.side.after_balance_id == statement.anchor.anchor_id:
            left_out += payment.amount
            continue
        holder = coverage.anchor_holding(payment.side)
        if holder is None or coverage.day_of(holder).civil != statement.observed_on:
            continue
        held.append(MarkedPayment(
            transfer_id=payment.plan.transfer.id,
            name=payment.plan.name,
            counted_on=payment.side.bank_day.civil,
            amount=payment.amount,
            balance_id=statement.anchor.anchor_id,
        ))
    held.sort(key=lambda payment: (payment.counted_on, payment.transfer_id))
    return MarkedPayments(held=tuple(held), left_out=left_out)


def _not_shown_by_the_card(statement: Statement) -> list[Share]:
    """Return the payments that reached this card that it has not shown itself.

    What the one reader says reached the card by transfer (step#6233), less those the
    card has shown (:func:`_shown_already`).  A deleted payment and one set back to
    Projected hold no record to be read (``app.event_infrastructure``), nor does one
    closed at ``$0.00``.
    """
    return [
        share for share in reached_by_transfer(
            [statement.account_id], statement.scenario_id,
        )
        if not _shown_already(share)
    ]


def _shown_already(payment: Share) -> bool:
    """Return whether the card has shown *payment*, which it received.

    One its own bank line shows is.  One linked to a balance on a day of the card's own is one
    he ticked here, or marked Paid by saying the balance had it, so it is shown already.
    Linked with no day of the card's own, he said only that the balance had it.  So he did of
    one ticked in checking's balance too, on checking's list: the card's list shows a payment
    still to be marked, and never ticks one marked there.

    Args:
        payment: What reached the card, its transfer's records loaded.
    """
    known = payment.side.bank_day.basis
    if known is SettledDayBasisEnum.OBSERVED:
        return True
    if payment.side.balance_id is None or known is None:
        return False
    paying, _arriving = side_legs(payment.plan.transfer)
    return paying.record.in_balance_id is None


def leave_out(
    statement: Statement,
    answers: Mapping[int, BalanceAnswer],
) -> None:
    """Record the payments unticked on this card's list as not in its balance.

    Through the transfer's one edit door, which stores the key and re-derives each
    side's day by it, and refuses an answer about a balance that is no longer the
    card's last.  Only an untick is a change, so only an untick can be out of date.
    Nothing off a card, whose list posts these answers for payments not marked yet
    (``_transfers._settle_one``).

    Args:
        statement: The statement being reconciled.
        answers: ``{transfer id: answer}`` as the list posted them.

    Raises:
        PageOutOfDate: A payment unticked is not one the list shows now, whatever it
            is and whoever's.
    """
    if statement.card_books_open_on is None:
        return
    unticked = {
        transfer_id: answer for transfer_id, answer in answers.items()
        if not answer.already_in
    }
    if not unticked:
        return
    listed = {
        payment.transfer_id for payment in marked_payments(statement).held
    }
    if not unticked.keys() <= listed:
        raise PageOutOfDate(_NOT_LISTED)
    for transfer_id, answer in unticked.items():
        transfer_service.update_transfer(
            transfer_id, statement.owner_id, balance_answer=answer,
        )


__all__ = ["MarkedPayment", "MarkedPayments", "leave_out", "marked_payments"]
