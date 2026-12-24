"""Balance-at-T seam -- the interest a card charges for one cycle, read off its balance.

Step#1246, developer ruling#6125 (the card's agreement decides).  What the card
company adds when a cycle closes: which part of the card's balance accrues on
each day of it, handed to the one walk of those days
(:func:`app.services.card_interest.cycle_interest`).

**Two statements decide it**, each by whether it was paid in full by its due
date (:attr:`~._statements_due.StatementToFallDue.grace_kept`): the one the cycle
opened on, and the last to fall due by the day it opened, which says whether
grace was already lost.  With ``old`` what is left at a day's end of what the
cycle opened on, and ``new`` what has been charged since (step#1246's Decisions
10 and 12):

* **both paid**: nothing accrues, and the charge is ``0.00``;
* **the first missed**: ``new``, and ``old`` as it stood at the end of the missed
  due date, from the cycle's first day.  What was repaid by then never accrues
  (12 CFR 1026.54(a)(1)(ii)); after it, ``old`` as it stands;
* **missed before, and this one paid**: ``old`` until it is paid off, and no
  purchase;
* **both missed**: all of it, ``old`` and ``new``.

$800.00 on the Jan 5 statement, due Jan 27, $500 paid Jan 20, at 29%: with the one
before it paid, $300.00 accrues on all 31 days, Jan 6 to Feb 5, $7.48.

**A payment counts from the day it arrived, and a refund from the day it was
made** (:attr:`~._card_credits._Credit.arrived_on`), as the due date's own answer
counts them, so a payment not yet marked paid, which the balance takes in
tomorrow, counts here from its own day.  A refund comes off ``old`` even when it
returns a newer purchase, because the due date counts it toward the statement
(step#1246's Decision 11).  **A purchase counts from the day it was bought**, and
never before the cycle opened: its posting day decides only which cycle holds it
(:class:`~._card_charges.CardCharge`).

**A balance update is read by what those since the cycle opened moved the card by
together** (ruling#4178).  A net drop comes off ``old``, so on a first miss, by the
missed due date, off every day: a payment was in time, and a statement entered
too high was never owed.  A net rise joins ``new`` on the day of the update: an
update never moves what a statement held (ruling#4159), so it is a purchase
nobody recorded.

**A statement from before the card's books open is not known**, so a charge that
rests on one is not worked out (:class:`StatementNotKnown`), but for a card whose
books opened owing nothing, which had paid it.

Nothing here adds the charge to the card's balance: step#1247 makes it a row.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app.models.account import Account
from app.services.account_projection import is_revolving
from app.services.card_apr import load_card_aprs
from app.services.card_interest import AprNotStated, cycle_interest
from app.services.card_statement import (
    CycleWindow,
    cycle_containing,
    due_date_for,
    last_close_before,
)
from app.services.liability_sign import owed
from app.utils.money import ZERO

from ._card_charges import CardCharge, card_charges_in
from ._card_credits import _money_coming
from ._cash_fold import AssembledCashFold, assembled_fold, balances_at
from ._statements_due import moved_by_true_ups

if TYPE_CHECKING:
    from app.models.credit_card_params import CreditCardParams

    from ._context import BalanceContext

_ZERO_MONEY = Decimal("0.00")


@dataclass(frozen=True)
class StatementNotKnown:
    """A cycle's interest cannot be worked out: it rests on a statement before the books.

    An answer rather than an error, as
    :class:`~app.services.card_interest.AprNotStated` is: every card opened
    owing something has such a cycle.  Never ``0.00``, which would say the
    statement was paid, and never the opening balance read as unpaid, which would
    charge for a card always paid in full.

    Attributes:
        closes: The close of that statement.
    """

    closes: date


def card_interest(
    card: Account, ctx: "BalanceContext", closes: date,
) -> "Decimal | AprNotStated | StatementNotKnown":
    """Return the interest *card* charges when the cycle closing on *closes* closes.

    Read against the plan for what is still to come, so an open or a later
    cycle's charge is the one the plan as it stands leads to.

    Args:
        card: The card.
        ctx: The read pass.
        closes: One of the card's close dates, no later than the last saved
            paycheck's end.

    Returns:
        The charge in cents, ``0.00`` in grace; or what it could not be worked
        out for: the statement before the books, or the first day a balance
        accrued with no APR stated.

    Raises:
        ValueError: *card* is not a revolving account; *closes* is no close
            date of its; or it is past the last saved paycheck, where a payment
            due has no row and every statement would read as missed.
        ForeignAccountError: The card belongs to another owner.
        BaselineMissingError: This pass has no baseline scenario.
        AmountUnresolvable: The card has no terms, so no cycle.
    """
    if not is_revolving(card):
        raise ValueError(
            f"Account {card.id} is not a credit card, so no cycle of its "
            f"closes on {closes}."
        )
    fold = assembled_fold(card, ctx)
    versions = fold.card_payments.terms.versions
    cycle = cycle_containing(versions, closes)
    horizon = fold.calendar.horizon()
    if cycle.closes != closes or horizon is None or closes > horizon:
        raise ValueError(
            f"Card {card.id} has no cycle to charge interest for closing on "
            f"{closes}: it must be a closing date (the next is {cycle.closes}) "
            f"on or before the last saved paycheck's end ({horizon})."
        )
    earlier = _last_to_fall_due_by(versions, cycle.previous_close)
    opening = fold.walk.opening
    if earlier < opening.opened_on and owed(opening.opening_equity) > ZERO:
        return StatementNotKnown(closes=earlier)
    before = _paid_in_full(fold, ctx.as_of, earlier)
    opened_on = _paid_in_full(fold, ctx.as_of, cycle.previous_close)
    due_on = due_date_for(versions, cycle.previous_close)
    if before and (opened_on or due_on >= closes):
        return _ZERO_MONEY
    owing = _owing(fold, cycle, card_charges_in(card, ctx, cycle))
    return cycle_interest(
        cycle,
        _accruing(
            cycle, owing,
            repaid_by=due_on if before else cycle.opens,
            purchases_accrue=not opened_on,
        ),
        load_card_aprs(card.id),
    )


def _last_to_fall_due_by(
    versions: "Sequence[CreditCardParams]", opened_on: date,
) -> date:
    """Return the close of the last statement before *opened_on*'s that was due by then.

    The one before it, but where a change of terms cut a cycle so short that it
    was not due yet when the next one closed: that one has lost no grace, and the
    one before it may have.

    Args:
        versions: The card's terms versions.
        opened_on: The close the cycle opened on.

    Returns:
        The close.
    """
    closes = last_close_before(versions, opened_on)
    while due_date_for(versions, closes) > opened_on:
        closes = last_close_before(versions, closes)
    return closes


def _paid_in_full(fold: AssembledCashFold, as_of: date, closes: date) -> bool:
    """Return whether the statement closing on *closes* was paid in full by its due date.

    Args:
        fold: The card's fold.
        as_of: The read pass's day.
        closes: A close of the card's.

    Returns:
        :attr:`~._statements_due.StatementToFallDue.grace_kept`; ``True`` for one
        that closed before the books opened, which its caller asks of a card
        that opened owing nothing alone.
    """
    if closes < fold.walk.opening.opened_on:
        return True
    return fold.card_payments.statement_closed_on(
        closes, as_of, fold.card_estimate.payments_after,
    ).grace_kept


@dataclass(frozen=True)
class _Owing:
    """What a card owes over one cycle, by day, split as its interest reads it.

    Attributes:
        owed_on: What it owes at the end of each day, each payment counted from
            the day it arrived (:attr:`~._card_credits._Credit.arrived_on`).
        moved_on: What the balance updates since the cycle opened have moved
            that by, by the end of each day
            (:func:`~._statements_due.moved_by_true_ups`).
        charges: The charges its balance took in during the cycle.
    """

    owed_on: "dict[date, Decimal]"
    moved_on: "dict[date, Decimal]"
    charges: "list[CardCharge]"

    def old(self, day: date) -> Decimal:
        """Return what is left at the end of *day* of what the cycle opened on.

        What the card owes less what is new since: every charge taken in, and a
        net rise by balance updates.  A net drop stays off it.  Negative for a
        card in credit.
        """
        return (
            self.owed_on[day]
            - sum((charge.owed for charge in self.charges if charge.on <= day), ZERO)
            - max(ZERO, self.moved_on[day])
        )

    def new(self, day: date, known_by: date) -> Decimal:
        """Return what has been charged since the cycle opened, by *day*.

        Every charge bought by then, and the net rise by balance updates, but
        for what a later one took back by *known_by*, which was a typo.
        """
        return sum(
            (charge.owed for charge in self.charges if charge.bought_on <= day), ZERO,
        ) + max(ZERO, min(self.moved_on[day], self.moved_on[known_by]))


def _owing(
    fold: AssembledCashFold, cycle: CycleWindow, charges: "list[CardCharge]",
) -> _Owing:
    """Return what the card owes over *cycle*, read off its one balance.

    The balance, less any money that counts by a day and joins the balance
    later: a payment dated by then and not yet marked paid, or a refund made by
    then and not yet posted.

    Args:
        fold: The card's fold.
        cycle: The cycle.
        charges: The charges its balance took in during it.

    Returns:
        The :class:`_Owing`.
    """
    held = balances_at(fold, cycle.days)
    payments = fold.card_payments
    money_in = [credit.as_arrived() for credit in payments.money_in]
    return _Owing(
        owed_on={
            day: owed(held[day]) - _money_coming(money_in, day, day)
            for day in cycle.days
        },
        moved_on={
            day: moved_by_true_ups(payments.corrections, cycle.previous_close, day)
            for day in cycle.days
        },
        charges=charges,
    )


def _accruing(
    cycle: CycleWindow, owing: _Owing, *, repaid_by: date, purchases_accrue: bool,
) -> "dict[date, Decimal]":
    """Return what accrues on each day of *cycle* (the module docstring's ``old`` and ``new``).

    Args:
        cycle: The cycle.
        owing: What the card owes over it.
        repaid_by: The day ``old`` is read on for every day up to it: the
            missed due date for a first miss, so what was repaid by then never
            accrues; the cycle's first day otherwise, which reads each day's own.
        purchases_accrue: Whether ``new`` joins it.

    Returns:
        One figure per day, negative where the card is in credit.
    """
    accruing = {}
    for day in cycle.days:
        read_on = max(day, repaid_by)
        new = owing.new(day, known_by=read_on) if purchases_accrue else ZERO
        accruing[day] = owing.old(read_on) + new
    return accruing


__all__ = ["StatementNotKnown", "card_interest"]
