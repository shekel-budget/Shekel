"""WHAT A PAYCHECK MAY HOLD (R-PC109's filed half), one case per kind, the OPENINGS RE-FILED
(R-PC114): an account's and a loan's opening filed in an added paycheck go back, and that NO
WORKED-OUT TOTAL MOVES (ruling#2517), which is why nothing is left to refuse.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app import ref_cache
from app.enums import LedgerAccountKindEnum, StatusEnum
from app.extensions import db
from app.models.pay_stub import PayStub
from app.models.transaction import Transaction
from app.models.transfer import Transfer
from app.services import (
    pay_period_admin,
    transaction_service,
    transfer_service,
)
from app.services.ledger_lines import linked_key
from tests._another_paycheck import recorded_money_counts_by_its_day
from tests._events import bought, paid
from tests._ledger_reads import (
    filed_period_id,
    opening_lines,
    owner_worked_out_lines,
    worked_out_totals,
)
from tests._test_helpers import (
    add_txn,
    create_loan_account,
    create_savings_account,
    LoanSpec,
    make_salary_profile,
    restate_account_opening,
    create_transfer,
)

from ._helpers import (
    _paydays,
    _stored_eras,
    _unchanged,
    _added_head,
    _monthly_bill_from,
    _monthly_transfer_from,
    _held,
)


def _opening_nets_by_period(scenario_id, account):
    """Return ``{period_id: net}`` of the opening on *account*'s own line.

    Nets that are zero are left out: a paycheck holding none of the opening's
    money is not an answer.
    """
    nets = {}
    for line in opening_lines(db.session, linked_key(account), scenario_id):
        filed = filed_period_id(line, account.user_id)
        nets[filed] = nets.get(filed, Decimal("0.00")) + line.amount
    return {period_id: net for period_id, net in nets.items() if net != 0}


class TestWhatAPaycheckMayHold:
    """R-PC109's filed half: anything but an untouched template row refuses.

    Each case adds two paychecks before the seeded owner's 2026-01-02 (so
    2025-12-05 and 2025-12-19), puts one kind of row into the 12-19 one, and
    starts from 01-02.  Every refusal writes nothing.
    """

    def _world(self, seed_user):
        """The seeded owner with two paychecks added before 01-02."""
        user_id = seed_user["user"].id
        head = _added_head(user_id, 2)
        return user_id, head

    def test_a_typed_row_is_refused_in_the_ruled_words(self, app, seed_user, seed_periods):
        """The ruling's own example: one row the owner typed, named."""
        with app.app_context():
            user_id, head = self._world(seed_user)
            add_txn(db.session, seed_user, head[1], "Groceries", "45.00")
            db.session.commit()
            paydays, eras = _paydays(user_id), _stored_eras(user_id)

            message = _held(user_id, seed_periods[0])

            assert message == (
                "The 2025-12-19 paycheck holds 1 item you entered or changed "
                "(Groceries). Delete or move it first."
            )
            _unchanged(user_id, paydays, eras)

    def test_a_bill_paid_in_a_later_paycheck_says_where_it_shows(
        self, app, monkeypatch, seed_user, seed_periods,
    ):
        """Electric, planned 12-19 and paid 01-05, is on no page of the paycheck that holds it.

        Water, paid in its own paycheck, is there to be seen.
        """
        with app.app_context():
            recorded_money_counts_by_its_day(monkeypatch)
            user_id, head = self._world(seed_user)
            for name, day in (("Electric", date(2026, 1, 5)), ("Water", date(2025, 12, 20))):
                paid(add_txn(db.session, seed_user, head[1], name, "45.00"), on=day)
            db.session.commit()

            assert _held(user_id, seed_periods[0]) == (
                "The 2025-12-19 paycheck holds 2 items you entered or changed (Electric, "
                "Water). Electric is planned in the 2025-12-19 paycheck and shows where it was "
                "paid, in the 2026-01-02 paycheck. Delete or move them first."
            )

    def test_items_in_two_paychecks_are_each_named(self, app, seed_user, seed_periods):
        """One sentence per paycheck, then one remedy in the plural."""
        with app.app_context():
            user_id, head = self._world(seed_user)
            add_txn(db.session, seed_user, head[0], "Gas", "30.00")
            add_txn(db.session, seed_user, head[1], "Groceries", "45.00")
            add_txn(db.session, seed_user, head[1], "Books", "12.00")
            db.session.commit()

            assert _held(user_id, seed_periods[0]) == (
                "The 2025-12-05 paycheck holds 1 item you entered or changed "
                "(Gas). The 2025-12-19 paycheck holds 2 items you entered or "
                "changed (Books, Groceries). Delete or move them first."
            )

    @pytest.mark.parametrize("status", [StatusEnum.DONE, StatusEnum.CANCELLED])
    def test_a_template_row_the_owner_marked_is_refused(
        self, app, seed_user, seed_periods, status,
    ):
        """A template row paid or cancelled is the owner's act.

        A row put on a card is stored Paid, so the DONE case is it too: a
        row stored in Credit stood beside them until step#1034, no row
        storing Credit since (ruling#5552).
        """
        with app.app_context():
            user_id = seed_user["user"].id
            _monthly_bill_from(seed_user, date(2025, 12, 20))
            db.session.commit()
            head = _added_head(user_id, 2)
            row = db.session.query(Transaction).filter_by(
                pay_period_id=head[1].id,
            ).one()
            if status == StatusEnum.DONE:
                paid(row, on=head[1].start_date)
            else:
                row.status_id = ref_cache.status_id(status)
            db.session.commit()

            assert "(Rent)" in _held(user_id, seed_periods[0])

    def test_a_template_row_the_owner_changed_is_refused(self, app, seed_user, seed_periods):
        """An override is the owner's figure, not the template's."""
        with app.app_context():
            user_id = seed_user["user"].id
            _monthly_bill_from(seed_user, date(2025, 12, 20))
            db.session.commit()
            head = _added_head(user_id, 2)
            db.session.query(Transaction).filter_by(
                pay_period_id=head[1].id,
            ).one().is_override = True
            db.session.commit()

            assert "(Rent)" in _held(user_id, seed_periods[0])

    def test_a_template_row_holding_a_purchase_is_refused(self, app, seed_user, seed_periods):
        """Untouched but for a purchase: the purchase is the owner's money."""
        with app.app_context():
            user_id = seed_user["user"].id
            _monthly_bill_from(seed_user, date(2025, 12, 20), is_envelope=True)
            db.session.commit()
            head = _added_head(user_id, 2)
            row = db.session.query(Transaction).filter_by(
                pay_period_id=head[1].id,
            ).one()
            bought(row, Decimal("20.00"), head[1].start_date)
            db.session.commit()

            assert "(Rent)" in _held(user_id, seed_periods[0])

    def test_a_transfer_made_by_hand_is_refused(self, app, seed_user, seed_periods):
        """A one-time transfer refuses the removal, counted as one item."""
        with app.app_context():
            user_id = seed_user["user"].id
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("500.00"),
            )
            db.session.commit()
            head = _added_head(user_id, 2)
            create_transfer(
                seed_user, seed_user["account"], savings, head[1],
                amount=Decimal("150.00"),
            )
            db.session.commit()

            message = _held(user_id, seed_periods[0])

            assert message.startswith("The 2025-12-19 paycheck holds 1 item ")

    def test_a_pay_stub_on_a_removed_payday_is_refused(self, app, seed_user, seed_periods):
        """A stub sits on a paycheck the app holds (R-SAL49)."""
        with app.app_context():
            user_id, head = self._world(seed_user)
            profile = make_salary_profile(seed_user, db.session)
            db.session.flush()
            db.session.add(PayStub(
                salary_profile_id=profile.id, payday=head[0].start_date,
                base_pay=Decimal("2884.62"),
            ))
            db.session.commit()

            assert _held(user_id, seed_periods[0]) == (
                "A pay stub is saved for 2025-12-05. Delete it first, or start "
                "from 2025-12-05 or earlier."
            )

    def test_a_template_row_paid_then_undone_goes_with_the_paycheck(
        self, app, seed_user, seed_periods,
    ):
        """The undo removes the payment, so the row is an untouched one again.

        It was refused in the ruled words (R-PC115, "Refuse, like every
        door") while a revert kept the payment on the row (R-BAL61).  Since
        step#6229 nothing the owner entered is left on it.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            _monthly_bill_from(seed_user, date(2025, 12, 20))
            db.session.commit()
            head = _added_head(user_id, 2)
            row = db.session.query(Transaction).filter_by(
                pay_period_id=head[1].id,
            ).one()
            row_id = row.id
            paid(row, on=head[1].start_date)
            db.session.commit()
            transaction_service.apply_requested_status(
                row, ref_cache.status_id(StatusEnum.PROJECTED),
            )
            db.session.commit()

            assert pay_period_admin.remove_earlier_pay_periods(
                user_id, seed_periods[0].id,
            ) == 2
            db.session.commit()

            assert db.session.query(Transaction).filter_by(
                id=row_id,
            ).count() == 0

    def test_a_transfer_paid_then_undone_goes_with_the_paycheck(
        self, app, seed_user, seed_periods,
    ):
        """The transfer's twin: both sides' records go at the undo, so nothing refuses.

        Each side kept its record through a revert until step#6229, and the
        transfer was named once in the refusal (R-PC115).
        """
        with app.app_context():
            user_id = seed_user["user"].id
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("500.00"),
            )
            # Savings' books must reach the added paychecks, or the books
            # bound (pay_calendar:C18-a) keeps the transfer out of them.
            restate_account_opening(db.session, savings, date(2023, 6, 1))
            _monthly_transfer_from(seed_user, savings, date(2025, 12, 20))
            db.session.commit()
            head = _added_head(user_id, 2)
            transfer_id = db.session.query(Transfer).filter_by(
                pay_period_id=head[1].id,
            ).one().id
            for status in (StatusEnum.DONE, StatusEnum.PROJECTED):
                transfer_service.update_transfer(
                    transfer_id, user_id, status_id=ref_cache.status_id(status),
                )
                db.session.commit()

            assert pay_period_admin.remove_earlier_pay_periods(
                user_id, seed_periods[0].id,
            ) == 2
            db.session.commit()

            assert db.session.query(Transfer).filter_by(
                id=transfer_id,
            ).count() == 0

    def test_template_rows_alone_go_with_the_paycheck(self, app, seed_user, seed_periods):
        """The control: the same world with nothing the owner made is removed."""
        with app.app_context():
            user_id = seed_user["user"].id
            _monthly_bill_from(seed_user, date(2025, 12, 6))
            db.session.commit()
            head = _added_head(user_id, 2)
            held = {period.id for period in head}
            assert db.session.query(Transaction).filter(
                Transaction.pay_period_id.in_(held),
            ).count() == 1

            assert pay_period_admin.remove_earlier_pay_periods(
                user_id, seed_periods[0].id,
            ) == 2
            db.session.commit()

            assert db.session.query(Transaction).filter(
                Transaction.pay_period_id.in_(held),
            ).count() == 0


class TestAnOpeningIsReFiled:
    """R-PC114 (amending R-PC109): an opening filed in an added paycheck is re-filed.

    The ledger files a line dated before the first paycheck in the EARLIEST
    one (R-PC53) -- so once a paycheck is added below the record, the books'
    or a loan's opening sits in it, and after the removal in the new first
    paycheck.
    """

    def test_an_account_opening_filed_in_an_added_paycheck_goes_back(
        self, app, seed_user, seed_periods,
    ):
        """Review 1's first probe: the add, then the removal."""
        with app.app_context():
            user_id = seed_user["user"].id
            head = _added_head(user_id, 2)
            db.session.commit()
            scenario = seed_user["scenario"].id
            nets = _opening_nets_by_period(scenario, seed_user["account"])
            added_first = head[0].id
            assert set(nets) == {added_first}, "the opening's money sits in the head"
            totals = worked_out_totals(db.session, user_id)

            assert pay_period_admin.remove_earlier_pay_periods(
                user_id, seed_periods[0].id,
            ) == 2
            db.session.commit()

            # Re-filed INTO THE NEW FIRST PAYCHECK (R-PC114's words), and
            # nowhere else, with every total as it was.
            assert _opening_nets_by_period(scenario, seed_user["account"]) == {
                seed_periods[0].id: nets[added_first],
            }
            assert worked_out_totals(db.session, user_id) == totals

    def test_a_loans_opening_filed_in_an_added_paycheck_goes_back(
        self, app, seed_user, seed_periods,
    ):
        """Review 1's second probe: a loan from 2020, then the add and the removal."""
        with app.app_context():
            user_id = seed_user["user"].id
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Car Loan", principal=Decimal("20000.00"), rate=Decimal("0.05"),
                    origination_date=date(2020, 1, 1),
                ),
            )
            db.session.commit()
            head = _added_head(user_id, 2)
            db.session.commit()
            scenario = seed_user["scenario"].id
            nets = _opening_nets_by_period(scenario, loan)
            added_first = head[0].id
            assert set(nets) == {added_first}, "the loan opening's money sits in the head"
            totals = worked_out_totals(db.session, user_id)

            assert pay_period_admin.remove_earlier_pay_periods(
                user_id, seed_periods[0].id,
            ) == 2
            db.session.commit()

            assert _opening_nets_by_period(scenario, loan) == {
                seed_periods[0].id: nets[added_first],
            }
            assert worked_out_totals(db.session, user_id) == totals


class TestNoWorkedOutTotalMoves:
    """ruling#2517: nothing is left for the deleted booked-total check to catch.

    A worked-out total moves only if a record holding money goes, and the
    gate refuses every row or transfer holding money the delete could take.
    What the head does hold is an opening filed in it, which names no
    paycheck, and the plan's rows, which the ledger's walk does not read.
    """

    def test_a_loans_and_an_accounts_openings_in_the_head_move_no_total(
        self, app, seed_user, seed_periods,
    ):
        """Openings and a loan's planned payments in the added paychecks; every total equal.

        A loan from 2020 and a monthly transfer into it from 2025-11-24, whose
        11-24 and 12-24 occurrences fall in the 11-21 and 12-19 paychecks the
        add records: a planned payment the delete takes, which must not move
        the loan's corrections.  Each opening files in the earliest paycheck,
        so in the head before the removal and in the first kept one after.
        """
        with app.app_context():
            user_id = seed_user["user"].id
            checking = seed_user["account"]
            loan = create_loan_account(
                seed_user, db.session,
                LoanSpec(
                    name="Car Loan", principal=Decimal("20000.00"), rate=Decimal("0.05"),
                    origination_date=date(2020, 1, 1),
                ),
            )
            _monthly_transfer_from(seed_user, loan, date(2025, 11, 24))
            db.session.commit()
            head = _added_head(user_id, 3)
            held = {period.id for period in head}
            db.session.commit()
            assert db.session.query(Transfer).filter(
                Transfer.pay_period_id.in_(held),
            ).count() == 2, "the head must hold the loan's planned payments"
            # The equity an account's opening books against, and a loan's: no
            # balance check here differs from its books, so neither books a
            # true-up there.
            openings = {
                LedgerAccountKindEnum.ANCHOR_EQUITY,
                LedgerAccountKindEnum.EQUITY_OPENING,
            }

            def _filed_openings():
                """Return the kinds of opening the worked-out ledger files, per paycheck."""
                filed = {}
                for _scenario_id, line in owner_worked_out_lines(db.session, user_id):
                    if line.key.kind in openings:
                        filed.setdefault(
                            filed_period_id(line, user_id), set(),
                        ).add(line.key.kind)
                return filed

            assert _filed_openings() == {head[0].id: openings}
            scenario = seed_user["scenario"].id
            before = worked_out_totals(db.session, user_id)
            # What each opening books, debit-positive: Checking's stated
            # $1,000.00, and the loan's principal owed, a liability's credit.
            assert before[(scenario, linked_key(checking))] == Decimal("1000.00")
            assert before[(scenario, linked_key(loan))] == Decimal("-20000.00")

            assert pay_period_admin.remove_earlier_pay_periods(
                user_id, seed_periods[0].id,
            ) == 3
            db.session.commit()

            assert worked_out_totals(db.session, user_id) == before
            assert _filed_openings() == {seed_periods[0].id: openings}
