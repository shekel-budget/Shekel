"""The income arm and a transfer's two sides: a paycheck covered in its own direction, both sides
of a transfer covered, its lifecycle, and a loan payment's loan-side record.
"""

from datetime import timedelta
from decimal import Decimal

from app import ref_cache
from app.enums import LedgerAccountClassEnum, StatusEnum
from app.extensions import db
from app.services import (
    balance_at,
    cash_ledger,
    money_writer,
    row_valuation,
    transfer_service,
)
from app.services.money_moved import moved_on
from app.services.transfer_legs import parent_of
from app.services.ledger_lines import transit_key
from app.utils.dates import display_today
from tests._empty import EMPTY_DICT
from tests._events import (
    BankDay,
    HowKnown,
    all_events,
    event,
    event_of,
    events_of,
    payment_of,
    side_on,
)
from tests._ledger_reads import (
    account_net,
    budgeted_lines,
    ledger_net,
    linked_key_of,
    posted_loan_balance_at,
)
from tests._paid_on import paid_on
from tests._records_oracle import posted_purchase_effect, settled_transfer_effect
from tests._test_helpers import (
    an_entered_day,
    create_loan_account,
    create_savings_account,
    generate_row_of,
    installment_day,
    make_income_template,
    on_both_sides,
)

from ._helpers import (
    _settle,
    _revert,
    _take_away,
    _per_day,
    _latest_anchor,
    _legs_of,
    _settled_pair,
)


def _paycheck(seed_user, period, amount="2572.78"):
    """One engine-generated income row of a fresh definition."""
    template = make_income_template(
        db.session, seed_user, amount=amount, name="Paycheck",
    )
    return generate_row_of(template, period)


class TestAPaycheckIsCoveredInItsOwnDirection:
    """Plan step X-bi-3b: the INCOME arm, and the control that names it.

    A settled paycheck is covered exactly as a bill is, and every reader of
    its movement reads ``+figure``: the walk's fact (``is_income`` and the
    delta both the parent's), the posted ledger's cash net, the ledger legs'
    kind and class, and the family valuation.  The plan's own control is the
    ``+figure`` assertion below: with the seam's income half deleted and the
    direction still spelled ``-amount`` anywhere, the fold reads
    ``-2572.78`` for a ``$2,572.78`` paycheck -- wrong by twice the figure.
    """

    def test_a_paycheck_settles_with_a_movement_reading_plus_figure(
        self, app, seed_user, seed_periods,
    ):
        """A ``$2,572.78`` paycheck, received, is one movement of ``+$2,572.78``."""
        with app.app_context():
            txn = _paycheck(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            assert txn.status.is_settled
            movement = payment_of(txn)
            assert movement.amount == Decimal("2572.78")
            # The movement carries the money IN: the fact says income, and
            # says +figure; the row is worth that movement (R-BAL81).
            facts = [
                fact for fact in moved_on(txn.account_id, txn.scenario_id)
                if fact.side.id == movement.ref
            ]
            assert len(facts) == 1
            assert facts[0].plan.is_income is True
            assert facts[0].amount == Decimal("2572.78")
            assert paid_on(txn, txn.account_id) == Decimal("2572.78")

    def test_the_fold_reads_the_movement_and_nothing_without_it(
        self, app, seed_user, seed_periods,
    ):
        """The movement IS the fold for income exactly as for a bill (R-BAL80)."""
        with app.app_context():
            txn = _paycheck(seed_user, seed_periods[0])
            _settle(txn)
            db.session.flush()
            account_id, scenario_id = txn.account_id, txn.scenario_id
            with_movement = _per_day(moved_on(account_id, scenario_id))
            assert with_movement[payment_of(txn).happened_on] == Decimal("2572.78")
            [share] = txn.payments
            _take_away(share.event)
            # Worth nothing without its movement (R-BAL81), as the fold reads.
            assert paid_on(txn, txn.account_id) == Decimal("0")
            assert _per_day(moved_on(account_id, scenario_id)) == EMPTY_DICT

    def test_the_posted_ledger_books_the_family_as_income(
        self, app, seed_user, seed_periods,
    ):
        """The cash net rises by the figure; the movement's legs are income.

        The counter leg lands in an INCOME-class category account, the
        parent's class read through the one mapping the worked-out read uses
        (``ledger_lines.ledger_class_of``).  Measured as a DELTA: the fixture's
        own opening correction already sits on the cash ledger.
        """
        with app.app_context():
            txn = _paycheck(seed_user, seed_periods[0])
            cash = linked_key_of(db.session, txn.account_id)
            before = ledger_net(db.session, cash, txn.scenario_id)
            _settle(txn)
            db.session.flush()
            after = ledger_net(db.session, cash, txn.scenario_id)
            assert after - before == Decimal("2572.78")
            lines = budgeted_lines(db.session, txn.scenario_id)
            [counter] = {line.key for line in lines} - {cash}
            assert len(lines) == 2
            assert {line.key: line.amount for line in lines} == {
                cash: Decimal("2572.78"),
                counter: Decimal("-2572.78"),
            }
            assert counter.ledger_class is LedgerAccountClassEnum.INCOME

    def test_an_undo_removes_it_and_the_ledger_moves_back(
        self, app, seed_user, seed_periods,
    ):
        """A ``$2,572.78`` paycheck received and undone, then received again from the plan.

        The payment goes with the undo (step#6229; it was kept un-dated until
        then), the ledger is as before, and the next Received books the plan's
        ``$2,572.78`` on a new movement.
        """
        with app.app_context():
            txn = _paycheck(seed_user, seed_periods[0])
            cash = linked_key_of(db.session, txn.account_id)
            before = ledger_net(db.session, cash, txn.scenario_id)
            _settle(txn)
            db.session.flush()
            movement_id = payment_of(txn).ref
            assert ledger_net(db.session, cash, txn.scenario_id) - before == Decimal("2572.78")
            _revert(txn)
            db.session.flush()
            assert not events_of(txn)
            assert event(movement_id) is None
            assert ledger_net(db.session, cash, txn.scenario_id) == before
            _settle(txn)
            db.session.flush()
            again = payment_of(txn)
            assert again.ref != movement_id
            assert again.amount == Decimal("2572.78")


def _leg_again(leg):
    """Return *leg* read afresh: its transfer's same side, as :func:`_legs_of` reads it."""
    expense, income = _legs_of(leg.transfer)
    return income if leg.is_income else expense


class TestATransferIsCoveredOnBothLegs:
    """Plan step X-bi-3c: each leg of a settled transfer holds its movement.

    The transfer settle reaches the seam through ``transfer_service``
    (Invariant 4), so both legs are covered by the ONE writer a bill and a
    paycheck are (ruling **R-BAL41**); each movement moves in its own leg's
    direction.  Each leg is read as its TRANSFER and its side's record, which
    hangs off the transfer since plan step balance:X-bi-6-4d-2 (off the side's
    shadow until then; ruling R-BAL167 classes 1 and 4, :func:`_legs_of`).
    The ledger books each side's movement against the owner's
    transfers-in-transit account, and nothing for the transfer whole (ruling
    **R-BAL45**, built at plan step ``balance:X-bi-6-3``); the walk reads each
    leg's movement and nothing of the leg (ruling **R-BAL80**), and each leg
    is worth its movement (ruling **R-BAL81**), so the fold reads nothing for
    a leg without one -- the control below.  Worked on ``$500.00`` Checking
    -> Savings.
    """

    def test_each_leg_holds_one_movement_in_its_own_direction(
        self, app, seed_user, seed_periods,
    ):
        """A ``$500.00`` transfer, paid, is one dated movement on each of its two sides."""
        with app.app_context():
            xfer, expense, income = _settled_pair(seed_user, seed_periods[0])
            moved = event_of(xfer)
            assert moved.amount == Decimal("500.00")
            for leg in (expense, income):
                assert leg.status.is_settled
                # Paid was pressed and no day given: none is stored but the day of the
                # press, which each side's is worked out from (step#7250).
                assert leg.record.stated_bank_day is None
                assert leg.record.event.occurred_on == display_today()
                assert leg.record.account_id == leg.account_id
                # The leg is worth what its side moves (R-BAL81).
                assert paid_on(leg, leg.account_id) == (
                    Decimal("500.00") if leg.is_income else Decimal("-500.00")
                )
            facts = {
                leg.cell_key: [
                    fact for fact in moved_on(leg.account_id, leg.scenario_id)
                    if fact.side.id == leg.record.id
                ]
                for leg in (expense, income)
            }
            assert [fact.amount for fact in facts[expense.cell_key]] == [Decimal("-500.00")]
            assert [fact.plan.is_income for fact in facts[expense.cell_key]] == [False]
            assert [fact.amount for fact in facts[income.cell_key]] == [Decimal("500.00")]
            assert [fact.plan.is_income for fact in facts[income.cell_key]] == [True]

    def test_the_fold_reads_each_legs_movement_and_nothing_without_it(
        self, app, seed_user, seed_periods,
    ):
        """The transfer's one event IS the fold on both of its accounts (R-BAL80)."""
        with app.app_context():
            xfer, expense, income = _settled_pair(seed_user, seed_periods[0])
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id, side_days=on_both_sides(
                    expense.account_id, income.account_id, an_entered_day(display_today()),
                ),
            )
            db.session.flush()
            expected = {
                expense.account_id: Decimal("-500.00"), income.account_id: Decimal("500.00"),
            }
            for account_id, figure in expected.items():
                assert _per_day(moved_on(account_id, xfer.scenario_id)) == {
                    display_today(): figure,
                }

            _take_away(xfer.event)

            for leg in _legs_of(xfer):
                assert paid_on(leg, leg.account_id) == Decimal("0")
                assert _per_day(moved_on(leg.account_id, xfer.scenario_id)) == EMPTY_DICT

    def test_the_ledger_books_each_movement_against_transit_and_nothing_whole(
        self, app, seed_user, seed_periods,
    ):
        """Ruling R-BAL45's ENDPOINT as the ledger shows it, graded by the oracle.

        Re-expressed from ``test_the_ledger_books_the_pair_whole_and_the_
        movements_nowhere`` at plan step ``balance:X-bi-6-3`` (ruling
        **R-BAL101**), which pinned the interval that step closes.  The cash
        nets move by exactly the figure on each account, the oracle's
        per-account identity holds on both, and the owner's
        Transfers-in-transit account nets to zero.  A movement booked beside a
        whole-pair line would read ``$1,000.00`` against the oracle's
        ``$500.00`` on that account.
        """
        with app.app_context():
            # Opened BEFORE the settle day, so the pair rides on top of the
            # opening instead of being absorbed by an assertion on the same
            # day (the lifecycle suite's stated precondition for this identity).
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
                observed_on=seed_periods[0].start_date,
            )
            accounts = (seed_user["account"], savings)
            scenario_id = seed_user["scenario"].id
            before = {
                account.id: account_net(db.session, account.id, scenario_id)
                for account in accounts
            }
            _settled_pair(seed_user, seed_periods[0], to_account=savings)
            after = {
                account.id: account_net(db.session, account.id, scenario_id)
                for account in accounts
            }
            assert after[accounts[0].id] - before[accounts[0].id] == Decimal("-500.00")
            assert after[savings.id] - before[savings.id] == Decimal("500.00")
            assert ledger_net(db.session, transit_key(), scenario_id) == Decimal("0.00")
            for account in accounts:
                opening = Decimal(str(cash_ledger.resolve_anchor(account).balance))
                assert account_net(db.session, account.id, scenario_id) == (
                    opening
                    + settled_transfer_effect(account.id, scenario_id)
                    + posted_purchase_effect(account.id, scenario_id)
                )

    def test_an_undo_removes_both_movements_and_the_pairs_lines_go(
        self, app, seed_user, seed_periods,
    ):
        """Both sides' records and the transfer's one figure go with the undo (step#6229)."""
        with app.app_context():
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
                observed_on=seed_periods[0].start_date,
            )
            account_ids = (seed_user["account"].id, savings.id)
            scenario_id = seed_user["scenario"].id
            before = {
                account_id: account_net(db.session, account_id, scenario_id)
                for account_id in account_ids
            }
            xfer, _, _ = _settled_pair(
                seed_user, seed_periods[0], to_account=savings,
            )
            assert account_net(db.session, savings.id, scenario_id) != before[savings.id]
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id,
                status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            )
            db.session.flush()
            # Each kept its record un-dated, and the transfer its ``$500.00``,
            # until step#6229 (ruling R-BAL61).
            for leg in _legs_of(xfer):
                assert not leg.status.is_settled
                assert leg.record is None
            assert not events_of(xfer)
            assert xfer.settled_figure is None
            assert {
                account_id: account_net(db.session, account_id, scenario_id)
                for account_id in account_ids
            } == before

    def test_the_reconcile_ticks_link_reaches_the_leg_and_its_movement_alone(
        self, app, seed_user, seed_periods,
    ):
        """``money_writer.in_balance`` links the side it is given, and never the other."""
        with app.app_context():
            xfer, expense, _ = _settled_pair(seed_user, seed_periods[0])
            anchor = _latest_anchor(expense.account_id)
            money_writer.in_balance([expense.record.id], anchor.id)
            db.session.flush()
            assert [side.in_balance_id for side in event_of(xfer).sides] == [
                anchor.id, None,
            ]

    def test_a_settle_day_correction_moves_both_movements(
        self, app, seed_user, seed_periods,
    ):
        """A paid transfer re-dated three days earlier moves both sides' bank days there."""
        with app.app_context():
            xfer, _, _ = _settled_pair(seed_user, seed_periods[0])
            corrected = event_of(xfer).sides[0].bank_day.day - timedelta(days=3)
            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id,
                side_days=on_both_sides(
                    xfer.from_account_id, xfer.to_account_id,
                    an_entered_day(corrected),
                ),
            )
            db.session.flush()
            assert [side.bank_day for side in event_of(xfer).sides] == [
                BankDay(corrected, HowKnown.OWNER),
            ] * 2


class TestATransfersMovementsFollowItsLifecycle:
    """Soft delete, restore and hard delete (R-BAL46)."""

    def test_an_undone_transfer_hidden_and_restored_is_a_plan(
        self, app, seed_user, seed_periods,
    ):
        """The undo took both sides' records: hidden with its item and restored, it holds none."""
        with app.app_context():
            xfer, _, _ = _settled_pair(seed_user, seed_periods[0])
            user_id = seed_user["user"].id
            transfer_service.update_transfer(
                xfer.id, user_id,
                status_id=ref_cache.status_id(StatusEnum.PROJECTED),
            )
            db.session.flush()
            assert not events_of(xfer)
            transfer_service.hide_transfer(xfer.id, user_id)
            db.session.flush()
            transfer_service.restore_transfer(xfer.id, user_id)
            db.session.flush()
            for leg in _legs_of(xfer):
                assert not leg.status.is_settled
                assert leg.record is None
            assert not events_of(xfer)

    def test_a_hard_deleted_transfer_takes_its_movements_with_it(
        self, app, seed_user, seed_periods,
    ):
        """Deleting a paid transfer for good leaves no payment behind."""
        with app.app_context():
            xfer, _, _ = _settled_pair(seed_user, seed_periods[0])
            db.session.commit()
            transfer_service.delete_transfer(xfer.id, seed_user["user"].id)
            db.session.commit()
            assert not all_events()


class TestALoanPaymentReStatedAtZeroMovesTheLoansPosition:
    """The loan replay prices a payment by what moved for its transfer.

    Every loan reader values a payment's loan side by its one event
    (``row_valuation.settled_contribution`` of its parent).  Re-stated as a close of nothing,
    a write around the doors, it is nothing moved, the loan's position moves with it, and the
    worked-out ledger follows the records to the position.
    """

    def test_a_zero_close_is_worth_nothing_to_the_loan_and_moves_its_position(
        self, app, seed_user, seed_periods,
    ):
        """Its ``$1,910.95`` payment closed at ``$0.00``, a paid-off loan owes ``$1,004.17``."""
        with app.app_context():
            loan = create_loan_account(seed_user, db.session)
            db.session.flush()
            xfer, _, income = _settled_pair(
                seed_user, seed_periods[0], to_account=loan, amount="1910.95",
                due_date=installment_day(loan, seed_periods[0]),
            )
            db.session.commit()
            user_id, scenario_id = seed_user["user"].id, seed_user["scenario"].id
            as_of = side_on(event_of(xfer), loan).bank_day.day

            def _read():
                ctx = balance_at.BalanceContext.build(user_id, as_of=as_of)
                return balance_at.positions(loan, ctx, [as_of])[as_of]

            assert row_valuation.settled_contribution(parent_of(income)) == Decimal("1910.95")
            with_movement = _read()
            # A paid transfer with no event is one closed at $0.00 (ruling R-BAL82).
            _take_away(xfer.event)
            db.session.commit()
            assert xfer.status.is_settled
            income = _leg_again(income)
            assert row_valuation.settled_contribution(parent_of(income)) == Decimal("0")
            without_movement = _read()
            # A $1,000.00 loan at 5%, which the $1,910.95 paid off.  At the
            # $0.00 close nothing paid it, and the missed installment charges
            # 1000 x 0.05 / 12 = 4.17: 1,004.17 owed.
            assert with_movement == Decimal("0.00")
            assert without_movement == Decimal("1004.17")
            # The worked-out ledger follows the records to the position.
            assert posted_loan_balance_at(
                loan.id, scenario_id, as_of,
            ) == Decimal("1004.17")
