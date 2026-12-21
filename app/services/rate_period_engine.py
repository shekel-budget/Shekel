"""
Shekel Budget App -- Rate-Period Amortization Engine

The model of a loan as an ordered sequence of fixed-rate periods: the
period record, the terms it is built from, the lookup of the period
governing a date, and an installment's number from origination.  No
Flask, no ``db`` -- the caller loads the data and passes plain values;
every function returns plain data.

**The periods are BUILT one tier up**
(:func:`app.services.loan_ledger.build_rate_periods`, plan step
recurrence:R16-f, ruling **plan#3984**): a recast the lender did not state
amortizes the balance the loan's one replay reaches, and that replay charges
by the period this module defines, so it sits above it.  The builder was
here until that step, over a contract walk of its own
(``_amortize_forward``).

## Why this exists

A conventional monthly-accrual mortgage (and an ARM inside any one of
its fixed-rate periods) accrues a twelfth of its annual rate each month,
``balance * (annual_rate / 12)`` -- the ``MONTHLY_1_12`` convention, which
every walk here charges through :func:`app.utils.money.installment_interest`
-- and is repaid by a level payment that is fixed for the whole period.
The level payment recasts ONLY at a rate adjustment, never month to
month, and never because the borrower prepaid or because a displayed
balance was corrected.  The earlier resolver modeled only
the first ARM window and, past it, re-amortized the payment every
month over a shrinking term -- the few-dollar "creep" the user
reported.  This module replaces that with the correct model:

1. A loan has fixed-rate periods bounded by ``origination`` then, for
   an ARM, ``origination + arm_first_adjustment_months`` and every
   ``arm_adjustment_interval_months`` after.  A fixed-rate loan is one
   period spanning the full term.
2. Each period carries the annual rate in effect at its start and a
   level P&I (principal + interest, NO escrow) held constant for the
   whole period.  The P&I is the recorded recast figure when the user
   supplied one (``RateHistory.monthly_pi``); otherwise it is derived
   by amortizing the period's contractual start balance over the
   installments left to bill at the period start.  Recording is required for a
   mid-life loan whose start balance is not reconstructable from the
   app's partial history -- the recorded value is on every statement.
3. The balance is NOT derived here.  Every payment is charged and
   allocated by the loan's one walk (``loan_ledger.replay_loan_events``),
   which reads each period's rate and level P&I off its record.  *Item 3
   was* ``replay_schedule`` *-- one scheduled step per confirmed payment
   from the latest anchor, ``principal = period_pi - interest`` -- until
   plan step recurrence:R16-e deleted it (ruling plan#3382, finding D60's
   third walk).*

Nothing here rounds: the period's level P&I arrives in cents from its
builder, and the confirmed schedule row this module shaped until plan task
plan#4006 is the seam's (:func:`app.services.balance_at.loan_schedule_rows`).
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.enums import InterestAccrualConventionEnum
from app.utils.dates import months_between

_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class RatePeriod:
    """One fixed-rate period of a loan.

    Frozen because the period set is a derived snapshot consumers read
    and render; the immutability guarantees the same instance cannot be
    silently amended between the balance walk and the payment display.

    Attributes:
        index: 0-based position; period 0 always starts at origination.
        start_date: First calendar day the period's rate is in effect.
            Period 0's ``start_date`` equals the loan's origination
            date.  The first installment the period bills is the first due
            AFTER it (:func:`period_billing`).
        annual_rate: Annual interest rate in effect for the period (a
            decimal fraction, e.g. ``Decimal("0.06")``).
        period_pi: Level P&I held constant for the whole period -- the
            recorded recast figure when supplied, else the amortization
            of the period's contractual start balance over
            ``term_months_at_start``.  Display this as the loan's
            monthly P&I when ``as_of`` falls in this period.
        start_month_index: Whole calendar months from origination to
            ``start_date`` (period 0 is 0).
        term_months_at_start: How many installments the contract still
            bills after ``start_date``: the term less those due on or before
            it, and the count a derived level payment amortizes over.  It
            was ``original term - start_month_index`` until plan step
            recurrence:R16-f, one too few where the period starts before the
            due day of its month.
        convention: How the loan's interest accrues
            (:class:`~app.enums.InterestAccrualConventionEnum`), the loan's own
            from :attr:`LoanTerms.convention`, the same on every period.  It
            rides the period because the period is what every walk already
            holds when it charges interest: the replay through
            :attr:`~app.services.loan_ledger.AccrualCharge.period` (plan step
            recurrence:R16-d).  *The contract's forward projection held it
            through its ``amortization_engine.PeriodTerms`` until plan step
            recurrence:R16-f deleted that projection.*
    """

    index: int
    start_date: date
    annual_rate: Decimal
    period_pi: Decimal
    start_month_index: int
    term_months_at_start: int
    convention: InterestAccrualConventionEnum


@dataclass(frozen=True)
class LoanTerms:  # pylint: disable=too-many-instance-attributes
    """The immutable identity of a loan -- everything fixed at origination.

    Pylint: ``too-many-instance-attributes`` (8/7) -- suppressed because this
    is one cohesive value record, the facts the loan's note fixes at
    origination, read as a unit by the period builder.  The eighth, the
    accrual convention (plan step recurrence:R16-d), is one more fact of the
    same note.  One split WOULD gain: the three ARM cadence fields as one
    value, absent for a fixed loan, bring the record to six and delete the
    guards ``loan_ledger._periods._period_boundary_dates`` keeps over their meaningless
    combinations.  That changes the ARM path, so it is finding plan#3462,
    owned by plan#2307, and not this step's.

    Bundled so the period builder takes one cohesive value object rather
    than a long parameter list, and so the same identity threads through
    the resolver unchanged.  The mutable, dated facts (rate changes,
    recorded recasts, anchors, confirmed payments) are passed separately
    because they evolve over the life of the loan.

    Attributes:
        origination_date: Loan origination date (period 0 start).
        original_principal: Loan amount at origination; must be > 0.
        base_rate: Original annual rate (decimal fraction); the
            rate-lookup fallback when no rate change applies.
        term_months: Original term in months; must be > 0.
        is_arm: Whether the loan is adjustable-rate.
        arm_first_adjustment_months: Months from origination to the
            first rate adjustment (``None`` for a fixed-rate loan).
        arm_adjustment_interval_months: Months between subsequent
            adjustments (``None`` when only the first is modeled).
        convention: How the note accrues interest
            (:class:`~app.enums.InterestAccrualConventionEnum`), from
            ``LoanParams.interest_accrual_convention_id`` through
            :func:`app.services.loan_resolver.accrual_convention` -- the ONE
            place it enters the loan's walks (finding **D52**).  No default:
            a builder that forgets it is a ``TypeError``.  Every period
            carries it (:attr:`RatePeriod.convention`).
    """

    origination_date: date
    original_principal: Decimal
    base_rate: Decimal
    term_months: int
    is_arm: bool
    arm_first_adjustment_months: int | None
    arm_adjustment_interval_months: int | None
    convention: InterestAccrualConventionEnum


def payment_number(origination_date: date, payment_date: date) -> int:
    """Return the scheduled-payment number (from origination) for a payment date.

    Payment N falls N whole calendar months after origination -- the first
    contractual payment, one month after origination, is payment 1.  Used
    to number the amortization schedule CONTINUOUSLY from origination so a
    mid-life loan's rows reflect total payments made (e.g. payment 90 for a
    loan in its 90th month) rather than the projected slice restarting at 1.
    It is every schedule row's ``month``, recorded or planned
    (:func:`app.services.balance_at.loan_schedule_rows`).

    It counts calendar MONTHS, so it numbers installment dates and nothing
    else: a payment due before the loan's first installment can fall in that
    installment's own month, and pays none.

    Args:
        origination_date: The loan's origination date.
        payment_date: The payment's date (true monthly due date).

    Returns:
        The 1-based payment number.  A payment dated in the origination
        month itself returns 0; callers display contractual schedules
        whose first row is one month after origination (payment 1).
    """
    return months_between(origination_date, payment_date)


def due_after_anchor(anchor_date: date, due_date: date) -> bool:
    """Return whether an installment due on *due_date* follows a balance assertion.

    THE post-anchor boundary, stated once: an installment due ON the date the
    balance was asserted is already inside that balance.  The forward loan
    plan applies it to every payment it would fold and every charge it would
    raise (``balance_at._plan``, ruling **R-R72**); the settled walk
    reproduces it STRUCTURALLY, resetting at each anchor after the day's
    payments (:func:`app.services.loan_ledger.replay_loan_events`).  The
    contract line keeps the same boundary in the calendar's
    own arithmetic rather than through this test: it starts at the first
    installment STRICTLY after the record's last event
    (:func:`app.services.installment_calendar.installment_after`, which sits
    below this module and cannot import it).  *The
    resolver's replay applied it through ``is_confirmed_payment_eligible``
    until plan step recurrence:R16-e deleted both (finding BAL-473, closed
    by that deletion).*

    Returns:
        ``True`` iff *due_date* is strictly after *anchor_date*.
    """
    return anchor_date < due_date


def period_for_date(periods: list[RatePeriod], target: date) -> RatePeriod:
    """Return the period whose half-open span contains ``target``.

    The latest period with ``start_date <= target``; the first period
    when ``target`` precedes it (a payment dated before origination is
    governed by the origination period).  It answers which rate is in
    EFFECT on a day; which period a payment due that day BILLS is
    :func:`period_billing`'s answer, the old one on the day a rate changes.

    Args:
        periods: Non-empty list from
            :func:`app.services.loan_ledger.build_rate_periods`.
        target: The date to locate.

    Returns:
        The governing :class:`RatePeriod`.

    Raises:
        ValueError: If ``periods`` is empty.
    """
    if not periods:
        raise ValueError("period_for_date requires a non-empty period list.")
    chosen = periods[0]
    for period in periods:
        if period.start_date <= target:
            chosen = period
        else:
            break
    return chosen


def period_billing(periods: list[RatePeriod], due: date) -> RatePeriod:
    """Return the period whose rate and level payment the installment due on *due* bills.

    The period in effect the day BEFORE *due* (:func:`period_for_date`), the
    last day of the month the installment covers: interest is paid in
    arrears, so an installment due on the very day a rate changes bills the
    old rate and the old payment, and the new ones start with the next
    installment (ruling **plan#4832**, plan step recurrence:R16-f).  Made-up
    figures, 6% at $2,398.20 a month going to 7% at $2,630.76 on Jan 1, due
    the 1st: Jan 1 bills $2,398.20 and Feb 1 the first $2,630.76.

    THE one answer for every tier that charges or prices an installment: the
    walk's charge (:func:`app.services.loan_ledger.contract_charges`), which
    the level payments are derived over too
    (:func:`app.services.loan_ledger.build_rate_periods`), and a derive-mode
    payment's cash (``cash_ledger._loan_installment``).  Until that ruling
    the charge and the cash took the new period on the change day while the
    derivation took the old one, so the two parted by an installment at each
    such change and the last payment made up the difference.

    Args:
        periods: Non-empty list from
            :func:`app.services.loan_ledger.build_rate_periods`.
        due: The installment's due date.

    Returns:
        The billing :class:`RatePeriod`; the first for an installment due on
        or before its start.

    Raises:
        ValueError: If ``periods`` is empty.
    """
    return period_for_date(periods, due - _ONE_DAY)
