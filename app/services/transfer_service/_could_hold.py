"""
Shekel Budget App -- Transfer Service: WHICH PAYMENTS A TYPED BALANCE COULD HOLD

An unpaid payment is asked about where the figure the card's website showed could already
count it (:mod:`._balance_question`).  **The day it is planned for does not say it was not
sent**: he may pay early and type the card's new balance before he marks the payment Paid
(**ruling#7037**).  So the reach is the paycheck after the balance's, not the balance's day
(**ruling#7165**).  **But for the balance the card was opened with**, which could hold only one
planned by its day (:mod:`._opening_reach`, **ruling#7410**).

**What stopping at the balance's day cost** (measured at 3e25cb7fa).  Checking $1,000.00,
$800.00 on the card, $300.00 typed over the Jan 30 payoff and sent Jan 27, and $500.00 typed
for Jan 28.  Nothing asked, so the $300.00 came off the $500.00 a second time: Feb 13 asked
$200.00 and checking read $500.00, where $500.00 and $200.00 are right.

:class:`CardReach` is the one test, read by the balance's save, by the payment's popup, and
by every way of marking it paid: Paid, a bank line's match, and a tick on the paying account's
list.

**One already marked Paid** is asked about too, where a balance is typed for a day before he
pressed it (:mod:`._paid_since`, **ruling#7331**).

Flask-isolated, and it writes nothing.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import joinedload

from app.models.account import Account
from app.models.transfer import Transfer
from app.services.balance_at import BalanceContext
from app.services.cash_ledger import (
    AmountRule,
    CashAnchorFact,
    account_opening_fact,
    books_hold,
    required_books_start,
    transfer_amount_rule,
)
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.transfer_legs import TransferLeg, planned_transfer_legs
from app.services.transfer_service._card_dates import dated_from, named_balance
from app.services.transfer_service._opening_reach import asked_of_the_opening
from app.services.transfer_service._paid_since import paid_since
from app.utils.balance_predicates import is_projected


def could_be_in(planned_for: date, read_on: date, calendar: PayCalendar) -> bool:
    """Return whether a balance read on *read_on* could hold a payment planned for a day.

    Args:
        planned_for: The day the unpaid payment is planned for.
        read_on: The day the balance was typed for.
        calendar: The owner's pay calendar.

    Returns:
        ``True`` by the end of the paycheck after *read_on*'s, or of *read_on*'s own where
        the schedule ends with it.  A payment planned further on is one he has not come to.
    """
    paycheck = calendar.period_starting_after(read_on)
    if paycheck is None:
        paycheck = calendar.span_containing(read_on)
    return planned_for <= paycheck.end_date


@dataclass(frozen=True)
class CardReach:
    """How far ahead a payment can be planned and still be in a balance typed for one card.

    Attributes:
        opened_with: The balance the card was opened with, a ``budget.account_anchor_history``
            row, or ``None`` where its opening names none.
        calendar: Its owner's pay calendar.
    """

    opened_with: int | None
    calendar: PayCalendar

    @classmethod
    def of(cls, card_id: int, calendar: PayCalendar) -> "CardReach":
        """Return *card_id*'s.

        Args:
            card_id: The card.
            calendar: Its owner's pay calendar.
        """
        return cls(account_opening_fact(card_id).balance_id, calendar)

    def holds(self, balance: CashAnchorFact, planned_for: date) -> bool:
        """Return whether *balance* could hold an unpaid payment planned for a day.

        Args:
            balance: A balance typed for the card.
            planned_for: The day.
        """
        read_on = balance.observed_on.civil
        if balance.anchor_id == self.opened_with:
            return asked_of_the_opening(planned_for, read_on)
        return could_be_in(planned_for, read_on, self.calendar)

    def holds_unpaid(self, balance: CashAnchorFact, transfer: Transfer) -> bool:
        """Return whether *transfer* is not paid and *balance* could hold it.

        Args:
            balance: A balance typed for the card.
            transfer: A payment into it, as stored.
        """
        return is_projected(transfer) and self.holds(balance, dated_from(transfer))


def first_that_could_hold(
    transfer: Transfer, planned_for: date, balances: Sequence[CashAnchorFact],
    reach: CardReach, *, asking_again: int | None = None,
) -> int | None:
    """Return the first of a card's balances a payment no balance holds could be in, by id.

    The payoff of Feb 13 could be in no balance typed before Jan 30, when the paycheck before
    its own opens, so what an earlier one is lower by was never this payment.

    Args:
        transfer: The payment.
        planned_for: The day it is planned for, which a save may be changing.
        balances: Every balance typed for the card, in their one order.
        reach: The card's.
        asking_again: A balance whose No is left out, as for the page that shows it;
            ``None`` for no balance.

    Returns:
        The first after the last one he said it is not in that *reach* lets hold it; ``None``
        where none could.
    """
    said_after = transfer.after_balance_id
    if said_after == asking_again:
        said_after = None
    later = said_after is None
    for balance in balances:
        if later and reach.holds(balance, planned_for):
            return balance.anchor_id
        later = later or balance.anchor_id == said_after
    return None


def has_an_amount_of_its_own(transfer: Transfer) -> bool:
    """Return whether the card does not work out what *transfer* pays.

    Args:
        transfer: The transfer.

    Returns:
        ``True`` for an extra payment, a repeating one of a set price, an automatic one with
        an amount typed over it, and any marked Paid, whose record says what was sent.
    """
    return (
        not is_projected(transfer)
        or transfer_amount_rule(transfer) is not AmountRule.CARD_PAYMENT
    )


def filled_in_day(
    transfer: Transfer, balance: CashAnchorFact, calendar: PayCalendar,
) -> date:
    """Return the day a Yes about an unpaid payment is filled in with, his to change.

    The payment's own date where its paycheck was still running on the balance's day,
    else the balance's day: $200.00 dated Dec 5 and sent Jan 8 is in the card's Jan 10
    balance, and recorded on Dec 5 it would be inside a checking balance typed on Dec
    31, which then reads $200.00 too high.  Never before an earlier balance he said it
    was not in, and the balance's day for one planned after it, the latest it can have
    been sent.

    Args:
        transfer: The unpaid transfer.
        balance: The balance the question is about.
        calendar: The owner's pay calendar.

    Returns:
        The day, never after *balance*'s.
    """
    read_on = balance.observed_on.civil
    paycheck = calendar.require_period(FiledRow.for_row(transfer))
    if paycheck.end_date < read_on:
        return read_on
    day = min(dated_from(transfer), read_on)
    named = named_balance(transfer)
    if named is None or named.anchor_id == balance.anchor_id:
        return day
    return max(day, named.observed_on.civil)


def can_be_told_of(account: Account, balance: CashAnchorFact) -> bool:
    """Return whether an answer about *balance* can be recorded of money moved by its day.

    Of any typed for a day after *account* was opened, and of the one it was opened with where
    its opening names that balance (step#7251).  An older opening names none: money moved by
    its day is refused, so nothing about it could be recorded.

    Args:
        account: The account *balance* was typed for, no loan.
        balance: The balance.
    """
    opening = account_opening_fact(account.id)
    return opening.balance_id is not None or books_hold(
        opening.opened_on, balance.observed_on.civil,
    )


def records_reach(account: Account, day: date) -> bool:
    """Return whether *account*'s records can hold money moved on *day*."""
    return books_hold(required_books_start(account.id).opened_on, day)


def unanswered_payments(
    card: Account, since: Sequence[CashAnchorFact], ctx: BalanceContext,
) -> "list[TransferLeg]":
    """Return the card's side of each payment a balance could hold, oldest first.

    Args:
        card: The card.
        since: The balance and every one after it, in their one order.
        ctx: The read pass.

    Returns:
        The legs; none where no Yes about it could be recorded (:func:`can_be_told_of`).
    """
    balance = since[0]
    if not can_be_told_of(card, balance):
        return []
    answered = {fact.anchor_id for fact in since}
    reach = CardReach.of(card.id, ctx.calendar())
    legs = [
        leg
        for leg in planned_transfer_legs(
            card.id, ctx.scenario_id, options=(joinedload(Transfer.pay_period),),
        )
        if leg.is_income
        and reach.holds_unpaid(balance, leg.transfer)
        and leg.transfer.after_balance_id not in answered
    ]
    legs += paid_since(card, since, ctx.scenario_id)
    return sorted(legs, key=lambda leg: (dated_from(leg.transfer), leg.transfer.id))
