"""Balance-at-T seam -- a card payment's rows to come, each as the card takes it in.

Step#1035's task#5767 (ruling#5787 and ruling#5817).  One listing of a
payment definition's rows still planned from a day, each the money it brings
into the card (:class:`~._card_credits._Credit`): the day its row is dated, the
day the card's running total takes it in, and its figure, each the fold's own.
The Recurring page's next payment
(:func:`~._card_payment_doors.next_card_payment`) and the payments the card
page's figure is already net of
(:func:`~._card_payment_doors.card_payments_through`) both read it, so the two
cannot name different rows or figures.

**A row dated before the day asked from and still unmarked is not listed**,
whatever it reads: its money is the grid's to show.  The earliest worked-out
row in the plan was the Recurring page's next until task#3700, so an unmarked
$0.00 row (none can be marked Paid) held the figure at $0.00 while the next one
asked $800, and a row typed over was passed by.  A cancelled or settled row is
not in the plan, so the next is the row after it.  The page's Next date came
from the repeat's schedule until task#3894 and named the cancelled row's day
beside the row after's figure.

**A module of its own** (task#5767): :mod:`._card_payment` stood at 990 lines
against the 1,000-line ceiling.  :class:`~._card_payment.CardPayments` hands
in what it holds, its plan, its calendar and its priced rows, and imports this;
this imports nothing of it.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no query, no write; all
money is :class:`~decimal.Decimal`.
"""

from datetime import date

from app.services.pay_calendar import PayCalendar
from app.services.transfer_legs import TransferLeg

from ._card_credits import _Credit
from ._cash_plan import _CashPlan, dated_on_a_card


def rows_from(
    plan: _CashPlan,
    calendar: PayCalendar,
    priced: "dict[int, _Credit]",
    template_id: int,
    on: date,
) -> "list[_Credit]":
    """Return a payment definition's rows still planned and dated on or after *on*.

    Each read as every reader of it reads it: a worked-out row as the credit
    its price makes (*priced*), and a row typed over at its own figure, held
    from the day the running total takes it in
    (:attr:`~._cash_plan._CashPlan.held`), which a true-up dated by the row's
    day makes that day itself (ruling#2963).  A row typed over and dated by
    the card's books' opening is inside the opening balance, which holds it
    already (:attr:`~._cash_plan.OwnDay.moves`), so the running total takes it
    in on no day of its own: it is held from its own date.

    Args:
        plan: The card's plan.
        calendar: The owner's pay calendar.
        priced: Each of the plan's worked-out rows as the credit its price
            makes, by transfer id.
        template_id: The definition.
        on: The first day a row can be dated and be listed: the pass's day.

    Returns:
        One :class:`~._card_credits._Credit` per row, in the plan's order;
        empty with none dated then.
    """
    held_from = {held.item: held.held_from for held in plan.held}
    rows: "list[_Credit]" = []
    for item in plan.rows:
        if not (
            isinstance(item, TransferLeg)
            and item.transfer.transfer_template_id == template_id
        ):
            continue
        dated_on = dated_on_a_card(item, calendar)
        if dated_on < on:
            continue
        transfer_id = item.transfer.id
        if transfer_id in priced:
            rows.append(priced[transfer_id])
            continue
        rows.append(_Credit(
            dated_on=dated_on,
            held_from=held_from.get(item, dated_on),
            amount=plan.deltas[item],
            transfer_id=transfer_id,
            is_payment=True,
            recorded=False,
        ))
    return rows
