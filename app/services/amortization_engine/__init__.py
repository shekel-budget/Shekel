"""
Shekel Budget App -- Amortization Engine

Pure-function package of a loan's amortization primitives: the transport
record of its rate history (:class:`RateChangeRecord`), one row of its
schedule table (:class:`AmortizationRow`), the pay-off-sooner lever's metrics
(:class:`AmortizationSummary`) and the standard payment formula
(:func:`calculate_monthly_payment`), the level P&I the rate-period engine
amortizes each period over.  No database access -- operates only on values
passed in, and no function here walks a loan: what a loan is charged and pays,
recorded, planned or contractual, is the one replay's
(``loan_ledger.replay_loan_events``).

*It walked the CONTRACT forward from a known starting state too,
``project_forward``, the fourth walk over a loan (finding D60), until plan step
recurrence:R16-f (ruling R-R53) deleted it with its terms feed
(``PeriodTerms``, ``ProjectionInputs``): the contract is the one replay with
the contract's cash (``loan_ledger.contract_projections``), and that step moved
the projection's last readers onto it -- the raw target-date search, the
contract plus a what-if extra (``balance_at.loan_contract_required_extra``),
and the refinance calculator's hypothetical loan, the contract with no extra
(``balance_at.loan_refinance_installments``).*

*A COMMITTED schedule -- the contract with the owner's projected transfers
routed through a ``monthly_override`` map -- was the projection's until plan
step R7d-g-3 (ruling **R-R88**); the balance seam's plan fold
(``balance_at._plan_fold``) is the one walk of what a loan is projected to
PAY, and every loan surface reads it there.*

A package (the C0302 root fix, same shape as the ``loan_resolver``
package) so existing imports from ``app.services.amortization_engine`` keep
working unchanged; :mod:`._projection` holds all four names.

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
    RateChangeRecord,
    calculate_monthly_payment,
)

__all__ = [
    "AmortizationRow",
    "AmortizationSummary",
    "RateChangeRecord",
    "calculate_monthly_payment",
]
