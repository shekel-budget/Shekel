"""
Shekel Budget App -- The ledger worked out from the records

The package that outlives the stored ledger (balance:X-ew, plan#2023).  X-ew's
first leaf (plan#2513) built here, BESIDE the stored journal, the ledger worked
out from today's records, and proved the two equal to the cent; its second leaf
(plan#2515) moved every reader onto it, and its third (plan#2516) deletes the
store, whose writers plan task plan#3133 deleted.

## Package layout

* :mod:`._chart` -- the chart of accounts worked out from the records (ruling
  plan#2518): the :class:`ChartKey` a line is booked on, the class rule applied
  when one is built, the label rule a statement reads, and ruling R-FO's
  counter dispatch.
* :mod:`._line` -- the :class:`LedgerLine` every rule below books, and the
  lines one booking is.
* :mod:`._movements` -- the movement rule: a dated movement's two legs
  (:func:`purchase_target`).
* :mod:`._account_walk` and :mod:`._account_anchors` -- a non-loan account's
  opening and true-ups: the framing of its records' walk into each correction
  (:func:`._account_walk.account_corrections`, which the read calls) and the
  lines each books (:func:`account_correction_lines`).
* :mod:`._loan_anchors`, :mod:`._loan_payments` and :mod:`._loan_corrections`
  -- a loan's opening, true-ups and payment splits off its one walk
  (:func:`loan_correction_lines`).
* :mod:`._worked_out` -- the READ: every line of one owner's
  ledger in one scenario, worked out by the rules above
  (:func:`worked_out_lines`), issuing no write of its own, and whether an
  account holds one (:func:`accounts_hold_lines`).

**The rules are the worked-out ledger's** (plan task plan#2526): every
rule the stored ledger's writers posted from moved here, so the read
summed the very legs the writers posted, and the rules outlived the writers
when plan task plan#3133 deleted them with the store's own part (resolving
each chart key to a stored row, reading what was posted, and emitting the
difference).

Flask-isolated per the project architecture rule (``CLAUDE.md`` Architecture
section): plain data in, plain data out; nothing here issues a write of
its own.
"""

from ._account_anchors import account_correction_lines
from ._account_walk import AccountAnchorCorrection
from ._chart import (
    ChartKey,
    account_counter_key,
    anchor_correction_counter_kind,
    category_key,
    chart_label,
    chart_record_type,
    ledger_class_of,
    linked_key,
    linked_ledger_class,
    loan_key,
    owner_bucket_key,
    transit_key,
)
from ._line import LedgerLine
from ._loan_anchors import anchor_correction_lines
from ._loan_corrections import loan_correction_lines
from ._loan_payments import payment_split_lines
from ._movements import is_transfer_leg, purchase_target
from ._worked_out import accounts_hold_lines, worked_out_lines

__all__ = [
    "AccountAnchorCorrection",
    "ChartKey",
    "LedgerLine",
    "account_correction_lines",
    "account_counter_key",
    "accounts_hold_lines",
    "anchor_correction_counter_kind",
    "anchor_correction_lines",
    "category_key",
    "chart_label",
    "chart_record_type",
    "is_transfer_leg",
    "ledger_class_of",
    "linked_key",
    "linked_ledger_class",
    "loan_correction_lines",
    "loan_key",
    "owner_bucket_key",
    "payment_split_lines",
    "purchase_target",
    "transit_key",
    "worked_out_lines",
]
