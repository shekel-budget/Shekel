"""Money a loan's projected bills do not state: the day it is there, and the bill it joins.

Plan step **recurrence:R16-f** (plan task plan#4955).  Two screens let an owner
try out money no bill asks for: the loan page, an extra amount a month (its
extra-payment and target-date answers), and the debt strategy page, that and
what a paid-off loan frees.  Such money is a hypothesis about the loan's
BILLS, so it is added to them before the replay
(:func:`.._replay.replay_loan_events`) walks the stream, and the replay states
no rule about it.  Two questions decide it, each with its one answer here:

* **Which bills it reaches** (:func:`money_per_bill`): the first due on or
  after the day it is there (ruling **plan#4931**).
* **When an extra a month starts** (:func:`monthly_money`): with the first bill
  not due yet (:func:`first_bill_ahead`, ruling **plan#4952**), never joining
  one already overdue, which has often gone out at its usual amount and is
  only not marked paid.

The standing extra on a recurring payment is neither: it is part of what that
payment bills, an overdue one's too, and sits in the bill's own cash
(``cash_ledger._loan_installment``, :func:`.._contract.contract_projections`).

*Until that task the rule had two spellings.  The replay added a tried-out
extra at each installment CHARGED after the loan's record, overdue ones
included, while the strategy page joined it to each bill due after the read.
A charge is not a bill: a payment due the 15th pays the installment charged on
the 1st, so between the two days no charge date can say it is still ahead.*

Pure: plain data in, plain values out.  No I/O, no clock, no Flask.  All money
is :class:`~decimal.Decimal`.
"""

from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from ._stream import LoanCashEvent, LoanEventStream, latest_recorded_on

_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class DatedMoney:
    """Cash for a loan's bills beyond what they state, and the first day it is there.

    Attributes:
        available_on: The day from which a bill can take it.
        amount: How much, ``>= 0``.
    """

    available_on: date
    amount: Decimal


def _ahead_of(stream: LoanEventStream, as_of: date) -> date:
    """Return the day a bill must be due AFTER to be ahead of a read on *as_of*.

    The read day, or the loan's latest recorded fact
    (:func:`.._stream.latest_recorded_on`) when that is later: a loan whose
    record is paid ahead has passed the installments through it.
    """
    recorded = latest_recorded_on(stream)
    return as_of if recorded is None else max(as_of, recorded)


def first_bill_ahead(stream: LoanEventStream, as_of: date) -> date | None:
    """Return the due date of *stream*'s first bill that is not due yet, or ``None``.

    The bill a tried-out extra starts with (ruling **plan#4952**): the first
    projection due after the read and after the loan's latest recorded fact.
    A bill due on the read day is due already, as it counts from the day after
    (:func:`app.utils.plan_landing.landing_day`).

    Args:
        stream: The loan's stream, its projections ascending by due date.
        as_of: The day of the read.

    Returns:
        That bill's own due date, or ``None`` when every projected bill is
        already due, or none is projected.
    """
    after = _ahead_of(stream, as_of)
    return next(
        (bill.on_date for bill in stream.projections if bill.on_date > after),
        None,
    )


def monthly_money(
    stream: LoanEventStream,
    amount: Decimal,
    as_of: date,
    installments: Iterable[date],
) -> list[DatedMoney]:
    """Return *amount* a month, tried out on *stream*'s loan, as dated money.

    One amount with the first bill ahead (:func:`first_bill_ahead`), and one
    on each of the loan's installment days after that bill.  So it is an
    amount a MONTH however the loan is paid: of two payments in a month the
    first takes it, and a payment covering three months takes three.  The
    months before that bill have none: an overdue bill takes no extra, and a
    month the record has already paid, or that the plan bills nothing in, has
    no bill for one to go with.  With every bill already due the amounts fall
    on the installment days after the read, where another loan may take them.

    Made-up figures, $100.00 a month on a loan due the 1st, read Mar 20 with
    Feb 1 and Mar 1 unpaid: $100.00 on Apr 1, on May 1, and so on.  Paid by a
    recurring payment due the 28th instead, the bill due Mar 28 takes the
    first, and Apr 28 the one that is there on Apr 1.

    Args:
        stream: The loan's stream, its projections ascending by due date.
        amount: The amount a month.
        as_of: The day of the read.
        installments: The loan's contractual due days, ascending, through the
            last day any bill can take the money.

    Returns:
        One :class:`DatedMoney` per month, ascending by day.
    """
    first = first_bill_ahead(stream, as_of)
    after = _ahead_of(stream, as_of) if first is None else first
    starts = [] if first is None else [first]
    return [
        DatedMoney(day, amount)
        for day in (*starts, *(day for day in installments if day > after))
    ]


def money_per_bill(
    bills: Sequence[LoanCashEvent], money: Iterable[DatedMoney],
) -> list[Decimal]:
    """Return what of *money* joins each of *bills*.

    Each amount joins the first bill due on or after the day it is there
    (ruling **plan#4931**), so it is never counted toward a bill already past
    and never paid as a payment of its own between two bills.  Of bills due
    the same day the first listed takes it.  Money no bill is left to take
    joins nothing.

    Args:
        bills: The projections, ascending by due date.
        money: What may join them, in any order.

    Returns:
        One amount per bill, in *bills*' order.
    """
    due_dates = [bill.on_date for bill in bills]
    joined = [_ZERO_MONEY] * len(bills)
    for cash in money:
        position = bisect_left(due_dates, cash.available_on)
        if position < len(joined):
            joined[position] += cash.amount
    return joined


def with_money_joined(
    stream: LoanEventStream, joined: Sequence[Decimal],
) -> LoanEventStream:
    """Return *stream* with each projected bill paying *joined*'s amount more.

    A CLOSING bill (:class:`.._stream.ClosingCash`) pays whatever closes the
    loan when the replay walks it, so it states no cash for an amount to join
    and is left as it is.

    Args:
        stream: The loan's stream.
        joined: One amount per projection, in their order
            (:func:`money_per_bill`).

    Returns:
        A copy of *stream*, its recorded facts and its charges untouched.
    """
    return replace(stream, projections=[
        bill if bill.closes else replace(bill, cash=bill.cash + amount)
        for bill, amount in zip(stream.projections, joined, strict=True)
    ])
