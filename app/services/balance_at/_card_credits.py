"""Balance-at-T seam -- the money into a card that its payment rule reads.

Plan step ``credit_card:CC-6``, rulings **R-CC22** (the rule) and ruling#2666.
Each movement into the card, recorded or planned, as the two days the rule
reads of it (:class:`_Credit`), which of it is a payment
(:func:`_payments_apart`, ruling#4258), the sums the rule takes over them
(:func:`_money_coming`, :func:`_counted_after`), payments taken a day at a time
(:func:`_payment_days`), and the first payment after a statement's due date
(:func:`_first_paid_after`, task#4189).  The rule itself, and why each day is
the one it reads, is :mod:`._card_payment`'s module docstring.

**A module of its own since task#4185**, a pure move: :mod:`._card_payment`
stood at 944 lines against the 1,000-line ceiling, and the statements' choices
priced there needed the room.  The dependency runs one way: :mod:`._card_payment`
imports this and this imports nothing of it.

Nothing here reads or writes the stored ledger (step#2516).

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from app.services.cash_ledger import CashLedgerWalk
from app.services.money_moved import Share
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.transfer_legs import PlanItem, TransferLeg, parent_of
from app.utils.money import ZERO

from ._cash_plan import _CashPlan, dated_on_a_card
from ._statements_due import NextCardPayment


@dataclass(frozen=True)
class _Credit:
    """Money into the card, and the days the rule reads of it.

    Attributes:
        dated_on: The day it counts from: by the last day a payment counts
            (:attr:`~._card_payment._Payment.counts_to`), it can shrink that payment.
            The earlier of its row's date and the day its money moves (the
            module docstring of :mod:`._card_payment`): planned, its row's date
            (:func:`~._cash_plan.dated_on_a_card`), which its money never moves
            before; recorded, :func:`_recorded_credit_date`.
        held_from: The day it joins the card's running total: after a day the
            rule reads, it is not yet inside that day's balance.  Never before
            :attr:`dated_on`, so no balance holds money dated after its day.
            A transfer dated past its paycheck landed at that paycheck's clamp
            until task#4588, before its date.
        amount: What it brings in, positive.
        transfer_id: The transfer it is a side of, ``None`` for a plan row's: a
            row's own money is never a credit against itself.
        is_payment: Whether it is a payment: a transfer into the card, or one
            planned beside the plan, which has no row.  A refund or a
            redemption is none: it lowers what is owed, but a minimum counts
            payments alone (ruling#4258).
        recorded: Whether the card has been recorded taking it in, so that
            :attr:`held_from` is the day it really did.  ``False`` for money
            planned, worked out or estimated.
    """

    dated_on: date
    held_from: date
    amount: Decimal
    transfer_id: "int | None"
    is_payment: bool
    recorded: bool

    @property
    def arrived_on(self) -> date:
        """The day it counts from when asked whether it was in by a due date.

        A recorded payment, the day the card's balance took it in, which is
        after :attr:`dated_on` for a row paid late (finding#6106).  Anything else
        the day it is dated: a payment not recorded, as no other day is known for
        it; and a refund or a redemption, recorded or not, because ruling#5785
        counts those dated by the due date (step#1246's Decision 11), so one made
        in time counts whatever day it posts.
        """
        if self.recorded and self.is_payment:
            return self.held_from
        return self.dated_on

    def as_arrived(self) -> "_Credit":
        """Return the same money, counted from the day it arrived (:attr:`arrived_on`)."""
        return replace(self, dated_on=self.arrived_on)


def _is_own(credit: _Credit, own: "int | None") -> bool:
    """Return whether *credit* is the priced payment's own money.

    A plan row's credit carries no transfer id either, so a payment with none
    owns nothing rather than every such credit.

    Args:
        credit: Money into the card.
        own: The priced payment's :attr:`~._card_payment._Payment.transfer_id`.

    Returns:
        ``True`` only for a side of the payment's own row.
    """
    return own is not None and credit.transfer_id == own


def _money_coming(
    money_in: "list[_Credit]", after: date, dated_by: date,
) -> Decimal:
    """Return the money not yet held at the end of *after*, and dated by *dated_by*.

    Args:
        money_in: The money to read.
        after: The day whose balance it is not yet inside.
        dated_by: The last day it can carry and count.

    Returns:
        The sum, never negative.
    """
    return sum(
        (
            credit.amount for credit in money_in
            if credit.held_from > after and credit.dated_on <= dated_by
        ),
        ZERO,
    )


def _counted_after(
    money_in: "list[_Credit]", valued_on: date, counts_to: date,
) -> Decimal:
    """Return X: money not yet held on the rule's day, dated after it and by *counts_to*.

    Money dated by the rule's day and not yet held is A's (the module
    docstring), so it is taken back out here.

    Args:
        money_in: The credits a payment may count.
        valued_on: The rule's day.
        counts_to: The latest date money can carry and still count.

    Returns:
        The sum, never negative.
    """
    return _money_coming(money_in, valued_on, counts_to) - _money_coming(
        money_in, valued_on, valued_on,
    )


def _payments_apart(
    money_in: "list[_Credit]",
) -> "tuple[list[_Credit], list[_Credit]]":
    """Return *money_in* split into the payments and the rest, each in its order.

    The one reading of :attr:`_Credit.is_payment` (ruling#4258): the
    minimum's X counts the payments alone, and a statement's warning names
    the rest, a refund or a redemption, apart from them.

    Args:
        money_in: The credits a payment may count.

    Returns:
        The payments, then the rest.
    """
    payments = [credit for credit in money_in if credit.is_payment]
    rest = [credit for credit in money_in if not credit.is_payment]
    return payments, rest


def _payment_days(payments: "Iterable[_Credit]") -> "list[NextCardPayment]":
    """Return each day among *payments*, in order, as one payment.

    The one spelling of "two payments dated one day are one payment that day"
    (:class:`~._statements_due.NextCardPayment`), which every question about
    a card's payments to come asks: the next payment (:func:`_first_day_of`)
    and the payments a figure is already net of
    (:func:`~._card_payment_doors.card_payments_through`).

    Args:
        payments: The payments, each dated by its row.

    Returns:
        One :class:`~._statements_due.NextCardPayment` per day, ascending;
        empty for none.
    """
    amounts: "dict[date, Decimal]" = {}
    for credit in payments:
        amounts[credit.dated_on] = (
            amounts.get(credit.dated_on, ZERO) + credit.amount
        )
    return [
        NextCardPayment(dated_on=day, amount=amounts[day])
        for day in sorted(amounts)
    ]


def _first_day_of(payments: "Iterable[_Credit]") -> "NextCardPayment | None":
    """Return the first day among *payments*, and what is paid that day together.

    The next payment both questions ask (:class:`~._statements_due.NextCardPayment`),
    the first of :func:`_payment_days`.

    Args:
        payments: The payments, each dated by its row.

    Returns:
        The :class:`~._statements_due.NextCardPayment`, or ``None`` for none.
    """
    return next(iter(_payment_days(payments)), None)


def _first_paid_after(
    payments: "list[_Credit]", day: date,
) -> "NextCardPayment | None":
    """Return the first payment into the card dated after *day*.

    task#4189: the payment that pays a statement short by its due date,
    late, saved or estimated (ruling#4546 and ruling#4556).  Each day's
    payments are one payment that day, as the Recurring page's Next reads two
    rows on one day (:func:`_first_day_of`); and a $0.00 row pays nothing, so
    it is none (ruling#3854), where the Recurring page names a payoff row
    with nothing to pay as its next.

    Args:
        payments: The payments into the card (:attr:`_Credit.is_payment`),
            recorded, planned and estimated past the last saved paycheck
            (:meth:`~._card_estimate.CardEstimate.payments_after`), each
            worked-out one at its price.
        day: The due date.

    Returns:
        The :class:`~._statements_due.NextCardPayment`, or ``None`` with none
        of *payments* dated after *day* paying anything.
    """
    return _first_day_of(
        credit for credit in payments
        if credit.dated_on > day and credit.amount > ZERO
    )


def _recorded_credit_date(
    share: Share, moved_on: date, calendar: PayCalendar,
) -> date:
    """Return the day a recorded credit counts from: its row's date or the day it moved.

    The earlier of the two (:mod:`._card_payment`'s module docstring): paid
    late, it counts from its row's date, so it is not paid twice; paid early,
    from the day it moved.  Its row's date is the one a planned credit is
    dated by (:func:`~._cash_plan.dated_on_a_card`, ruling#4823): the
    parent's own ``due_date``, unclamped, or its paycheck's day where the parent
    is an ad-hoc transfer with none (a row always has one).  So a payment into
    the card marked as moved on its date reads as it did unmarked.  It read the
    paycheck's clamp of that date until task#4588, and a payment dated outside
    its paycheck moved onto another statement when marked: $200 dated Jan 3 in
    the Jan 16 paycheck, marked as moved Jan 6, counted from Jan 6, after a Jan 5
    close it was dated before.

    A refund under an expense row is dated the day it was made: that row was
    budgeted for something else, so its date says nothing about the refund.

    Args:
        share: Money the card took in.
        moved_on: The day the card's balance counts it from
            (:meth:`~app.services.cash_ledger.StatementCoverage.counted_from`).
        calendar: The owner's pay calendar, read for a transfer with no date.

    Returns:
        The day it counts from.

    Raises:
        RuntimeError: A transfer with no date names a pay period *calendar*
            does not hold.
    """
    if not share.plan.is_income:
        return share.happened.day
    row_day = share.plan.due_date
    if row_day is None:
        row_day = calendar.require_period(
            FiledRow.for_row(parent_of(share.plan)),
        ).attribution_day(None)
    return min(row_day, moved_on)


def _transfer_id(item: PlanItem | Share) -> int | None:
    """Return the transfer *item* is a side of, or ``None`` for anything else."""
    return item.transfer.id if isinstance(item, TransferLeg) else None


def _recorded_credits(
    walk: CashLedgerWalk, calendar: PayCalendar,
) -> "list[_Credit]":
    """Return the money the card has been recorded taking in.

    Each from the day the card's balance counts it (step#6768): a payment inside the
    $800.00 typed Jan 17 and posted Jan 18 paid what was owed on Jan 17, and dated
    Jan 18 a close between the two would ask for it again.

    Args:
        walk: The card's walk.
        calendar: The owner's pay calendar.

    Returns:
        One :class:`_Credit` per dated movement worth more than zero.
    """
    coverage = walk.coverage
    counted = [
        (share, coverage.counted_from(share.side))
        for share in walk.moved if share.amount > ZERO
    ]
    return [
        _Credit(
            dated_on=_recorded_credit_date(share, counted_from, calendar),
            held_from=counted_from,
            amount=share.amount,
            transfer_id=_transfer_id(share.plan),
            is_payment=isinstance(share.plan, TransferLeg),
            recorded=True,
        )
        for share, counted_from in counted
    ]


def _planned_credits(plan: _CashPlan, calendar: PayCalendar) -> "list[_Credit]":
    """Return the money the card's plan brings in, its worked-out rows aside.

    Listed one item at a time, because the rule reads each credit's own two
    days: the day the running total takes it in and its price, the plan's
    own (:attr:`~._cash_plan._CashPlan.held`): an item landing by ruling R-G
    on its landing day, and one counted from its own date
    (:attr:`~._cash_plan._CashPlan.priced_on_their_dates`) from that date but
    for a refund made by the books' opening, held from the day after; and the
    day its row is dated (:func:`~._cash_plan.dated_on_a_card`).

    Args:
        plan: The card's plan.
        calendar: The owner's pay calendar.

    Returns:
        One :class:`_Credit` per planned item worth more than zero.
    """
    return [
        _Credit(
            dated_on=dated_on_a_card(held.item, calendar),
            held_from=held.held_from,
            amount=held.net,
            transfer_id=_transfer_id(held.item),
            is_payment=isinstance(held.item, TransferLeg),
            recorded=False,
        )
        for held in plan.held
        if held.net > ZERO
    ]
