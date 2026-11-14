"""The payoff composer: its contractual schedule, the anchor it seeds from, the confirmed view it
reads, and the settled day it cuts on.
"""

import inspect
import io
import tokenize
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.services import loan_resolver
from app.services.loan_resolver import (
    ConfirmedLedgerView,
    LoanInputs,
    compute_payoff_scenarios,
    resolve_loan,
)
from app.utils.money import round_money

from ._helpers import (
    FakeLoanParams,
    FakeAnchorEvent,
    _arm_400k_params,
    _origination_anchor,
    _rate_feed,
)


# -- C13-11 -- payoff date and total_interest -------------------------------


def test_payoff_date_and_total_interest():
    """C13-11 (re-pinned at C6): hand-computable payoff date and total interest.

    Setup: small fixed-rate loan $10,000 / 6% / 12 months from
    2026-01-01.  Contractual payment =
    amortize(10000, 0.06, 12) = $860.66 (HALF_UP from the exact
    $860.6643...).

    Hand-computed schedule (per-row interest is
    ``balance * 0.005`` quantized HALF_UP, principal is
    ``860.66 - interest`` in rows 1-11, balance reduced accordingly):

        r1  i=50.00 p=810.66 bal=9189.34
        r2  i=45.95 p=814.71 bal=8374.63
        r3  i=41.87 p=818.79 bal=7555.84
        r4  i=37.78 p=822.88 bal=6732.96
        r5  i=33.66 p=827.00 bal=5905.96
        r6  i=29.53 p=831.13 bal=5074.83
        r7  i=25.37 p=835.29 bal=4239.54
        r8  i=21.20 p=839.46 bal=3400.08
        r9  i=17.00 p=843.66 bal=2556.42
        r10 i=12.78 p=847.88 bal=1708.54
        r11 i= 8.54 p=852.12 bal= 856.42
        r12 i= 4.28 p=856.42 bal=   0.00  (final row absorbs residue)

    Twelve rows ending 2027-01-01.  Total interest = $327.96
    (sum of rows 1-12; cross-check: also equals the sum the
    pre-C6 engine produced because the pre-C6 13-row schedule had
    interest=$0.00 on its phantom $0.04 residue row, so the total
    is unchanged).

    Re-pinning context (per
    ``remediation_follow_up_common.md`` Apply-rule 4): the pre-C6
    ``generate_schedule`` produced a 13-row schedule ending
    2027-02-01 with row 13 being a phantom payment=$0.04 row
    that absorbed sub-penny residue left by rounding the
    contractual payment to two places.  That residue row was a
    math artifact of ``generate_schedule``'s ``max_months =
    remaining_months + term_months`` slack; it was never user-
    facing-correct (a 12-month loan does not "pay off in month
    13").  ``project_forward`` (Commit 2 primitive; used here via
    ``compute_payoff_scenarios`` in :func:`resolve_loan` after
    Commit 6) forces ``is_final = month_num == remaining_months``
    on the final scheduled month so the last row absorbs residue
    into a slightly larger final payment ($860.70 = $856.42
    principal + $4.28 interest).  This matches real-lender
    practice (the final scheduled payment fully retires the loan
    within the contractual term).  See
    ``docs/plans/2026-05-21-amortization-engine-split-implementation.md``
    Section 9 Commit 6 for the architectural finding.
    """
    params = FakeLoanParams(
        origination_date=date(2026, 1, 1),
        term_months=12,
        original_principal=Decimal("10000.00"),
        interest_rate=Decimal("0.06"),
        payment_day=1,
    )
    anchor = _origination_anchor(params)

    state = resolve_loan(
        LoanInputs(params, [anchor], _rate_feed(params)),
        date(2026, 2, 1),
    )

    # The schedule's last row IS the contractual payoff (the resolver no longer
    # publishes a payoff_date field -- plan C8d moved the payoff to the balance
    # seam's fold-to-zero; this pins the SCHEDULE, which is what this test is
    # about).
    assert state.schedule[-1].payment_date == date(2027, 1, 1)
    assert state.total_interest == Decimal("327.96")
    # Twelve rows: the final row absorbs residue into the
    # contractual term rather than emitting a phantom 13th row.
    assert len(state.schedule) == 12
    assert state.schedule[-1].remaining_balance == Decimal("0.00")


# -- Defensive coverage beyond the plan's enumerated cases ------------------


def test_empty_anchor_events_raises_value_error():
    """The anchor-fact guarantee is structural: empty raises loud.

    A configured loan's origination anchor is SYNTHESIZED from its
    immutable params (``loan_loaders.load_loan_anchor_facts``), so an
    empty anchor list means the caller bypassed the shared loader;
    silently producing a "no anchor, project from origination" answer
    would mask the bug.  The resolver raises ValueError to surface it.
    """
    params = _arm_400k_params()
    with pytest.raises(ValueError, match="at least one anchor fact"):
        resolve_loan(
            LoanInputs(params, [], _rate_feed(params)),
            date(2026, 6, 1),
        )


def test_latest_anchor_breaks_tie_by_created_at():
    """Two anchors on the same date: latest created_at wins.

    Mirrors the ORM ``backref(order_by="anchor_date DESC, created_at DESC")``
    so a same-day correction (operator typed the wrong number, hit
    save, fixed it, saved again -- both with the same anchor_date)
    deterministically prefers the later row.
    """
    params = FakeLoanParams(
        origination_date=date(2026, 1, 1),
        term_months=360,
        original_principal=Decimal("300000.00"),
        interest_rate=Decimal("0.06"),
        payment_day=1,
    )
    earlier = FakeAnchorEvent(
        anchor_date=date(2026, 6, 1),
        anchor_balance=Decimal("280000.00"),
        created_at=datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc),
    )
    later = FakeAnchorEvent(
        anchor_date=date(2026, 6, 1),
        anchor_balance=Decimal("275000.00"),
        created_at=datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
                   + timedelta(seconds=5),
    )

    inputs = LoanInputs(params, [earlier, later], _rate_feed(params))

    # The later-created anchor governs, and the contract line (no view)
    # seeds from its balance: Jul 1's interest is round(275000.00 x 0.005)
    # = 1,375.00, where the earlier one's would be 1,400.00.
    assert loan_resolver.select_latest_anchor(inputs.anchor_events) is later
    first = compute_payoff_scenarios(loan_inputs=inputs).original_forward[0]
    assert (first.payment_date, first.interest) == (
        date(2026, 7, 1), Decimal("1375.00"),
    )


# -- TestComputePayoffScenarios (Commit 3, C3-1..C3-15) ---------------------
#
# The composer is the load-bearing fix for the architectural defect
# described in
# ``docs/plans/2026-05-21-amortization-engine-split-replay-projection.md``:
# replay of confirmed history and projection of the future are split
# into two primitives, and the composer is the single producer that
# every Payoff Calculator surface reads through.  Chart series and
# summary metrics derive from one return value, so they cannot
# diverge.
#
# C3-10 is the originally-reported-bug regression lock.  The
# reproduction has a multi-month temporal gap between origination
# (2024-01-01) and the first confirmed payment (2026-01-01); this is
# the input shape that surfaces the "extra applied to ghost
# historical months" defect that
# ``tests/test_services/test_amortization_engine.py::TestPaymentAwareSchedule``
# could never catch (it set ORIGINATION = first confirmed payment's
# month, eliminating the gap).  Every test in this class deliberately
# preserves a gap unless the test name says otherwise.


def _fixed_rate_300k_params() -> FakeLoanParams:
    """30 yr / $300k / 6% / payment_day=1 from 2024-01-01.

    Matches the C3-10 originally-reported-bug regression setup.
    Used by most tests in this class -- the long origination-to-first-
    confirmed-payment gap (2024-01-01 to 2026-01-01) is the shape
    the architectural bug exists in.
    """
    return FakeLoanParams(
        origination_date=date(2024, 1, 1),
        term_months=360,
        original_principal=Decimal("300000.00"),
        interest_rate=Decimal("0.06"),
        payment_day=1,
    )


class TestComputePayoffScenarios:
    """C3-1..C3-15: scenario composer in loan_resolver.

    Pins the composer's two standing invariants: it takes no extra, no plan
    and no evaluation date, and it is pure.  *Its history, starting-balance,
    first-row-date, row-dating, temporal-gap and ARM-anchor tests (C3-1, C3-2,
    C3-3, C3-5, C3-11, C3-14 and the due-date regression) graded the deleted
    replay's rows and start, and went with it at plan step recurrence:R16-e
    (ruling plan#3382): the view supplies the rows now (``test_confirmed_view``),
    and the start is ``test_the_contract_line_start``'s.*
    """


    def test_the_composer_takes_no_extra_and_no_plan(self):
        """R7d-g-3: the composer walks the contract; the fold walks the plan.

        Until plan step R7d-g-3 this composer took a loan-level
        ``extra_principal`` (Leaf A deleted it: a projected row's cash
        carries its own definition's extra through amount rule 4, so the
        composer adding one again paid it twice on every row-covered month)
        and the lever's ``extra_monthly`` beside a ``monthly_override`` of the
        projected rows (ruling **R-R88** deleted both: the balance seam's plan
        fold is the one walk of what a loan is projected to pay).  Four
        pins: none of the three keywords exists -- ``as_of`` went with the
        replay it bounded at plan step recurrence:R16-e -- so a re-threading
        cannot land silently; and the forward it does compose is the CONTRACT,
        extra-free rows, every one at the contractual P&I.
        """
        params = _fixed_rate_300k_params()
        anchor = _origination_anchor(params)
        inputs = LoanInputs(
            loan_params=params,
            anchor_events=[anchor],
            rate_changes=_rate_feed(params),
        )
        for gone in ("extra_principal", "extra_monthly", "as_of"):
            with pytest.raises(TypeError, match=gone):
                compute_payoff_scenarios(
                    loan_inputs=inputs, **{gone: Decimal("500.00")},
                )
        scenarios = compute_payoff_scenarios(loan_inputs=inputs)
        june = next(
            row for row in scenarios.original_forward
            if row.payment_date == date(2026, 6, 1)
        )
        assert june.payment == Decimal("1798.65")
        for row in scenarios.original_forward:
            assert row.extra_payment == Decimal("0.00")

    def test_composer_is_pure(self):
        """C3-12: compute_payoff_scenarios source has no Flask / db references.

        The composer lives in ``loan_resolver`` (the resolver itself
        was already locked pure at C13-8); this assertion focuses on
        the composer's own body to catch a future refactor that
        sneaks a ``db.session.query`` or ``current_user`` into
        scenario composition.  Composing scenarios requires only
        plain data + the two engine primitives; any I/O dependency
        would break test/task contexts where no app context is
        available.
        """
        source = inspect.getsource(compute_payoff_scenarios)
        code_tokens = []
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type in (tokenize.STRING, tokenize.COMMENT):
                continue
            if tok.type == getattr(tokenize, "FSTRING_MIDDLE", -1):
                continue
            code_tokens.append(tok.string)
        code_only = " ".join(code_tokens)
        for marker in (
            "from flask", "import flask", "current_user",
            "db.session", "request.", "session[",
        ):
            assert marker not in code_only, (
                f"compute_payoff_scenarios references {marker!r} in "
                f"executable code; the composer must remain pure."
            )


class TestConfirmedLedgerView:
    """The read-switch seam: ``confirmed_view`` (the ConfirmedLedgerView bundle).

    The one bundle the loan read switch threads into the resolver so a loan's
    displayed balance, its confirmed schedule rows, and every figure projected
    from them come from the genesis ledger.  Supplying it overrides the
    forward projection's starting balance and start, AND the schedule's
    confirmed slice (one bundle, threaded once), so the card, the table, and
    the chart cannot desync off-schedule; omitting it (``None``) seeds the
    resolver from the loan's latest assertion with no history (the anchor
    replay it fell back to went at plan step recurrence:R16-e).  These pin the
    seam directly at
    ``resolve_loan``, ``compute_payoff_scenarios``, and
    ``target_date_outlook`` -- the three entry points the loaders and the
    loan-detail chart / payoff calculators wire.  The fixtures carry no
    payments, so the view's ``history_rows`` are the empty ledger history a
    payment-less opened loan reads.
    """

    AS_OF = date(2026, 1, 1)
    SEED = Decimal("290000.00")

    def _view(self):
        """The payment-less ledger view: the seed balance, no history rows.

        Its last event is the loan's opening on ``AS_OF``, the origination,
        so the line starts at the first installment, Feb 1 2026.
        """
        return ConfirmedLedgerView(
            balance=self.SEED, history_rows=[], last_recorded_on=self.AS_OF,
        )

    def _fixed_300k(self):
        """$300k / 6% / 360mo from 2026-01-01, origination anchor, no payments."""
        params = FakeLoanParams(
            origination_date=date(2026, 1, 1),
            term_months=360,
            original_principal=Decimal("300000.00"),
            interest_rate=Decimal("0.06"),
            payment_day=1,
        )
        return params, _origination_anchor(params)

    def test_resolve_loan_seed_overrides_the_projection_not_the_payment(self):
        """A seed overrides the forward projection's start, not the payment.

        The origination anchor puts the un-seeded line at the full $300,000.
        Seeding $290,000 (a $10,000 lower confirmed balance, as an off-schedule
        paydown would leave) makes the forward projection amortize the seed: at
        $1,798.65 contractual P&I and 0.5% monthly interest the first projected
        row pays 1,798.65 - round(290000 * 0.005)=1,450.00 -> 348.65 of
        principal, leaving 289,651.35 (vs 299,701.35 un-seeded:
        300000 - (1798.65 - 1500.00)).  The seed is projection-only: the
        rate-period-derived payment and rate do not move, while the lower
        balance pays off sooner with less total interest.  (The seed's old
        second job -- the headline ``current_balance`` -- was deleted at plan
        step D2a: the bundle carries no balance, and the seam folds one from
        the loan's recorded events.)
        """
        params, anchor = self._fixed_300k()
        loan_inputs = LoanInputs(params, [anchor], _rate_feed(params))

        seeded = resolve_loan(
            loan_inputs, self.AS_OF, confirmed_view=self._view(),
        )
        unseeded = resolve_loan(loan_inputs, self.AS_OF)

        # Forward projection seeds from the view's balance (first projected row).
        assert seeded.schedule[0].remaining_balance == Decimal("289651.35")
        assert unseeded.schedule[0].remaining_balance == Decimal("299701.35")

        # Balance-only: the payment and rate do not move; the lower balance pays
        # off sooner and accrues less total interest.
        assert seeded.monthly_payment == unseeded.monthly_payment
        assert seeded.current_rate == unseeded.current_rate
        assert seeded.total_interest < unseeded.total_interest
        assert (
            seeded.schedule[-1].payment_date
            < unseeded.schedule[-1].payment_date
        )

    def test_compute_payoff_scenarios_seeds_the_forward_slice(self):
        """The composer's contractual forward starts from the seed, not the anchor.

        The direct-call path the loan-detail chart's x-axis and the lever's
        contract reference wire (they bypass ``resolve_loan``).  With the
        $290,000 seed the contractual slice's first row leaves 289,651.35 (vs
        299,701.35 un-seeded) and its life-of-remaining interest is strictly
        less.
        """
        params, anchor = self._fixed_300k()
        loan_inputs = LoanInputs(params, [anchor], _rate_feed(params))
        seeded = compute_payoff_scenarios(
            loan_inputs=loan_inputs, confirmed_view=self._view(),
        )
        unseeded = compute_payoff_scenarios(loan_inputs=loan_inputs)
        assert seeded.original_forward[0].remaining_balance == Decimal(
            "289651.35"
        )
        assert unseeded.original_forward[0].remaining_balance == Decimal(
            "299701.35"
        )
        assert sum(
            (row.interest for row in seeded.original_forward), Decimal("0.00"),
        ) < sum(
            (row.interest for row in unseeded.original_forward), Decimal("0.00"),
        )


    # ``test_target_date_outlook_uses_the_seed`` was deleted with
    # ``target_date_outlook`` at plan step C8f (see the note above
    # ``TestConfirmedLedgerView``).  What it pinned -- that the confirmed-present
    # seed, not the anchor replay, drives the target-date answer -- is now
    # structural rather than testable here: the seam's ``loan_required_extra``
    # reads the SAME memoized timeline ``positions()`` and ``loan_payoff_date``
    # read (one replay from the origination since recurrence:R16-c-1), so there
    # is no second seeding path left to diverge.  ``TestLoanRequiredExtraSeam``
    # grades the producer.



class TestTheReplayProjectionCutIsTheSettledDay:
    """Plan step **X-an** / finding **N-187**: one cut, on the day cash moved.

    Until X-an the resolver asked whether a payment's PAY PERIOD had begun,
    while the posted ledger that seeds the projection counted the same payment
    from the day its cash moved (``loan_ledger.payment_visible_on``).  A
    payment settled EARLY -- before the paycheck period funding it opens --
    was already in the ledger's balance and was planned again, so the forward
    chart paid it twice: measured on a $300,000 / 6% / 360-month loan whose
    2026-08-01 installment is funded by the pay period opening 2026-07-31 and
    whose cash left 2026-07-30, read on 2026-07-30 the projected balance was
    $310.81 low the following month, growing to $1,789.69 at the tail.

    **Since plan step recurrence:R16-e the cut has ONE home** (ruling
    plan#3382): the walk the confirmed view folds holds the payments visible
    by the pass's date, and the view carries the record's last event, here the
    August installment's own due date; the contract line starts at the
    installment after it.  The replay's own half of the cut, and the partition
    tests that graded it against ``has_settled_by``, went with the replay.
    These two pin what the reader sees: the line opens in September, from the
    balance seven installments leave.
    """

    PI = Decimal("1798.65")

    def _params(self):
        """$300k / 6% / 360mo from 2026-01-01, due on the 1st."""
        return FakeLoanParams(
            origination_date=date(2026, 1, 1),
            term_months=360,
            original_principal=Decimal("300000.00"),
            interest_rate=Decimal("0.06"),
            payment_day=1,
        )

    def _ledger_view(self, payments_counted: int):
        """The view a walk reports after the Feb.. installments, N of them.

        Walked by hand at the loan's single rate period: each installment
        accrues ``balance * 0.06 / 12`` and pays ``1798.65 - interest`` of
        principal.  This is what the fold answers on 2026-07-30, where all
        SEVEN payments have settled -- the August one that very day -- and
        the last of them is due on the first of month ``1 + N``.
        """
        balance = Decimal("300000.00")
        for _ in range(payments_counted):
            interest = round_money(balance * Decimal("0.06") / Decimal("12"))
            balance = round_money(balance - (self.PI - interest))
        return ConfirmedLedgerView(
            balance=balance, history_rows=[],
            last_recorded_on=date(2026, 1 + payments_counted, 1),
        )

    def test_an_early_settled_payment_is_not_planned_again(self):
        """The August installment is history, so the plan starts in September.

        Its cash moved 2026-07-30 and the read is as of that day, so the ledger
        seed already contains it, and the view's last event is its Aug 1 due
        date.  The forward slice must therefore open at the SEPTEMBER
        installment.  Reading the pay period instead (07-31, still ahead of the
        read) left it in ``monthly_override``, so the committed slice opened at
        2026-08-01 and paid the installment a second time on a balance that
        already reflected it.
        """
        params = self._params()
        scenarios = compute_payoff_scenarios(
            loan_inputs=LoanInputs(
                params, [_origination_anchor(params)], _rate_feed(params),
            ),
            confirmed_view=self._ledger_view(7),
        )
        assert scenarios.original_forward[0].payment_date == date(2026, 9, 1)

    def test_the_projected_balance_is_not_one_installment_low(self):
        """The figure the double count moved, pinned by hand.

        Ledger balance on 2026-07-30 after seven installments is $297,877.84.
        The first forward month is September: interest
        ``round(297877.84 * 0.005) = 1,489.39``, principal
        ``1798.65 - 1489.39 = 309.26``, leaving **297,568.58**.  With the
        August installment re-planned the schedule reached that figure a month
        early and then kept going, so every later month read one installment's
        principal low -- $310.81 by October, $1,789.69 at the tail.
        """
        params = self._params()
        view = self._ledger_view(7)
        assert view.balance == Decimal("297877.84")

        scenarios = compute_payoff_scenarios(
            loan_inputs=LoanInputs(
                params, [_origination_anchor(params)], _rate_feed(params),
            ),
            confirmed_view=view,
        )
        by_month = {
            (row.payment_date.year, row.payment_date.month):
                row.remaining_balance
            for row in scenarios.original_forward
        }
        assert (2026, 8) not in by_month
        assert by_month[(2026, 9)] == Decimal("297568.58")
        assert by_month[(2026, 10)] == Decimal("297257.77")
