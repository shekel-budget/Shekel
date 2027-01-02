"""
Shekel Budget App -- Money that moved: the one reader of what moved, where, when and for what

Account balances, the worked-out ledger and the loan replay all start from one
question: how much money moved, on which account, on which day, and for which
plan.  This package is the one answer (step#6231).  It speaks the words of
``docs/design/event_model.md`` over the event tables, so a caller cannot tell
which table answered.

* :mod:`._share` -- the values: a :class:`Share` is how much of an event was for
  one plan, holding the :class:`Side` it moved through, and says which paycheck it
  counts in (:meth:`Share.counted_in`, step#6533).
* :mod:`._days` -- the two days, each with one function: the day the bank took
  a side's money, and the day the event happened.
* :mod:`._given` -- the day somebody gave: a bank line, its owner or a tick
  (:func:`day_given`, :func:`days_given`), and the days its owner typed for a side itself
  (:func:`days_typed`).
* :mod:`._worked_out` -- the day of a transfer's side nobody gave one: as it is recorded,
  and as a save would leave it (:class:`WorkingOut`, asked of a :class:`SaidOfATransfer`).
* :mod:`._figure` -- how much, and which way.
* :mod:`._read` -- the loads: :func:`moved_on` one account, :func:`moved_for_owner`
  over every account of one owner, :func:`reached_by_transfer` the payments
  into an account, :func:`on_its_way` what the bank has not been seen to take,
  :func:`first_day_worked_out_on` the first day worked out on an account,
  :func:`recorded_on` both of those, :func:`transferred_on` its transfers' part
  of them, :func:`shares_of` a few read again by id, :func:`share_owned_by` one by
  its id and its owner, and :func:`shares_in_hand` stored sides already in hand,
  :func:`share_of` one.
* :mod:`._plan` -- the same money asked of a PLAN already in hand:
  :func:`spent_on` how much, :func:`spent_from` how much of it left the accounts asked
  about, :func:`purchases_of`, :func:`payments_of`, :func:`payments_of_each` and
  :func:`payment_of` which events, :func:`recorded_for` and :func:`recorded_for_each`
  both kinds, :func:`refund_estimated` what a tax return was expected to come to (step#7648),
  :func:`holds_money` the plans that hold any, and :func:`recorded_load` the one option that
  loads them (step#6232).
* :mod:`._counted` -- what the paycheck money counts in asks of the database:
  :func:`may_count_in`, the plans that could hold money counted in some, and which plans are
  pay (step#6537).
* :mod:`._explained` -- whether a bank line already explains it: :func:`explained`
  asks it of sides, :func:`other_sides_explained` of the other side of a transfer,
  and :func:`lines_explaining_money_on` which lines are taken.
* :mod:`._matches` -- which match, and the line it explains: :func:`matches_of`, a
  :class:`NamedMatch` for each record in one.
* :mod:`._beneath` -- what is stored beneath a bank line's word: :func:`only_a_line_says_so`,
  whether anybody else said the money moved, and :func:`put_down`, a purchase as he entered it.

**It stands below everything that reads it, and that placement is the point.**
The answer lived in :mod:`app.services.cash_ledger` until step#6231, which
imports the loan packages, so the loan loaders could not ask it and picked
their payments by the transfer's status instead: a second rule for one fact.
This package imports :mod:`app.services.transfer_legs`,
:mod:`app.services.pay_calendar`, :mod:`app.services.settle_day`,
:mod:`app.services.typed_balances` and :mod:`app.services.account_projection`, and
nothing higher.

**It asks nothing of a plan's state** (step#6230): money the bank took moved,
whatever became of the bill or envelope it was recorded for.  It does ask the
plan's scenario, in one clause (:func:`._read._in_scenario`).

Services-boundary discipline: plain data in, frozen values out; no Flask
import, no write.  All money is :class:`~decimal.Decimal`.
"""

from ._beneath import only_a_line_says_so, put_down
from ._counted import may_count_in
from ._explained import (
    explained,
    lines_explaining_money_on,
    other_sides_explained,
)
from ._figure import movement_cash_leg, movement_figure_for, signed_by_type
from ._given import day_given, days_given, days_typed, own_date_on_a_card
from ._matches import NamedLine, NamedMatch, matches_of
from ._plan import (
    RECORDED_KEY,
    TRANSFER_RECORDED_KEY,
    holds_money,
    payment_of,
    payments_of,
    payments_of_each,
    purchases_of,
    recorded_for,
    recorded_for_each,
    recorded_load,
    refund_estimated,
    spent_from,
    spent_on,
)
from ._read import (
    by_account,
    every_transfer_on,
    first_day_worked_out_on,
    moved_for_owner,
    moved_on,
    on_its_way,
    reached_by_transfer,
    recorded_on,
    rows_moving_money_on,
    share_of,
    share_owned_by,
    shares_in_hand,
    shares_of,
    transferred_on,
)
from ._share import DayKnown, HappenedDay, Share, Side
from ._worked_out import (
    PairMoved,
    SaidOfATransfer,
    SaidPaid,
    WorkingOut,
)

__all__ = [
    "DayKnown",
    "HappenedDay",
    "NamedLine",
    "NamedMatch",
    "PairMoved",
    "RECORDED_KEY",
    "SaidOfATransfer",
    "SaidPaid",
    "Share",
    "Side",
    "TRANSFER_RECORDED_KEY",
    "WorkingOut",
    "by_account",
    "day_given",
    "days_given",
    "days_typed",
    "every_transfer_on",
    "explained",
    "first_day_worked_out_on",
    "holds_money",
    "lines_explaining_money_on",
    "matches_of",
    "may_count_in",
    "moved_for_owner",
    "moved_on",
    "movement_cash_leg",
    "movement_figure_for",
    "on_its_way",
    "only_a_line_says_so",
    "other_sides_explained",
    "own_date_on_a_card",
    "payment_of",
    "payments_of",
    "payments_of_each",
    "purchases_of",
    "put_down",
    "reached_by_transfer",
    "recorded_for",
    "recorded_for_each",
    "recorded_load",
    "recorded_on",
    "refund_estimated",
    "rows_moving_money_on",
    "share_of",
    "share_owned_by",
    "shares_in_hand",
    "shares_of",
    "signed_by_type",
    "spent_from",
    "spent_on",
    "transferred_on",
]
