"""
Shekel Budget App -- Loan Data Loaders (the loan services' leaf layer)

The pure data-loading functions every loan consumer shares, in three modules:

* :mod:`._terms` -- a loan's CONTRACTUAL facts: the
  :class:`~app.models.loan_params.LoanParams` /
  :class:`~app.models.loan_anchor_event.LoanAnchorEvent` /
  :class:`~app.models.loan_features.RateHistory` /
  :class:`~app.models.escrow_line.EscrowLine` loaders, the synthesized
  origination anchor, and the contract-time due date each loan payment
  satisfies.
* :mod:`._legs` -- WHICH transfers are an account's payments and which of
  them have HAPPENED: the one list of each that every consumer reads.
* :mod:`._records` -- many loans' records at once (task#2649): each
  kind a loan's walk folds, loaded once for every loan an owner holds, over
  the same bodies the one-loan doors above call.
* :mod:`._configured` -- whether an account IS a configured loan
  (task#3964, ruling#3954): the one Python statement of it, which the
  balance seam's dispatch and the books boundary both ask.

The graph has no cycle -- ``_terms`` imports ``_legs`` for the settled set the
escrow forward-only guard bounds on, ``_records`` imports both, ``_configured``
imports neither, and nothing reads back.

**It was one module until plan step balance:X-bl-2a**, which gave the shadow
half a partition producer and moved the amount model's eager-load set out of the
query and onto the caller, pushing the file to 1,054 lines past pylint's 1,000
ceiling.  The cut is the seam that step created rather than the line count, and
it is a PACKAGE rather than a second module so every
``app.services.loan_loaders.<name>`` path a caller or a docstring already spells
stays true.

Extracted from ``loan_payment_service`` (the read switch's final arc) so it
and the loan POSTING package both depended on one leaf instead of on each
other.  Both are gone: the posting package at task#3133, and the
service at plan step recurrence:R16-f, when a read pass's one load of a loan's
contract (:class:`app.services.loan_ledger.LoanContract`) replaced the second
load it held (finding **REC-559**).

This package is a LEAF: it imports models, the pure engine primitives
(:class:`~app.services.amortization_engine.RateChangeRecord`,
:func:`~app.services.installment_calendar.monthly_due_date`), the account-kind
classifier (:func:`~app.services.account_projection.classify_account`, pure
over a loaded account), the shared balance predicates, the transfer-leg leaf
(:mod:`app.services.transfer_legs`) and the reader of money that moved
(:mod:`app.services.money_moved`), both of which stand below every loan
package -- never another loan service.  Flask-isolated, reads only, no commits.

A payment still PLANNED is a transfer into the account that is Projected
(ruling R-BAL13).  One that has HAPPENED is money that arrived, asked of the
reader every balance is built on, or a transfer closed at ``$0.00``, asked of
the plan (step#6231); until that step it was a transfer that was no longer
Projected.
"""

from ._configured import loan_dispatch, when_configured_loan
from ._legs import (
    SettledPayment,
    projected_income_legs,
    scenarios_with_loan_payments,
    settled_payments,
)
from ._records import LoanRecords, load_loan_records
from ._terms import (
    LoanAnchorFact,
    installment_for,
    precedes_origination,
    load_escrow_lines,
    load_loan_account_ids_for_user,
    load_loan_anchor_facts,
    load_loan_params,
    load_loans_params,
    load_rate_history,
    load_standing_loan_assertions,
    loan_payment_due_date,
    rate_change_records,
    synthesize_origination_anchor,
)

__all__ = [
    "LoanAnchorFact",
    "LoanRecords",
    "SettledPayment",
    "installment_for",
    "precedes_origination",
    "load_escrow_lines",
    "load_loan_account_ids_for_user",
    "load_loan_anchor_facts",
    "load_loan_params",
    "load_loan_records",
    "load_loans_params",
    "load_rate_history",
    "load_standing_loan_assertions",
    "loan_dispatch",
    "loan_payment_due_date",
    "projected_income_legs",
    "rate_change_records",
    "scenarios_with_loan_payments",
    "settled_payments",
    "synthesize_origination_anchor",
    "when_configured_loan",
]
