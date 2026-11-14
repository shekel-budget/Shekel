"""Loan-resolver state: the (payment, rate) producer.

:func:`resolve_loan` is the single-source-of-truth producer every loan-touching
surface reads through.  *Two cheaper lookups that skipped the schedule
generation stood beside it -- ``compute_monthly_payment_baseline`` (the
payment) and ``current_rate_baseline`` (the rate) -- until plan task plan#3498
deleted them (ruling plan#3496): the first's one caller was the escrow floor's
threshold, deleted at plan task plan#3388, and the second had none since plan
step X-au-g-2b.*

There is deliberately no BALANCE here (plan step D2a).  ``LoanState`` carried a
``current_balance`` -- a balance-at-``as_of`` -- which made every holder of the
bundle one attribute read away from a loan balance that never passed the
``balance_at`` seam, and for a loan whose posting ledger cannot answer it fell
back to the anchor replay, which was BLIND TO MONEY (it advanced one scheduled
step per confirmed payment and discarded the cash; plan step recurrence:R16-e
deleted it).  The seam's readers fold the
loan's recorded events instead (``balance_at._fold``), so the balance a page
shows and the walk its projections extend are ONE derivation.

There is no SCHEDULE here either (plan step recurrence:R16-f, ruling
**R-R53**).  ``LoanState.schedule`` was the confirmed history plus the
composer's contractual forward, a walk of its own beside the one replay, and
``total_interest`` its life-of-loan sum; no app code read either once the
property chart's pre-tracking estimate read the contract from origination off
the one replay (:func:`app.services.balance_at._loan_stream.origination_contract_line`).
The confirmed rows are the confirmed view's
(:attr:`._periods.ConfirmedLedgerView.history_rows`), and the contract's
remaining installments are the contract line's
(:func:`app.services.balance_at.loan_contract_installments`).

Pure: no Flask, no ``db.session``; the caller loads the data and passes it in.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.services.rate_period_engine import period_for_date

from ._periods import (
    LoanInputs,
    resolve_periods,
)


@dataclass(frozen=True)
class LoanState:
    """Resolved loan state for a single ``as_of`` evaluation.

    Frozen because the resolver returns a snapshot the caller must
    not mutate.  Every consumer (loan dashboard card, /savings debt
    card, net-worth liability, debt-strategy, year-end summary) reads
    these two fields and renders them; the immutability guarantees
    the same instance cannot be silently amended between consumers.

    There is deliberately no ``current_balance`` here (plan step D2a).  A
    balance-at-``as_of`` on this bundle put a loan balance one attribute read
    from any holder with every gate silent, and for a loan whose posting
    ledger cannot answer it was the money-blind anchor replay -- while every
    displayed balance folds the loan's recorded events
    (``balance_at.positions``).  The seam's readers derive the balance from
    the fold (``balance_at._fold.fold_from_walk`` over the read pass's
    memoized walk), so the balance and its consumers cannot fork.

    Attributes:
        monthly_payment: P&I payment as of ``as_of``.  For an ARM
            inside its fixed-rate window this is held constant for
            every ``as_of`` in the window (E-02 invariant).  Outside
            the window or for a fixed-rate loan this is the
            contractual / re-amortized payment per the resolver
            algorithm in the module docstring.
        current_rate: Annual interest rate in effect on ``as_of`` (a
            decimal fraction, e.g. ``Decimal("0.06875")``) -- the
            governing rate period's rate.  The single source of truth
            for "the loan's current rate" that DH-#56 retired the
            ``LoanParams.interest_rate`` column in favour of: every
            display and money surface (loan card, /savings cards,
            debt-strategy accrual, payoff/refinance calculators) reads
            this instead of the stored column.

    There is deliberately no ``schedule`` or ``total_interest`` here (plan
    step recurrence:R16-f): see the module docstring.

    There is deliberately no ``payoff_date`` here (plan step C8d).  It
    was the schedule walk's last row -- and that walk amortizes one
    contractual installment per month whether or not a payment stands
    behind it, and forces a final row at the contractual date for a
    loan paying short, so the "payoff" it reported was a property of
    the schedule rather than of the balance.  The payoff is now
    DERIVED from the fold that produces the balance itself
    (:func:`app.services.balance_at.loan_payoff_date` -- the date the
    balance reaches zero), so the payoff and the balance cannot
    disagree.  A consumer takes it from
    :attr:`~app.services.balance_at.LoanFigures.payoff_date`.
    """

    monthly_payment: Decimal
    current_rate: Decimal


def resolve_loan(
    loan_inputs: LoanInputs,
    as_of: date,
) -> LoanState:
    """Resolve a loan to its (payment, rate) on *as_of*.

    Single-source-of-truth producer for every loan-touching surface.
    Reads the rate period governing *as_of* off the loan's full period set
    (:func:`._periods.resolve_periods`): its level P&I is the monthly payment
    and its rate the current rate.  **It generated a schedule too until plan
    step recurrence:R16-f** (ruling **R-R53**), the confirmed history plus
    the composer's contractual forward, and summed its interest; it took the
    loan's confirmed view only to seed that forward, so it takes none now.
    The loan's BALANCE is not here
    (plan step D2a): the ``balance_at`` seam folds it from the loan's recorded
    events (see the :class:`LoanState` docstring).

    The function is pure: it takes plain data (the :class:`LoanInputs`
    bundle of model instances and plain Python lists), returns a frozen
    :class:`LoanState`, and performs no I/O.  This honors the services
    boundary so the resolver is safe to call from any layer (route,
    service, test) and produces deterministic output for a given input.

    Args:
        loan_inputs: The loan's loaded :class:`LoanInputs` bundle; its
            ``loan_params`` and ``rate_changes`` are read.
        as_of: The evaluation date.  Selects the governing rate period, and
            so the monthly payment and the current rate.

    Returns:
        A :class:`LoanState` with the two resolver fields.
    """
    periods = resolve_periods(
        loan_inputs.loan_params, loan_inputs.rate_changes,
    )

    # Monthly P&I is the current rate period's level payment, held
    # constant within the period and recast only at an adjustment
    # boundary -- independent of the anchor balance, so a balance
    # true-up never moves the displayed payment.  The same period's
    # rate is the loan's current rate (DH-#56: the resolver-derived
    # source of truth that replaced the LoanParams.interest_rate column).
    current_period = period_for_date(periods, as_of)
    return LoanState(
        monthly_payment=current_period.period_pi,
        current_rate=current_period.annual_rate,
    )
