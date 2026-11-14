"""Loan-resolver shared foundation: rate periods, the confirmed view, the inputs.

The pure machinery both the resolver state (:mod:`._state`) and the payoff
composer (:mod:`._payoff`) build on: constructing a loan's rate periods from
its params + rate-change feed, the :class:`ConfirmedLedgerView` the seam hands
the composer, and the :class:`LoanInputs` bundle that carries a loan's loaded
data into :func:`._state.resolve_loan`.

*It replayed a loan's confirmed payments forward from its governing anchor
too, one contractual step per payment record (``_replay_from_anchor`` over
``rate_period_engine.replay_schedule``), until plan step recurrence:R16-e
deleted the replay (ruling plan#3382, finding D60's third walk): what the
composer kept of it were two calendar facts, and the loan's record stated
both until plan step recurrence:R16-f deleted the composer's contractual
forward that read them (ruling R-R53).  What only that forward read went at
plan task plan#4165: the governing anchor's selection
(``select_latest_anchor``), the anchors it chose from
(``LoanInputs.anchor_events``), and the view's balance and last event's
date.*

Pure: no Flask, no ``db.session``; the caller loads the data and passes it in.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from app import ref_cache
from app.enums import InterestAccrualConventionEnum
from app.services.amortization_engine import (
    AmortizationRow,
    PeriodTerms,
    RateChangeRecord,
)
from app.services.rate_period_engine import (
    LoanTerms,
    RatePeriod,
    build_rate_periods,
)

if TYPE_CHECKING:
    # Typing-only import: keeps this resolver a runtime model-free leaf
    # (no Flask, no db.session, duck-typed ``loan_params``) while still
    # giving ``LoanInputs.loan_params`` a precise hint.  ``from __future__
    # import annotations`` makes the reference a lazy string, so the model
    # layer is never imported at runtime.
    from app.models.loan_params import LoanParams


def _origination_rate(rate_changes: list | None) -> Decimal:
    """Return the loan's origination (period-0) rate from the rate-change feed.

    DH-#56 retired ``LoanParams.interest_rate``, so the engine's base /
    period-0 rate is now the earliest :class:`RateChangeRecord` in the
    feed -- the origination :class:`RateHistory` row every loan carries
    (``create_params`` seeds it on setup; the DH-#56 migration backfilled
    every pre-existing loan).  Because that origination-dated row always
    covers period 0 via :func:`_rate_at_date`, this value is what
    :func:`build_rate_periods` resolves for period 0 anyway; populating
    ``LoanTerms.base_rate`` from it keeps the (now-unreached) fallback
    consistent with the feed.

    Raises:
        ValueError: When ``rate_changes`` is empty/``None``.  Every loan
            must carry an origination :class:`RateHistory` row, so an
            empty feed is a data-invariant violation the caller must
            surface loudly rather than paper over with a silent default.
    """
    if not rate_changes:
        raise ValueError(
            "loan rate resolution requires at least one RateHistory row "
            "(the origination rate) -- received an empty rate-change "
            "feed.  create_params seeds the origination row on setup and "
            "the DH-#56 migration backfilled every pre-existing loan; an "
            "empty feed means that invariant was violated."
        )
    earliest = min(rate_changes, key=lambda change: change.effective_date)
    return Decimal(str(earliest.interest_rate))


def accrual_convention(loan_params: LoanParams) -> InterestAccrualConventionEnum:
    """Return how *loan_params*'s note accrues interest, as the enum member.

    THE one reading of ``LoanParams.interest_accrual_convention_id`` (plan step
    recurrence:R16-d, finding **D52**): the stored id becomes the
    :class:`~app.enums.InterestAccrualConventionEnum` member the one interest
    producer (:func:`app.utils.money.installment_interest`) takes.  The
    resolver's terms read it here (:func:`_loan_terms_from`), and so do the
    two readers that hold a loan's params outside the resolver's periods --
    the payoff strategy's terms
    (:func:`app.services.balance_at.loan_terms`) and the refinance
    calculator's hypothetical loan
    (:func:`app.services.balance_at.loan_refinance_installments`) -- so the
    conversion is spelled once.

    **An id that names no member is refused HERE**, where it is read: a
    ``LoanParams`` built in memory without the column reads ``None``, and
    handed on it would fail only at a walk's first charge, or never on a path
    that charges nothing.  A row the database holds cannot reach the refusal
    (the column is NOT NULL under a foreign key onto the list).  A
    ``KeyError``, the :func:`app.ref_cache.ledger_class_is_debit_normal`
    precedent for a lookup that drives logic, and not a ``ValueError``, which
    the debt-strategy page's handlers turn into a form message.

    Args:
        loan_params: A LoanParams-shaped object exposing
            ``interest_accrual_convention_id``.

    Returns:
        The member the id names.

    Raises:
        KeyError: When the id names no member: ``None``, or an id the ref
            cache does not hold.  The message names the id read.
    """
    convention_id = loan_params.interest_accrual_convention_id
    member = ref_cache.interest_accrual_convention_member(convention_id)
    if member is None:
        raise KeyError(
            f"interest_accrual_convention_id {convention_id!r} names no "
            f"InterestAccrualConventionEnum member.  A loan row the database "
            f"holds cannot (NOT NULL, a foreign key onto "
            f"ref.interest_accrual_conventions), so a LoanParams built in "
            f"memory must state the column."
        )
    return member


def _loan_terms_from(loan_params, base_rate: Decimal) -> LoanTerms:
    """Build the rate-period engine's :class:`LoanTerms` from a LoanParams.

    Reads the immutable origination fields a loan's amortization is
    defined by.  ``base_rate`` is the loan's origination (period-0) rate,
    supplied by the caller from the origination :class:`RateHistory` row
    (see :func:`_origination_rate`) since DH-#56 retired the
    ``LoanParams.interest_rate`` column; the :class:`RateHistory`-layered
    rate changes override it per period.  The ARM cadence columns drive
    the fixed-rate period boundaries, and the accrual convention
    (:func:`accrual_convention`) rides every period the terms build.

    Args:
        loan_params: A LoanParams-shaped object exposing
            ``origination_date``, ``original_principal``,
            ``term_months``, ``is_arm``,
            ``arm_first_adjustment_months``,
            ``arm_adjustment_interval_months`` and
            ``interest_accrual_convention_id``.
        base_rate: The origination annual rate (decimal fraction) the
            caller resolved from the loan's earliest rate-change record.

    Returns:
        The corresponding :class:`LoanTerms`.
    """
    return LoanTerms(
        origination_date=loan_params.origination_date,
        original_principal=Decimal(str(loan_params.original_principal)),
        base_rate=base_rate,
        term_months=loan_params.term_months,
        is_arm=bool(getattr(loan_params, "is_arm", False)),
        arm_first_adjustment_months=getattr(
            loan_params, "arm_first_adjustment_months", None,
        ),
        arm_adjustment_interval_months=getattr(
            loan_params, "arm_adjustment_interval_months", None,
        ),
        convention=accrual_convention(loan_params),
    )


def _recorded_pi_from(
    rate_changes: list[RateChangeRecord] | None,
) -> dict[date, Decimal]:
    """Extract the recorded recast-P&I map from the rate-change feed.

    A rate change's ``monthly_pi`` (when present) is the lender's
    recorded recast payment for the fixed-rate period that change
    begins.  Keying by ``effective_date`` lets
    :func:`rate_period_engine.build_rate_periods` hold that exact figure
    constant for the period instead of deriving it.

    Args:
        rate_changes: Optional :class:`RateChangeRecord` list; entries
            without a ``monthly_pi`` are omitted (their period's P&I is
            derived).

    Returns:
        A ``{effective_date: monthly_pi}`` dict (empty when none recorded).
    """
    if not rate_changes:
        return {}
    return {
        change.effective_date: Decimal(str(change.monthly_pi))
        for change in rate_changes
        if change.monthly_pi is not None
    }


def resolve_periods(loan_params, rate_changes):
    """Build the loan's rate periods from its params and rate-change feed.

    One construction shared by every resolver entry point
    (:func:`._state.resolve_loan`, :func:`engine_terms`) so the period set
    they read cannot drift apart.  The payoff composer read it too until plan
    step recurrence:R16-f deleted its contractual forward.  Re-exported from
    the package so the out-of-package Build-Order Step 4 split walk
    (:func:`app.services.loan_ledger.compute_loan_payment_splits`) reads the
    identical period set -- its accrued-interest rate per payment is sampled
    from these very periods, so a posted loan-payment split can never disagree
    with the resolver's contract line on the rate in effect.  *It was the
    resolver's replayed balance until plan step recurrence:R16-e deleted the
    replay.*

    Args:
        loan_params: The loan's :class:`LoanParams`-shaped object.
        rate_changes: Optional :class:`RateChangeRecord` feed.

    Returns:
        The ordered :class:`~app.services.rate_period_engine.RatePeriod`
        list for the loan.
    """
    return build_rate_periods(
        terms=_loan_terms_from(loan_params, _origination_rate(rate_changes)),
        rate_changes=rate_changes,
        recorded_period_pi=_recorded_pi_from(rate_changes),
    )


def _terms_from_periods(periods: list[RatePeriod]) -> list[PeriodTerms]:
    """Map the loan's rate periods onto the projection engine's terms feed.

    One :class:`~app.services.amortization_engine.PeriodTerms` per
    :class:`~app.services.rate_period_engine.RatePeriod`, carrying the
    period's start date, rate, level P&I and accrual convention verbatim -- the rate-period
    engine stays the single producer of those figures and
    ``project_forward`` consumes them unchanged, so the schedule's
    projected rows and the loan card cannot diverge (DH-#1).  The full
    period set is mapped, past periods included: a projection whose
    ``starting_date`` lags ``as_of`` (a stale anchor with no confirmed
    payments) is still governed month by month by its true periods.

    Args:
        periods: The ordered :class:`RatePeriod` list from
            :func:`resolve_periods`.

    Returns:
        The corresponding :class:`PeriodTerms` list, in the same order.
    """
    return [
        PeriodTerms(
            start_date=period.start_date,
            annual_rate=period.annual_rate,
            monthly_pi=period.period_pi,
            convention=period.convention,
        )
        for period in periods
    ]


def engine_terms(loan_params, rate_changes) -> list[PeriodTerms]:
    """Build the projection engine's terms schedule for a loan.

    Public entry point for a caller OUTSIDE the resolver that drives the
    amortization engine's projection directly, so its projection reads the
    same rate-period figures the resolver and the loan card do.  *The loan
    route's raw target-date search (``amortization_engine.PayoffRequest``)
    was that caller until plan step recurrence:R16-f moved the answer onto
    the contract line; no production reader is left, and the projection it
    feeds goes with it in the same step.*  *The payoff composer mapped its own period list through
    :func:`_terms_from_periods` until plan step recurrence:R16-f deleted its
    contractual forward.*

    Args:
        loan_params: The loan's :class:`LoanParams`-shaped object.
        rate_changes: Optional :class:`RateChangeRecord` feed (must
            contain the origination row, per :func:`_origination_rate`).

    Returns:
        The loan's full :class:`PeriodTerms` schedule.
    """
    return _terms_from_periods(resolve_periods(loan_params, rate_changes))


@dataclass(frozen=True)
class ConfirmedLedgerView:
    """A loan's genesis-ledger confirmed rows: the payments its record holds.

    What the seam's :func:`app.services.balance_at.confirmed_view` folds off
    the loan's walk, and the loan page's composer
    (:func:`._payoff.compute_payoff_scenarios`) hands its amortization table
    and its band chart.  Produced only there (the single reader call site);
    the pure resolver consumes it blind.

    *It bundled two more values beside the rows until plan task plan#4165:
    the record-confirmed balance owed as of the evaluation date, and the date
    of the latest fact the view folded.  Bundled so the composer's contractual
    forward (seeded at the balance, started at the first installment after
    that date, ruling plan#3382) and the table's rows could never desync:
    they all came from the ledger, or all from the loan's latest assertion
    when no view was supplied.  That forward went at plan step
    recurrence:R16-f (ruling R-R53) and nothing read either value since.  The
    balance was a second home of the fold's balance at the read, which the
    seam folds once (:func:`app.services.balance_at.positions`); the date is
    the record's own (:func:`app.services.loan_ledger.latest_recorded_on`),
    which the contract line starts after
    (:func:`app.services.loan_ledger.contract_projections`).*

    Attributes:
        history_rows: The record-derived confirmed schedule rows (the seam's
            :func:`app.services.balance_at.confirmed_view`, folded from the loan's
            walk since plan step E1d-b),
            chronological, each carrying its payment's ACTUAL principal /
            interest and the real running balance.  Becomes the loan page's
            confirmed rows (``PayoffScenarios.history_rows``), and was
            ``LoanState.schedule``'s confirmed slice until plan step
            recurrence:R16-f.  May be empty (a configured loan with no
            confirmed payment yet).
    """

    history_rows: list[AmortizationRow]


@dataclass(frozen=True)
class LoanInputs:
    """The loaded input data :func:`._state.resolve_loan` reads for a single loan.

    Bundles the two pieces of loan data the resolver consumes into one
    immutable argument: the ``LoanParams`` row and its rate-change feed.  *The
    payoff composer took it too until plan step recurrence:R16-f deleted its
    contractual forward.*  The evaluation date (``as_of``) is deliberately NOT
    bundled here -- it is the per-call question asked of a given loan, not part
    of the loan's data.

    Frozen so a caller cannot mutate a bundle another consumer is holding.

    *It carried two more pieces.  The loan's prepared payment feed went at plan
    step recurrence:R16-e (ruling plan#3382): the composer handed the feed's
    dates to a replay that charged one contractual step per payment record,
    and what it kept of that walk -- where the contract's remaining
    installments begin, and how many are left -- the loan's record states
    without one (:func:`app.services.loan_ledger.latest_recorded_on`).  The
    loan's anchor events went at plan task plan#4165: the latest of them
    (``select_latest_anchor``, by
    :func:`app.utils.dates.anchor_chronology_key`) seeded the composer's
    contractual forward where no confirmed view was supplied, and nothing
    read them once plan step recurrence:R16-f deleted that forward.  The
    resolver's payment and rate are the governing rate period's, which no
    balance assertion moves.*

    Attributes:
        loan_params: A :class:`LoanParams`-shaped object exposing the
            origination / principal / rate / term / ARM-cadence fields
            and ``payment_day``.  Plain SQLAlchemy ``LoanParams`` rows
            work unchanged; duck-typed test fixtures work too (the type
            hint is a typing-only forward reference, not a runtime
            constraint).
        rate_changes: Optional :class:`RateChangeRecord` ARM
            rate-history.  ``None`` or empty for a fixed-rate loan.
    """

    loan_params: LoanParams
    rate_changes: list[RateChangeRecord] | None
