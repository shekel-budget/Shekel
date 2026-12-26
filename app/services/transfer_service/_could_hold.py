"""
Shekel Budget App -- Transfer Service: WHICH PAYMENTS A TYPED BALANCE COULD HOLD

An unpaid payment is asked about where the figure the card's website showed could already
count it (:mod:`._balance_question`).  **The day it is planned for does not say it was not
sent**: he may pay early and type the card's new balance before he marks the payment Paid
(**ruling#7037**).  So the reach is the paycheck after the balance's, not the balance's day
(**ruling#7165**).

**What stopping at the balance's day cost** (measured at 3e25cb7fa).  Checking $1,000.00,
$800.00 on the card, $300.00 typed over the Jan 30 payoff and sent Jan 27, and $500.00 typed
for Jan 28.  Nothing asked, so the $300.00 came off the $500.00 a second time: Feb 13 asked
$200.00 and checking read $500.00, where $500.00 and $200.00 are right.

:func:`could_be_in` is the one test, read by the balance's save, by the payment's popup, and
by every way of marking it paid: Paid, a bank line's match, and a tick on the paying account's
list.

Flask-isolated, and it writes nothing.
"""

from datetime import date

from app.models.transfer import Transfer
from app.services.cash_ledger import (
    AmountRule,
    CashAnchorFact,
    transfer_amount_rule,
)
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.transfer_service._card_dates import dated_from, named_balance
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


def may_be_in(transfer: Transfer, read_on: date, calendar: PayCalendar) -> bool:
    """Return whether *transfer* is unpaid and a balance read on *read_on* could hold it.

    Args:
        transfer: The transfer.
        read_on: The day the balance was typed for.
        calendar: Its owner's pay calendar.

    Returns:
        ``True`` where the website's figure for that day could already count it.
    """
    return is_projected(transfer) and could_be_in(
        dated_from(transfer), read_on, calendar,
    )


def has_an_amount_of_its_own(transfer: Transfer) -> bool:
    """Return whether the card does not work out what *transfer* pays.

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
