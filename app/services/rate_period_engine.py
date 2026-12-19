"""
Shekel Budget App -- Rate-Period Amortization Engine

The model of a loan as an ordered sequence of fixed-rate periods: the
period record, the terms it is built from, the lookup of the period
governing a date, and the confirmed schedule row a period sizes.  No Flask,
no ``db`` -- the caller loads the data and passes plain values; every
function returns plain data.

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

The monetary rounding boundary is :func:`app.utils.money.round_money`
(2dp, ROUND_HALF_UP) -- the convention every hand-computed financial
test in this project assumes.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from app.enums import InterestAccrualConventionEnum
from app.services.amortization_engine import AmortizationRow
from app.utils.dates import months_between
from app.utils.money import round_money

ZERO_MONEY = Decimal("0.00")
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

    This is the same figure each confirmed row carries on its ``month``
    (:func:`confirmed_amortization_row`); exposing it lets the dashboard
    renumber the projected rows on the same scale, and the payoff composer
    count the contract's installments left from the one its line starts on.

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
    payoff composer's contract line keeps the same boundary in the calendar's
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


@dataclass(frozen=True)
class ConfirmedRowInputs:
    """The inputs that position and value ONE confirmed amortization row.

    The cohesive argument bundle of :func:`confirmed_amortization_row`: the real
    economics of one settled payment (its ACTUAL ``principal`` and ``interest``),
    the installment it pays (its ``installment`` and governing ``period``), the
    loan's ``origination_date`` that numbers the row, and the running
    ``remaining_balance`` owed after it that the caller's own walk produced.
    Bundled so the shared builder the posted reader and the walk view both call
    takes ONE argument rather than six positional values.

    Attributes:
        origination_date: The loan's origination date, numbering the row
            (:func:`payment_number`).
        installment: The contractual installment this payment PAYS -- the
            row's date and number, and the date the schedule prices its escrow
            on -- NOT its settled date, and not its own due date when that
            falls off the contractual day: a payment due Mar 10 on a loan due
            the 22nd is row ``#1 Feb 22`` of a loan from Jan 22 (ruling
            **R-R109**, the caller places it with
            :func:`~app.services.installment_calendar.installment_paid_by`).
            It was the payment's due date until that ruling.
        principal: The payment's REAL principal paid down (may be NEGATIVE for an
            underpayment, plan D5).
        interest: The payment's REAL accrued interest.
        period: The :class:`RatePeriod` governing the installment -- its
            ``period_pi`` sizes the extra split, its ``annual_rate`` tags the row.
        remaining_balance: The balance owed AFTER this payment, from the caller's
            running walk (already cent-quantized).
    """

    origination_date: date
    installment: date
    principal: Decimal
    interest: Decimal
    period: RatePeriod
    remaining_balance: Decimal


def confirmed_amortization_row(row: ConfirmedRowInputs) -> AmortizationRow:
    """Build a CONFIRMED history row from a payment's ACTUAL principal and interest.

    The ONE construction of a confirmed schedule row, shared by the two producers
    that read a loan's real payment history so they could not drift on HOW a
    payment's actual economics become a row: the posted-ledger reader
    ``confirmed_loan_history_rows`` and the walk-based confirmed view
    (:func:`app.services.balance_at.confirmed_view`, plan step E1c).  Both read the
    SAME split from the SAME walk (the posted legs are a projection of it, plan
    step E1a), so their rows were byte-identical -- and extracting the emitter is
    what made that equality STRUCTURAL rather than two copies that happened to
    match, which is what let plan step E1d-b DELETE the reader and leave the view
    as this builder's SOLE caller.  It stays a named emitter because the row's
    shaping (its P&I / extra split, its numbering, its rate) is a display contract
    worth stating once.

    It takes the payment's REAL principal and interest -- the CONTRACTUAL replay
    that wrote ``principal = period_pi - interest`` instead went at plan step
    recurrence:R16-e -- and splits its P&I against the governing period's
    contractual ``period_pi`` under the schedule-row invariant
    ``principal + interest == payment + extra_payment``: the excess above
    contractual is ``extra_payment`` (an off-schedule or extra payment), the rest
    the contractual-shaped ``payment``.  So the schedule table's totals need no
    per-row special-casing, and an underpayment (``principal < 0``, plan D5) or a
    payoff overpayment surfaces in the row rather than being clamped.

    Pure: plain data in, one row out.  The caller supplies the post-payment
    ``remaining_balance`` from its own running walk, because the running balance is
    the caller's -- the posted reader prefix-sums the linked-ledger nets, the walk
    view folds the source splits -- while THIS row-shaping is identical for both.

    Args:
        row: The :class:`ConfirmedRowInputs` positioning and valuing this row.

    Returns:
        The confirmed :class:`~app.services.amortization_engine.AmortizationRow`.
    """
    extra = max(row.principal + row.interest - row.period.period_pi, ZERO_MONEY)
    return AmortizationRow(
        month=payment_number(row.origination_date, row.installment),
        payment_date=row.installment,
        payment=round_money(row.principal + row.interest - extra),
        principal=row.principal,
        interest=row.interest,
        extra_payment=round_money(extra),
        remaining_balance=row.remaining_balance,
        is_confirmed=True,
        interest_rate=row.period.annual_rate,
    )
