"""Balance-at-T seam -- a cash fold as if one of its movements were not on it.

task#3095, ruling#3955: the what-if read a paid bill's left-in-credit line asks.  **A module
of its own since task#5579**, its code moved unchanged: :mod:`._cash_fold`
stood at 991 lines against the 1,000-line ceiling, and a card's cash back
joining its running total needed the room.  The dependency runs one way: this imports the
fold and the fold imports nothing of it, the direction :mod:`._cash_periods`
and :mod:`._cash_day_facts` already take.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from dataclasses import replace
from typing import TYPE_CHECKING

from app.models.account import Account

from ._cash_fold import AssembledCashFold, _fold_walk, assembled_fold

if TYPE_CHECKING:
    # Type-only: the read pass imports the seam, never the reverse
    # (``_context``'s docstring, task#4520).
    from ._context import BalanceContext


def fold_without_movement(
    account: Account, ctx: "BalanceContext", movement_id: int,
) -> AssembledCashFold:
    """Return *account*'s fold as if one of its movements were not on it.

    **The what-if read a paid bill's left-in-credit line asks** (task#3095,
    ruling#3955): undoing the payment takes it off the card it is on
    (``status_seam._covering._undo_payment``), and so does moving it to another
    account, so what the card holds after either is this fold with that
    movement left out of the card's walk.
    The same fold the card's balance always is
    (:func:`~._cash_fold._fold_walk`), so the card's worked-out payments
    re-price without the movement, a true-up after it absorbs it, and a
    payment already marked stays on the card.  It adds no plan: a bill that
    lives on the card is planned there again once undone, which this does not
    read, so its undo is not asked (``transaction_service.LeftInCredit``).
    The plan and the ESTIMATED tier are the real fold's own
    (:attr:`~._cash_fold.AssembledCashFold.plan`,
    :attr:`~._cash_fold.AssembledCashFold.estimate`): a plan reads only the
    walk's true-ups and the day its books opened, and the estimate the
    account's recurring definitions, so leaving a movement out changes
    neither.  The card's own payments past the last saved paycheck are this
    fold's (:attr:`~._cash_fold.AssembledCashFold.card_estimate`), priced off
    its running total without the movement, as its saved rows are
    (ruling#4547), and so is its cash back
    (:attr:`~._cash_fold.AssembledCashFold.rewards`, task#5579): a purchase
    left out earns nothing, and the automatic redemptions are worked out
    again without it.

    **Never stored on the pass**: ``ctx._cash_folds`` holds the account's
    REAL fold, and every other reading of the account on this pass reads
    that.  The walk is the memo's, read once, and the what-if replays it
    less one fact, as the loan's what-if replays its memoized stream
    (``_loan_stream.what_if_timeline``).

    Args:
        account: The account the movement is on.  Must belong to
            ``ctx.user_id`` (:func:`~._cash_fold.assembled_fold` refuses it
            otherwise).
        ctx: The read pass.
        movement_id: The ``budget.transaction_entries`` row to leave out.

    Returns:
        A fresh :class:`~._cash_fold.AssembledCashFold`, held by nothing on
        *ctx*.

    Raises:
        ValueError: When *account*'s walk holds no dated movement
            *movement_id*: a movement on another account, or one with no
            day, moves nothing here, and a fold that left it out would
            silently read the account as it is.
        ForeignAccountError: From :func:`~._cash_fold.assembled_fold`.
    """
    real = assembled_fold(account, ctx)
    walk = real.walk
    kept = [fact for fact in walk.source_facts if fact.entry_id != movement_id]
    if len(kept) == len(walk.source_facts):
        raise ValueError(
            f"account {account.id}'s walk holds no dated movement "
            f"{movement_id}, so leaving it out changes nothing: ask with the "
            f"account the movement is on"
        )
    return _fold_walk(
        account, replace(walk, source_facts=kept), real.plan, real.calendar,
        real.estimate,
    )


__all__ = ["fold_without_movement"]
