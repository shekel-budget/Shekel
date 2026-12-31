"""
Shekel Budget App -- Is there anything to pay on an unpaid item?

An item can be unpaid and have nothing to pay.  A card has one payment each payday whether
or not it owes anything by then, and an envelope spent whole and carried forward leaves an
empty ``$0.00`` row in the next paycheck, where a purchase removed later rolls into
(ruling#4902).  A list of what is due has no use for either, so each list leaves them out
(ruling#7018): the dashboard's due list, the calendar, and what Reconcile offers against a
statement.  **They ask it here** (step#3845).  The dashboard and the calendar borrowed the
grid's rule for a blank cell until then, which knows a card's payment alone, and Reconcile
asked its transfers and never its rows, so an empty envelope was offered there and its tick
refused the whole save.

**It is asked of a figure the caller already holds**, because pricing an item is the amount
model's (:mod:`app.services.cash_ledger`) and each list has priced its items by the time it
draws them.  So this stands below every list and prices nothing.  Past the last saved paycheck
the calendar draws estimates with no item behind them, which nobody can have paid or bought
under, so there the price alone answers (``calendar_items._estimated_flows``).

**What it is not.**  Whether the grid's cell prints a zero is
:func:`app.services.grid_view_service.draws_blank`, which asks this and one thing more.
Whether a bank line could be the item is statement matching's own test: a line is never
``$0.00``, and an envelope with purchases is worth nothing there because each purchase is what
the bank shows (**bank_import:R-BAL78**).  Which empty envelope Carry Forward moves along is
its own too (``carry_forward_service._context._empty_rows``): it takes only a row that states
``$0.00`` of its own, never one its item prices there.

Services-boundary discipline: plain data in, plain data out; no Flask import, no query of its
own, no write.
"""

from decimal import Decimal

from app.services.money_moved import purchases_of
from app.services.transfer_legs import PlanItem, parent_of
from app.utils.balance_predicates import is_projected


def has_nothing_to_pay(item: PlanItem, figure: Decimal) -> bool:
    """Return whether *item* is unpaid, comes to ``$0.00`` and holds no purchase.

    **No purchase is part of the question**, because an open envelope with purchases has
    three figures and any of them can be ``$0.00`` while it is still to be closed.  An empty
    row with ``$20.00`` bought under it has ``$0.00`` left, the figure the dashboard
    holds, and is ``$20.00`` over.  One planned at ``$100.00`` with ``$40.00`` bought and
    ``$40.00`` refunded would be recorded at ``$0.00``, the figure Reconcile holds, and lets
    ``$100.00`` go when it closes.  With nothing recorded the three are one number (what is left
    of it, what it comes to in all, what a tick would record), so each list passes the
    one it has.

    **A bill paid in part is asked of what is left to pay** (step#6239), which is also what a tick
    would record.  $120.00 paid of $120.00, and not marked Paid because more is owed than was
    planned, has nothing to pay until its amount is raised.  The calendar passes what it comes to
    in all, $120.00, and draws it: that money moved.

    **Money set aside for one-time expenses** (step#6129) can come to nothing with nothing
    recorded under it.  ``$350.00`` with an ``$80.00`` order out of it has ``$270.00`` left, the
    dashboard's figure and the calendar's, and a tick would record ``$0.00``, Reconcile's, which
    so offers none.

    An item marked Paid or Received at ``$0.00`` is not unpaid: it is a record that nothing
    was paid, and is still shown (ruling#5174).

    Args:
        item: A row, with its purchases loaded, or one side of a transfer.  Income counts the
            same way: a deposit of nothing brings nothing in.
        figure: What is left of it, or what it comes to in all, money carried into it included.

    Returns:
        ``True`` when a list of what is due leaves it out.
    """
    return (
        figure == 0
        and is_projected(parent_of(item))
        and not purchases_of(item)
    )
