"""Balance-at-T seam -- the money into a card that its payment rule reads.

Plan step ``credit_card:CC-6``, rulings **R-CC22** (the rule) and plan#2666.
Each movement into the card, recorded or planned, as the two days the rule
reads of it (:class:`_Credit`), which of it is a payment
(:func:`_payments_apart`, ruling plan#4258), the sums the rule takes over them
(:func:`_money_coming`, :func:`_counted_after`), and the first payment after a
statement's due date (:func:`_first_paid_after`, task plan#4189).  The rule
itself, and why each day is the one it reads, is :mod:`._card_payment`'s module
docstring.

**A module of its own since task plan#4185**, a pure move: :mod:`._card_payment`
stood at 944 lines against the 1,000-line ceiling, and the statements' choices
priced there needed the room.  The dependency runs one way: :mod:`._card_payment`
imports this and this imports nothing of it.

Nothing here reads or writes the stored ledger (plan#2516).

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services.cash_ledger import CashLedgerWalk, CashSourceFact
from app.services.pay_calendar import FiledRow, PayCalendar
from app.services.transfer_legs import TransferLeg
from app.utils.money import ZERO

from ._cash_plan import _CashPlan, dated_on_a_card
from ._statements_due import NextCardPayment


@dataclass(frozen=True)
class _Credit:
    """Money into the card, and the two days the rule reads of it.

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
            until task plan#4588, before its date.
        amount: What it brings in, positive.
        transfer_id: The transfer it is a side of, ``None`` for a plan row's: a
            row's own money is never a credit against itself.
        is_payment: Whether it is a payment: a transfer into the card, or one
            planned beside the plan, which has no row.  A refund or a
            redemption is none: it lowers what is owed, but a minimum counts
            payments alone (ruling plan#4258).
    """

    dated_on: date
    held_from: date
    amount: Decimal
    transfer_id: "int | None"
    is_payment: bool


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

    The one reading of :attr:`_Credit.is_payment` (ruling plan#4258): the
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


def _first_day_of(
    dated: "Iterable[tuple[date, Decimal]]",
) -> "NextCardPayment | None":
    """Return the first day among *dated*, and what is paid that day together.

    The one spelling of "the next payment" both questions ask
    (:class:`~._statements_due.NextCardPayment`): two payments dated one day
    are one payment that day.

    Args:
        dated: Each payment's day and figure.

    Returns:
        The :class:`~._statements_due.NextCardPayment`, or ``None`` for none.
    """
    by_day: "dict[date, Decimal]" = {}
    for dated_on, amount in dated:
        by_day[dated_on] = by_day.get(dated_on, ZERO) + amount
    if not by_day:
        return None
    first = min(by_day)
    return NextCardPayment(dated_on=first, amount=by_day[first])


def _first_paid_after(
    payments: "list[_Credit]", day: date,
) -> "NextCardPayment | None":
    """Return the first payment into the card dated after *day*.

    Task plan#4189: the payment that pays a statement short by its due date,
    late, saved or estimated (rulings plan#4546 and plan#4556).  Each day's
    payments are one payment that day, as the Recurring page's Next reads two
    rows on one day (:func:`_first_day_of`); and a $0.00 row pays nothing, so
    it is none (ruling plan#3854), where the Recurring page names a payoff row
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
        (credit.dated_on, credit.amount) for credit in payments
        if credit.dated_on > day and credit.amount > ZERO
    )


def _filed(fact: CashSourceFact) -> FiledRow:
    """Return the row a recorded movement's parent is filed as."""
    if fact.transfer_id is not None:
        return FiledRow(
            table=Transfer.__table__.fullname,
            row_id=fact.transfer_id,
            period_id=fact.pay_period_id,
        )
    return FiledRow(
        table=Transaction.__table__.fullname,
        row_id=fact.transaction_id,
        period_id=fact.pay_period_id,
    )


def _recorded_credit_date(fact: CashSourceFact, calendar: PayCalendar) -> date:
    """Return the day a recorded credit counts from: its row's date or the day it moved.

    The earlier of the two (:mod:`._card_payment`'s module docstring): paid
    late, it counts from its row's date, so it is not paid twice; paid early,
    from the day it moved.  Its row's date is the one a planned credit is
    dated by (:func:`~._cash_plan.dated_on_a_card`, ruling plan#4823): the
    parent's own ``due_date``, unclamped, or its paycheck's day with none.  So
    a payment into the card marked as moved on its date reads as it did
    unmarked.  It read the paycheck's clamp of that date until task plan#4588,
    and a payment dated outside its paycheck moved onto another statement when
    marked: $200 dated Jan 3 in the Jan 16 paycheck, marked as moved Jan 6,
    counted from Jan 6, after a Jan 5 close it was dated before.

    A refund under an expense row is dated the day it was made: that row was
    budgeted for something else, so its date says nothing about the refund.

    Args:
        fact: A recorded movement into the card.
        calendar: The owner's pay calendar, read for a row with no date.

    Returns:
        The day it counts from.

    Raises:
        RuntimeError: A row with no date names a pay period *calendar* does
            not hold.
    """
    if not fact.is_income:
        return fact.purchased_on
    row_day = fact.parent_due_date
    if row_day is None:
        row_day = calendar.require_period(_filed(fact)).attribution_day(None)
    return min(row_day, fact.settled_on)


def _recorded_credits(
    walk: CashLedgerWalk, calendar: PayCalendar,
) -> "list[_Credit]":
    """Return the money the card has been recorded taking in.

    Args:
        walk: The card's walk.
        calendar: The owner's pay calendar.

    Returns:
        One :class:`_Credit` per dated movement worth more than zero.
    """
    return [
        _Credit(
            dated_on=_recorded_credit_date(fact, calendar),
            held_from=fact.settled_on,
            amount=fact.delta,
            transfer_id=fact.transfer_id,
            is_payment=fact.transfer_id is not None,
        )
        for fact in walk.source_facts
        if fact.delta > ZERO
    ]


def _planned_credits(plan: _CashPlan, calendar: PayCalendar) -> "list[_Credit]":
    """Return the money the card's plan brings in, its worked-out rows aside.

    Listed one item at a time, because the rule reads each credit's own two
    days, each at the plan's one price for it
    (:attr:`~._cash_plan._CashPlan.deltas`): an item landing by ruling R-G,
    and one counted from its own date
    (:attr:`~._cash_plan._CashPlan.priced_on_their_dates`), which it is held
    from but for a refund made by the books' opening, held from the day after.

    Args:
        plan: The card's plan.
        calendar: The owner's pay calendar.

    Returns:
        One :class:`_Credit` per planned item worth more than zero.
    """
    coming = [
        (item, lands_on, plan.deltas[item])
        for lands_on, items in plan.by_day.items()
        for item in items
    ]
    coming.extend(
        (priced.item, priced.day, priced.net)
        for priced in plan.priced_on_their_dates
    )
    return [
        _Credit(
            dated_on=dated_on_a_card(item, calendar),
            held_from=held_from,
            amount=net,
            transfer_id=item.transfer.id if isinstance(item, TransferLeg) else None,
            is_payment=isinstance(item, TransferLeg),
        )
        for item, held_from, net in coming
        if net > ZERO
    ]
