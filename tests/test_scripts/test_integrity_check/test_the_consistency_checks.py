"""The DC-* checks: a self transfer, an active template on an inactive account, two rows answering
one occurrence, a user with no settings or no baseline scenario, a deduction aimed at another
user's account, and a bill paid in two payments, which is no fault.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.extensions import db
from app.models.paycheck_line import PaycheckLine
from app.models.ref import (
    AccountType,
    CalcMethod,
    FilingStatus,
    PaycheckLineKind,
    Status,
    TransactionType,
)
from app.models.salary_profile import SalaryProfile
from app.models.scenario import Scenario
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.user import User, UserSettings
from app.services.auth_service import hash_password
from app.services import account_service
from app.services.amount_ownership import state_own_amount
from app.services.one_off import place_row_of
from tests._events import paid, paid_in_part, payments_of
from tests._test_helpers import (
    add_txn,
    create_savings_account,
    definition_firing_twice_in_a_paycheck,
    derived_span,
    generate_row_of,
    generate_transfer_of,
    make_expense_template,
    make_transfer_template,
    moved_by_the_owner,
    one_off_row_of,
    open_books_before_the_first_assertion,
    open_owner_calendar,
    populate_in_a_fresh_pass,
    row_to_place,
    start_test_pay_list,
    leftover_answer_for,
)
from scripts.integrity_check import check_data_consistency


# ── Data Consistency ─────────────────────────────────────────────


class TestDataConsistency:
    """Tests for DC-* data consistency checks."""

    @pytest.mark.usefixtures("seed_periods")
    def test_clean_database_passes(self):
        """All consistency checks pass on a properly seeded database.

        DC-02 through DC-09: DC-01 was removed 2026-06-11 (settling
        without a manual actual is a designed legal state -- see the
        ``check_data_consistency`` docstring); the remaining IDs keep
        their historical numbers.  DC-11 arrived at plan step
        ``balance:X-bi-4a`` with the alarm the cash walk's row read used to
        raise (a settled row the fold cannot see), and went at step#6239,
        which lets a bill hold several payments.  DC-12 arrived at
        ``balance:X-bi-6-3`` with the one the posting writer stopped raising
        (Transfer Invariant 1, a pair missing a shadow) and went at
        ``balance:X-bi-6-4d-2`` with the twin rows it counted (rulings
        **R-BAL166**, **R-BAL258**).  DC-10 (an un-dated movement holding a
        live journal leg) went at task#3077 with the deploy's
        ledger hooks: no reader reads the stored legs it graded.  DC-04 (CC
        payback chains) went at step#1034's task#5586: no CC Payback row is
        left to chain (ruling#5552).
        """
        results = check_data_consistency(db.session)
        assert len(results) == 7
        # Critical checks must pass on clean data.
        critical_results = [r for r in results if r.severity == "critical"]
        assert all(r.passed for r in critical_results), (
            f"Critical failures: {[r.check_id for r in critical_results if not r.passed]}"
        )

    def test_settled_without_a_correction_is_not_flagged(self, seed_user, seed_periods):
        """A Paid transaction nobody corrected passes every check.

        Pins the DC-01 removal: marking a row paid without typing a figure is
        the designed workflow, so no consistency check may flag it.  Before the
        removal this exact row failed DC-01 as critical, turning every backup
        verification red on routine data.

        **What such a row looks like changed at plan step X-au-c3.**  It carried
        no figure at all and every reader fell back to its estimate; it now
        RECORDS what the settle booked, on the ``derived`` basis, and the
        estimate beside it is the plan; since plan step balance:X-bi-4b-2 that
        record IS the covering movement.  The check must pass on that shape,
        which is what paying the bill builds.
        """
        txn_type = db.session.query(TransactionType).filter_by(name="Expense").one()

        txn = one_off_row_of(
            seed_periods[0],
            name="Done No Correction",
            amount=Decimal("50.00"),
            user_id=seed_periods[0].user_id,
            account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=txn_type.id,
        )
        paid(txn, on=seed_periods[0].start_date)

        results = check_data_consistency(db.session)
        assert all(r.passed for r in results), (
            f"Failures: {[r.check_id for r in results if not r.passed]}"
        )

    def test_dc02_detects_self_transfer(self, seed_user, seed_periods):
        """DC-02: Transfers where from_account equals to_account.

        The Transfer model has a CHECK constraint (ck_transfers_different_accounts)
        preventing this at the DB level.  We temporarily drop the constraint,
        insert the anomaly, run the check, then restore it.
        """
        account = seed_user["account"]
        status_projected = db.session.query(Status).filter_by(name="Projected").one()

        # Drop the CHECK constraint so we can insert a self-transfer.
        db.session.execute(db.text(
            "ALTER TABLE budget.transfers "
            "DROP CONSTRAINT ck_transfers_different_accounts"
        ))
        try:
            db.session.execute(db.text("""
                INSERT INTO budget.transfers
                    (user_id, pay_period_id, scenario_id, status_id,
                     from_account_id, to_account_id, name, amount,
                     is_override, is_deleted)
                VALUES (:uid, :pid, :sid, :stid, :aid, :aid,
                        'Self Transfer', 100.00, FALSE, FALSE)
            """), {
                "uid": seed_user["user"].id,
                "pid": seed_periods[0].id,
                "sid": seed_user["scenario"].id,
                "stid": status_projected.id,
                "aid": account.id,
            })
            db.session.flush()

            results = check_data_consistency(db.session)
            dc02 = next(r for r in results if r.check_id == "DC-02")
            assert not dc02.passed
            assert dc02.detail_count == 1
            assert dc02.details[0]["from_account_id"] == account.id
            assert dc02.details[0]["to_account_id"] == account.id
        finally:
            # Restore the CHECK constraint.
            db.session.execute(db.text(
                "ALTER TABLE budget.transfers "
                "ADD CONSTRAINT ck_transfers_different_accounts "
                "CHECK (from_account_id != to_account_id) NOT VALID"
            ))

    def test_dc05_detects_active_template_inactive_account(self, seed_user):
        """DC-05 flags an active template referencing an inactive account."""
        txn_type = db.session.query(TransactionType).filter_by(name="Expense").one()
        account = seed_user["account"]
        category = list(seed_user["categories"].values())[0]

        template = TransactionTemplate(
            user_id=seed_user["user"].id,
            newest_account_id=account.id,
            category_id=category.id,
            transaction_type_id=txn_type.id,
            leftover_answer_id=leftover_answer_for(),
            name="Active Template",
        )
        db.session.add(template)
        db.session.flush()

        # Deactivate the account.
        account.is_active = False
        db.session.flush()

        results = check_data_consistency(db.session)
        dc05 = next(r for r in results if r.check_id == "DC-05")
        assert not dc05.passed
        assert dc05.detail_count == 1  # 1 active template on inactive account

    def _template_with_generated_row(self, seed_user, seed_periods):
        """Create a template plus the ENGINE's row of it in the first paycheck.

        The row is the definition's own (:func:`generate_row_of`, plan step
        balance:X-cf), so it answers an occurrence and is derived, exactly as
        the rows DC-06 sweeps on production are.

        Returns:
            tuple: (template, generated Transaction).
        """
        template = make_expense_template(
            db.session, seed_user, amount="100.00", name="DC06 Template",
        )
        return template, generate_row_of(template, seed_periods[0])

    def test_dc06_allows_override_sibling(self, seed_user, seed_periods):
        """The row money left over waits on, beside the bill a schedule wrote: no duplicate.

        Carry Forward writes one in the paycheck it carries into
        (``_execute._create_target_override_row``): changed by hand, due a day, answering
        none of its schedule's, and budgeting $0.00 of its own.  The bill beside it is one a
        schedule wrote before rows recorded their day.  Both are the engine's rows, the
        sibling moved in by the move door's two acts.
        """
        template, generated = self._template_with_generated_row(
            seed_user, seed_periods,
        )
        generated.place_in_line = None
        generated.occurs_on = None
        override_sibling = generate_row_of(template, seed_periods[1])
        override_sibling.place_in_line = override_sibling.series_number = None
        override_sibling.occurs_on = override_sibling.first_due_on = None
        state_own_amount(override_sibling, Decimal("0.00"))
        moved_by_the_owner(override_sibling, into=seed_periods[0])

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert dc06.passed

    @pytest.mark.parametrize("due_date", [date(2026, 1, 8), None], ids=["one day", "no day"])
    def test_dc06_allows_two_purchases_of_one_name(self, seed_user, seed_periods, due_date):
        """Two of one item in one paycheck, both due Jan 8 or neither given a day.

        Each is a purchase of its own (ruling#7985), which the database stores since
        ruling#8004 took the two rules off that refused it.
        """
        first = add_txn(
            db.session, seed_user, seed_periods[0], "Amazon", "16.00", due_date=due_date,
        )
        place_row_of(
            first.template, derived_span(seed_periods[0]),
            row_to_place("16.00", due_date=due_date),
            scenario_id=first.scenario_id,
        )
        db.session.flush()

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert dc06.passed, dc06.details

    @pytest.mark.parametrize(
        "undated_too", [False, True],
        ids=["not overridden", "overridden, given no day"],
    )
    def test_dc06_detects_two_transfers_nothing_tells_apart(
        self, seed_user, seed_periods, undated_too,
    ):
        """Two in one paycheck that answer no day of a schedule, or are given none at all.

        ``idx_transfers_template_scenario_undated`` refuses the pair, so it is dropped to
        stage what a partial restore or a statement by hand leaves.  It is not made again:
        every case clones its own database.
        """
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        template = make_transfer_template(
            db.session, seed_user, savings, amount="200.00",
        )
        pair = [generate_transfer_of(template, period) for period in seed_periods[:2]]
        if undated_too:
            for transfer in pair:
                transfer.stated_due_date = None
                transfer.is_override = True
        db.session.flush()

        db.session.execute(db.text(
            "DROP INDEX budget.idx_transfers_template_scenario_undated"
        ))
        for transfer in pair:
            transfer.place_in_line = None
            transfer.occurs_on = None
            transfer.pay_period_id = seed_periods[0].id
        db.session.flush()

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert not dc06.passed
        assert [(row["source"], row["cnt"]) for row in dc06.details] == [("transfers", 2)]

    def test_dc06_allows_two_rows_answering_different_occurrences(self, seed_user):
        """One paycheck, two occurrences, two rows -- and that is CORRECT.

        The state plan step **R17** made storable and this check must not call
        corruption: a cadence that names one paycheck more than once (a monthly
        bill at a pay cadence of 30 days or more) legitimately funds two
        installments from one paycheck.  Asking the OLD question here -- group
        by ``(template, pay_period, scenario)`` -- reports this as a critical
        duplicate, which is exactly the second-fence failure the re-key exists
        to remove.

        The pair is the ENGINE's own output (plan step balance:X-cf): a
        monthly cadence inside a 60-day paycheck names two occurrences there
        (:func:`definition_firing_twice_in_a_paycheck`) and the generate pass
        writes both.
        """
        template, _first, period = definition_firing_twice_in_a_paycheck(
            db.session, seed_user, name="DC06 Template",
        )
        populate_in_a_fresh_pass(seed_user["user"].id, [period.id])
        pair = db.session.query(Transaction).filter_by(
            template_id=template.id,
        ).all()
        assert len(pair) == 2, "the cadence names two occurrences here"
        assert pair[0].pay_period_id == pair[1].pay_period_id

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert dc06.passed, (
            "two rows answering different occurrences of one cadence are a "
            "correct state, not a duplicate"
        )

    def test_dc06_allows_two_bills_off_their_schedule_on_one_date(self, seed_user, seed_periods):
        """Two bills a change of repeat took off the schedule, both due one day: no duplicate.

        Each was written by the schedule, so each is a real bill (task#6406).
        """
        template, generated = self._template_with_generated_row(seed_user, seed_periods)
        other = generate_row_of(template, seed_periods[1])
        generated.place_in_line = None
        other.place_in_line = None
        other.occurs_on = generated.occurs_on
        db.session.flush()

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert dc06.passed, dc06.details

    def test_dc06_detects_two_live_rows_holding_one_place(self, seed_user, seed_periods):
        """Two live rows answering one PLACE in the line: the duplicate since step#5216.

        A row with a place is keyed by it (``idx_transactions_template_
        scenario_place``), so the index is dropped to stage the pair.  The
        engine's two rows, on different dates, are given one place by hand.
        """
        template, generated = self._template_with_generated_row(
            seed_user, seed_periods,
        )
        duplicate = generate_row_of(template, seed_periods[1])
        db.session.execute(db.text(
            "DROP INDEX budget.idx_transactions_template_scenario_place"
        ))
        generated.place_in_line = 1
        duplicate.place_in_line = 1
        db.session.flush()

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert not dc06.passed
        assert dc06.detail_count == 1
        assert dc06.details[0]["key"] == "place"
        assert dc06.details[0]["place_in_line"] == 1
        assert dc06.details[0]["cnt"] == 2

    def test_dc06_allows_two_placed_rows_on_one_date(self, seed_user, seed_periods):
        """Two live rows on one date answering two places: CORRECT, not a duplicate.

        The state the place key makes storable with every index standing: it
        holds each row's own place.  A DC-06 still grouping every dated row by
        its date would report it critical.
        """
        template, generated = self._template_with_generated_row(
            seed_user, seed_periods,
        )
        other = generate_row_of(template, seed_periods[1])
        generated.place_in_line = 1
        other.place_in_line = 2
        other.occurs_on = generated.occurs_on
        db.session.flush()

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert dc06.passed, dc06.details

    def test_dc06_detects_two_live_transfers_holding_one_place(self, seed_user, seed_periods):
        """The transfer table's place arm, on the twin of the transaction case above."""
        savings = create_savings_account(
            seed_user, db.session, "DC06 Savings", Decimal("0.00"),
        )
        template = make_transfer_template(db.session, seed_user, savings)
        first = generate_transfer_of(template, seed_periods[0])
        second = generate_transfer_of(template, seed_periods[1])
        db.session.execute(db.text(
            "DROP INDEX budget.idx_transfers_template_scenario_place"
        ))
        first.place_in_line = 1
        second.place_in_line = 1
        db.session.flush()

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert not dc06.passed
        assert dc06.detail_count == 1
        assert dc06.details[0]["source"] == "transfers"
        assert dc06.details[0]["key"] == "place"
        assert dc06.details[0]["cnt"] == 2

    def test_dc06_allows_two_transfers_with_no_place_on_one_date(self, seed_user, seed_periods):
        """A cleared schedule's two transfers on one date: two payments, not a duplicate.

        Storable with every index standing (ruling#5996).
        """
        savings = create_savings_account(
            seed_user, db.session, "DC06 Savings", Decimal("0.00"),
        )
        template = make_transfer_template(db.session, seed_user, savings)
        first = generate_transfer_of(template, seed_periods[0])
        second = generate_transfer_of(template, seed_periods[1])
        first.place_in_line = None
        second.place_in_line = None
        second.occurs_on = first.occurs_on
        db.session.flush()

        results = check_data_consistency(db.session)
        dc06 = next(r for r in results if r.check_id == "DC-06")
        assert dc06.passed, dc06.details

    def test_dc07_detects_user_without_settings(self):
        """DC-07 detects a user without a user_settings row."""
        # Create a user without settings by bypassing the normal seed.
        user = User(
            email="nosettings@shekel.local",
            password_hash=hash_password("testpass"),
            display_name="No Settings",
        )
        db.session.add(user)
        db.session.flush()

        results = check_data_consistency(db.session)
        dc07 = next(r for r in results if r.check_id == "DC-07")
        assert not dc07.passed
        assert dc07.detail_count == 1  # 1 user without settings
        assert any(
            d.get("email") == "nosettings@shekel.local"
            for d in dc07.details
        )

    def test_dc08_detects_user_without_baseline(self, seed_user):
        """DC-08 detects an owner-role user without a baseline scenario."""
        # Remove the baseline flag from the seed scenario.
        seed_user["scenario"].is_baseline = False
        db.session.flush()

        results = check_data_consistency(db.session)
        dc08 = next(r for r in results if r.check_id == "DC-08")
        assert not dc08.passed
        assert dc08.detail_count == 1  # 1 user without baseline scenario

    def test_dc08_ignores_companion_users(self, seed_companion):
        """A companion with no scenario is NOT flagged by DC-08.

        Companions view the linked owner's data and own no budget rows
        of their own (no accounts, periods, or scenarios) by design --
        "no baseline scenario" is their correct steady state.  Before
        the 2026-06-11 recalibration DC-08 flagged every companion as a
        critical failure on every prod run.
        """
        # Precondition: the companion really has no scenarios.
        scenario_count = (
            db.session.query(Scenario)
            .filter_by(user_id=seed_companion["user"].id)
            .count()
        )
        assert scenario_count == 0

        results = check_data_consistency(db.session)
        dc08 = next(r for r in results if r.check_id == "DC-08")
        assert dc08.passed

    def test_dc09_detects_cross_user_deduction_target(self, seed_user):
        """DC-09 flags a deduction targeting another user's account."""
        # Create a second user with their own account.
        user2 = User(
            email="user2@shekel.local",
            password_hash=hash_password("testpass"),
            display_name="User Two",
        )
        db.session.add(user2)
        db.session.flush()
        settings2 = UserSettings(user_id=user2.id)
        db.session.add(settings2)
        scenario2 = Scenario(user_id=user2.id, name="Baseline", is_baseline=True)
        db.session.add(scenario2)
        # user2's calendar, so the account factory has an anchor to assign.
        # Through the writer that owns the table (plan step pay_calendar:C4-b-1).
        _bootstrap2 = open_owner_calendar(user2.id, date(2024, 1, 5))[0]

        checking_type = db.session.query(AccountType).filter_by(name="Checking").one()
        account2 = account_service.create_account(
            account_service.AccountSpec(
                user_id=user2.id,
                account_type_id=checking_type.id,
                name="User2 Checking",
                anchor_balance=Decimal("0"),
            ),
        )
        db.session.flush()
        # Its BOOKS open before anything this fixture dates (plan step
        # X-f3c-2b, ruling **R-HG**): ``create_account`` opens them on the day it
        # asserts -- the owner's today -- and this suite settles on or before it.
        open_books_before_the_first_assertion(db.session, account2)

        # Create a salary profile for user 1 with a deduction targeting user 2's account.
        filing = db.session.query(FilingStatus).first()
        profile = SalaryProfile(
            period_end_days_before_payday=6,
            user_id=seed_user["user"].id,
            scenario_id=seed_user["scenario"].id,
            filing_status_id=filing.id,
            name="Test Salary",
        )
        db.session.add(profile)
        start_test_pay_list(profile, Decimal("3076.92"))  # $80,000.00 a year / 26
        db.session.flush()

        timing = db.session.query(PaycheckLineKind).first()
        method = db.session.query(CalcMethod).filter_by(name="flat").one()
        deduction = PaycheckLine(
            salary_profile_id=profile.id,
            paycheck_line_kind_id=timing.id,
            calc_method_id=method.id,
            name="Cross-user deduction",
            amount=Decimal("100.00"),
            target_account_id=account2.id,  # User 2's account!
        )
        db.session.add(deduction)
        db.session.flush()

        results = check_data_consistency(db.session)
        dc09 = next(r for r in results if r.check_id == "DC-09")
        assert not dc09.passed
        assert dc09.detail_count == 1  # 1 deduction targeting another user's account

    def test_a_bill_paid_in_two_payments_is_no_fault(self, seed_user, seed_periods):
        """$148.32 paid $100.00 and then $48.32: every check passes (step#6239).

        DC-11 reported it as critical until a bill could be paid in several.
        """
        txn = generate_row_of(
            make_expense_template(
                db.session, seed_user, amount="148.32",
                name="Electric", category_key="Rent",
            ),
            seed_periods[0],
        )
        paid_in_part(txn, Decimal("100.00"), on=seed_periods[0].start_date)
        paid(txn, on=seed_periods[0].start_date)
        assert len(payments_of(txn)) == 2

        assert not [r.check_id for r in check_data_consistency(db.session) if not r.passed]
