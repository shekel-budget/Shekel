"""
Shekel Budget App -- which rows are a card's payoff rows

A card's worked-out payment repeats in one of two ways, as its card's page sets
it (``card_payoff.PAYMENT_CHOICES``): on each statement's due date, the scheduled
payment, or each payday, the PAYOFF ROW.  The two differ in what a row's date
is.  A scheduled row is dated by a deadline and pays its own statement; a payoff
row is only its paycheck's, and asks for whatever the card owes by then
(``balance_at._card_payment``).

So "is this a payoff row" decides two things, and this is its one home:

* **what a move does to it** (**ruling#4909** and **ruling#4910**): it is
  cancelled where it is, because its figure belongs to its paycheck and the
  later paycheck has a payoff row of its own
  (``transfer_service._payoff_move``), where every other row is re-dated
  (:mod:`app.services.card_today`);
* **which money it counts and which statement it pays**, off how its definition repeated at
  its place in the line (``balance_at._card_payment_rule``).

**The first is asked of the row and not of its definition alone** (step#4601,
finding#4927).  A payment switched from due dates to paydays can still hold a row
its old repeat wrote: one paid or cancelled, or one whose owner typed its amount.
None of those is its paycheck's payment, which the new repeat wrote, so none is a
payoff row: the one kept is money of its own, dated by its own day.  Which repeat
wrote a row is its place in the line
(:func:`~app.services.recurrence.is_its_own_place`).

**Which day its card keeps it on** when it is marked after a true-up (**ruling#4906**) is
asked of every payment into the card the owner sends himself, a payoff row one of them
(``transfer_service._card_dates.taken_on_its_due_date``, step#6885).

It never reads who typed the figure, so a payoff row typed over is one.  A leaf: it
writes nothing and imports no Flask.
"""

from datetime import date

from sqlalchemy.orm import contains_eager

from app.enums import RecurrenceUnitEnum
from app.extensions import db
from app.models.pay_period import PayPeriod
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.cash_ledger import (
    AmountRule,
    is_card_payment_definition,
    transfer_amount_rule,
)
from app.services.recurrence import cadence_at, is_its_own_place
from app.utils.balance_predicates import is_projected


def repeats_on_paydays(definition: TransferTemplate, place_in_line: int | None) -> bool:
    """Return whether *definition* repeated on paydays, each or every few, at *place_in_line*.

    Such a payment's date is only its paycheck's, where any other's is a
    deadline (``balance_at._card_payment``'s docstring).  **Asked of the payment and not of
    its definition alone** (step#5218): one left from before the card's payment was switched
    is still what it was planned as.

    Args:
        definition: The payment's definition, which names its repeat.
        place_in_line: The payment's place in its line, or ``None`` for one no line has
            taken in, read by how the definition repeats now.

    Returns:
        ``True`` for a repeat counted in paydays.
    """
    rule = definition.recurrence_rule
    return (
        rule is not None
        and cadence_at(rule, place_in_line).unit is RecurrenceUnitEnum.PERIOD
    )


def is_paid_each_payday(definition: TransferTemplate | None) -> bool:
    """Return whether *definition* is a card's worked-out payment sent on paydays.

    Args:
        definition: A transfer's definition, or ``None`` for a transfer with none.

    Returns:
        ``True`` for a payment whose rows, those its present repeat wrote, are
        payoff rows.
    """
    return is_card_payment_definition(definition) and repeats_on_paydays(
        definition, place_in_line=None,
    )


def is_payoff_row(transfer: Transfer) -> bool:
    """Return whether *transfer* is its paycheck's worked-out payment to its card.

    Args:
        transfer: The transfer, its definition loaded or loadable.

    Returns:
        ``True`` for a row the present repeat of a card's payment on paydays wrote
        or took in, its figure worked out or typed over.
    """
    template = transfer.template
    return is_paid_each_payday(template) and is_its_own_place(
        template.recurrence_rule, transfer.place_in_line,
    )


def payments_beside(
    transfer: Transfer, starts_on: date | None = None,
) -> list[Transfer]:
    """Return the live rows of the schedule *transfer*'s card is paid on, in paycheck order.

    Args:
        transfer: A row of a card's repeating payment, itself one of them or left from
            an earlier schedule (:mod:`app.services.old_card_payment`).
        starts_on: The first day of the first paycheck to read; ``None`` for all.

    Returns:
        The rows in *transfer*'s scenario, whatever their status, each with its
        paycheck loaded: the payoff rows, for a payment on paydays.  One left from an
        earlier schedule is not among them
        (:func:`~app.services.recurrence.is_its_own_place`): a put-off neither cancels
        it nor asks it.
    """
    rows = (
        db.session.query(Transfer)
        .join(Transfer.pay_period)
        .options(contains_eager(Transfer.pay_period))
        .filter(
            Transfer.user_id == transfer.user_id,
            Transfer.transfer_template_id == transfer.transfer_template_id,
            Transfer.scenario_id == transfer.scenario_id,
            Transfer.is_deleted.is_(False),
        )
        .order_by(PayPeriod.start_date, Transfer.id)
    )
    if starts_on is not None:
        rows = rows.filter(PayPeriod.start_date >= starts_on)
    rule = transfer.template.recurrence_rule
    return [row for row in rows if is_its_own_place(rule, row.place_in_line)]


def sits_on_its_payday(transfer: Transfer) -> bool:
    """Return whether *transfer* is still where a repeat on paydays would put it.

    The first day of a paycheck, which it both answers and is due on.  A row its
    owner moved, or gave another date, is another paycheck's money or none's.

    Args:
        transfer: A row of a card's payment.

    Returns:
        ``True`` where the paycheck it is in is the one it could be the payment of.
    """
    return transfer.occurs_on == transfer.due_date == transfer.payday


def asks_for_what_is_owed(transfer: Transfer) -> bool:
    """Return whether *transfer* is unpaid and still the card's to work out.

    Args:
        transfer: A row of a card's payment.

    Returns:
        ``True`` for an unpaid one with no amount typed on it.
    """
    return (
        is_projected(transfer)
        and transfer_amount_rule(transfer) is AmountRule.CARD_PAYMENT
    )


__all__ = [
    "asks_for_what_is_owed",
    "is_paid_each_payday",
    "is_payoff_row",
    "payments_beside",
    "repeats_on_paydays",
    "sits_on_its_payday",
]
