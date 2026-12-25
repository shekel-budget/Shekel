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
* **which money it counts and which statement it pays**, off its definition
  alone (``balance_at._card_payment_rule``).

**Which day its card keeps it on** when it is marked after a true-up (**ruling#4906**) is
asked of every payment into the card the owner sends himself, a payoff row one of them
(``transfer_service._card_dates.taken_on_its_due_date``, step#6885).

It reads the definition, never who typed the figure, so a payoff row typed over
is one.  A leaf: it writes nothing and imports no Flask.
"""

from app import ref_cache
from app.enums import RecurrenceUnitEnum
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services.cash_ledger import is_card_payment_definition


def repeats_on_paydays(definition: TransferTemplate) -> bool:
    """Return whether *definition* repeats on paydays, each or every few.

    Such a payment's date is only its paycheck's, where any other's is a
    deadline (``balance_at._card_payment``'s docstring).

    Args:
        definition: The payment's definition, which names its repeat.

    Returns:
        ``True`` for a repeat counted in paydays.
    """
    rule = definition.recurrence_rule
    return (
        rule is not None
        and rule.newest.unit_id == ref_cache.recurrence_unit_id(RecurrenceUnitEnum.PERIOD)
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
    return is_card_payment_definition(template) and repeats_on_paydays(template)


__all__ = ["is_payoff_row", "repeats_on_paydays"]
