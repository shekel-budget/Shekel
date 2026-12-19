"""A loan's opening and true-ups as ledger lines.

The genesis balance corrections -- the once-per-loan OPENING and every user
balance TRUE-UP -- a loan books into the double-entry ledger, so its
confirmed balance is fully reconstructable as ``-(sum of its linked lines)``
with no external anchor read.  It was ``loan_posting_service._anchors`` until
plan task plan#2526 moved it beside the worked-out read, which sums it.

Every anchor a loan carries books one balanced correction
(:mod:`app.services.loan_ledger` computes its ``owed_before``)::

    loan-linked line      (owed_before - anchor_balance)
    opening-equity line   (anchor_balance - owed_before)
                          ------------------------------
                          0

The origination anchor's ``owed_before`` is zero, so its correction is the
opening ``-original_principal`` onto the loan and ``+original_principal`` onto its
per-loan opening-equity (Equity) account.  A user-trueup's correction is
``owed_before - verified`` -- the jump from the walked balance to the verified
one, on top of every line before it.  A change to a pre-true-up payment moves a
true-up's ``owed_before``, and the read works the true-up out again from the
walk as it stands.

**An anchor's lines name no paycheck**: none budgets one
(``budget.loan_anchor_events`` carries no ``pay_period_id`` column, and the
origination anchor is SYNTHESIZED from ``LoanParams``, so it has no row to
carry one), and a reader windowing by paycheck files each by its day on
whichever paycheck stands when it asks
(:meth:`app.services.ledger_lines.LedgerLine.filed_period_id`, finding
plan#2875, ruling plan#2519).  The account twin's lines are filed by the same
rule (:mod:`._account_anchors`, ruling R-EA), and so there is no filing to go
stale when the calendar grows a paycheck around an anchor that had none
(finding N-161).

**Each anchor books lines of its own** (ruling plan#4779, :mod:`._line`), two
true-ups of one day included, which the table permits: ruling R-EQ deleted its
unique index over the row's values (:mod:`app.models.loan_anchor_event`).
"""

from app.enums import LedgerAccountKindEnum
from app.models.account import Account
from app.services.loan_ledger import LoanAnchorCorrection

from ._chart import linked_key, loan_key
from ._line import LedgerLine, booking_lines


def anchor_correction_lines(
    corrections: list[LoanAnchorCorrection], loan: Account,
) -> list[LedgerLine]:
    """Return a loan's opening and true-up lines, two for each anchor.

    The loan-linked leg is ``owed_before - anchor_balance`` and the per-loan
    opening-equity leg its negative, so the two sum to zero and the ledger's
    implied ``owed`` moves from ``owed_before`` to the verified value.  A
    true-up that matches the walked balance books ``$0.00`` on both, which the
    read drops (:func:`._worked_out.worked_out_lines`).

    Args:
        corrections: The loan's anchor corrections from
            :func:`~app.services.loan_ledger.walk_loan_ledger`, chronological.
        loan: The loan the walk is of, with ``account_type`` loaded: the
            account every one of its anchors is asserted for.

    Returns:
        Two lines per anchor, in the corrections' order, naming no paycheck.
    """
    own = linked_key(loan)
    equity = loan_key(LedgerAccountKindEnum.EQUITY_OPENING, loan.id)
    lines: list[LedgerLine] = []
    for correction in corrections:
        paid_down = correction.owed_before - correction.anchor.anchor_balance
        lines.extend(booking_lines(
            {own: paid_down, equity: -paid_down},
            budgeted_period_id=None,
            entry_date=correction.anchor.anchor_date,
        ))
    return lines
