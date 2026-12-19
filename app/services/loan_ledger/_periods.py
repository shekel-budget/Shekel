"""A loan's rate periods: the level payment each one bills, read off the ONE replay.

A loan is a sequence of fixed-rate periods
(:class:`~app.services.rate_period_engine.RatePeriod`), each billing one level
P&I from its first installment to its last.  The first period's amortizes the
amount lent over the term.  A later one's is the recast the lender stated
(``RateHistory.monthly_pi``) where one is recorded, and otherwise amortizes
what the loan's contract leaves owing on the day the rate changes over the
installments it still has to bill (:func:`build_rate_periods`).

**What the contract leaves owing is the one replay's answer** (plan step
recurrence:R16-f, ruling **plan#3984**): the installments each earlier period
bills are charged (:func:`._charges.installment_charge`) and paid by
:func:`._replay.replay_loan_events`, as every loan balance in the app is.
Until that step ``rate_period_engine`` walked them itself
(``_amortize_forward``), a contract walk of its own.  It parted from the
replay twice: its months were counted from the period's start rather than
taken from the loan's installments (:func:`build_rate_periods` has the
figures), and it billed an installment due on the day a rate changes at the
old rate where the replay billed the new one.  Both bill the old one since
ruling **plan#4832**, through the one lookup
(:func:`~app.services.rate_period_engine.period_billing`).

The builder sits HERE because it needs the replay, and the replay needs the
period it charges by: :mod:`app.services.rate_period_engine` keeps the period
record and its lookup, below both.  Moving it took
``loan_resolver.resolve_periods`` along (:func:`resolve_periods`), since the
resolver sits below this package; :func:`app.services.loan_resolver
.resolve_loan` takes the periods from its caller.

Pure: plain data in, plain data out.  No I/O, no clock, no Flask.  All money
is :class:`~decimal.Decimal`.
"""

from bisect import bisect_right
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from app.models.loan_params import LoanParams
from app.services.amortization_engine import (
    RateChangeRecord,
    calculate_monthly_payment,
)
from app.services.installment_calendar import installment_dates
from app.services.loan_resolver import accrual_convention
from app.services.rate_period_engine import LoanTerms, RatePeriod
from app.utils.dates import add_months, months_between
from app.utils.money import round_money

from ._charges import LoanCalendar, installment_charge
from ._replay import replay_loan_events
from ._stream import LoanCashEvent, LoanEventStream


def _rate_at_date(
    rate_changes: list[RateChangeRecord] | None,
    target_date: date,
    base_rate: Decimal,
) -> Decimal:
    """Return the annual rate in effect on ``target_date``.

    The most recent rate change with ``effective_date <= target_date``,
    falling back to ``base_rate`` (the loan's original
    ``interest_rate``) when none qualifies.  Operates on the unsorted
    public :class:`RateChangeRecord` list;
    :func:`~app.services.rate_period_engine.period_for_date` applies the
    same latest-at-or-before rule to the built periods.

    Args:
        rate_changes: Optional :class:`RateChangeRecord` list (unsorted).
        target_date: Date to query.
        base_rate: Fallback when no rate change applies.

    Returns:
        The applicable annual rate as a Decimal.
    """
    if not rate_changes:
        return base_rate
    applicable = base_rate
    for change in sorted(rate_changes, key=lambda r: r.effective_date):
        if change.effective_date <= target_date:
            applicable = change.interest_rate
        else:
            break
    return applicable


def _recorded_pi_at_date(
    recorded_period_pi: dict[date, Decimal] | None,
    target_date: date,
) -> Decimal | None:
    """Return the recorded recast P&I governing ``target_date``, or None.

    ``recorded_period_pi`` maps a recast effective date to the lender's
    stated P&I (from ``RateHistory.monthly_pi``).  Returns the value
    for the most recent key ``<= target_date`` so a recast recorded a
    few days off the computed period boundary still governs the period;
    ``None`` when no recorded recast applies (the period's P&I is then
    derived).

    Args:
        recorded_period_pi: Optional ``{effective_date: monthly_pi}``.
        target_date: The period start date being resolved.

    Returns:
        The governing recorded P&I, or ``None``.
    """
    if not recorded_period_pi:
        return None
    applicable: Decimal | None = None
    for effective_date in sorted(recorded_period_pi):
        if effective_date <= target_date:
            applicable = recorded_period_pi[effective_date]
        else:
            break
    return applicable


def _period_boundary_dates(
    terms: LoanTerms,
    rate_changes: list[RateChangeRecord] | None,
) -> list[date]:
    """Return the dates (ascending) where a fixed-rate period starts.

    Always begins with the origination date.  Two sources add further
    boundaries:

    * **Recorded rate changes.**  A rate change recasts the payment, so
      each :class:`RateChangeRecord` whose ``effective_date`` is strictly
      after origination and before the term end begins a new period.
      This is what makes a loan whose rate history is recorded -- but
      whose ARM cadence columns are unset -- recast correctly at the
      adjustment instead of staying frozen at the origination payment.
    * **ARM cadence.**  For an ARM, ``arm_first_adjustment_months`` and
      ``arm_adjustment_interval_months`` project FUTURE boundaries past
      the last recorded rate change (where no rate-change row exists
      yet), so the forward schedule still recasts on schedule.

    A fixed-rate loan with no rate changes is a single period spanning
    the full term.  Boundaries are deduplicated, so a rate change that
    coincides with a cadence adjustment date counts once.

    A cadence boundary and the term's end are the origination date plus
    whole months, day-clamped (2026-01-31 + 1 month is 2026-02-28), through
    the project's one month step, :func:`app.utils.dates.add_months` -- the
    rate-period engine, which held this until plan step recurrence:R16-f,
    wrote its own copy of that step and its clamp until plan step
    recurrence:R25 (ruling **R-R106**, finding **REC-546**).  The day kept is
    the ORIGINATION's, not the payment day: a boundary is when a rate takes
    effect, and the first installment billed at it is the first due after it
    (:func:`~app.services.rate_period_engine.period_billing`).

    Args:
        terms: The loan's :class:`LoanTerms`.
        rate_changes: Optional :class:`RateChangeRecord` list; each
            change's ``effective_date`` (after origination, within term)
            begins a period.

    Returns:
        Ascending, deduplicated list of boundary dates beginning with
        the origination date.
    """
    origination = terms.origination_date
    term_end = add_months(origination, terms.term_months)
    boundaries = {origination}
    for change in (rate_changes or []):
        if origination < change.effective_date < term_end:
            boundaries.add(change.effective_date)
    first = terms.arm_first_adjustment_months
    if terms.is_arm and first is not None and 0 < first < terms.term_months:
        interval = terms.arm_adjustment_interval_months
        offset = first
        while offset < terms.term_months:
            boundaries.add(add_months(origination, offset))
            if interval is None or interval <= 0:
                break
            offset += interval
    return sorted(boundaries)


def _owed_after(
    balance: Decimal, calendar: LoanCalendar, due: Sequence[date],
) -> Decimal:
    """Return what *balance* stands at once each installment on *due* is paid as billed.

    The one replay (:func:`._replay.replay_loan_events`) seeded at *balance*
    over those installments alone: each is charged
    (:func:`._charges.installment_charge`) and paid its period's level P&I on
    its own due date.  Every payment clears what its installment charged, so
    nothing but the balance passes from one installment to the next, and
    replaying a loan's installments a period at a time reaches the balance
    one replay from origination does.

    Args:
        balance: What the loan owes before the first of *due*.
        calendar: The loan's terms over the periods known so far, the last
            of which bills every installment on *due*, escrowing nothing.
        due: Consecutive installment dates, ascending.

    Returns:
        The balance after the last of them; *balance* itself when *due* is
        empty.
    """
    charges = [installment_charge(calendar, on_date) for on_date in due]
    outcomes = replay_loan_events(balance, LoanEventStream(
        charges=charges,
        payments=[
            LoanCashEvent(
                on_date=charge.on_date, cash=charge.period.period_pi,
                source=charge, visible_on=charge.on_date,
            )
            for charge in charges
        ],
        calendar=calendar,
    )).payments
    return outcomes[-1].balance_after if outcomes else balance


def build_rate_periods(
    *,
    terms: LoanTerms,
    payment_day: int,
    rate_changes: list[RateChangeRecord] | None,
    recorded_period_pi: dict[date, Decimal] | None,
) -> list[RatePeriod]:
    """Build the ordered fixed-rate periods spanning the whole loan term.

    Period boundaries come from the recorded rate changes (each recast is a
    boundary) and, for an ARM, its cadence
    (:func:`_period_boundary_dates`).  Each period's rate is the one in
    effect at its start (:func:`_rate_at_date`), and its level P&I the
    recorded recast (:func:`_recorded_pi_at_date`) where there is one, which
    is how a loan whose contract the app cannot reconstruct (a prepayment, a
    mid-life import) bills the lender's own figure.  Otherwise::

        period_pi = amortize(owed, annual_rate, term - billed)

    ``owed`` is what the loan owes at the boundary had every installment due
    on or before it been paid as its own period bills it
    (:func:`_owed_after`), and ``billed`` is how many those are.  An
    installment due ON the boundary is inside that balance because it bills
    the period before (:func:`~app.services.rate_period_engine
    .period_billing`, ruling plan#4832), so a period's level payment
    amortizes exactly the installments it bills.

    **The balance and the count come off one calendar** (plan step
    recurrence:R16-f, ruling plan#3984).  Until that step both were whole
    calendar months from origination, which counts one installment too many
    when the rate changes before the due day of its month.  Made-up figures,
    $400,000.00 at 6% over 360 months from Jan 5, 2020, due the 22nd, going
    to 7% on Jan 5, 2025: 59 installments have fallen due, leaving
    $372,752.02 over 301, $2,631.30 a month; the month count took 60 as paid
    and billed $2,630.76.  Due the 1st, 60 have fallen due either way:
    $372,217.58 over 300, $2,630.76.

    Args:
        terms: The loan's :class:`~app.services.rate_period_engine.LoanTerms`
            (origination, amount lent, base rate, term and ARM cadence).
        payment_day: The loan's contractual day-of-month due day, 1-31.
        rate_changes: The loan's rate-change feed, in any order.
        recorded_period_pi: ``{effective_date: monthly_pi}`` of the recasts
            the lender stated.

    Returns:
        A non-empty list of :class:`~app.services.rate_period_engine
        .RatePeriod` in start-date order.
    """
    boundaries = _period_boundary_dates(terms, rate_changes)
    installments = installment_dates(
        terms.origination_date, payment_day, boundaries[-1],
    )
    periods: list[RatePeriod] = []
    owed = terms.original_principal
    billed = 0
    for index, start_date in enumerate(boundaries):
        if periods:
            due = installments[billed:bisect_right(installments, start_date)]
            owed = _owed_after(
                owed,
                LoanCalendar(
                    origination_date=terms.origination_date,
                    payment_day=payment_day,
                    term_months=terms.term_months,
                    original_principal=terms.original_principal,
                    periods=periods,
                    escrow_lines=(),
                ),
                due,
            )
            billed += len(due)
        annual_rate = _rate_at_date(rate_changes, start_date, terms.base_rate)
        left = terms.term_months - billed
        recorded = _recorded_pi_at_date(recorded_period_pi, start_date)
        periods.append(RatePeriod(
            index=index,
            start_date=start_date,
            annual_rate=annual_rate,
            period_pi=round_money(
                calculate_monthly_payment(owed, annual_rate, left)
                if recorded is None else recorded
            ),
            start_month_index=months_between(
                terms.origination_date, start_date,
            ),
            term_months_at_start=left,
            convention=terms.convention,
        ))
    return periods


def _origination_rate(rate_changes: list[RateChangeRecord] | None) -> Decimal:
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


def _loan_terms_from(loan_params: LoanParams, base_rate: Decimal) -> LoanTerms:
    """Build the rate-period engine's :class:`LoanTerms` from a LoanParams.

    Reads the immutable origination fields a loan's amortization is
    defined by.  ``base_rate`` is the loan's origination (period-0) rate,
    supplied by the caller from the origination :class:`RateHistory` row
    (see :func:`_origination_rate`) since DH-#56 retired the
    ``LoanParams.interest_rate`` column; the :class:`RateHistory`-layered
    rate changes override it per period.  The ARM cadence columns drive
    the fixed-rate period boundaries, and the accrual convention
    (:func:`app.services.loan_resolver.accrual_convention`) rides every
    period the terms build.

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
    :func:`build_rate_periods` hold that exact figure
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


def resolve_periods(
    loan_params: LoanParams, rate_changes: list[RateChangeRecord] | None,
) -> list[RatePeriod]:
    """Build a stored loan's rate periods from its params and rate-change feed.

    The one construction every reader of a stored loan's periods shares: the
    calendar its walk is charged on and its payments are priced on
    (:func:`._calendars.build_loan_calendar`) and the payment and rate its
    cards show (:func:`app.services.loan_resolver.resolve_loan`), so a
    payment's split and the displayed payment cannot disagree on the rate in
    effect.

    Args:
        loan_params: The loan's :class:`~app.models.loan_params.LoanParams`,
            or an object exposing the same terms.
        rate_changes: Its rate-change feed, which holds the origination rate
            at the least.

    Returns:
        The loan's periods in start-date order (:func:`build_rate_periods`).

    Raises:
        ValueError: When *rate_changes* is empty or ``None``
            (:func:`_origination_rate`).
        KeyError: When the loan's accrual convention names no member
            (:func:`app.services.loan_resolver.accrual_convention`).
    """
    return build_rate_periods(
        terms=_loan_terms_from(loan_params, _origination_rate(rate_changes)),
        payment_day=loan_params.payment_day,
        rate_changes=rate_changes,
        recorded_period_pi=_recorded_pi_from(rate_changes),
    )
