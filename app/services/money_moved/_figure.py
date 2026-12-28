"""How much a movement moved, and which way.

**The sign follows the plan's TYPE** (ruling **R-BAL35**): money for an income
plan comes in, money for an expense goes out, and a movement has no direction of
its own, as it has no category of its own.  It never follows the account's
class, so a charge on a card and a bill paid from checking both read negative.

**A row's movement holds its figure and a transfer's does not.**  A transfer's
money is one figure, the transfer's own
(:attr:`~app.models.transfer.Transfer.settled_figure`, rulings **R-BAL365** and
**R-BAL366**), and its two records say where and when it left and arrived.
:func:`_moved_figure` is the one place the two kinds part.

**While a bank line is matched, the bank says how much** (step#7250): what the line
comes to, less what its other records moved, for the one record of a match that takes the
rest (:mod:`app.models._line_word`).  What was put down is read once the match is undone.
"""

from __future__ import annotations

from decimal import Decimal

from app.models.transaction_entry import TransactionEntry
from app.services.transfer_legs import PlanItem


def movement_cash_leg(parent: PlanItem, entry: TransactionEntry) -> Decimal:
    """Return the signed cash ONE movement moves through its OWN account.

    Its whole figure in its plan's direction: ``+`` under an income plan, ``-``
    under an expense.  WHICH account is the movement's own ``account_id`` (ruling
    **R-BAL75**); this answers how much and which way, and takes no position on
    where.  Nor does it ask whether the bank has taken the money, or what became
    of the plan (step#6230): what moved is worth its figure either way.

    Args:
        parent: What the movement is for, in any state: a plan row, or the
            :class:`~app.services.transfer_legs.TransferLeg` whose record it is.
        entry: The movement.

    Returns:
        The signed ``Decimal``, positive INTO the account.  A stored refund (a
        negative purchase, ruling **bank_import:R-II**) comes out as money
        coming back, because this is arithmetic and not a case analysis.
    """
    return signed_by_type(parent, _moved_figure(parent, entry))


def _moved_figure(parent: PlanItem, entry: TransactionEntry) -> Decimal:
    """Return the figure ONE movement moved, unsigned by its plan.

    A transfer side's record is the one movement that names no plan row
    (``ck_transaction_entries_one_parent``), and its *parent* is its leg.

    Args:
        parent: As :func:`movement_cash_leg` takes it.
        entry: The movement.

    Returns:
        The transfer's one settled figure for a side's record, else the movement's
        own (``TransactionEntry.moved``).
    """
    if entry.transaction_id is None:
        return parent.transfer.settled_figure
    return entry.moved


def movement_figure_for(parent: PlanItem, cash: Decimal) -> Decimal:
    """Return the figure a movement under *parent* must STORE to move *cash*.

    The inverse of :func:`movement_cash_leg`, for the doors that write a figure
    FROM a bank line's cash: the statement matcher recording a purchase from a
    line and re-pricing one to a line, and a card's cash back.  The sign rule
    undoes itself, so this is :func:`signed_by_type` again.

    Args:
        parent: The plan the movement records money for.
        cash: The signed cash the bank states, positive INTO the account.

    Returns:
        ``-cash`` under an expense (``-28.29`` out is a purchase of ``28.29``,
        and ``28.29`` in a refund of ``-28.29``), ``+cash`` under income.
    """
    return signed_by_type(parent, cash)


def signed_by_type(parent: PlanItem, magnitude: Decimal) -> Decimal:
    """Return *magnitude* signed by *parent*'s TYPE: ``+`` income, ``-`` expense.

    The one expression of the direction rule, for money that moved here and for
    what a planned row would move (``cash_ledger.cash_leg_of``).

    Args:
        parent: A plan row or a transfer leg.
        magnitude: The figure to sign.

    Returns:
        *magnitude* under an income plan, else its negative.
    """
    return magnitude if parent.is_income else -magnitude
