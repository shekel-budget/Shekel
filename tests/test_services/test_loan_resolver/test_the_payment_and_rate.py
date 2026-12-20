"""The resolver's payment and rate: the ARM window held constant, recorded and derived recasts, a
true-up, a zero rate, and the frozen snapshot.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.services.amortization_engine import RateChangeRecord
from app.services.loan_ledger import resolve_periods
from app.services.loan_resolver import resolve_loan
from app.utils.dates import add_months

from ._helpers import (
    FakeLoanParams,
    FakeAnchorEvent,
    _arm_400k_params,
    _contract_installments,
    _rate_feed,
)


# -- C13-1 -- ARM payment constant across the fixed-rate window -------------


def test_arm_payment_constant_in_fixed_window():
    """C13-1: 5/5 ARM payment is byte-identical for every month in [0, 60).

    Hand-computed contractual payment for the 5/5 ARM at $400k/6%/
    360mo (per 05_symptoms.md:957-961):

        i = 0.06 / 12 = 0.005
        (1.005)^360 = 6.022575
        denom = 1 - (1.005)^(-360) = 1 - 0.166042 = 0.833958
        M* = 400000 * 0.005 / 0.833958 = $2,398.20

    Pre-fix, the engine's ARM scalar site re-amortized the frozen
    stored principal over a calendar-shrinking ``n``, so the
    displayed Monthly P&I drifted upward every month.  The
    resolver reads the payment off the governing rate period, which
    holds it constant for every ``as_of`` in the window
    (E-02 invariant; symptom #4 fix).
    """
    params = _arm_400k_params()
    expected = Decimal("2398.20")

    payments_observed = set()
    for month_offset in range(60):
        as_of = add_months(params.origination_date, month_offset)
        state = resolve_loan(
            resolve_periods(params, _rate_feed(params)), as_of,
        )
        payments_observed.add(state.monthly_payment)

    assert payments_observed == {expected}, (
        f"E-02 violation: payment varied across the fixed window: "
        f"{sorted(payments_observed)}"
    )


# -- C13-2 -- ARM no creep month 24 vs month 25 -----------------------------


def test_arm_no_creep_month_24_vs_25():
    """C13-2: Resolver payment at month 24 == month 25 (no creep).

    Pre-fix the engine returned $2,460.45 at month 24 and $2,463.28
    at month 25 (hand-recomputed in 05_symptoms.md:965-973 -- both
    differ from and exceed the correct constant $2,398.20).  The
    resolver returns one constant for every as_of in the window.
    """
    params = _arm_400k_params()

    state_24 = resolve_loan(
        resolve_periods(params, _rate_feed(params)),
        add_months(params.origination_date, 24),
    )
    state_25 = resolve_loan(
        resolve_periods(params, _rate_feed(params)),
        add_months(params.origination_date, 25),
    )

    # Byte-identical Decimal comparison (not numeric equality with
    # different scales).  The pre-fix values $2,460.45 / $2,463.28
    # both differed from $2,398.20 and from each other; we assert
    # the resolver pins them to the same correct value.
    assert state_24.monthly_payment == Decimal("2398.20")
    assert state_25.monthly_payment == Decimal("2398.20")
    assert state_24.monthly_payment == state_25.monthly_payment


# -- DH-#56 -- current_rate is the resolver-derived rate in effect today -----


def test_current_rate_is_rate_at_today_not_a_stored_scalar():
    """DH-#56: ``state.current_rate`` is the rate in effect on ``as_of``.

    A 5/5 ARM originated at 6% with a recorded adjustment to 7% effective at
    its first reset (month 60, 2031-01-01).  Inside the fixed-rate window the
    current rate is the 6% origination rate; after the reset it is the 7%
    rate now in effect.  This is the headline DH-#56 fix: the retired
    ``LoanParams.interest_rate`` mirror drifted to the LATEST recorded rate on
    every change (corrupting period 0 for a backdated / out-of-order change),
    whereas ``current_rate`` is resolved per-date from the rate-period series,
    so it always reports the rate actually in effect.

    Revert-proof: a single stored scalar cannot be BOTH 6% and 7%, so any
    regression that re-sourced ``current_rate`` from one column would fail
    one of the two assertions.
    """
    params = _arm_400k_params()  # 2026-01-01, 6%, 5/5 ARM
    reset = RateChangeRecord(
        effective_date=date(2031, 1, 1),  # month 60: the first ARM reset
        interest_rate=Decimal("0.07"),
        monthly_pi=None,
    )
    feed = _rate_feed(params, [reset])

    in_window = resolve_loan(
        resolve_periods(params, feed), date(2027, 1, 1),
    )
    assert in_window.current_rate == Decimal("0.06")

    after_reset = resolve_loan(
        resolve_periods(params, feed), date(2031, 6, 1),
    )
    assert after_reset.current_rate == Decimal("0.07")


# -- C13-7 -- rate change after window applied ------------------------------


def test_rate_change_after_window_applied():
    """C13-7 (re-pinned): post-adjustment ARM holds the period recast, constant.

    Re-pinned under the rate-period model (CLAUDE rule 5 exception; the
    developer chose to hold the ARM payment constant within each
    fixed-rate period).  The prior assertion pinned $2,830.61 -- the
    payment from re-amortizing the FROZEN original $400,000 over a
    calendar-shrinking term every month (the symptom-#4 creep).  That
    behavior is gone.

    Setup: 5/5 ARM, $400k / 6% / 360mo, origination 2026-01-01, first
    adjustment at month 60 (2031-01-01), rate change to 7% effective
    2031-01-01.  No confirmed payments.

    For any as_of inside the second period, the monthly payment is the
    period's level recast: amortize(the contractual balance at month 60,
    7%, 300).  A $400k/6%/360 loan paid on schedule sits at ~$372,217 at
    month 60, and amortize(~$372,217, 7%, 300) = $2,630.76.  Critically
    it is held CONSTANT for every as_of in the period -- no creep.
    """
    params = _arm_400k_params()
    rate_changes = [
        RateChangeRecord(
            effective_date=date(2031, 1, 1),
            interest_rate=Decimal("0.07"),
        ),
    ]

    feed = _rate_feed(params, rate_changes)
    state_feb = resolve_loan(
        resolve_periods(params, feed), date(2031, 2, 1),
    )
    state_later = resolve_loan(
        resolve_periods(params, feed), date(2033, 6, 1),
    )

    # Period recast of the reduced month-60 balance at 7% (NOT the old
    # $2,830.61 re-amortization of the frozen original principal).
    assert state_feb.monthly_payment == Decimal("2630.76")
    # Held constant across the period -- the anti-creep guarantee.
    assert state_feb.monthly_payment == state_later.monthly_payment


# -- C13-10 -- zero-rate loan -----------------------------------------------


def test_zero_rate_loan_payment_is_principal_over_n():
    """C13-10: Zero-rate loan returns payment = principal / n; no div-by-zero.

    A 0% loan amortizes as equal-principal payments with no
    interest accrual.  The engine's ``calculate_monthly_payment``
    handles the ``annual_rate <= 0`` branch as
    ``principal / remaining_months``.  The resolver must surface
    this without dividing by zero or producing a ``Decimal('NaN')``.

    Setup: $12,000 / 0% / 12 months.  Expected payment = $1,000.00.
    """
    params = FakeLoanParams(
        origination_date=date(2026, 1, 1),
        term_months=12,
        original_principal=Decimal("12000.00"),
        interest_rate=Decimal("0"),
        payment_day=1,
    )

    periods = resolve_periods(params, _rate_feed(params))
    state = resolve_loan(periods, date(2026, 2, 1))

    assert state.monthly_payment == Decimal("1000.00")
    # The contract line's first installment, Feb 1: no interest at 0%, so the
    # whole 1,000.00 is principal, leaving 12,000.00 - 1,000.00 = 11,000.00.
    # (``state.schedule[0]`` until plan step recurrence:R16-f.)
    first = _contract_installments(
        params, _rate_feed(params), date(2026, 2, 1),
    )[0]
    assert (first.due_date, first.interest, first.principal) == (
        date(2026, 2, 1), Decimal("0.00"), Decimal("1000.00"),
    )
    assert first.balance_after == Decimal("11000.00")


def test_loan_state_is_frozen():
    """LoanState is a frozen dataclass; consumers cannot mutate the snapshot.

    The resolver returns a snapshot the caller renders; mutating
    fields between consumers would silently produce divergent
    surfaces (the bug E-18 exists to prevent).  ``frozen=True``
    on the dataclass enforces this at runtime.
    """
    params = _arm_400k_params()
    state = resolve_loan(
        resolve_periods(params, _rate_feed(params)),
        date(2026, 6, 1),
    )

    with pytest.raises(AttributeError):
        # Type-checked at runtime by @dataclass(frozen=True).
        state.monthly_payment = Decimal("0")  # type: ignore[misc]


def test_arm_trueup_does_not_change_payment():
    """A balance true-up corrects the balance only -- the payment is unchanged.

    Re-pinned under the decided "balance-only true-up" behavior (CLAUDE
    rule 5 exception; developer decision).  The prior test asserted a
    true-up BORN a new constant payment ($2,337.47, from re-amortizing
    the trued-up $380,000); that coupling is exactly what made the
    displayed payment wander every time the user corrected the balance,
    and it is gone.  The monthly P&I is the current rate period's
    contractual level payment, independent of the anchor balance: since
    plan task plan#4165 the resolver takes no assertion at all
    (it takes the loan's rate periods alone), so no true-up can
    reach it, and what the true-up moves is the contract line it starts.

    Setup: 5/5 ARM, $400k/6%/360mo, origination 2026-01-01.  A
    user_trueup at 2028-01-01 (month 24) sets the balance to $380,000.
    The origination-period P&I is amortize($400,000, 6%, 360) =
    $2,398.20 and stays that for every in-period as_of; only the
    balance reflects the true-up.
    """
    params = _arm_400k_params()
    trueup_anchor = FakeAnchorEvent(
        anchor_date=date(2028, 1, 1),
        anchor_balance=Decimal("380000.00"),
    )

    # Resolve at two as_of dates past the trueup.
    periods = resolve_periods(params, _rate_feed(params))
    state_a = resolve_loan(periods, date(2028, 6, 1))
    state_b = resolve_loan(periods, date(2030, 6, 1))

    # Payment unchanged by the true-up: the origination-period level P&I.
    assert state_a.monthly_payment == Decimal("2398.20")
    assert state_a.monthly_payment == state_b.monthly_payment
    # The true-up DID move the balance: the contract line starts after it,
    # so Feb 1 2028's interest is round(380000.00 x 0.005) = 1,900.00
    # (``state_a.schedule[0]`` until plan step recurrence:R16-f).
    first = _contract_installments(
        params, _rate_feed(params), date(2028, 6, 1), (trueup_anchor,),
    )[0]
    assert (first.due_date, first.interest) == (
        date(2028, 2, 1), Decimal("1900.00"),
    )


def test_arm_second_period_uses_recorded_recast_held_constant():
    """A 5/5 ARM's second fixed period uses its recorded recast, held constant.

    Exercises ``arm_adjustment_interval_months`` (now load-bearing) and
    the recorded-recast path end to end through ``resolve_loan``: the
    lender's stated P&I at the adjustment is held flat for the whole
    period, and the origination period is unaffected.  This is the
    production shape for a mid-life 5/5 ARM whose current P&I was
    recorded at setup.

    Setup: 5/5 ARM, $400k/6%/360mo, origination 2026-01-01, first
    adjustment at month 60 then every 60 (interval).  At 2031-01-01 the
    rate adjusts to 7% with a recorded recast P&I of $2,500.00.  No
    confirmed payments.  The second period is [2031-01-01, 2036-01-01).
    """
    params = FakeLoanParams(
        origination_date=date(2026, 1, 1),
        term_months=360,
        original_principal=Decimal("400000.00"),
        interest_rate=Decimal("0.06"),
        payment_day=1,
        is_arm=True,
        arm_first_adjustment_months=60,
        arm_adjustment_interval_months=60,
    )
    rate_changes = [
        RateChangeRecord(
            effective_date=date(2031, 1, 1),
            interest_rate=Decimal("0.07"),
            monthly_pi=Decimal("2500.00"),
        ),
    ]

    feed = _rate_feed(params, rate_changes)

    # Two as_of dates inside the second period -> the recorded recast,
    # held constant (no month-to-month re-amortization).
    state_early = resolve_loan(
        resolve_periods(params, feed), date(2032, 6, 1),
    )
    state_late = resolve_loan(
        resolve_periods(params, feed), date(2035, 6, 1),
    )
    assert state_early.monthly_payment == Decimal("2500.00")
    assert state_early.monthly_payment == state_late.monthly_payment

    # DH-#25: the contract agrees with the card.  Every installment due
    # after the adjustment, through the one due on the next boundary
    # (ruling plan#4832: an installment due on the day a rate changes bills
    # the old period), bills the recorded $2,500.00 at 7% -- this was the
    # uncovered assertion that let the card ($2,500.00) and the schedule
    # ($2,582.13, re-amortized) silently diverge (DH-#1); proven to fail
    # against the pre-SSOT engine.  Installments past the third boundary
    # (2036-01-01, a later derived recast) are exempt.  It read
    # ``state_early.schedule``'s projected rows until plan step
    # recurrence:R16-f; the contract line is the one replay's.
    contract = _contract_installments(params, feed, date(2032, 6, 1))
    second_period = [
        outcome for outcome in contract
        if date(2031, 1, 1) < outcome.due_date <= date(2036, 1, 1)
    ]
    assert len(second_period) == 60, "the contract must bill the second period"
    for outcome in second_period:
        assert outcome.cash == Decimal("2500.00"), (
            f"{outcome.due_date}: the contract bills {outcome.cash}, the "
            f"card shows the recorded 2500.00"
        )
        assert outcome.period.annual_rate == Decimal("0.07")
    # And the installments before the recast bill the ORIGINATION period's
    # P&I (each installment at its own period's terms, not the as_of
    # period's).
    first_period = [
        outcome for outcome in contract
        if outcome.due_date <= date(2031, 1, 1)
    ]
    assert len(first_period) == 60
    for outcome in first_period:
        assert outcome.cash == Decimal("2398.20")

    # The origination period is unaffected: still the contractual P&I.
    state_p0 = resolve_loan(
        resolve_periods(params, feed), date(2028, 1, 1),
    )
    assert state_p0.monthly_payment == Decimal("2398.20")


def test_future_recorded_recast_notice_honored_in_schedule():
    """DH-#1 state A: an advance adjustment notice governs forward rows.

    ARM lenders send the rate-adjustment notice 60-120 days BEFORE the
    new payment takes effect, stating the exact new P&I -- entering it
    in advance is the natural ``add_rate_change`` workflow (the route
    accepts any post-origination ``effective_date``).  The schedule's
    rows past the future recast must pay the recorded figure, while the
    card (today, pre-recast) keeps the current period's P&I.  The
    pre-SSOT engine re-amortized $2,622.20 here from its own balance.

    Setup: the 5/5 ARM at $400k/6%/360 from 2026-01-01; a true-up
    anchor 2030-11-01 at $372,000; notice recorded for 2031-01-01 ->
    7% with monthly_pi $2,500.00; as_of 2030-11-15 (recast in the
    future).
    """
    params = _arm_400k_params()
    anchor = FakeAnchorEvent(
        anchor_date=date(2030, 11, 1),
        anchor_balance=Decimal("372000.00"),
    )
    feed = _rate_feed(params, [
        RateChangeRecord(
            effective_date=date(2031, 1, 1),
            interest_rate=Decimal("0.07"),
            monthly_pi=Decimal("2500.00"),
        ),
    ])
    state = resolve_loan(
        resolve_periods(params, feed), date(2030, 11, 15),
    )

    # Card today: still the origination period's contractual P&I.
    assert state.monthly_payment == Decimal("2398.20")

    # The contract's installments past the recast bill the notice's recorded
    # figure (the closing installment exempt); it read ``state.schedule``
    # until plan step recurrence:R16-f.
    contract = _contract_installments(
        params, feed, date(2030, 11, 15), (anchor,),
    )
    post_recast = [
        outcome for outcome in contract
        if outcome.due_date > date(2031, 1, 1)
    ]
    assert post_recast, "the contract must reach the recast"
    for outcome in post_recast[:-1]:
        assert outcome.cash == Decimal("2500.00"), (
            f"{outcome.due_date}: billed {outcome.cash}, the notice "
            f"recorded 2500.00"
        )
    # The installments through the recast day keep the current contractual:
    # the one due that day covers the month before it (ruling plan#4832).
    pre_recast = [
        outcome for outcome in contract
        if outcome.due_date <= date(2031, 1, 1)
    ]
    assert [outcome.due_date for outcome in pre_recast] == [
        date(2030, 12, 1), date(2031, 1, 1),
    ]
    assert all(
        outcome.cash == Decimal("2398.20") for outcome in pre_recast
    )


def test_stale_anchor_derived_recast_schedule_matches_card():
    """DH-#1 state C: card == schedule for a DERIVED recast, stale anchor.

    With no recorded ``monthly_pi``, both the card and the schedule
    must read the rate-period engine's derived level payment.  Under
    the pre-SSOT engine the projection started at the origination
    anchor with the as_of period's payment and re-amortized at the
    boundary from its own walked balance -- card $2,630.76 vs schedule
    $2,517.60.  Now the schedule's post-recast rows equal the card by
    construction.

    Setup: the 5/5 ARM at $400k/6%/360 anchored at origination (the
    exact anchor ``create_params`` writes for every new loan), rate
    change 2031-01-01 -> 7% with NO recorded P&I, no confirmed
    payments, as_of 2032-06-01.
    """
    params = _arm_400k_params()
    feed = _rate_feed(params, [
        RateChangeRecord(
            effective_date=date(2031, 1, 1),
            interest_rate=Decimal("0.07"),
            monthly_pi=None,
        ),
    ])
    state = resolve_loan(
        resolve_periods(params, feed), date(2032, 6, 1),
    )

    # Hand arithmetic: the derived second-period P&I amortizes the
    # CONTRACTUAL balance at the boundary over the remaining 300
    # months at 7% -- the value period_for_date gives the card.
    assert state.monthly_payment == Decimal("2630.76")

    # The contract's installments past the recast bill the card's figure
    # (the closing installment exempt); it read ``state.schedule`` until
    # plan step recurrence:R16-f.
    contract = _contract_installments(params, feed, date(2032, 6, 1))
    post_recast = [
        outcome for outcome in contract
        if outcome.due_date > date(2031, 1, 1)
    ]
    assert post_recast
    for outcome in post_recast[:-1]:
        assert outcome.cash == state.monthly_payment, (
            f"{outcome.due_date}: the contract bills {outcome.cash}, the "
            f"card shows {state.monthly_payment}"
        )
    # The installments through the recast day bill the origination period's
    # P&I (ruling plan#4832).
    pre_recast = [
        outcome for outcome in contract
        if outcome.due_date <= date(2031, 1, 1)
    ]
    assert len(pre_recast) == 60
    assert all(
        outcome.cash == Decimal("2398.20") for outcome in pre_recast
    )


# -- The derived payment reads the contract's own walk (plan task plan#4003) --


@pytest.mark.parametrize(("payment_day", "steps", "installments", "last_bill"), [
    pytest.param(
        1, [("2031-01-01", "0.07"), ("2036-01-01", "0.08")],
        [(60, "2398.20"), (60, "2630.76"), (239, "2838.22")], "2837.41",
        id="each-change-on-a-due-day",
    ),
    pytest.param(
        22, [("2031-01-01", "0.07")],
        [(59, "2398.20"), (300, "2631.30")], "2634.67",
        id="a-change-before-the-months-due-day",
    ),
])
def test_a_derived_recast_amortizes_exactly_the_installments_it_bills(
    payment_day, steps, installments, last_bill,
):
    """Each derived payment is worked out from the balance its first installment finds.

    $400,000.00 at 6% over 360 months from 2026-01-01, interest and balance
    rounded to the cent each month, worked by plain arithmetic outside the
    app (M = P * i / (1 - (1 + i)^-n), i = rate / 12):

    Due the 1st, each change on a due day, which bills the old rate (ruling
    plan#4832):
      60 installments at M(400,000.00, 6%, 360)     = 2,398.20 -> 372,217.58
      60 installments at M(372,217.58, 7%, 300)     = 2,630.76 -> 339,321.24
      239 installments at M(339,321.24, 8%, 240)    = 2,838.22, and the last
      closes the loan at 2,837.41.  Until that ruling the change days'
      installments billed the new period in the walk and the old one in the
      derivation, and the last bill made up the difference: 3,757.24.

    Due the 22nd, the change on the 1st: 59 installments are behind it, not
    the 60 months between the dates, so 301 are left:
      59 installments at 2,398.20                   -> 372,752.02
      300 installments at M(372,752.02, 7%, 301)    = 2,631.30, the last
      2,634.67.  Counted as months (372,217.58 over 300) it was 2,630.76.
    """
    params = FakeLoanParams(
        origination_date=date(2026, 1, 1),
        term_months=360,
        original_principal=Decimal("400000.00"),
        interest_rate=Decimal("0.06"),
        payment_day=payment_day,
    )
    feed = _rate_feed(params, [
        RateChangeRecord(
            effective_date=date.fromisoformat(effective),
            interest_rate=Decimal(rate), monthly_pi=None,
        )
        for effective, rate in steps
    ])

    contract = _contract_installments(params, feed, date(2026, 1, 1))

    assert len(contract) == 360
    assert [outcome.cash for outcome in contract[:-1]] == [
        Decimal(level) for count, level in installments for _ in range(count)
    ]
    assert contract[-1].cash == Decimal(last_bill)
    assert contract[-1].balance_after == Decimal("0.00")
    # The card's payment for each period is the one its installments bill.
    assert [period.period_pi for period in resolve_periods(params, feed)] == [
        Decimal(level) for _count, level in installments
    ]
