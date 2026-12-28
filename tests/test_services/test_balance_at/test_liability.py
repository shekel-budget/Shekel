"""Balance-at seam tests: the scalar and the per-period map agreeing on seven loan shapes.

Split from ``tests/test_services/test_balance_at.py`` by ``tools/split`` (ruling R-BAL301).
The forward view's tests it held beside these moved to ``test_forward.py`` at
task#4146, with the view they test.
"""

from datetime import date
from decimal import Decimal

from app.enums import AcctTypeEnum
from app.extensions import db
from app.services import balance_at
from app.services.balance_at import BalanceContext
from tests._test_helpers import (
    create_loan_account,
    insert_tracking_start_event,
    insert_trueup_event,
    last_covered_day,
    loan_params_for,
    LoanSpec,
)

from ._helpers import _paid_then_trued_loan


class TestScalarAndMapAgree:
    """The scalar and the per-period map agree on every day of seven loan shapes.

    Defect 2a was a $3,455.79 divergence between ``balance_at`` and ``balance_map``
    for the same loan on the same day -- two producers the code's own docstrings
    called siblings, with nothing comparing them.  Since the cutover BOTH read the
    one loan producer :func:`~app.services.balance_at.positions` (the scalar at
    step C3b1, the per-period map at C3b3), so a divergence from two DIFFERENT
    readers is now structurally impossible -- which is the cutover's whole point.

    **What this now pins, stated plainly so the next reader does not over-trust
    it.**  Both sides call ``positions``, so this is no longer a two-reader
    comparison; it is a SAMPLING-consistency check.  It pins that the map's
    per-period sampler (:func:`~app.services.balance_at.positions_period_map`)
    asks ``positions`` at the SAME date the scalar is asked at for each period --
    ``min(period.end, as_of)`` for a begun period (the current-period clamp) and
    ``period.end`` for a future one.  A regression in that sampling -- most
    dangerously dropping the current-period clamp, which would hand the current
    period to the forward projection -- would surface here across all seven shapes,
    including the origination-inside-the-current-period keying trap (shape 6).  The
    balance VALUES themselves are pinned elsewhere: B2's fold-vs-reader oracle and
    the C6a hand-computed fold oracles (``test_loan_plan_forward_oracle.py`` and
    ``test_loan_plan_assembly.py``) -- plan Section 7.2: never two producers that
    share code proving each other.

    "Every loan shape the app can produce" is what this docstring used to claim.
    It is a fixture matrix, not a proof of exhaustiveness, and the shapes are
    enumerated rather than generated.

    **The probe date follows each period's OWN keying, and that is not a detail.**
    The map is period-END keyed since step C2 (a posting counts from its own
    ``entry_date``, which can fall mid period, so a payment settled during a period
    must count in it): a BEGUN period's confirmed value is the ledger at its END,
    and a FUTURE period's is the projection at its END.  The scalar reader,
    though, RAISES / PROJECTS for a future date, so the current period (begun, but
    its end is future) is probed at TODAY -- where the confirmed map, carrying every
    posting flat, equals the confirmed scalar.  Probing the current period at its
    END instead would compare the confirmed map to ``balance_at(period.end_date)``,
    which projects FORWARD (reducing by an overdue-but-unpaid installment -- FU-7)
    and is a different, smaller number.  Hence ``min(period.end_date, today)`` for a
    begun period, ``period.end_date`` for a future one.
    """

    def _assert_agrees(self, acct, bctx, periods, shape):
        """Every period: map[p] == balance_at at the day that period is keyed to."""
        bmap = balance_at.balance_map(acct, bctx)
        for period in periods:
            begun = period.start_date <= bctx.as_of
            # Period-END keyed (C2), clamped to today for the current period,
            # whose end is future (the scalar would project there, not confirm).
            probe = (
                min(last_covered_day(period), bctx.as_of) if begun else last_covered_day(period)
            )
            scalar = balance_at.balance_at(acct, bctx, probe)
            assert bmap[period.id] == scalar, (
                f"{shape}: period {period.start_date}.."
                f"{last_covered_day(period)} "
                f"({'begun' if begun else 'future'}) -- "
                f"map={bmap[period.id]} scalar@{probe}={scalar}"
            )

    def test_every_enumerated_loan_shape(self, app, seed_user, seed_periods):
        """Seven shapes, including the two this arc was built to handle.

        The frozen 2026-03-20 clock (this package's autouse fixture) puts six of
        ``seed_periods`` in the past and four ahead, so both splice branches run
        for every shape.
        """
        with app.app_context():
            periods = seed_periods
            bctx_user = seed_user["user"].id

            # 1. Never paid, originated long ago -- the shape defect 2a lived in.
            never_paid = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Never Paid", principal=Decimal("240000.00"), rate=Decimal("0.06000"),
                    term=360, origination_date=date(2024, 9, 1), payment_day=1,
                    account_type=AcctTypeEnum.MORTGAGE,
                ),
            )
            # 2. Trued up (the operator asserted a balance).
            trued_up = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Trued Up", principal=Decimal("100000.00"), rate=Decimal("0.05000"),
                    term=120, origination_date=date(2025, 2, 1), payment_day=1,
                    account_type=AcctTypeEnum.AUTO_LOAN,
                ),
            )
            insert_trueup_event(
                loan_params_for(db.session, trued_up.id),
                Decimal("88000.00"), anchor_date=date(2026, 2, 10),
            )
            # 3. Mid-life import (the ledger opens at a tracking start).
            mid_life = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Mid Life", principal=Decimal("300000.00"), rate=Decimal("0.04500"),
                    term=360, origination_date=date(2019, 6, 1), payment_day=1,
                    account_type=AcctTypeEnum.MORTGAGE,
                ),
            )
            insert_tracking_start_event(
                loan_params_for(db.session, mid_life.id),
                Decimal("240000.00"), date(2026, 1, 20),
            )
            # 4. Paid off (a $0.00 true-up -- the operator's explicit action).
            paid_off = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Paid Off", principal=Decimal("15000.00"), rate=Decimal("0.07000"),
                    term=48, origination_date=date(2025, 1, 1), payment_day=1,
                    account_type=AcctTypeEnum.AUTO_LOAN,
                ),
            )
            insert_trueup_event(
                loan_params_for(db.session, paid_off.id),
                Decimal("0.00"), anchor_date=date(2026, 3, 1),
            )
            # 5. Not yet originated (C2's shape).
            upcoming = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Upcoming", principal=Decimal("200000.00"), rate=Decimal("0.05000"),
                    term=360, origination_date=date(2026, 4, 15), payment_day=1,
                    account_type=AcctTypeEnum.MORTGAGE,
                ),
            )
            # 6. Originating INSIDE the current pay period -- the keying trap.
            closing_now = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Closing Now", principal=Decimal("180000.00"), rate=Decimal("0.05500"),
                    term=360, origination_date=date(2026, 3, 25), payment_day=1,
                    account_type=AcctTypeEnum.MORTGAGE,
                ),
            )
            db.session.commit()
            # 7. PAID, then trued up -- the shape the forward producers exist
            # for, and the one this matrix lacked (plan Section 7.4).  Its
            # CONFIRMED rows are what make the begun half a real two-reader
            # check rather than a walk over an all-unconfirmed schedule.
            paid_then_trued = _paid_then_trued_loan(
                seed_user, db.session, periods,
            )

            bctx = BalanceContext.build(bctx_user)
            for acct, shape in [
                (never_paid, "never-paid"),
                (trued_up, "trued-up"),
                (mid_life, "mid-life import"),
                (paid_off, "paid-off"),
                (upcoming, "not-yet-originated"),
                (closing_now, "originating inside the current period"),
                (paid_then_trued, "paid, then trued up"),
            ]:
                self._assert_agrees(acct, bctx, periods, shape)
