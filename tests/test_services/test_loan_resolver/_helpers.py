"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_services/test_loan_resolver.py``, moved verbatim by ``tools/split``, and the
contract line a duck-typed loan bills (plan step recurrence:R16-f).
"""

import pathlib
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal

from app import ref_cache
from app.enums import InterestAccrualConventionEnum
from app.services import loan_resolver
from app.services.amortization_engine import RateChangeRecord
# Pylint: ``shekel-private-module-import`` -- the seam publishes the contract
# line's projections alone, for a stored loan
# (``balance_at.loan_contract_installments``); these tests' loans are
# duck-typed params with no row, so their contract is read off the seam
# module that composes it, as ``test_the_contract_line`` does.
# pylint: disable-next=shekel-private-module-import
from app.services.balance_at._loan_stream import contract_line
from app.services.loan_ledger import (
    LoanCalendar,
    LoanEventStream,
    LoanResetEvent,
    PaymentOutcome,
    with_contract_charges,
)


def _loan_resolver_package_source() -> str:
    """Concatenated source of every module in the ``loan_resolver`` package.

    The E-18 resolver was split into the ``app/services/loan_resolver/``
    package (Phase-3 pylint cleanup), so ``inspect.getsource(loan_resolver)``
    now returns only ``__init__.py``.  The purity / rounding / no-engine
    source guards must scan every sub-module where the resolver's code
    actually lives, so they read the package directory directly.
    """
    package_dir = pathlib.Path(loan_resolver.__file__).parent
    return "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(package_dir.glob("*.py"))
    )


# -- Duck-typed fixtures ----------------------------------------------------


@dataclass
class FakeLoanParams:
    """Minimal duck-type for LoanParams.

    The resolver reads only the listed attributes; this avoids a
    DB-bound LoanParams instance and keeps the tests pure.
    """

    origination_date: date
    term_months: int
    original_principal: Decimal
    interest_rate: Decimal
    payment_day: int
    is_arm: bool = False
    arm_first_adjustment_months: int | None = None
    arm_adjustment_interval_months: int | None = None
    # A real row's NOT NULL column (plan step recurrence:R16-d); every loan
    # holds the list's one member, so the fake states it rather than each test.
    interest_accrual_convention_id: int = field(
        default_factory=lambda: ref_cache.interest_accrual_convention_id(
            InterestAccrualConventionEnum.MONTHLY_1_12,
        ),
    )


@dataclass
class FakeAnchorEvent:
    """Minimal duck-type for a :class:`LoanAnchorFact`.

    Carries the three terms of the resolver's chronology key
    (:func:`app.services.loan_resolver.select_latest_anchor`).  ``created_at``
    and ``event_id`` both default to a deterministic value so the latest-anchor
    pick is stable in every test that does not care about a tie; a test that
    DOES construct one sets them explicitly.
    """

    anchor_date: date
    anchor_balance: Decimal
    created_at: datetime = field(
        default_factory=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc)
    )
    event_id: int = 0


def _arm_400k_params() -> FakeLoanParams:
    """Return a 5/5 ARM at $400k / 6% / 360 months from 2026-01-01.

    Matches the 05_symptoms.md Symptom #4 worked example exactly so
    the hand-computed constant payment of $2,398.20 ties out.
    """
    return FakeLoanParams(
        origination_date=date(2026, 1, 1),
        term_months=360,
        original_principal=Decimal("400000.00"),
        interest_rate=Decimal("0.06"),
        payment_day=1,
        is_arm=True,
        arm_first_adjustment_months=60,
    )


def _origination_anchor(
    params: FakeLoanParams, balance: Decimal | None = None,
) -> FakeAnchorEvent:
    """Return the origination anchor Commit 12 backfilled for *params*."""
    return FakeAnchorEvent(
        anchor_date=params.origination_date,
        anchor_balance=balance or params.original_principal,
    )


def _origination_rate_change(params: FakeLoanParams) -> RateChangeRecord:
    """Return the origination (period-0) ``RateChangeRecord`` for *params*.

    DH-#56 retired ``LoanParams.interest_rate``; the resolver now derives a
    loan's base / period-0 rate from the earliest entry in its rate-change
    feed -- the origination :class:`RateHistory` row every loan carries
    (effective at ``origination_date``).  These resolver tests build
    duck-typed :class:`FakeLoanParams` rather than DB-bound ORM rows, so the
    in-memory analogue of that origination row is a
    :class:`RateChangeRecord` effective at ``origination_date`` carrying the
    params' ``interest_rate``.  ``_origination_rate`` raises ``ValueError``
    on an empty feed, so every ``resolve_loan`` / ``compute_payoff_scenarios``
    call must include this record.  The rate value is unchanged from the
    retired column, so every hand-computed expectation stays byte-identical.
    """
    return RateChangeRecord(
        effective_date=params.origination_date,
        interest_rate=params.interest_rate,
        monthly_pi=None,
    )


def _rate_feed(
    params: FakeLoanParams,
    rate_changes: list[RateChangeRecord] | None = None,
) -> list[RateChangeRecord]:
    """Return the loan's full rate-change feed including the origination rate.

    Prepends the origination (period-0) :class:`RateChangeRecord` (see
    :func:`_origination_rate_change`) to any later ARM ``rate_changes`` the
    test supplies.  When the test passes no later changes the feed is just
    the origination rate -- enough for the resolver to resolve period 0.
    The origination rate equals the retired ``LoanParams.interest_rate``, so
    period 0 (and every downstream expectation) is byte-identical.
    """
    feed = [_origination_rate_change(params)]
    if rate_changes:
        feed.extend(rate_changes)
    return feed


def _contract_installments(
    params: FakeLoanParams,
    rate_changes: list[RateChangeRecord],
    as_of: date,
    true_ups: tuple[FakeAnchorEvent, ...] = (),
) -> list[PaymentOutcome]:
    """The installments *params*' contract still bills, read on *as_of*: the contract line's.

    The loan's record is its opening at the amount lent on the origination
    day and each of *true_ups*, with no payment, so every installment after
    the latest of them is billed at its period's level P&I (escrowing
    nothing) and the term's last closes the loan
    (``balance_at._loan_stream.contract_line``).  The calendar is the
    loan's terms over its full rate-period set
    (:func:`~app.services.loan_resolver.resolve_periods` over
    *rate_changes*), the set :func:`~app.services.loan_resolver.resolve_loan`
    reads the card's payment off, so the two read one statement of each
    period's P&I.  *These tests read that contract off
    ``LoanState.schedule`` until plan step recurrence:R16-f deleted it.*
    """
    calendar = LoanCalendar(
        origination_date=params.origination_date,
        payment_day=params.payment_day,
        term_months=params.term_months,
        original_principal=params.original_principal,
        periods=loan_resolver.resolve_periods(params, rate_changes),
        escrow_lines=(),
    )
    facts = with_contract_charges(
        LoanEventStream(
            charges=(),
            payments=(),
            resets=[
                LoanResetEvent(
                    on_date=params.origination_date,
                    balance=params.original_principal, source=None,
                    is_opening=True, is_tracking_start=False,
                ),
                *(
                    LoanResetEvent(
                        on_date=anchor.anchor_date,
                        balance=anchor.anchor_balance, source=None,
                        is_opening=False, is_tracking_start=False,
                    )
                    for anchor in true_ups
                ),
            ],
        ),
        calendar,
    )
    return contract_line(facts, as_of).projected_splits
