"""
Shekel Budget App -- Loan Resolver (E-18 canonical loan producer)

Single source of truth for "this loan's monthly payment, current
rate, schedule, and life-of-loan interest."  Its current balance went
at plan step D2a and its payoff date at plan step C8d: the balance seam
(``balance_at``) folds the balance from the loan's recorded events, and
the payoff is the date that fold, carried through the loan's forward
plan, reaches zero.  Every
loan-touching surface (dashboard card, /savings debt card, net-worth
liability, debt strategy, year-end summary) reads from here so the
same loan on the same day cannot show three different numbers.

Pure function, no Flask, no `db.session` reads or writes.  The caller
loads the data and passes it in; the resolver returns plain data.

## Package layout

This is a package, split (Phase-3 pylint cleanup) by concern into
sub-modules; the public surface is re-exported here so
``from app.services.loan_resolver import resolve_loan`` and
``loan_resolver.compute_payoff_scenarios`` keep working unchanged:

* :mod:`._periods` -- the shared foundation: how the note accrues interest
  (:func:`accrual_convention`) and the :class:`ConfirmedLedgerView` the loan
  page's rows are read off.  It built the loan's rate periods until plan step
  recurrence:R16-f moved the builder beside the one replay
  (:func:`app.services.loan_ledger.resolve_periods`, ruling plan#3984), and
  :func:`resolve_loan` takes the periods since.  It selected the
  loan's governing anchor too (``select_latest_anchor``) until plan task
  plan#4165: its one reader was the contract's old forward, gone at plan step
  recurrence:R16-f.  The same step deleted its map of the periods onto the
  amortization engine's projection terms (``engine_terms``) with the
  projection.
* :mod:`._state` -- :func:`resolve_loan` (the SSOT current-state producer:
  the payment and the rate) and :class:`LoanState`.  Its two cheap lookups, the level payment
  (``compute_monthly_payment_baseline``) and the rate
  (``current_rate_baseline``), went at plan task plan#3498 (ruling
  plan#3496), when the last caller of either was gone.
* :mod:`._payoff` -- :func:`compute_payoff_scenarios` (the confirmed
  history) and :class:`PayoffScenarios`.  It projected the contract's
  forward too until plan step recurrence:R16-f (ruling **R-R53**): the
  contract line is the one replay over the loan's facts with the contract's
  cash (:func:`app.services.balance_at.loan_contract_installments`).

## What this fixes

Pre-E-18, sixteen sites assembled their own ``(principal, rate, n)``
triple.  Two failure modes appeared on the displayed cards:

* **Symptom #3 -- frozen principal.** ``LoanParams.current_principal``
  had no settle-driven writer (`grep proved zero attribute writes`),
  so confirmed PITI transfers never reduced it.  Until a user manually
  edited the field, the card stayed at the originally-entered value.

* **Symptom #4 -- ARM fixed-window payment creep.** The ARM scalar
  site (`amortization_engine.py:950-954` pre-fix) re-amortized the
  frozen stored principal over a calendar-shrinking
  ``calculate_remaining_months`` count.  The displayed P&I drifted a
  few dollars upward every month inside the supposedly fixed-rate
  window (hand-recomputed: $2,460.45 at month 24 to $2,463.28 at
  month 25 for a 5/5 ARM at $400k/6%/360mo, both above the correct
  constant $2,398.20).  See ``docs/audits/financial_calculations/
  05_symptoms.md`` Symptom #4 for the worked example.

The resolver collapses both onto a single derivation:

1. Take the loan's fixed-rate periods, built from its immutable terms and
   its rate-change feed (:func:`app.services.loan_ledger.resolve_periods`).
   Each period's level P&I is the lender's recorded recast where one is
   recorded, else the contract's amortization at the period's start (for the
   origination period, the original principal over the full term).
2. Read the period governing ``as_of``: its level P&I is the monthly payment
   and its rate the current rate.  An ARM's payment is therefore one
   constant for every ``as_of`` inside a fixed-rate window (the E-02
   fixed-window invariant), recast only at a period boundary, and no
   balance true-up moves it.
3. Round nothing of its own: the period's figures are the rate-period
   engine's, rounded there, and ``round_money`` is the one rounding
   boundary a module here may call (C13-9).

*It picked the latest anchor fact first and read where the loan's record
stood from it, to start the contract's remaining installments: until plan
step recurrence:R16-e by REPLAYING the payments settled by ``as_of`` from
the anchor, one contractual step per payment record, and until plan step
recurrence:R16-f from the balance seam's confirmed view or the latest
anchor (ruling plan#3382).  The contract line is the one replay's since
(ruling R-R53), and the anchor's selection went at plan task plan#4165.
Its ARM step computed the window's payment from the anchor balance, so a
true-up inside the window bore a new constant, until the developer ruled
the true-up corrects the balance only
(``test_the_payment_and_rate``'s ``test_arm_trueup_does_not_change_payment``).*

## What the resolver is NOT

* Not a query layer.  Callers load the ``LoanParams`` row and its
  ``RateChangeRecord`` feed themselves (typically via
  ``loan_payment_service.load_loan_context`` for the rate-change feed) and
  build the periods from them, and the balance seam folds the confirmed view
  the composer reads.  *Callers loaded the anchor facts too
  (``loan_loaders.load_loan_anchor_facts``) until plan task plan#4165.*
* Not a payment reader.  It took the loan's prepared payment feed
  (``loan_payment_service.prepare_payments_for_engine``) until plan step
  recurrence:R16-e; the confirmed view states what was paid.
* Not a writer.  The resolver never inserts or updates anything;
  Commit 16 owns the trueup write path via ``anchor_service``.
"""

from ._payoff import (
    PayoffScenarios,
    compute_payoff_scenarios,
)
from ._periods import (
    ConfirmedLedgerView,
    accrual_convention,
)
from ._state import (
    LoanState,
    resolve_loan,
)

__all__ = [
    "ConfirmedLedgerView",
    "LoanState",
    "PayoffScenarios",
    "accrual_convention",
    "compute_payoff_scenarios",
    "resolve_loan",
]
