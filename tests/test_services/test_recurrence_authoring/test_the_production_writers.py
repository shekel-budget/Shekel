"""The production writers routed through the door: a salary profile's create, a loan payment's
create and its payment-day sync.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.enums import AcctTypeEnum, RecurrenceUnitEnum
from app.extensions import db
from app.models.ref import FilingStatus
from app.services.pay_calendar import calendar_for
from app.utils.dates import display_today
from app.services.recurrence import author_rule, occurrence_placements, scheduling_day_of_month
from tests._stub_period import stub_period_on
from tests.oracles.recurrence_baseline import MONTHLY
from tests._test_helpers import (
    LoanSpec,
    bind_rule_to_loan,
    bare_expense_template,
    create_loan_account,
    sole_rule_owned_by,
)

from ._helpers import (
    resolved_for,
    spec_for,
    assert_reauthoring_changes_nothing,
    assert_resolves_completely,
)


class TestSalaryProfileWriter:
    """``salary.create_profile`` -- one of the five production writers."""

    def test_a_created_profile_carries_a_resolved_every_period_rule(
        self, auth_client, seed_user, seed_periods_today,
    ):
        """The salary template's rule resolves to every-paycheck from TODAY's paycheck.

        The rule's first occurrence is the later of the day the profile is
        created and its first pay entry's payday (ruling#4132 and
        ruling#4245), which the cadence resolves to the payday of the paycheck
        containing it.  The first pay entry is stated on today's paycheck's
        payday, the current one, which is what the create form offers, so the
        later of the two is today and the rule starts on that payday:
        ``seed_periods_today``'s fifth.  It was the schedule's OPENING payday
        until plan step R7f, which wrote a paycheck into every period the owner
        had, closed ones included.  The other two arms of the rule are
        ``tests/test_routes/test_salary/test_where_paychecks_start.py``'s.
        """
        filing_status = db.session.query(FilingStatus).filter_by(
            name="single",
        ).one()
        # The paycheck containing the app's civil today: the last one whose
        # payday is on or before it.
        todays_payday = [
            period.start_date for period in seed_periods_today
            if period.start_date <= display_today()
        ][-1]
        assert todays_payday > seed_periods_today[0].start_date, (
            "the case tells today's paycheck from the opening one only while "
            "the schedule opens before today"
        )

        resp = auth_client.post("/salary", data={
            "name": "Day Job",
            "pay_amount": "4000.00",  # $104,000.00 a year / 26
            "pay_payday": todays_payday.isoformat(),
            **stub_period_on(todays_payday.isoformat()),
            "filing_status_id": str(filing_status.id),
            # A state the law lists: since plan step salary:X-at-3 the create
            # door refuses any other (it posted "PA" until then).
            "state_code": "NC",
        })
        # A refused create redirects too, so the 302 alone cannot tell the two
        # apart: the profile must exist.
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/edit"), resp.headers["Location"]

        rule = sole_rule_owned_by(seed_user["user"].id)
        assert_resolves_completely(rule)
        assert_reauthoring_changes_nothing(rule)
        resolved = resolved_for(rule)
        assert resolved.newest.starts_on == todays_payday
        assert resolved.newest.unit is RecurrenceUnitEnum.PERIOD
        assert resolved.newest.interval_n == 1


class TestLoanPaymentTransferWriter:
    """``loan.create_payment_transfer`` plus the loan-sync re-author."""

    @pytest.mark.usefixtures("seed_periods")
    def test_the_created_rule_anchors_on_the_loans_contractual_day(self, auth_client, seed_user):
        """The first occurrence IS the loan's first contractual installment.

        With an origination of 2023-06-01 and a payment day of 1, that
        installment is 2023-07-01, and since plan step R7c-b that is what the
        column holds: ``loan_cadence_start`` derives it once, before the rule
        is built (developer ruling, Fork 2).

        **It used to hold 2026-02-01**, the first day-1 occurrence at or after
        the schedule's opening -- because the date was an opening BOUND and the
        resolver clamped it to the schedule before deriving an anchor.  That
        made the stored value HORIZON-DEPENDENT, which is plan ledger row
        D10's own shape: extending the schedule backwards moved it.  The
        loan's first installment is a fact about the loan.

        **That step left what generates as it was**: the walk emits 35
        occurrences from 2023-07-01, and those that precede the schedule place
        nowhere and are dropped, which is the same reason a payment does not
        generate before its loan exists.  30 do and 5 place, the first due on
        2026-01-01: New Year's Day, so the bank takes it on 2026-01-02, the
        first payday (step#1253).  It was dropped too until then.
        """
        loan = create_loan_account(
            seed_user, db.session,
            LoanSpec(
                name="Mortgage", principal=Decimal("250000.00"), rate=Decimal("0.06500"), term=360,
                origination_date=date(2023, 6, 1), payment_day=1,
                account_type=AcctTypeEnum.MORTGAGE,
            ),
        )

        resp = auth_client.post(
            f"/accounts/{loan.id}/loan/create-transfer",
            data={"source_account_id": str(seed_user["account"].id)},
        )
        assert resp.status_code == 302

        rule = sole_rule_owned_by(seed_user["user"].id)
        assert_resolves_completely(rule)
        assert_reauthoring_changes_nothing(rule)
        assert scheduling_day_of_month(rule) == 1
        assert rule.newest.starts_on == date(2023, 7, 1)
        resolved = resolved_for(rule)
        assert resolved.newest.starts_on == date(2023, 7, 1)
        assert resolved.newest.unit is RecurrenceUnitEnum.MONTH
        # The first occurrence the SCHEDULE can host, whose money leaves on its first payday.
        placed = [
            placement
            for placement in occurrence_placements(
                resolved, calendar_for(rule.user_id),
            )
            if placement.period is not None
        ]
        assert [one.occurrence for one in placed] == [
            date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1),
            date(2026, 5, 1),
        ]

    @pytest.mark.usefixtures("seed_periods")
    def test_a_payment_day_edit_moves_the_anchor_with_it(self, seed_user):
        """Moving the payment day moves the first occurrence with it.

        The first occurrence is DERIVED from the loan's terms, so the two
        cannot disagree -- which is the point of plan step R2d, and of the
        ruling that made ``loan_cadence_start`` the one producer.  Before the
        write door existed, ``_sync_loan_cadence`` wrote ``day_of_month`` and
        ``start_date`` alone; while the anchor was a stored column that left
        it on the day the servicer no longer bills, with no query able to tell
        the stale value from a fresh one.

        Origination 2023-06-01: at payment day 1 the first installment is
        2023-07-01, and at 20 it is 2023-07-20 -- the first billing month
        is the one after origination either way, so only the DAY moves.
        """
        loan = create_loan_account(
            seed_user, db.session,
            LoanSpec(
                name="Auto", principal=Decimal("20000.00"), rate=Decimal("0.04000"), term=48,
                origination_date=date(2023, 6, 1), payment_day=1,
                account_type=AcctTypeEnum.AUTO_LOAN,
            ),
        )
        rule = author_rule(
            spec_for(
                MONTHLY,
                user_id=seed_user["user"].id,
                starts_on=date(2026, 2, 1),
            ),
            calendar_for(seed_user["user"].id),
            bare_expense_template(db.session, seed_user),
        )
        bind_rule_to_loan(rule, loan.id)
        db.session.flush()
        assert resolved_for(rule).newest.starts_on == date(2023, 7, 1)

        params = loan.loan_params
        params.payment_day = 20
        bind_rule_to_loan(rule, loan.id)
        db.session.flush()

        assert scheduling_day_of_month(rule) == 20
        assert resolved_for(rule).newest.starts_on == date(2023, 7, 20)
        assert_reauthoring_changes_nothing(rule)
