"""How much money moved, and which way.

**The sign follows the plan's TYPE** (ruling **R-BAL35**): money for an income
plan comes in, money for an expense goes out, and a share has no direction of
its own, as it has no category of its own.  It never follows the account's
class, so a charge on a card and a bill paid from checking both read negative.

**How much is one figure, the share's** (:attr:`~app.models.financial_event.EventShare.moved`):
what was put down, or while a bank line is matched what the bank says (step#7250).  A
transfer's one share is on both of its accounts, so its two legs move one figure (rulings
**R-BAL365**, **R-BAL366**).
"""

from __future__ import annotations

from decimal import Decimal

from app.models.financial_event import EventShare
from app.services.transfer_legs import PlanItem


def movement_cash_leg(parent: PlanItem, share: EventShare) -> Decimal:
    """Return the signed cash one share of an event moves through the account it is read on.

    Its whole figure in its plan's direction: ``+`` under an income plan, ``-``
    under an expense.  It takes no position on which account that is (ruling
    **R-BAL75**), nor asks whether the bank has taken the money, or what became
    of the plan (step#6230): what moved is worth its figure either way.

    Args:
        parent: What the money is for, in any state: a plan row, or the
            :class:`~app.services.transfer_legs.TransferLeg` on the account asked about.
        share: The share.

    Returns:
        The signed ``Decimal``, positive INTO the account.  A stored refund (a
        negative purchase, ruling **bank_import:R-II**) comes out as money
        coming back, because this is arithmetic and not a case analysis.
    """
    return signed_by_type(parent, share.moved)


def movement_figure_for(parent: PlanItem, cash: Decimal) -> Decimal:
    """Return the figure a share for *parent* must STORE to move *cash*.

    The inverse of :func:`movement_cash_leg`, for the doors that write a figure
    FROM a bank line's cash: the statement matcher recording a purchase from a
    line and re-pricing one to a line, and a card's cash back.  The sign rule
    undoes itself, so this is :func:`signed_by_type` again.

    Args:
        parent: The plan the money is recorded for.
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
