"""What the BANK says of an account: what it held on a day, and which lines are answered.

The files he imports state a balance now and then and every line between, and together
they say what the bank held at the end of any day they cover.  That is read here and
worked out nowhere else:

* :func:`bank_record` -- everything the record says of one account, read once: the runs of
  covered days (:class:`RecordedRun`), what each is walked from (:class:`BankAnchor`) and
  checked against (:class:`Checkpoint`), and how firmly each balance is held.
* :func:`fold_bank_balances` / :func:`bank_balance_on` -- that record sampled at the days
  asked for, or at one (:class:`BankBalances`).
* :func:`bank_levels` / :func:`standing_bank_levels` -- the balances the files stated, with
  each one's withdrawal, and the ones that stand.
* :func:`lines_not_answered_on` / :func:`lines_skipped_on` -- which lines no act has
  answered, and which a skip has; and :func:`answers_by_day`, the days they leave
  answered (:class:`AnswersByDay`).
* :func:`walk_rank` and :func:`file_names_of` -- the rule for which balance is walked
  from, and the files' names, which the import door and its pages read beside them.

**A package of its own, outside** :mod:`app.services.statement_import` (step#7917), as
:mod:`app.services.bank_file_coverage` is and for the same reason: a card's balance goes
by the bank's own close of a day, and the balance seam cannot reach the import package,
which imports the seam.  It reads models, :mod:`app.services.bank_file_coverage` and
:mod:`app.services.money_moved`, all below the seam, so both sides reach the one reading.

It reads and never writes.  Services-boundary discipline: no Flask import, no clock read.
"""

from ._answered import (
    AnswersByDay,
    answers_by_day,
    lines_not_answered_on,
    lines_skipped_on,
)
from ._walk import (
    BankAnchor,
    BankBalances,
    BankRecord,
    Checkpoint,
    RecordedRun,
    bank_balance_on,
    bank_levels,
    bank_record,
    file_names_of,
    fold_bank_balances,
    standing_bank_levels,
    walk_rank,
)

__all__ = [
    "AnswersByDay",
    "BankAnchor",
    "BankBalances",
    "BankRecord",
    "Checkpoint",
    "RecordedRun",
    "answers_by_day",
    "bank_balance_on",
    "bank_levels",
    "bank_record",
    "file_names_of",
    "fold_bank_balances",
    "lines_not_answered_on",
    "lines_skipped_on",
    "standing_bank_levels",
    "walk_rank",
]
