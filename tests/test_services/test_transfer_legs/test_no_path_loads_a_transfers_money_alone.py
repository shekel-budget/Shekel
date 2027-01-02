"""No page or act loads what moved for one transfer on its own.

**finding#2067**: **ruling#1984** made a transfer side's record a
read off what is stored, and said a forgotten pre-load costs a query, never a
wrong answer, which statement-count tests guard.  Only the popover
(``test_transfer_popover_loads_its_records_once``) and the two mechanisms
themselves (``test_a_sides_record_is_read_off_its_transfers_event``) had one,
so a pre-load deleted from any other path passed the suite.
**ruling#2136** (developer 2026-10-28) then placed every fetch: what moved is
loaded only where something reads it, every transfer in ONE statement
(``transfer_legs.preload_side_records``), or filled at no cost by a loader that
built the side FROM its record (``recorded_transfer_legs``,
``movement_parent``) -- never one transfer at a time.

**So every path takes the same control: inside it, no transfer's money is
loaded alone.**  :func:`_loaded_alone` collects each load a read of one
transfer's event, or of that event's sides or shares, starts for itself, and
each case below asserts it collects none while its fixture holds transfers the
path draws.  The pre-load and the fill start none, so neither is collected.
Zero holds whatever rows the fixture builds, where a total statement count
pinned today's figure would break on unrelated work.  Each page case holds
planned transfers too, since a page of Paid ones alone hides a read of a
planned one's behind the fold's fill (the review of task#2086, finding M2).

**What makes each control fire is named in its docstring.**  The last three
classes hold the ruling's other halves: an act that reads no record fetches
none (task#2138), one transfer's act fetches what moved once (finding#2147) and
once more for the cell it draws after the save (a Decision on step#6533), and a
batch act fetches its transfers' in one pre-load for all of them while its
reader fetches none (finding L1).  :func:`_money_fetches` counts those.
"""

from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import ColumnElement, Join, Select, event, inspect
from sqlalchemy.orm import Session
from sqlalchemy.sql import visitors

from app import ref_cache
from app.enums import StatusEnum
from app.extensions import db
from app.models.financial_event import EventShare, EventSide, FinancialEvent
from app.models.transfer import Transfer
from app.services import (
    reconcile_service,
    statement_match,
    transfer_service,
)
from app.services.balance_at import BalanceContext
from app.services.money_moved import moved_on
from app.services.statement_match import RowKind
from app.services.statement_match._valuation import repriced
from app.services.transfer_legs import preload_side_records, transfer_side_leg
from app.utils.dates import display_today
from tests._empty import EMPTY_LIST
from tests._match_submission import a_submission
from tests._reconcile_ticks import panel_typed_for
from tests._review_pass import a_scope, answered
from tests._statement_rows import a_bank_line, an_import
from tests._test_helpers import outstanding_set_of
from tests._test_helpers import (
    LoanSpec,
    create_loan_account,
    create_settled_transfer,
    create_transfer,
    installment_day,
    open_books_before_the_first_assertion,
)

from ._helpers import _savings


#: The header an HTMX swap sends, which the grid's transfer doors are reached
#: with.  Without it the pulse redirects to the dashboard and an Analytics tab
#: answers with its page shell, so neither would reach the section it draws.
_HTMX = {"HX-Request": "true"}


#: The columns that say which transfer what moved was for: its event's, and each side's.
_LINKS = (
    FinancialEvent.__table__.c.transfer_id,
    EventSide.__table__.c.transfer_id,
    EventSide.__table__.c.from_transfer_id,
    EventSide.__table__.c.to_transfer_id,
)

#: What a transfer's money is stored as, which a read of one event loads.
_MONEY = (FinancialEvent, EventSide, EventShare)


def _asks_which_transfer(statement) -> bool:
    """Return whether *statement*'s criteria name the transfer some money moved for.

    The criteria are a SELECT's WHERE clause and the ON clause of every join
    in its FROM list (``get_final_froms``, which computes the joins an eager
    load adds too), and never its columns.  A column counts by lineage
    (``shares_lineage``), so the ORM's annotated spelling of a link and an
    aliased one both name it.

    Args:
        statement: The statement a session is about to execute.
    """
    if not isinstance(statement, Select):
        return False
    criteria = [] if statement.whereclause is None else [statement.whereclause]
    criteria.extend(
        node.onclause
        for source in statement.get_final_froms()
        for node in visitors.iterate(source)
        if isinstance(node, Join) and node.onclause is not None
    )
    return any(
        link.shares_lineage(node)
        for criterion in criteria
        for node in visitors.iterate(criterion)
        if isinstance(node, ColumnElement)
        for link in _LINKS
    )


@contextmanager
def _collecting(collect):
    """Collect what *collect* answers for each statement a session executes inside this block.

    Args:
        collect: ``ORMExecuteState -> item or None``; ``None`` collects nothing.

    Yields:
        The items, appended in execution order as the block runs.
    """
    found = []

    def _record(orm_state):
        item = collect(orm_state)
        if item is not None:
            found.append(item)

    event.listen(Session, "do_orm_execute", _record)
    try:
        yield found
    finally:
        event.remove(Session, "do_orm_execute", _record)


def _loaded_alone():
    """Collect each load of one transfer's money that a read started for itself, in this block.

    A read of ``Transfer.event``, or of an event's sides or shares, on an object nobody loaded
    it for: SQLAlchemy then loads that one object's, by a statement of its own
    (``lazy_loaded_from``).

    Returns:
        A context manager yielding ``[(the class read from, its id), ...]``, in execution
        order.
    """
    def _alone(orm_state):
        parent = orm_state.lazy_loaded_from
        if parent is None or orm_state.bind_mapper.class_ not in _MONEY:
            return None
        return parent.class_, parent.identity[0]

    return _collecting(_alone)


def _money_fetches():
    """Collect each statement that fetches what moved for transfers, inside this block.

    Any statement that asks which transfer some money moved for (:func:`_asks_which_transfer`):
    a batched pre-load, a loader's join, or one transfer's own load.

    Returns:
        A context manager yielding the statements, in execution order.
    """
    return _collecting(
        lambda orm_state: (
            orm_state.statement if _asks_which_transfer(orm_state.statement) else None
        ),
    )


def _a_savings_account(seed_user):
    """A savings account whose books open before any day these fixtures date."""
    savings = _savings(seed_user)
    open_books_before_the_first_assertion(db.session, savings)
    return savings


def _paid(seed_user, from_account, to_account, period, amount, **kwargs):
    """Settle a transfer three days ago through the writer: each side holds its record."""
    return create_settled_transfer(
        seed_user, from_account, to_account, period,
        amount=Decimal(amount),
        settled_on=kwargs.pop("settled_on", display_today() - timedelta(days=3)),
        **kwargs,
    )


class TestTheInstrument:
    """:func:`_loaded_alone` collects a transfer's money loaded alone, and not the pre-load."""

    def test_a_side_read_off_an_unloaded_transfer_is_collected(
        self, app, seed_user, seed_periods_today,
    ):
        """One side read after the session forgot it: its event, then that event's sides."""
        with app.app_context():
            checking = seed_user["account"]
            paid = _paid(
                seed_user, checking, _a_savings_account(seed_user),
                seed_periods_today[3], "120.00",
            )
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                record = transfer_side_leg(paid, is_income=False).record

            assert record is not None
            assert alone == [(Transfer, paid.id), (FinancialEvent, record.event_id)]

    def test_the_batched_preload_is_one_fetch_and_not_collected(
        self, app, seed_user, seed_periods_today,
    ):
        """Two transfers' four sides pre-loaded, then read: ONE fetch, and nothing alone."""
        with app.app_context():
            checking = seed_user["account"]
            savings = _a_savings_account(seed_user)
            paid = [
                _paid(seed_user, checking, savings, seed_periods_today[index], "120.00")
                for index in (2, 3)
            ]
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone, _money_fetches() as fetches:
                preload_side_records(paid)
                records = [
                    transfer_side_leg(xfer, is_income=flag).record
                    for xfer in paid for flag in (False, True)
                ]
                figures = [xfer.settled_figure for xfer in paid]

            assert all(record is not None for record in records)
            assert figures == [Decimal("120.00")] * 2
            assert alone == EMPTY_LIST
            assert len(fetches) == 1


class TestNoPageLoadsOneTransfersMoney:
    """The pages that draw transfer sides load none of their records one transfer at a time."""

    @pytest.mark.parametrize("page", [
        ("/grid", {}),
        ("/dashboard", {}),
        ("/dashboard/pulse", _HTMX),
        ("/analytics/calendar", _HTMX),
        ("/savings", {}),
    ], ids=lambda page: page[0])
    def test_a_page_whose_cash_fold_reads_the_settled_sides(
        self, app, auth_client, seed_user, seed_periods_today, page,
    ):
        """The grid, the dashboard's bills and pulse, the calendar and the savings metric.

        Each draws its legs off their transfers (``grid_transfer_legs``
        loads no record, **ruling#2136**), and the records it meets are
        its cash fold's: two transfers Paid out of Checking, each side's
        record read off the event the fold's settled half filled when it built
        the side from that record (``recorded_transfer_legs``).  Without the
        fill each page loads the two alone.

        Two more out of Checking are still planned, in today's period and
        the next, because no loader fills a planned transfer's event: a page
        that reads one loads it alone, where with only Paid
        transfers the fold's fill hid that read (the review of task#2086,
        finding M2).
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _a_savings_account(seed_user)
            for index, amount in ((2, "120.00"), (3, "130.00")):
                _paid(seed_user, checking, savings, seed_periods_today[index], amount)
            for index, amount in ((4, "140.00"), (5, "150.00")):
                create_transfer(
                    seed_user, checking, savings,
                    seed_periods_today[index], amount=Decimal(amount),
                )
            db.session.commit()
            db.session.expire_all()

            url, headers = page
            with _loaded_alone() as alone:
                response = auth_client.get(url, headers=headers)

            assert response.status_code == 200
            assert alone == EMPTY_LIST

    def test_the_spending_report_reads_its_settled_legs_records_together(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """The Spending report's payment timing reads its settled legs' records in one statement.

        Two transfers out of Checking, each due and Paid on the same day, so
        both fall in that day's month (a transfer is attributed to its due
        day).  The report's timeliness metric reads each expense leg's
        record, which the one plan-item loader loads with it (``money_moved.recorded_load``);
        without that it loads them alone.  Two more due that day are still planned, which the
        report does not draw (they hold no money and are not closed); they stand in the fixture
        so a read of a planned transfer's record, which nothing fills, would be
        seen here as on every other page (finding M2).
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _a_savings_account(seed_user)
            due = display_today() - timedelta(days=3)
            for amount in ("120.00", "130.00"):
                _paid(
                    seed_user, checking, savings, seed_periods_today[3], amount,
                    due_date=due, settled_on=due,
                )
            for amount in ("140.00", "150.00"):
                create_transfer(
                    seed_user, checking, savings,
                    seed_periods_today[3], amount=Decimal(amount), due_date=due,
                )
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                response = auth_client.get(
                    f"/analytics/spending?month={due.month}&year={due.year}",
                    headers=_HTMX,
                )

            assert response.status_code == 200
            assert alone == EMPTY_LIST

    def test_the_loan_page_reads_its_settled_payments_records_together(
        self, app, auth_client, seed_user, seed_periods,
    ):
        """The loan page reads each settled payment's record, loaded in one statement.

        Three payments into the loan, each Paid on its period's first day.
        The page's settled payments are ``loan_loaders.settled_payments``,
        whose one statement of the money that arrived holds each record;
        without it the page would load each alone.  Two later payments are still
        planned, whose events nothing fills, so a read of a planned one's record is
        seen too (finding M2).
        """
        with app.app_context():
            loan = create_loan_account(seed_user, db.session, LoanSpec(
                name="Settled Leg Loan", principal=Decimal("100000.00"), rate=Decimal("0.06000"),
                term=360, origination_date=date(2026, 2, 1), payment_day=1,
            ))
            db.session.commit()
            for index in (3, 4, 5):
                period = seed_periods[index]
                _paid(
                    seed_user, seed_user["account"], loan, period, "1000.00",
                    settled_on=period.start_date, due_date=installment_day(loan, period),
                )
            for index in (6, 7):
                create_transfer(
                    seed_user, seed_user["account"], loan,
                    seed_periods[index], amount=Decimal("1000.00"),
                    due_date=installment_day(loan, seed_periods[index]),
                )
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                response = auth_client.get(f"/accounts/{loan.id}/loan")

            assert response.status_code == 200
            assert alone == EMPTY_LIST


class TestNoReaderLoadsOneTransfersMoney:
    """The services that build sides for a reader of their records load those records together."""

    def test_the_cash_fold_reads_the_records_it_built_its_sides_from(
        self, app, seed_user, seed_periods_today,
    ):
        """The cash fold's settled half fills each transfer's event with the one it built from.

        Two transfers Paid out of Checking: the fold over Checking
        (``money_moved.moved_on``) reads each side's record off the
        event ``recorded_transfer_legs`` filled; without the fill it loads
        both alone.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _a_savings_account(seed_user)
            for index, amount in ((2, "120.00"), (3, "130.00")):
                _paid(seed_user, checking, savings, seed_periods_today[index], amount)
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                facts = moved_on(checking.id, seed_user["scenario"].id)

            assert facts
            assert alone == EMPTY_LIST

    def test_the_statement_match_candidates_read_their_legs_records_together(
        self, app, seed_user, seed_periods_today,
    ):
        """The match candidates read offered and settled legs' records without a load for each.

        Two transfers out of Checking still planned in started periods (the
        offers, which hold no record since step#6229 and must ask for none)
        and two Paid (the settlement candidates, each side built from its
        record by ``recorded_transfer_legs``, which fills its event).  Without
        the fill the candidates load the two Paid ones' alone.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _a_savings_account(seed_user)
            for index, amount in ((2, "140.00"), (3, "150.00")):
                create_transfer(
                    seed_user, checking, savings,
                    seed_periods_today[index], amount=Decimal(amount),
                )
                _paid(seed_user, checking, savings, seed_periods_today[index], "1" + amount)
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                rows = statement_match.candidates_for(
                    checking.id, BalanceContext.build(seed_user["user"].id),
                ).rows

            assert {row.kind for row in rows} >= {RowKind.LEG, RowKind.SETTLEMENT}
            assert alone == EMPTY_LIST

    @pytest.mark.parametrize("kind", [RowKind.LEG, RowKind.SETTLEMENT])
    def test_a_re_price_reads_its_legs_record_with_no_load_of_its_own(
        self, app, seed_user, seed_periods_today, kind,
    ):
        """Re-pricing an offered or a settled leg reads its record without a load of its own.

        The candidates' fixture.  ``statement_match``'s re-price
        (``_valuation.repriced``, which the accept and the resolve call on
        every ticked row) re-reads each row: an offered leg through
        ``unpaid_leg``, which holds no record to ask for (step#6229), and a
        settled one through ``recorded_transfer_legs``, whose fill it shares.
        An offered leg that asked, or a settled one without the fill, would
        load its transfer's alone.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _a_savings_account(seed_user)
            for index, amount in ((2, "140.00"), (3, "150.00")):
                create_transfer(
                    seed_user, checking, savings,
                    seed_periods_today[index], amount=Decimal(amount),
                )
                _paid(seed_user, checking, savings, seed_periods_today[index], "1" + amount)
            db.session.commit()
            scope = a_scope(seed_user)
            rows = [row for row in scope.candidates.rows if row.kind is kind]
            db.session.expire_all()

            with _loaded_alone() as alone:
                repriced_rows = [
                    repriced(row, scope.calendar, scope.basis, checking.id)
                    for row in rows
                ]

            assert len(rows) == 2
            assert all(row is not None for row in repriced_rows)
            assert alone == EMPTY_LIST

    def test_done_reads_the_matched_legs_records_it_built_them_from(
        self, app, seed_user, seed_periods_today,
    ):
        """The Reconcile page's Done resolves each matched movement's leg and fills its event.

        Two planned transfers out of Checking, each matched to a bank line.
        Done resolves each matched record's parent by
        ``transfer_legs.movement_parent``, which fills the transfer's event with
        that record's; without the fill the page loads each alone.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _a_savings_account(seed_user)
            statement = an_import(seed_user, declared=(
                seed_periods_today[0].start_date, display_today(),
            ))
            for index, amount in ((2, "140.00"), (3, "150.00")):
                planned = create_transfer(
                    seed_user, checking, savings,
                    seed_periods_today[index], amount=Decimal(amount),
                )
                db.session.commit()
                line = a_bank_line(
                    seed_user, statement, amount=f"-{amount}",
                    posted_on=planned.pay_period.start_date + timedelta(days=1),
                )
                scope = a_scope(seed_user)
                statement_match.accept_match(
                    a_submission(scope, line=line, transfers=[planned]), scope,
                    filed_at_import=False,
                )
                db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                done = answered(seed_user)

            assert [one.where for one in done] == [f"Transfer to {savings.name}"] * 2
            assert alone == EMPTY_LIST


class TestNoActLoadsMoneyByReadingIt:
    """The transfer writer's acts load what moved before they read it, in one statement."""

    def test_mark_paid_on_a_leg_reads_both_sides_together(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Mark Paid on a grid leg: the seam pass reads both sides' records in one statement.

        The status applier (``transfer_service._status``) builds the pair
        through ``transfer_legs.transfer_sides``, which pre-loads its event;
        without that pre-load the settle's read of a side loads it.  The leg's
        cell it renders after reads none.
        """
        with app.app_context():
            checking = seed_user["account"]
            planned = create_transfer(
                seed_user, checking, _a_savings_account(seed_user),
                seed_periods_today[4], amount=Decimal("120.00"),
            )
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                response = auth_client.post(
                    f"/transfers/instance/{planned.id}/mark-done",
                    data={"leg_account_id": checking.id},
                    headers=_HTMX,
                )

            assert response.status_code == 200
            assert db.session.get(Transfer, planned.id).status.is_settled
            assert alone == EMPTY_LIST

    def test_cancel_on_a_leg_and_its_cell_read_no_record_alone(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Cancel on a grid leg, and the leg's cell it renders, read no side's record alone.

        A cancel moves a planned transfer outside the settled band, where
        the seam writes no record, and the leg's cell
        (``routes/transfers/_helpers._render_leg_surface``) reads none
        (**ruling#2136**), so nothing on this path needs a pre-load.
        This control fires when the cell is made to read its leg's record.
        """
        with app.app_context():
            checking = seed_user["account"]
            planned = create_transfer(
                seed_user, checking, _a_savings_account(seed_user),
                seed_periods_today[4], amount=Decimal("120.00"),
            )
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                response = auth_client.post(
                    f"/transfers/instance/{planned.id}/cancel",
                    data={"leg_account_id": checking.id},
                    headers=_HTMX,
                )

            assert response.status_code == 200
            assert db.session.get(Transfer, planned.id).status_id == (
                ref_cache.status_id(StatusEnum.CANCELLED)
            )
            assert alone == EMPTY_LIST

    def test_a_reconcile_tick_and_its_statement_link_read_both_sides_together(
        self, app, seed_user, seed_periods_today,
    ):
        """A reconcile tick settles two transfers and links the statement, reading no side alone.

        The writer pre-loads every ticked transfer's records in one
        statement (the transfer arm's loader, ``reconcile_service._transfers``),
        then each tick settles its transfer through the status applier
        (``transfer_sides``, whose own pre-load finds the event loaded) and
        records which statement showed its leg (``money_writer.in_balance``),
        reading the record that settle wrote.  Either pre-load alone keeps a
        tick from loading one transfer's alone; without both, each tick does.
        """
        with app.app_context():
            checking = seed_user["account"]
            savings = _a_savings_account(seed_user)
            ticked = {
                create_transfer(
                    seed_user, checking, savings,
                    seed_periods_today[index], amount=Decimal(amount),
                ).id
                for index, amount in ((2, "140.00"), (3, "150.00"))
            }
            db.session.commit()
            db.session.expire_all()

            with _loaded_alone() as alone:
                reconcile_service.record_reconciliation(
                    panel_typed_for(seed_user, observed_on=display_today()),
                    reconcile_service.Ticks(
                        entry_ids=set(), transaction_ids=set(), corrections={},
                        transfer_ids=ticked, transfer_corrections={}, shown={},
                    ),
                )

            assert all(
                db.session.get(Transfer, xfer_id).status.is_settled
                for xfer_id in ticked
            )
            assert alone == EMPTY_LIST

    def test_a_patch_reads_the_day_boxes_records_together(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """A Save of a Paid transfer's popover reads both day boxes' records in one statement.

        The PATCH (``routes/transfers/mutations``) grades each side's day box
        against its record, which it pre-loads; without that pre-load its
        first read loads it.
        """
        with app.app_context():
            paid = _paid(
                seed_user, seed_user["account"], _a_savings_account(seed_user),
                seed_periods_today[3], "120.00",
            )
            db.session.commit()
            version = paid.version_id
            db.session.expire_all()

            with _loaded_alone() as alone:
                response = auth_client.patch(
                    f"/transfers/instance/{paid.id}",
                    data={"notes": "Moved to savings", "version_id": version},
                    headers=_HTMX,
                )

            assert response.status_code == 200
            assert db.session.get(Transfer, paid.id).notes == "Moved to savings"
            assert alone == EMPTY_LIST


class TestAMoveThatReadsNoRecordFetchesNone:
    """ruling#2136's other half: a records fetch runs only where something reads it."""

    def test_a_cancel_loads_neither_sides_records(
        self, app, seed_user, seed_periods_today,
    ):
        """Cancelling a planned transfer leaves its event unloaded.

        A cancel moves the transfer between two statuses outside the settled
        band, so it moves and reads no record
        (``balance_predicates.touches_settled_band``), and the status writer
        builds the pair without its records (``transfer_legs.side_legs``)
        where it loaded them for every move (task#2138).  The act still
        runs the seam's refusals; only the fetch is gone.
        """
        with app.app_context():
            checking = seed_user["account"]
            planned = create_transfer(
                seed_user, checking, _a_savings_account(seed_user),
                seed_periods_today[4], amount=Decimal("120.00"),
            )
            db.session.commit()
            db.session.expire_all()
            xfer = db.session.get(Transfer, planned.id)

            transfer_service.update_transfer(
                xfer.id, seed_user["user"].id,
                status_id=ref_cache.status_id(StatusEnum.CANCELLED),
            )

            assert xfer.status_id == ref_cache.status_id(StatusEnum.CANCELLED)
            assert Transfer.event.key in inspect(xfer).unloaded
            db.session.rollback()


class TestAPaymentActFetchesBothSidesRecordsTogether:
    """One transfer's act: one fetch for the press and one for what is drawn after it.

    ruling#2136 chose one query for the whole act (finding#2147).  A Decision on step#6533
    departs from it for the cell drawn after the save.
    """

    def test_mark_paid_fetches_the_pairs_records_once_and_its_redraw_once(
        self, app, auth_client, seed_user, seed_periods_today,
    ):
        """Mark Paid on a grid leg fetches both sides' records once, and its redraw once.

        Two statements.  The first is the press's.  The second is the
        cell drawn after the save, which asks the records which paycheck they count in
        (a Decision on step#6533).

        The seam pass builds the pair through ``transfer_legs.transfer_sides``,
        whose pre-load is the first, and nothing after it fetches them
        again (**finding#2147**).
        """
        with app.app_context():
            checking = seed_user["account"]
            planned = create_transfer(
                seed_user, checking, _a_savings_account(seed_user),
                seed_periods_today[4], amount=Decimal("120.00"),
            )
            db.session.commit()
            db.session.expire_all()

            with _money_fetches() as fetches:
                response = auth_client.post(
                    f"/transfers/instance/{planned.id}/mark-done",
                    data={"leg_account_id": checking.id},
                    headers=_HTMX,
                )

            assert response.status_code == 200
            assert db.session.get(Transfer, planned.id).status.is_settled
            assert len(fetches) == 2


class TestAReconcileFetchesItsTransfersRecordsOnce:
    """ruling#2136's "one query for all of them" for a batch act, and none for its reader."""

    @staticmethod
    def _three_planned(seed_user, seed_periods_today):
        """Three transfers out of Checking still planned, in periods started before today."""
        checking = seed_user["account"]
        savings = _a_savings_account(seed_user)
        ticked = {
            create_transfer(
                seed_user, checking, savings,
                seed_periods_today[index], amount=Decimal(amount),
            ).id
            for index, amount in ((1, "130.00"), (2, "140.00"), (3, "150.00"))
        }
        db.session.commit()
        db.session.expire_all()
        return ticked

    def test_a_reconcile_of_three_transfers_pre_loads_their_records_in_one_statement(
        self, app, seed_user, seed_periods_today,
    ):
        """Ticking three transfers fetches all their records in one pre-load, not one per settle.

        The writer's narrowing (the transfer arm's loader given the ticked
        ids, ``reconcile_service._transfers``) pre-loads every ticked
        transfer's records in ONE statement, so each settle's pair
        (``transfer_legs.transfer_sides``) finds the event loaded and
        fetches nothing, and nothing after the settles fetches them again.
        Without the pre-load each settle fetches its own, ``3``.
        """
        with app.app_context():
            ticked = self._three_planned(seed_user, seed_periods_today)

            with _loaded_alone() as alone, _money_fetches() as fetches:
                reconcile_service.record_reconciliation(
                    panel_typed_for(seed_user, observed_on=display_today()),
                    reconcile_service.Ticks(
                        entry_ids=set(), transaction_ids=set(), corrections={},
                        transfer_ids=ticked, transfer_corrections={}, shown={},
                    ),
                )

            assert all(
                db.session.get(Transfer, xfer_id).status.is_settled
                for xfer_id in ticked
            )
            assert alone == EMPTY_LIST
            # The pre-load alone, of all three transfers.
            assert len(fetches) == 1

    def test_the_reconcile_panel_fetches_no_record_of_the_transfers_it_offers(
        self, app, seed_user, seed_periods_today,
    ):
        """The panel offers the three transfers and fetches none of their records.

        Its reader (the same loader with no narrowing) prices each leg off
        its transfer (``transaction_service.settle_amounts_by_key``) and reads
        no side's record, so it fetches none.
        """
        with app.app_context():
            ticked = self._three_planned(seed_user, seed_periods_today)
            checking_id = seed_user["account"].id

            with _money_fetches() as fetches:
                groups = outstanding_set_of(
                    panel_typed_for(seed_user, observed_on=display_today()),
                ).groups

            assert {
                group.key for group in groups
                if group.settle.kind is reconcile_service.OfferKind.TRANSFER
            } == {(xfer_id, checking_id) for xfer_id in ticked}
            assert fetches == EMPTY_LIST
