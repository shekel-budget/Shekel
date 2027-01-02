"""
Shekel Budget App -- Which of the bills their owner pays by hand are to pay now.

Most bills pay themselves, and one their owner has to send looks the same on every page until it
is missed (step#7066, ruling#7664).  An item says which it is
(``paid_by_hand`` on :class:`~app.models.transaction_template.TransactionTemplate` and
:class:`~app.models.transfer_template.TransferTemplate`), and this says how each bill of such an
item stands today: further ahead, to pay now, late, or sent and not shown by the bank yet.

**The Budget grid's marks, the count beside Budget and the dashboard's "overdue" all ask it here**,
so no two of them can disagree about one bill.

**Everything else gets no mark at all** (ruling#7687, ruling#7694): a bill that pays itself,
groceries, spending money.  So does the account a transfer reaches, since a bill is paid from the
one it leaves, and income, which nobody pays.

**It answers from what is read already**: what is unpaid
(:func:`app.services.balance_at.unpaid`), what each comes to, and what was recorded for a paid one,
which says whether the bank has shown it.  The bills of a page and of the count are read together;
only the next one to come is looked for one at a time.

Services-boundary discipline (``CLAUDE.md`` Architecture): no Flask symbol, no write, and no clock:
a caller passes the day its page is drawn on.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum

from app.enums import SettledDayBasisEnum
from app.models.transaction import Transaction
from app.services.balance_at import BalanceContext, Unpaid, unpaid
from app.services.bank_file_coverage import covered_runs
from app.services.cash_ledger import money_by_key
from app.services.money_moved import Share
from app.services.nothing_to_pay import has_nothing_to_pay
from app.services.plan_parts import PartKey, PlanPart
from app.services.planned_and_spent import PlannedAndSpent
from app.services.status_seam import card_it_is_on
from app.services.transfer_legs import PlanItem, cell_key, parent_of
from app.services.unpaid_item import UnpaidItem, UnpaidSide

#: How long before its due day a bill is to pay, where its paycheck has not begun.  One due on a
#: payday belongs to the paycheck starting that day, and would otherwise first show the morning it
#: is due.
_AHEAD_OF_ITS_DAY = timedelta(days=7)

#: How far past the day a bill was paid its bank's files reach before one they never showed stops
#: saying "sent".
_LONGEST_THE_BANK_TAKES = timedelta(days=7)


class HandPaid(Enum):
    """How a bill its owner pays by hand stands: ``bill-`` and the value is its CSS class."""

    AHEAD = "ahead"
    TO_PAY = "to-pay"
    LATE = "late"
    SENT = "sent"


@dataclass(frozen=True)
class HandPaidMark:
    """What a page shows of a bill its owner pays by hand.

    Attributes:
        state: How it stands.
        day: The day it is due; for one sent, the day it was paid.  ``None`` for an unpaid one
            nobody gave a day (:func:`_day_given`).
        days_ago: How many days ago that was, for one late or sent; ``0`` for any other, and for
            one sent today.
    """

    state: HandPaid
    day: date | None
    days_ago: int = 0

    @property
    def is_late(self) -> bool:
        """Whether its day has passed unpaid."""
        return self.state is HandPaid.LATE

    @property
    def is_sent(self) -> bool:
        """Whether it is paid and its bank has not shown it."""
        return self.state is HandPaid.SENT

    @property
    def is_to_pay_now(self) -> bool:
        """Whether it is one the count counts: to pay, or late."""
        return self.state in (HandPaid.TO_PAY, HandPaid.LATE)


@dataclass(frozen=True)
class ToPayNow:
    """The bills an owner has to pay by hand now, or when the next one is due.

    Attributes:
        bills: Each on the account that pays it, the one due longest ago first.
        next_day: With none to pay now, the day the next is due; ``None`` while there are some,
            and where no paycheck saved holds one.
    """

    bills: tuple[UnpaidSide, ...]
    next_day: date | None


def mark_of(plan: PlanItem, held: Unpaid, today: date) -> HandPaidMark | None:
    """Return how an unpaid bill its owner pays by hand stands on *today*.

    **To pay now** once the paycheck it is in has begun, or from 7 days before it is due.
    **Late** the day after it is due.  One nobody gave a day is due on none.

    Args:
        plan: A row, or one side of a transfer.
        held: What the pass's owner has still to pay (:func:`app.services.balance_at.unpaid`).
        today: The owner's day.

    Returns:
        The mark, whatever the bill comes to: a caller leaves out one with nothing to pay.
        ``None`` for an item its owner does not pay by hand, and for one not unpaid.
    """
    item = held.of(plan) if _is_paid_by_hand(plan) else None
    if item is None:
        return None
    day = _day_given(item)
    if day is not None and day < today:
        return HandPaidMark(HandPaid.LATE, day, (today - day).days)
    is_now = (
        item.paychecks.now_in.start_date <= today
        or (day is not None and day <= today + _AHEAD_OF_ITS_DAY)
    )
    return HandPaidMark(HandPaid.TO_PAY if is_now else HandPaid.AHEAD, day)


def marks_by_part(
    parts: Iterable[PlanPart],
    money: Mapping[int | tuple[int, int], PlannedAndSpent],
    ctx: BalanceContext,
    today: date,
) -> dict[PartKey, HandPaidMark]:
    """Return the mark of each bill among *parts* that its owner pays by hand.

    An unpaid one is :func:`mark_of`'s, unless there is nothing to pay on it.  A paid one says it
    was sent until its bank shows it (:func:`_sent_and_not_shown`), and so does what was paid in
    one paycheck of a bill the rest of which waits in another.

    Args:
        parts: What a page draws (:func:`app.services.plan_parts.plan_parts`).
        money: What each item comes to, from the page's one map
            (:func:`app.services.cash_ledger.money_by_key`).
        ctx: The page's read pass.
        today: The owner's day.

    Returns:
        ``{part.key: mark}``, with nothing for a part that has none.
    """
    held, his = unpaid(ctx), [part for part in parts if _is_paid_by_hand(part.item)]
    marks = _sent_and_not_shown(his, today)
    for part in his:
        if part.unpaid_here and not has_nothing_to_pay(
            part.item, money[cell_key(part.item)].left,
        ):
            marks[part.key] = mark_of(part.item, held, today)
    return marks


def to_pay_now(ctx: BalanceContext, today: date) -> ToPayNow:
    """Return the bills the pass's owner has to pay by hand now, on every account of theirs.

    Args:
        ctx: The read pass.
        today: The owner's day.

    Returns:
        The :class:`ToPayNow`.  A bill with nothing to pay on it is not in it, and names no next
        day.
    """
    held = unpaid(ctx)
    his = sorted(
        (
            side for item in held.items for side in item.sides()
            if _is_paid_by_hand(side.plan)
        ),
        key=lambda side: side.item.days.due_date,
    )
    now = [side for side in his if mark_of(side.plan, held, today).is_to_pay_now]
    bills = _with_a_payment_to_make(now, ctx)
    if bills:
        return ToPayNow(bills, None)
    # One at a time: the first of two years of bills nearly always has something to pay.
    return ToPayNow((), next(
        (
            side.item.days.due_date for side in his
            if side not in now and _with_a_payment_to_make([side], ctx)
        ),
        None,
    ))


def _is_paid_by_hand(plan: PlanItem) -> bool:
    """Return whether *plan* is money its owner sends: an item ticked so, where it leaves."""
    definition = parent_of(plan).template
    return definition is not None and definition.paid_by_hand and plan.is_expense


def _day_given(item: UnpaidItem) -> date | None:
    """Return the day *item* is due, or ``None`` where nobody gave it one.

    Every item shows a due day, the first day of its paycheck where nobody gave one.  A repeat
    always gives one, its payday where it repeats every paycheck: a card paid off each payday is
    due that day (ruling#7700).  A bill no repeat wrote has one when somebody gave it, one added
    by hand beside a repeating bill of its name among them (step#6532).

    Args:
        item: A bill of an item that is paid by hand.
    """
    return item.days.due_date if item.record.recurs else item.record.stated_due_date


def _with_a_payment_to_make(
    sides: list[UnpaidSide], ctx: BalanceContext,
) -> tuple[UnpaidSide, ...]:
    """Return those of *sides* that come to anything: a card owed nothing has ``$0.00`` to pay."""
    money = money_by_key([side.plan for side in sides], ctx.amounts())
    return tuple(
        side for side in sides
        if not has_nothing_to_pay(side.plan, money[cell_key(side.plan)].left)
    )


def _sent_and_not_shown(
    parts: Iterable[PlanPart], today: date,
) -> dict[PartKey, HandPaidMark]:
    """Return the mark of each paid bill among *parts* that its bank has not shown yet.

    **The bank has shown it** once a line of its file is matched to the payment, or its owner
    ticked the payment as in a balance they typed.  **It is no longer waited for** once the files
    reach 7 days past the day it was paid, and never was on an account no file is imported for.
    One paid on a credit card says so on its own (``CC``), and is left out.

    Args:
        parts: Those of items paid by hand.
        today: The owner's day.
    """
    waited_for = {
        part.key: payment for part in parts
        if (payment := _payment_nobody_has_shown(part)) is not None
    }
    files_reach = {
        account_id: max((last for _, last in covered_runs(account_id)), default=None)
        for account_id in {payment.side.account_id for payment in waited_for.values()}
    }
    return {
        key: HandPaidMark(
            HandPaid.SENT, payment.happened.day, (today - payment.happened.day).days,
        )
        for key, payment in waited_for.items()
        if (reach := files_reach[payment.side.account_id]) is not None
        and reach < payment.happened.day + _LONGEST_THE_BANK_TAKES
    }


def _payment_nobody_has_shown(part: PlanPart) -> Share | None:
    """Return the oldest payment among what was paid here that only its owner says moved.

    ``None`` where the bill waits, where it was closed on its purchases or at ``$0.00``, which
    holds no payment, and where its bank has shown every payment or each is on a card.  A bill
    paid in parts waits for the one its bank has had longest (step#6239).
    """
    if part.settled is None:
        return None
    return next(
        (
            share for share in part.recorded
            if not share.is_purchase
            and not _went_on_a_card(part, share)
            and share.side.balance_id is None
            and share.side.bank_day.basis is not SettledDayBasisEnum.OBSERVED
        ),
        None,
    )


def _went_on_a_card(part: PlanPart, payment: Share) -> bool:
    """Return whether *payment* of *part*'s bill was put on a credit card.

    No bank line of checking's will show it, so nothing waits for one.  A refund received onto
    a card is waited for, as any deposit is.
    """
    return (
        isinstance(part.item, Transaction) and not part.item.is_income
        and card_it_is_on(payment) is not None
    )


__all__ = ["HandPaid", "HandPaidMark", "ToPayNow", "mark_of", "marks_by_part", "to_pay_now"]
