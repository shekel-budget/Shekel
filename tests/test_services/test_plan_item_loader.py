"""
Shekel Budget App -- the ONE plan-item loader: a screen states its scope once (step#2130)

:func:`~app.services.cash_flow_set.load_plan_items` turns each part of a
:class:`~app.services.cash_flow_set.PlanScope` -- the cash-flow set, the
scenario, the window, live, the status band and expenses only -- into a clause
for BOTH parent tables, and answers one list: the bill rows by id, then the
transfer sides in transfer order.  Each case below seeds a row AND a transfer
for the part it grades, so a part spelled for one table only fails here.

The far-leg rule (which side of a transfer the set draws) is
:func:`~app.services.cash_flow_set.leg_accounts_shown`'s, graded in
``test_transfer_legs/test_the_grids_legs.py``; the screens' own loads are
graded in their screens' suites.
"""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.orm import joinedload

from app import ref_cache
from app.enums import StatusEnum, TxnTypeEnum
from app.extensions import db
from app.models.amount_ownership import AmountOwnership
from app.models.scenario import Scenario
from app.models.transaction import Transaction
from app.services import transfer_service
from app.services.balance_at import BalanceContext
from app.services.cash_flow_set import (
    AttributionSpan,
    CashFlowSet,
    DrawnSpan,
    Paychecks,
    PlanBand,
    PlanScope,
    load_plan_items,
)
from app.services.transfer_legs import cell_key
from app.utils.amount_relationships import transfer_period_load_option
from tests._empty import EMPTY_LIST
from tests._events import bought, paid, transferred
from tests._test_helpers import (
    capture_sql_statements,
    create_envelope_txn,
    create_savings_account,
    create_settled_cash_transaction,
    create_settled_transfer,
    create_transfer,
    generate_row_of,
    last_covered_day,
    make_expense_template,
    one_off_row_of,
)


def _row(seed_user, period, name, *, account=None, scenario=None,
         is_income=False, status=StatusEnum.PROJECTED, due_date=None):
    """Place a one-off row of *seed_user*'s in *period*, at *status*, flushed."""
    account = seed_user["account"] if account is None else account
    scenario = seed_user["scenario"] if scenario is None else scenario
    row = one_off_row_of(
        period, name=name, amount=Decimal("10.00"),
        user_id=seed_user["user"].id, account_id=account.id,
        scenario_id=scenario.id,
        transaction_type_id=ref_cache.txn_type_id(
            TxnTypeEnum.INCOME if is_income else TxnTypeEnum.EXPENSE,
        ),
        due_date=due_date,
    )
    row.status_id = ref_cache.status_id(status)
    db.session.flush()
    return row


def _cancelled_transfer(seed_user, from_account, to_account, period, amount):
    """Create a CANCELLED transfer through the creation door, flushed."""
    return transfer_service.create_transfer(transfer_service.TransferSpec(
        user_id=seed_user["user"].id,
        from_account_id=from_account.id,
        to_account_id=to_account.id,
        pay_period_id=period.id,
        scenario_id=seed_user["scenario"].id,
        amount_ownership=AmountOwnership.own(amount),
        status_id=ref_cache.status_id(StatusEnum.CANCELLED),
        category_id=None,
    ))


def _what_if(seed_user):
    """A second, non-baseline scenario of the seeded owner."""
    scenario = Scenario(
        user_id=seed_user["user"].id, name="What-if", is_baseline=False,
    )
    db.session.add(scenario)
    db.session.flush()
    return scenario


def _scope(seed_user, window, band, *, expenses_only=False, cash_flow=None):
    """The seeded owner's checking set behind *window* and *band*."""
    return PlanScope(
        cash_flow=(
            CashFlowSet.single(seed_user["account"])
            if cash_flow is None else cash_flow
        ),
        ctx=BalanceContext.build(seed_user["user"].id),
        window=window,
        band=band,
        expenses_only=expenses_only,
        money_on=(),
    )


def _keys(items):
    """The items' identities, in the order the loader answered them."""
    return [cell_key(item) for item in items]


class TestEveryScopePartOnBothTables:
    """One state holding, for each part, a row and a transfer inside it and outside it."""

    @pytest.fixture()
    def state(self, app, seed_user, seed_periods):
        """Seed checking's set with an item of each kind in and out of every part.

        Inside (period 0, baseline, live, on checking): a projected expense,
        a Paid expense, a cancelled expense and a projected income row (a
        row stored in Credit stood beside them until step#1034, no row
        storing Credit since, ruling#5552); a projected transfer out to savings, a projected one in
        from savings, a Paid one out and a cancelled one out.  Outside, one of
        each table per part: period 2, the what-if scenario, soft-deleted, on
        savings (not a member).  Amounts differ so no two ad-hoc transfers
        meet ``uq_transfers_adhoc_dedupe``.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            )
            other = create_savings_account(
                seed_user, db.session, "Other", Decimal("0.00"),
            )
            what_if = _what_if(seed_user)
            here, later = seed_periods[0], seed_periods[2]

            rows = {
                "projected": _row(seed_user, here, "Projected"),
                "paid": create_settled_cash_transaction(
                    seed_user, here, Decimal("20.00"), name="Paid",
                ),
                "cancelled": _row(
                    seed_user, here, "Cancelled", status=StatusEnum.CANCELLED,
                ),
                "income": _row(seed_user, here, "Income", is_income=True),
            }
            deleted_row = _row(seed_user, here, "Deleted")
            deleted_row.is_deleted = True
            _row(seed_user, later, "Later")
            _row(seed_user, here, "What-if", scenario=what_if)
            _row(seed_user, here, "On savings", account=savings)

            transfers = {
                "out": create_transfer(
                    seed_user, checking, savings, here,
                    amount=Decimal("101.00"),
                ),
                "in": create_transfer(
                    seed_user, savings, checking, here,
                    amount=Decimal("102.00"),
                ),
                "paid": create_settled_transfer(
                    seed_user, checking, savings, here,
                    amount=Decimal("103.00"),
                ),
                "cancelled": _cancelled_transfer(
                    seed_user, checking, savings, here, Decimal("104.00"),
                ),
            }
            deleted = create_transfer(
                seed_user, checking, savings, here,
                amount=Decimal("105.00"),
            )
            create_transfer(
                seed_user, checking, savings, later,
                amount=Decimal("106.00"),
            )
            create_transfer(
                seed_user, checking, savings, here,
                amount=Decimal("107.00"), scenario=what_if,
            )
            create_transfer(
                seed_user, savings, other, here,
                amount=Decimal("108.00"),
            )
            db.session.commit()
            transfer_service.hide_transfer(deleted.id, seed_user["user"].id)
            db.session.commit()
            yield {
                "rows": {name: row.id for name, row in rows.items()},
                "sides": {
                    name: (transfer.id, checking.id)
                    for name, transfer in transfers.items()
                },
                "window": Paychecks((here.id,)),
            }

    @pytest.mark.parametrize(
        ("band", "expenses_only", "row_names", "side_names"),
        [
            (
                PlanBand.EVERY, False,
                ["projected", "paid", "cancelled", "income"],
                ["out", "in", "paid", "cancelled"],
            ),
            (
                PlanBand.BALANCE_CONTRIBUTING, False,
                ["projected", "paid", "income"], ["out", "in", "paid"],
            ),
            (PlanBand.PROJECTED, False, ["projected", "income"], ["out", "in"]),
            (PlanBand.PROJECTED, True, ["projected"], ["out"]),
            (PlanBand.SETTLED, True, ["paid"], ["paid"]),
        ],
    )
    def test_the_band_and_expenses_select_alike_on_rows_and_sides(
        self, app, seed_user, state, band, expenses_only, row_names, side_names,
    ):
        """Each band admits the same statuses of a row and of a transfer.

        Every case drops the outside items alike -- period 2, the what-if
        scenario, the soft-deleted, savings' own row and the savings -> other
        transfer that touches no member -- so each expected list is the
        inside items the band (and expenses only) keeps: the rows by id, then
        the sides by transfer id, each on checking.  Expenses only drops the
        income row and the transfer INTO checking, whose side on checking is
        money arriving.
        """
        with app.app_context():
            items = load_plan_items(
                _scope(seed_user, state["window"], band,
                       expenses_only=expenses_only),
                (),
                (),
            )

            expected_rows = sorted(state["rows"][name] for name in row_names)
            expected_sides = sorted(state["sides"][name] for name in side_names)
            assert _keys(items) == [*expected_rows, *expected_sides]

    def test_holding_money_is_not_a_state(self, app, seed_user, seed_periods):
        """Open, paid and closed at $0.00, a row of each and a transfer of each (step#6232).

        An open envelope holds the $5.00 bought from it and is not closed; what was closed at
        nothing is closed and holds none; what was paid is both.  An open transfer is neither.
        """
        with app.app_context():
            checking, here = seed_user["account"], seed_periods[0]
            savings = create_savings_account(seed_user, db.session, "Savings", Decimal("0.00"))
            envelope = create_envelope_txn(
                seed_user, db.session, here, "Groceries", Decimal("50.00"),
            )
            bought(envelope, Decimal("5.00"), here.start_date)
            bill, nothing_paid = _row(seed_user, here, "Water"), _row(seed_user, here, "Gym")
            paid(bill)
            paid(nothing_paid, amount=Decimal("0.00"))
            sent, nothing_sent, _planned = (
                create_transfer(seed_user, checking, savings, here, amount=Decimal(amount))
                for amount in ("101.00", "102.00", "103.00")
            )
            transferred(sent)
            transferred(nothing_sent, amount=Decimal("0.00"))
            db.session.commit()

            holding_money, closed = (
                _keys(load_plan_items(
                    _scope(seed_user, Paychecks((here.id,)), band, expenses_only=True), (), (),
                ))
                for band in (PlanBand.HOLDS_MONEY, PlanBand.SETTLED)
            )
            assert holding_money == [envelope.id, bill.id, (sent.id, checking.id)]
            assert closed == [
                bill.id, nothing_paid.id, (sent.id, checking.id), (nothing_sent.id, checking.id),
            ]

    def test_money_on_the_balance_account_brings_in_the_row_it_belongs_to(
        self, app, seed_user, seed_periods,
    ):
        """A Savings bill paid from checking is loaded only when the scope asks (ruling#4938).

        Two $10.00 bills filed on Savings and settled, one from checking and
        one from Savings.  Neither is on a member of checking's set, so the
        grid's scope loads neither; the calendar's loads the one whose money
        left checking.
        """
        with app.app_context():
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("500.00"),
            )
            from_checking, _from_savings = (
                create_settled_cash_transaction(
                    seed_user, seed_periods[0], Decimal("10.00"),
                    account=savings, name=name,
                )
                for name in ("From checking", "From savings")
            )
            [payment] = from_checking.entries
            payment.account_id = seed_user["account"].id
            db.session.flush()
            scope = _scope(
                seed_user, Paychecks((seed_periods[0].id,)),
                PlanBand.BALANCE_CONTRIBUTING,
            )

            assert _keys(load_plan_items(scope, (), ())) == EMPTY_LIST
            assert _keys(load_plan_items(
                replace(scope, money_on=(seed_user["account"].id,)), (), (),
            )) == [from_checking.id]

    @pytest.mark.parametrize("band", [
        PlanBand.EVERY, PlanBand.BALANCE_CONTRIBUTING, PlanBand.PROJECTED,
    ])
    def test_an_open_envelope_off_the_set_is_drawn_for_its_money(
        self, app, seed_user, seed_periods, band,
    ):
        """A Savings envelope still open, with $5.00 of it bought from checking (ruling#4938).

        It is unpaid and on no account of checking's set, so the list of what is unpaid
        there does not hold it: the scope that asks for money on checking draws it once.
        One that asks for two accounts' money draws what either paid for (step#5116).
        """
        with app.app_context():
            here = seed_periods[0]
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("500.00"),
            )
            envelope = generate_row_of(
                make_expense_template(
                    db.session, seed_user, amount="50.00", name="Groceries",
                    category_key="Groceries", is_envelope=True, account=savings,
                ),
                here,
            )
            on_checking = create_envelope_txn(
                seed_user, db.session, here, "Fuel", Decimal("40.00"),
            )
            for row in (envelope, on_checking):
                bought(row, Decimal("5.00"), here.start_date, account=seed_user["account"])
            db.session.commit()
            scope = _scope(seed_user, Paychecks((here.id,)), band)

            assert _keys(load_plan_items(scope, (), ())) == [on_checking.id]
            for money_on in (
                (seed_user["account"].id,), (seed_user["account"].id, savings.id),
                (savings.id, seed_user["account"].id),
            ):
                assert _keys(load_plan_items(
                    replace(scope, money_on=money_on), (), (),
                )) == [envelope.id, on_checking.id]
            assert _keys(load_plan_items(
                replace(scope, money_on=(savings.id,)), (), (),
            )) == [on_checking.id]


class TestTheAttributionSpan:
    """An item belongs to a span by ``COALESCE(due_date, its period's start)``."""

    def test_a_row_and_a_transfer_are_the_span_their_day_falls_in(
        self, app, seed_user, seed_periods,
    ):
        """Filed in period 0 but due inside period 2's span: in period 2's span.

        Filed in period 2 but due on period 0's start: in neither period 2's
        span nor period 0's membership answer for the span.  A transfer with
        no due date falls back to its period's start (period 2's), so it is
        in period 2's span; a row cannot be built undated, so the fallback is
        graded on the transfer.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            )
            early, late = seed_periods[0], seed_periods[2]
            inside_day = late.start_date + timedelta(days=3)
            early_row = _row(seed_user, early, "Due late", due_date=inside_day)
            _row(seed_user, late, "Due early", due_date=early.start_date)
            early_transfer = create_transfer(
                seed_user, checking, savings, early,
                amount=Decimal("201.00"), due_date=inside_day,
            )
            create_transfer(
                seed_user, checking, savings, late,
                amount=Decimal("202.00"), due_date=early.start_date,
            )
            undated = create_transfer(
                seed_user, checking, savings, late,
                amount=Decimal("203.00"),
            )
            db.session.commit()
            assert undated.due_date is None

            items = load_plan_items(
                _scope(
                    seed_user,
                    AttributionSpan(late.start_date, last_covered_day(late)),
                    PlanBand.EVERY,
                ),
                (),
                (),
            )

            assert _keys(items) == [
                early_row.id,
                (early_transfer.id, checking.id),
                (undated.id, checking.id),
            ]

    def test_a_transfer_filed_under_another_owners_period_is_in_no_span(
        self, app, seed_user, seed_periods, seed_second_periods,
    ):
        """The joined period must be the transfer's own owner's.

        A row's period is held to its owner by ``fk_transactions_owner_period``
        and a transfer's by no key, so this case moves an undated, paid transfer
        onto the SECOND owner's period 2 (the same dates as the first
        owner's) in SQL, the one writer that can.  Its fallback day would be
        that period's start, inside the span, so only the owner term keeps it
        out.  An unpaid one in that state is refused by name, as every balance
        refuses it (a Decision on step#5219), and not left out in silence.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            )
            late = seed_periods[2]
            span = AttributionSpan(late.start_date, last_covered_day(late))

            def stray(transfer):
                """File *transfer* under the second owner's period 2, and load the span."""
                db.session.commit()
                db.session.execute(
                    text(
                        "UPDATE budget.transfers SET pay_period_id = :period "
                        "WHERE id = :transfer"
                    ),
                    {"period": seed_second_periods[2].id, "transfer": transfer.id},
                )
                db.session.commit()
                return load_plan_items(_scope(seed_user, span, PlanBand.EVERY), (), ())

            assert seed_second_periods[2].start_date == late.start_date
            assert _keys(stray(create_settled_transfer(
                seed_user, checking, savings, late, amount=Decimal("204.00"),
            ))) == EMPTY_LIST
            with pytest.raises(RuntimeError, match="pay calendar does not hold"):
                stray(create_transfer(
                    seed_user, checking, savings, late, amount=Decimal("205.00"),
                ))


class TestTheDrawnSpan:
    """An item is loaded where it is filed in a paycheck of the span or dated in it."""

    @pytest.mark.parametrize("is_paid", [False, True])
    def test_a_paid_item_and_an_unpaid_one_are_held_by_one_rule(
        self, app, seed_user, seed_periods, is_paid,
    ):
        """Three bills and period 2's span: filed there, dated there, and neither.

        The first is filed in period 2 and dated in period 0, the second the other way
        about, the third in period 0 on both counts.  The unpaid ones come from the pass's
        one list and the paid ones from a query, and each answers the first two.
        """
        with app.app_context():
            early, late = seed_periods[0], seed_periods[2]
            inside = late.start_date + timedelta(days=3)
            rows = [
                _row(seed_user, filed, name, due_date=due)
                for name, filed, due in (
                    ("Filed there", late, early.start_date),
                    ("Dated there", early, inside),
                    ("Neither", early, early.start_date),
                )
            ]
            if is_paid:
                for row in rows:
                    paid(row)
            db.session.commit()

            items = load_plan_items(
                _scope(
                    seed_user,
                    DrawnSpan((late.id,), late.start_date, last_covered_day(late)),
                    PlanBand.BALANCE_CONTRIBUTING,
                ),
                (),
                (),
            )

            assert _keys(items) == [row.id for row in rows[:2]]

    def test_an_undated_transfer_is_held_by_its_paycheck_alone(
        self, app, seed_user, seed_periods,
    ):
        """Two unpaid transfers with no due date, and period 2's span holds the one in it."""
        with app.app_context():
            checking = seed_user["account"]
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            )
            late = seed_periods[2]
            _outside, inside = (
                create_transfer(
                    seed_user, checking, savings, period, amount=Decimal("205.00"),
                )
                for period in (seed_periods[0], late)
            )
            db.session.commit()
            assert inside.due_date is None

            items = load_plan_items(
                _scope(
                    seed_user,
                    DrawnSpan((late.id,), late.start_date, last_covered_day(late)),
                    PlanBand.BALANCE_CONTRIBUTING,
                ),
                (),
                (),
            )

            assert _keys(items) == [(inside.id, checking.id)]


class TestTheListsOrder:
    """Rows by id, then sides by transfer id: finding#2186."""

    def test_rows_load_in_id_order_whatever_the_heap_holds(self, app, seed_user, seed_periods):
        """Two rows answer in id order after the first is moved to the next paycheck.

        The move rewrites an INDEXED column, so the first row's new version
        lands after the second's in the heap and in the period index alike:
        a scan with no ORDER BY, sequential or by index, returns the second
        first -- the planner-chosen order a grid cell drew before this step
        (finding#2186).
        """
        with app.app_context():
            first = _row(seed_user, seed_periods[0], "First")
            second = _row(seed_user, seed_periods[0], "Second")
            db.session.commit()
            first.pay_period_id = seed_periods[1].id
            db.session.commit()
            window = Paychecks((seed_periods[0].id, seed_periods[1].id))

            items = load_plan_items(
                _scope(seed_user, window, PlanBand.EVERY), (), (),
            )

            assert _keys(items) == [first.id, second.id]

    def test_sides_load_in_transfer_id_order_whatever_the_heap_holds(
        self, app, seed_user, seed_periods,
    ):
        """Two transfers' sides answer in transfer id order after the first is moved.

        The rows case's technique, for the transfer table: the move to the
        next paycheck goes through the transfer door and rewrites
        ``pay_period_id``, an INDEXED column (``idx_transfers_period_scenario``),
        so the first transfer's new version lands after the second's and a
        scan with no ORDER BY returns the second first.  Every other fixture
        creates its transfers in id order, which is why the sides' ORDER BY
        stood ungraded until the adversarial review of step#2130 deleted it
        and 869 tests stayed green.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            )
            first = create_transfer(
                seed_user, checking, savings, seed_periods[0],
                amount=Decimal("301.00"),
            )
            second = create_transfer(
                seed_user, checking, savings, seed_periods[0],
                amount=Decimal("302.00"),
            )
            db.session.commit()
            transfer_service.update_transfer(
                first.id, seed_user["user"].id, pay_period_id=seed_periods[1].id,
            )
            db.session.commit()
            window = Paychecks((seed_periods[0].id, seed_periods[1].id))

            items = load_plan_items(
                _scope(seed_user, window, PlanBand.EVERY), (), (),
            )

            assert _keys(items) == [
                (first.id, checking.id), (second.id, checking.id),
            ]


class TestWhatTheLoaderIssues:
    """Statements: none for an empty window, and the records' one only when asked."""

    def test_an_empty_paycheck_window_issues_nothing(self, app, seed_user):
        """``Paychecks(())`` answers ``[]`` before any statement."""
        with app.app_context():
            scope = _scope(seed_user, Paychecks(()), PlanBand.EVERY)
            items, statements = capture_sql_statements(
                lambda: load_plan_items(scope, (), ()),
            )
            assert items == EMPTY_LIST
            assert statements == EMPTY_LIST

    def test_each_table_takes_the_loads_its_screen_names_and_no_other(
        self, app, seed_user, seed_periods,
    ):
        """A row and a transfer come back with what the screen named loaded, and nothing more.

        What pricing reads is the amount model's to load (task#4569,
        ruling#4121), so the loader adds no load of its own to either
        table: it applied a transfer's whole pricing chain to every screen
        until that task.  Asked for nothing, a row's definition and a
        transfer's definition and period stay unloaded; asked for a row's
        definition and a transfer's period (the dashboard's two reads of
        that kind), exactly those load, and what pricing reads beneath the
        definition does not.  The session is emptied before each load, so
        neither inherits the other's loaded state.  Both are paid: an unpaid one
        comes with its definition, from the pass's one list (step#5219).
        """
        with app.app_context():
            period = seed_periods[0]
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            )
            paid(_row(seed_user, period, "Bill"))
            create_settled_transfer(
                seed_user, seed_user["account"], savings, period,
                amount=Decimal("250.00"),
            )
            db.session.commit()
            scope = _scope(seed_user, Paychecks((period.id,)), PlanBand.EVERY)

            db.session.expunge_all()
            [row, side] = load_plan_items(scope, (), ())
            assert {"template", "entries"} <= inspect(row).unloaded
            assert {"template", "pay_period"} <= inspect(side.transfer).unloaded

            db.session.expunge_all()
            [row, side] = load_plan_items(
                scope,
                (joinedload(Transaction.template),),
                (transfer_period_load_option(),),
            )
            assert "template" not in inspect(row).unloaded
            assert "entries" in inspect(row).unloaded
            assert {"amount_versions", "salary_profiles"} <= (
                inspect(row.template).unloaded
            )
            assert "pay_period" not in inspect(side.transfer).unloaded
            assert "template" in inspect(side.transfer).unloaded

    def test_side_records_load_every_sides_record_in_one_more_statement(
        self, app, seed_user, seed_periods,
    ):
        """With ``side_records`` a settled side's record reads no statement.

        Without it the record is read lazily, one statement at the read; with
        it that statement moves into the load (one more than the plain load)
        and the read issues none.  The identity map is emptied before each
        load, so neither inherits the other's loaded lists.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = create_savings_account(
                seed_user, db.session, "Savings", Decimal("0.00"),
            )
            period = seed_periods[0]
            settled = create_settled_transfer(
                seed_user, checking, savings, period,
                amount=Decimal("250.00"),
            )
            db.session.commit()
            settled_id = settled.id
            scope = _scope(seed_user, Paychecks((period.id,)), PlanBand.SETTLED)

            db.session.expunge_all()
            [plain], plain_load = capture_sql_statements(
                lambda: load_plan_items(scope, (), ()),
            )
            _record, plain_read = capture_sql_statements(lambda: plain.record)
            db.session.expunge_all()
            [loaded], loaded_load = capture_sql_statements(
                lambda: load_plan_items(scope, (), (), side_records=True),
            )
            record, loaded_read = capture_sql_statements(lambda: loaded.record)

            assert len(plain_read) == 1
            assert (len(loaded_load), len(loaded_read)) == (len(plain_load) + 1, 0)
            assert record is not None and record.expense_transfer_id == settled_id
