"""
Shekel Budget App -- Amortization Engine

Pure-function package for loan amortization calculations.
Generates amortization schedules and their summary metrics.
No database access -- operates only on values passed in.

It projects the CONTRACT forward from a known starting state; what a loan
actually paid is its walk's (``loan_ledger.replay_loan_events``), and no
function here takes a payment list.  No reader in ``app/`` takes a projection
from it since plan step recurrence:R16-f (ruling R-R53), which moved both of
its last onto the one replay: the raw target-date search's, the contract plus
a what-if extra (``balance_at.loan_contract_required_extra``), and the
refinance calculator's hypothetical loan, the contract with no extra
(``balance_at.loan_refinance_installments``).  A later task of that step
deletes the projection.

A COMMITTED schedule -- the contract with the owner's projected transfers
routed through a ``monthly_override`` map -- was the third until plan step
R7d-g-3 (ruling **R-R88**); the balance seam's plan fold
(``balance_at._plan_fold``) is the one walk of what a loan is projected to
PAY, and every loan surface reads it there.

A package (the C0302 root fix, same shape as the ``loan_resolver``
package) so existing imports from ``app.services.amortization_engine`` keep
working unchanged:

* :mod:`._projection` -- the value records, the standard payment
  formula and :func:`project_forward` itself.  It writes no date arithmetic
  of its own since plan step recurrence:R25, which deleted its month step
  and clamp: a projected row's date is :func:`app.utils.dates.clamped_day`'s.
  Per-month rate and contractual P&I come from the projection's
  :class:`PeriodTerms` schedule (mapped from the rate-period engine's
  periods), so projected rows pay the same single-source-of-truth
  figures the loan card displays.

*The payoff-by-date question layer (``_payoff``: ``PayoffRequest``,
``required_extra_for_projection``, ``calculate_payoff_by_date``) sat beside it,
and the month count it read (``calculate_remaining_months``) in it, until plan
step recurrence:R16-f deleted both with the raw target-date search.*

*A payment's three dates (``PaymentDates``, in ``_dates``) and the
schedule-slot helpers (``schedule_dates``, ``slotted_dates``) lived here too,
for the payment feeds and the schedule replay, until plan task plan#3389
deleted them with the date feed (plan step recurrence:R16-e): the replay went
at plan task plan#3385 and the priced feed at plan task plan#3388, which left
the date feed the chain's one reader.*
"""

from ._projection import (
    AmortizationRow,
    AmortizationSummary,
    PeriodTerms,
    ProjectionInputs,
    RateChangeRecord,
    calculate_monthly_payment,
    project_forward,
)

__all__ = [
    "AmortizationRow",
    "AmortizationSummary",
    "PeriodTerms",
    "ProjectionInputs",
    "RateChangeRecord",
    "calculate_monthly_payment",
    "project_forward",
]
