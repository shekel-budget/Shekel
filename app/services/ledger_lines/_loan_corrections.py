"""A loan's corrections as ledger lines: its opening, true-ups and payment splits.

A loan's ledger is three kinds of balanced correction, all projected from ONE
running-balance walk (:func:`app.services.loan_ledger.walk_loan_ledger`) --
the opening and every true-up (:mod:`._loan_anchors`) and every settled
payment's principal / interest / escrow / refund split
(:mod:`._loan_payments`) -- and this module is their ONE combined answer
(task#2526), which the worked-out read sums (the stored ledger's
writer reconciled to it, ``loan_posting_service.reconcile_loan_corrections``,
until task#3133 deleted it).  The two halves must come off the same
walk: interest accrues on the running balance the anchors reset, so a
pre-true-up payment change re-splits
every later payment AND moves the true-up's ``owed_before``.

Over the walk it is handed, and the pass's calendar where there is a payment to place: no
write.
"""

from app.models.account import Account
from app.services.balance_at import BalanceContext
from app.services.loan_ledger import LoanLedgerWalk

from ._line import LedgerLine
from ._loan_anchors import anchor_correction_lines
from ._loan_payments import payment_split_lines


def loan_correction_lines(
    walk: LoanLedgerWalk, loan: Account, ctx: BalanceContext,
) -> list[LedgerLine]:
    """Return a loan's opening, true-up and payment-split lines.

    The anchors' lines first (naming no paycheck, so a reader windowing by
    paycheck files each by its day, ruling#2519), then the splits' (each
    in the paycheck its payment counts in).

    Args:
        walk: The loan's :class:`~app.services.loan_ledger.LoanLedgerWalk`
            -- its ``anchor_corrections`` and ``settled_splits``, whole.
        loan: The loan the walk is of, with ``account_type`` loaded.
        ctx: The read pass, of the loan's owner.

    Returns:
        The loan's correction lines, the anchors' before the splits'.
    """
    return [
        *anchor_correction_lines(walk.anchor_corrections, loan),
        *payment_split_lines(walk.settled_splits, loan, ctx),
    ]
