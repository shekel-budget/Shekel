"""
Shekel Budget App -- Money that moved: the one reader of what moved, where, when and for what

Account balances, the worked-out ledger and the loan replay all start from one
question: how much money moved, on which account, on which day, and for which
plan.  This package is the one answer (step#6231).  It speaks the words of
``docs/design/event_model.md`` over today's tables, so a caller cannot tell
which table answered and step#6237 changes the tables behind it alone.

* :mod:`._share` -- the values: a :class:`Share` is how much of an event was for
  one plan, holding the :class:`Side` it moved through.
* :mod:`._days` -- the two days, each with one function: the day the bank took
  a side's money, and the day the event happened.
* :mod:`._made` -- the day a payment into a card was sent, off its bank line.
* :mod:`._figure` -- how much, and which way.
* :mod:`._read` -- the loads: :func:`moved_on` one account, :func:`moved_for_owner`
  over every account of one owner, :func:`reached_by_transfer` the payments
  into an account, :func:`on_its_way` what the bank has not been seen to take,
  and :func:`share_of` one movement already in hand.
* :mod:`._plan` -- the same money asked of a PLAN already in hand:
  :func:`spent_on` how much, :func:`purchases_of` and :func:`payment_of` which
  events, :func:`recorded_for` both kinds, :func:`holds_money` the plans that
  hold any, and :func:`recorded_load` the one option that loads them (step#6232).

**It stands below everything that reads it, and that placement is the point.**
The answer lived in :mod:`app.services.cash_ledger` until step#6231, which
imports the loan packages, so the loan loaders could not ask it and picked
their payments by the transfer's status instead: a second rule for one fact.
This package imports :mod:`app.services.transfer_legs`,
:mod:`app.services.settle_day` and two leaves, :mod:`app.services.account_projection` and
:mod:`app.services.bank_line_days`, and nothing higher.

**It asks nothing of a plan's state** (step#6230): money the bank took moved,
whatever became of the bill or envelope it was recorded for.  It does ask the
plan's scenario, in one clause (:func:`._read._in_scenario`).

Services-boundary discipline: plain data in, frozen values out; no Flask
import, no write.  All money is :class:`~decimal.Decimal`.
"""

from ._figure import movement_cash_leg, movement_figure_for, signed_by_type
from ._plan import (
    RECORDED_KEY,
    holds_money,
    payment_of,
    purchases_of,
    recorded_for,
    recorded_load,
    spent_on,
)
from ._read import (
    by_account,
    moved_for_owner,
    moved_on,
    on_its_way,
    reached_by_transfer,
    rows_moving_money_on,
    share_of,
)
from ._share import DayKnown, HappenedDay, Share, Side

__all__ = [
    "DayKnown",
    "HappenedDay",
    "RECORDED_KEY",
    "Share",
    "Side",
    "by_account",
    "holds_money",
    "moved_for_owner",
    "moved_on",
    "movement_cash_leg",
    "movement_figure_for",
    "on_its_way",
    "payment_of",
    "purchases_of",
    "reached_by_transfer",
    "recorded_for",
    "recorded_load",
    "rows_moving_money_on",
    "share_of",
    "signed_by_type",
    "spent_on",
]
