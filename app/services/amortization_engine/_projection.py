"""Amortization primitives: the loan value records and the level-payment formula.

What the amortization engine holds since plan step recurrence:R16-f (ruling
**R-R53**): the transport record of a loan's rate history
(:class:`RateChangeRecord`), one row of a loan's schedule table
(:class:`AmortizationRow`), the pay-off-sooner lever's metrics
(:class:`AmortizationSummary`) and the standard payment formula
(:func:`calculate_monthly_payment`, the level P&I a rate period amortizes
over its months left).  Pure functions and frozen-or-plain value records, no
database access -- operates only on values passed in.

*It held the contract's forward projection too, ``project_forward``, with its
terms feed (``PeriodTerms``, mapped from the rate-period engine's periods by the
loan resolver's ``engine_terms``), its starting state (``ProjectionInputs``),
its terms selection (``_governing_terms``) and its closing rule
(``_apply_contractual_payment``'s ``is_last_month``), until plan step
recurrence:R16-f deleted them: a loan's contract is the one replay with the
contract's cash (:func:`app.services.loan_ledger.contract_projections`), which
charges, allocates and closes it by the replay's own rules.  The
schedule-slot helpers (``schedule_dates``, ``slotted_dates``) lived here until
plan task plan#3389 deleted them with the payment-dates chain they served (plan
step recurrence:R16-e).*

They are re-exported flat from the package ``__init__`` so consumers
keep importing from ``app.services.amortization_engine`` unchanged.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.utils.money import MONTHS_PER_YEAR, round_money


@dataclass(frozen=True)
class RateChangeRecord:
    """A historical or scheduled rate change applied to an ARM loan.

    The transport record for a loan's rate history (one per
    ``RateHistory`` row): the rate-period builder consumes the list to
    place period boundaries and resolve each period's rate and recorded
    P&I (:func:`~app.services.loan_ledger.build_rate_periods`),
    and the loan's walk charges each installment under the period it
    falls in (:attr:`app.services.loan_ledger.AccrualCharge.period`).
    *The resulting periods fed the contract's forward projection too, as
    its ``PeriodTerms``, until plan step recurrence:R16-f deleted it.*

    Attributes:
        effective_date: The date the new rate takes effect.
        interest_rate: The new annual interest rate as a Decimal
            (e.g., Decimal("0.065") for 6.5%).  Must be >= 0.
        monthly_pi: Optional recorded recast P&I (principal + interest,
            no escrow) the lender set when this rate took effect.  The
            rate-period builder holds it constant for the period this
            change begins; ``None`` means that period's P&I is derived
            by amortization instead.  Must be > 0 when present.
    """

    effective_date: date
    interest_rate: Decimal
    monthly_pi: Decimal | None = None

    def __post_init__(self):
        """Validate rate change record fields at construction time.

        Catches invalid data immediately rather than producing wrong
        results deep in the schedule loop.

        Raises:
            TypeError: If effective_date is not a date or interest_rate
                is not a Decimal.
            ValueError: If interest_rate is negative.
        """
        if not isinstance(self.effective_date, date):
            raise TypeError(
                f"effective_date must be a date, "
                f"got {type(self.effective_date).__name__}"
            )
        if not isinstance(self.interest_rate, Decimal):
            raise TypeError(
                f"interest_rate must be a Decimal, "
                f"got {type(self.interest_rate).__name__}"
            )
        if self.interest_rate < 0:
            raise ValueError(
                f"interest_rate must be >= 0, got {self.interest_rate}"
            )
        if self.monthly_pi is not None:
            if not isinstance(self.monthly_pi, Decimal):
                raise TypeError(
                    f"monthly_pi must be a Decimal or None, "
                    f"got {type(self.monthly_pi).__name__}"
                )
            if self.monthly_pi <= 0:
                raise ValueError(
                    f"monthly_pi must be > 0 when present, got {self.monthly_pi}"
                )


@dataclass
class AmortizationRow:  # pylint: disable=too-many-instance-attributes
    """One row of a loan's schedule table: one installment's payments.

    Built in one place, off the loan's walk
    (:func:`app.services.balance_at.loan_schedule_rows`), for a recorded
    payment and for what the plan pays toward an installment alike, so every
    field is set on every row.  ``is_confirmed`` tells the two apart.
    ``month`` is the installment's number from origination, the table's "#"
    column; ``payment_date`` the installment itself, not the day the money
    moved; ``escrow`` what the payments impounded, which the row holds since
    plan step recurrence:R16-f (finding **REC-551**: the schedule page looked
    it up by the row's date until then).  ``principal + interest ==
    payment + extra_payment``, and with ``escrow`` beside them they are the
    cash that moved, less a payoff's refund.

    Pylint: ``too-many-instance-attributes`` (10/7) -- suppressed
    because this is a cohesive value record -- one amortization-table
    row -- and every field is an irreducible column of that row;
    splitting it would fragment a single domain concept and break every
    consumer for no design gain.
    """

    month: int
    payment_date: date
    payment: Decimal
    principal: Decimal
    interest: Decimal
    escrow: Decimal
    extra_payment: Decimal
    remaining_balance: Decimal
    is_confirmed: bool
    interest_rate: Decimal


@dataclass
class AmortizationSummary:
    """The pay-off-sooner lever's metrics: the plan as it stands vs with an extra.

    Filled from the balance seam's fold since plan step R7d-g-3 (ruling
    **R-R88**; ``routes/loan/calculators._build_payoff_summary``).  A fold
    that never reaches zero has no payoff date, so both dates are optional,
    and so are the two savings -- a difference against a trajectory summed
    to the plan's horizon rather than to a payoff is not a saving -- and
    the partial says so.
    """
    monthly_payment: Decimal
    total_interest: Decimal
    payoff_date: date | None
    total_interest_with_extra: Decimal
    payoff_date_with_extra: date | None
    months_saved: int | None
    interest_saved: Decimal | None


def calculate_monthly_payment(
    principal: Decimal,
    annual_rate: Decimal,
    remaining_months: int,
) -> Decimal:
    """Standard amortization formula: M = P * [r(1+r)^n] / [(1+r)^n - 1].

    Returns $0 if principal <= 0 or remaining_months <= 0.
    For zero-rate loans, returns principal / remaining_months.
    """
    if principal <= 0 or remaining_months <= 0:
        return Decimal("0.00")

    if annual_rate <= 0:
        return round_money(principal / remaining_months)

    monthly_rate = annual_rate / MONTHS_PER_YEAR
    factor = (1 + monthly_rate) ** remaining_months
    payment = principal * (monthly_rate * factor) / (factor - 1)
    return round_money(payment)
