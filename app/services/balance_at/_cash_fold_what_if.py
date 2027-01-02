"""Balance-at-T seam -- a cash fold as if something recorded on the account were not.

A movement left out (task#3095, ruling#3955: the what-if read a paid bill's left-in-credit
line asks), or what some of the balances typed for a card were (step#7183: what its
records come to, and its payoff asked for, before a balance that already counts it).  **A module
of its own since task#5579**, its code moved unchanged: :mod:`._cash_fold`
stood at 991 lines against the 1,000-line ceiling, and a card's cash back
joining its running total needed the room.  The dependency runs one way: this imports the
fold and the fold imports nothing of it, the direction :mod:`._cash_periods`
and :mod:`._cash_day_facts` already take.

Boundary discipline (``CLAUDE.md``): no Flask symbol, no writes; all money is
:class:`~decimal.Decimal`.  Seam-PRIVATE.
"""

from collections.abc import Collection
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
    (``money_writer.remove``), and so does moving it to another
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

    **A day the bank sets is set to the same figure** (:mod:`._closed_days`, step#7917).
    One matched to a bank line is taken off by neither act until the match is undone
    (ruling#563), and money no line dates is in no such figure, nor asked by what
    decides one.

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
        movement_id: The side (``budget.financial_event_sides``) to leave out.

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
    kept = [share for share in walk.moved if share.side.id != movement_id]
    if len(kept) == len(walk.moved):
        raise ValueError(
            f"account {account.id}'s walk holds no dated movement "
            f"{movement_id}, so leaving it out changes nothing: ask with the "
            f"account the movement is on"
        )
    return _fold_walk(
        account, replace(walk, moved=kept), real.plan, real.calendar,
        real.estimate,
    )


def fold_as_the_records_say(
    account: Account, ctx: "BalanceContext", left_out: "Collection[int]",
) -> AssembledCashFold:
    """Return a card's fold as if nobody had said what some of its typed balances were.

    **What the records come to, and what a payoff asks, without those balances**
    (step#7183).  $600.00 owed and sent, $0.00 typed: every payoff asks $0.00 from then on,
    and the one he sent asked $600.00.  With that balance's figure left out it asks that
    again, and the records come to $600.00 on its day.

    **The balances stay, their figures unread**
    (:attr:`~app.services.cash_ledger.CashLedgerWalk.unread`).  A tick names the
    balance it was made on, so a walk with one taken out could not say what holds that
    purchase (:meth:`~app.services.cash_ledger.StatementCoverage.named_anchor_id`).

    **Nor is one of them evidence.**  A balance typed also says whether a payment nobody
    marked had gone by its day (:mod:`._card_rows_known`), and so whether interest was
    charged: $800.00 due Jan 27 and unmarked reads as paid until $800.00 typed Feb 10 says
    it was not, which charges $19.94.  Left out, it charges nothing, and the records come to
    the $800.00 the form showed him as he typed.

    The plan and the ESTIMATED tier are the real fold's own, as in
    :func:`fold_without_movement`: neither reads a balance's figure.  Never stored on the
    pass, for that function's reason.

    Args:
        account: The card.  Must belong to ``ctx.user_id``.
        ctx: The read pass.
        left_out: The ids of the balances whose figures are not read.

    Returns:
        A fresh :class:`~._cash_fold.AssembledCashFold`, held by nothing on *ctx*.

    Raises:
        ForeignAccountError: From :func:`~._cash_fold.assembled_fold`.
    """
    real = assembled_fold(account, ctx)
    return _fold_walk(
        account, replace(real.walk, unread=frozenset(left_out)), real.plan, real.calendar,
        real.estimate,
    )


__all__ = ["fold_as_the_records_say", "fold_without_movement"]
