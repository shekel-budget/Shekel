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
* **which money it counts and which statement it pays**, off its definition and its place
  in the line (``balance_at._card_payment_rule``).

**Which day its card keeps it on** when it is marked after a true-up (**ruling#4906**) is
asked of every payment into the card the owner sends himself, a payoff row one of them
(``transfer_service._card_dates.taken_on_its_due_date``, step#6885).

It reads the definition, never who typed the figure, so a payoff row typed over
is one.  A leaf: it writes nothing and imports no Flask.
"""

from app.enums import RecurrenceUnitEnum
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.cash_ledger import is_card_payment_definition
from app.services.recurrence import cadence_at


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


def is_payoff_row(transfer: Transfer) -> bool:
    """Return whether *transfer* is its card's worked-out payment sent each payday.

    Args:
        transfer: The transfer, its definition loaded or loadable.

    Returns:
        ``True`` for a row of a card's payment repeating on paydays, its figure
        worked out or typed over.
    """
    template = transfer.template
    return is_card_payment_definition(template) and repeats_on_paydays(
        template, transfer.place_in_line,
    )


__all__ = ["is_payoff_row", "repeats_on_paydays"]
