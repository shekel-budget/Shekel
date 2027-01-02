"""The claim read answers many definitions at once, exactly, in one statement per table.

step#4524 (task#4629, ruling#4623): a read pass past the
owner's last saved paycheck estimates every recurring definition the owner has,
and asked each one's claims in a statement of its own.  The batch
(:func:`app.services._occurrence_claims.rows_claiming_each`) asks them all at
once, and these cases pin what that must not change and what it must deliver:

* each definition is answered exactly the rows that claim ITS occurrences --
  never a row of its own on a date only another definition asked about,
  never another definition's row, and never a row of another scenario;
* the statement count is one per table, however many definitions are asked;
* a batch larger than a list of pairs could bind (two parameters a pair,
  65,535 a statement) runs;
* the transaction read names its definitions alone, so the table's template
  index can serve it (task#4802);
* the decision (:func:`~app.services._occurrence_claims.occurrences_to_write_each`)
  is each definition's own.

Placements are duck-typed on ``.place_in_line``, ``.occurrence`` and
``.period.period_id``, as the module states (since step#5216 a row with a place
answers its place, :class:`~app.services._occurrence_claims.AnswersBy`); the
rows are the engine's own (``generate_row_of``, ``generate_transfer_of``), each
holding the place the engine's walk gave it, and a placement asking about a
row's occurrence states that row's place.
"""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app import ref_cache
from app.enums import TxnTypeEnum
from app.extensions import db
from app.models.scenario import Scenario
from app.services import recurrence_engine
from app.services._occurrence_claims import (
    ClaimAsk,
    OccurrenceClaims,
    occurrences_to_write,
    occurrences_to_write_each,
    plans_nothing,
    rows_claiming,
    rows_claiming_each,
)
from app.services._template_rows import row_selector_for
from app.services.amount_ownership import state_own_amount
from app.services.balance_at import BalanceContext
from app.services.generation_schedule import GenerationSchedule
from tests._empty import EMPTY_LIST
from tests._test_helpers import (
    capture_sql_statements,
    create_savings_account,
    generate_row_of,
    generate_transfer_of,
    make_expense_template,
    make_transfer_template,
    one_off_row_of,
    repriced_by_the_owner,
)


def _at(occurrence, place_in_line, period_id):
    """Return a placement of *occurrence*, at *place_in_line*, on the paycheck *period_id*.

    *period_id* ``None`` is a projected paycheck.
    """
    return SimpleNamespace(
        occurrence=occurrence, place_in_line=place_in_line,
        period=SimpleNamespace(period_id=period_id),
    )


def _of(row, period_id):
    """Return the placement of the occurrence *row* answers, on the paycheck *period_id*."""
    return _at(row.occurs_on, row.place_in_line, period_id)


def _ask(template, seed_user, *placements):
    """Return the claims question for *template*'s rows in the owner's baseline."""
    return ClaimAsk(
        row_selector_for(template, seed_user["scenario"].id), tuple(placements),
    )


def _ids(rows):
    """Return the ids of *rows*, sorted, for an order-free comparison."""
    return sorted(row.id for row in rows)


class TestEachDefinitionIsAnsweredExactly:
    """A batch hands each definition the rows claiming its OWN occurrences."""

    def test_no_row_comes_back_for_a_date_only_another_definition_asked(
        self, seed_user, seed_periods,
    ):
        """Rent and Phone each get their own claimants and nothing else.

        The engine writes Rent's rows in paychecks 0 and 1 and Phone's in 0
        and 2, each answering its paycheck's occurrence.  Rent's paycheck-1 row
        is then soft-deleted, which still claims (every state counts).  Rent
        is asked about its paycheck-1 occurrence and about the date Phone's
        paycheck-2 row answers; Phone about its paycheck-0 occurrence.

        Rent: its paycheck-1 row only.  Its paycheck-0 row answers a date only
        Phone asked about, and Phone's paycheck-2 row is Phone's.  Phone: its
        paycheck-0 row only; its paycheck-2 row answers a date only Rent
        asked about.  A fetch of every row on any asked date would hand Rent
        its paycheck-0 row and Phone its paycheck-2 row.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        phone = make_expense_template(
            db.session, seed_user, amount="80.00", name="Phone",
        )
        rent_0 = generate_row_of(rent, seed_periods[0])
        rent_1 = generate_row_of(rent, seed_periods[1])
        phone_0 = generate_row_of(phone, seed_periods[0])
        phone_2 = generate_row_of(phone, seed_periods[2])
        rent_1.is_deleted = True
        db.session.flush()

        rent_rows, phone_rows = rows_claiming_each([
            _ask(
                rent, seed_user,
                _of(rent_1, seed_periods[1].id),
                _of(phone_2, seed_periods[2].id),
            ),
            _ask(phone, seed_user, _of(phone_0, seed_periods[0].id)),
        ])

        assert rent_0.occurs_on not in {rent_1.occurs_on, phone_2.occurs_on}
        # Rent's paycheck-0 row holds the place Phone asked about.
        assert rent_0.place_in_line == phone_0.place_in_line
        assert _ids(rent_rows) == [rent_1.id]
        assert _ids(phone_rows) == [phone_0.id]

    def test_an_undated_row_holds_only_its_own_definitions_paycheck(
        self, seed_user, seed_periods,
    ):
        """An undated row is its own definition's claimant, and only where it is asked.

        The engine writes Rent's paycheck-3 row and Phone's paycheck-4 row,
        then each has its ``occurs_on`` cleared, so each holds its paycheck
        whole.  Rent is asked about a date in paycheck 3 and one in paycheck
        4; Phone about a date in paycheck 3 only.

        Rent: its undated paycheck-3 row.  Phone: nothing -- its undated row
        holds paycheck 4, which only Rent asked about, and Rent's paycheck-3
        row is Rent's.  A projected placement (no paycheck id) is asked too,
        and holds nothing.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        phone = make_expense_template(
            db.session, seed_user, amount="80.00", name="Phone",
        )
        rent_3 = generate_row_of(rent, seed_periods[3])
        phone_4 = generate_row_of(phone, seed_periods[4])
        asked_3 = _of(rent_3, seed_periods[3].id)
        asked_4 = _of(phone_4, seed_periods[4].id)
        # An undated row answers no place either (the table refuses one).
        rent_3.place_in_line = None
        phone_4.place_in_line = None
        rent_3.occurs_on = None
        phone_4.occurs_on = None
        db.session.flush()
        past_the_schedule = seed_periods[-1].start_date + timedelta(days=60)

        rent_rows, phone_rows = rows_claiming_each([
            _ask(
                rent, seed_user,
                asked_3,
                asked_4,
                # A place past every paycheck's, which no row holds.
                _at(past_the_schedule, len(seed_periods) + 5, None),
            ),
            _ask(phone, seed_user, asked_3),
        ])

        assert _ids(rent_rows) == [rent_3.id]
        assert phone_rows == EMPTY_LIST

    def test_a_row_no_schedule_wrote_holds_no_paycheck_at_any_figure(
        self, seed_user, seed_periods,
    ):
        """What somebody added to Rent never stops the rent (task#8006).

        Rent's paycheck-3 and paycheck-4 rows are left as ones no schedule wrote, the
        first at $0.00 as the line Carry Forward makes is, the second at $1,200.00.  Asked
        to write both dates, Rent writes both.  Its paycheck-5 row, which the schedule
        wrote with no date recorded, still holds its paycheck.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        waiting, added, undated = (
            generate_row_of(rent, seed_periods[index]) for index in (3, 4, 5)
        )
        asked = [
            _of(row, row.pay_period_id) for row in (waiting, added, undated)
        ]
        for row, figure in ((waiting, "0.00"), (added, "1200.00")):
            repriced_by_the_owner(row, Decimal(figure))
            row.occurs_on = row.place_in_line = row.first_due_on = None
            row.series_number = None
        undated.occurs_on = undated.place_in_line = None
        db.session.flush()

        to_write = occurrences_to_write(
            row_selector_for(rent, seed_user["scenario"].id), asked,
        )

        assert [placed.occurrence for placed in to_write] == [
            asked[0].occurrence, asked[1].occurrence,
        ]

    def test_a_one_time_items_row_at_nothing_is_a_line_money_waits_on(
        self, seed_user, seed_periods,
    ):
        """It states $0.00 of its own, so it plans nothing, as beside a repeating bill.

        The shape Carry Forward leaves a one-time envelope's money in, whether a bill of the
        item stands beside it or not (a Decision on step#6532); at $5.00 of its own it plans
        that.  No schedule wrote it, so it claims nothing of one its item is given later.
        """
        trip = one_off_row_of(
            seed_periods[3], name="Trip", amount=Decimal("0.00"),
            user_id=seed_user["user"].id, account_id=seed_user["account"].id,
            scenario_id=seed_user["scenario"].id,
            transaction_type_id=ref_cache.txn_type_id(TxnTypeEnum.EXPENSE),
            is_envelope=True,
        )
        state_own_amount(trip, Decimal("0.00"))
        db.session.flush()

        assert (trip.stated_due_date, trip.occurs_on) == (None, None)
        assert plans_nothing(trip) is True
        assert OccurrenceClaims.over([trip]).keys == frozenset()

        state_own_amount(trip, Decimal("5.00"))
        assert plans_nothing(trip) is False

    def test_transactions_and_transfers_are_answered_from_their_own_tables(
        self, seed_user, seed_periods,
    ):
        """A transfer definition and a transaction definition in one batch.

        Rent's paycheck-0 row and the Savings transfer's paycheck-0 transfer
        both answer that paycheck's occurrence.  Each is asked about it, and
        each gets its own row: a transaction id is never read as a transfer
        template's, or the reverse.
        """
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        rent = make_expense_template(db.session, seed_user, name="Rent")
        to_savings = make_transfer_template(
            db.session, seed_user, savings, amount="200.00",
        )
        rent_0 = generate_row_of(rent, seed_periods[0])
        transfer_0 = generate_transfer_of(to_savings, seed_periods[0])

        rent_rows, transfer_rows = rows_claiming_each([
            _ask(rent, seed_user, _of(rent_0, seed_periods[0].id)),
            _ask(to_savings, seed_user, _of(transfer_0, seed_periods[0].id)),
        ])

        assert _ids(rent_rows) == [rent_0.id]
        assert _ids(transfer_rows) == [transfer_0.id]

    def test_a_row_of_another_scenario_answers_only_in_its_own(
        self, seed_user, seed_periods,
    ):
        """Rent's paycheck-1 row in a what-if scenario claims nothing asked in the baseline.

        The engine writes Rent's one row into a second scenario of the same
        owner and none into the baseline.  Asked about that date in the
        baseline, the read finds no row; asked in the what-if scenario, it
        finds that one, so the first answer is the scenario filter's and not
        an empty table's.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        what_if = Scenario(
            user_id=seed_user["user"].id, name="What-if", is_baseline=False,
        )
        db.session.add(what_if)
        db.session.flush()
        (row,) = recurrence_engine.generate_for_template(
            rent,
            GenerationSchedule.for_period_ids(
                BalanceContext.build(seed_user["user"].id), [seed_periods[0].id],
            ),
            what_if.id,
        )
        placement = _of(row, seed_periods[0].id)

        (in_the_baseline,) = rows_claiming_each([_ask(rent, seed_user, placement)])
        (in_the_what_if,) = rows_claiming_each([
            ClaimAsk(row_selector_for(rent, what_if.id), (placement,)),
        ])

        assert in_the_baseline == EMPTY_LIST
        assert _ids(in_the_what_if) == [row.id]


class TestEachRowAnswersByTheKeyItHolds:
    """A row with a place answers it; a dated row with none claims nothing (step#5216)."""

    def test_a_row_with_a_place_answers_its_place_whatever_its_date(
        self, seed_user, seed_periods,
    ):
        """Rent's paycheck-0 row answers its place, not the date it falls due on.

        Asked about the NEXT place on the row's own date, the read finds
        nothing and the decision writes it.  Asked about the row's own place on
        the next paycheck's date -- what a line re-dated by two weeks asks of
        its occurrence -- the read finds the row and the decision writes nothing.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        row = generate_row_of(rent, seed_periods[0])
        selector = row_selector_for(rent, seed_user["scenario"].id)
        its_date_next_place = _at(
            row.occurs_on, row.place_in_line + 1, seed_periods[0].id,
        )
        its_place_next_date = _at(
            row.occurs_on + timedelta(days=14), row.place_in_line,
            seed_periods[1].id,
        )

        assert row.place_in_line is not None
        assert rows_claiming(selector, [its_date_next_place]) == EMPTY_LIST
        assert _ids(rows_claiming(selector, [its_place_next_date])) == [row.id]
        assert occurrences_to_write(
            selector, [its_date_next_place, its_place_next_date],
        ) == [its_date_next_place]

    def test_a_dated_row_with_no_place_claims_nothing(
        self, seed_user, seed_periods,
    ):
        """Rent's paycheck-0 row, its place taken away, blocks neither its date nor its place.

        It is off the schedule (task#6406): a date typed later that puts an occurrence on
        its day is a second bill, so both are due.  Which row a new line takes in on each
        of its dates is settled when the line begins, never by this read.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        row = generate_row_of(rent, seed_periods[0])
        old_place = row.place_in_line
        row.place_in_line = None
        db.session.flush()
        selector = row_selector_for(rent, seed_user["scenario"].id)
        its_date_another_place = _at(
            row.occurs_on, old_place + 1, seed_periods[0].id,
        )
        its_old_place_another_date = _at(
            row.occurs_on + timedelta(days=14), old_place, seed_periods[1].id,
        )

        asked = [its_date_another_place, its_old_place_another_date]
        assert rows_claiming(selector, asked) == EMPTY_LIST
        assert occurrences_to_write(selector, asked) == asked


class TestTheStatementCount:
    """One statement per table, however many definitions are asked."""

    @staticmethod
    def _statements_for(seed_user, seed_periods, savings, first, count):
        """Add *count* expense definitions and *count* transfers; ask about all of them.

        Each is asked about the first two paychecks' occurrences, one of which
        its engine-written row answers.  Names are numbered from *first*, so a
        second call does not repeat one.

        Returns:
            How many SQL statements the one batched read ran.
        """
        asks = []
        for number in range(first, first + count):
            expense = make_expense_template(
                db.session, seed_user, amount="10.00", name=f"Bill {number}",
            )
            transfer = make_transfer_template(
                db.session, seed_user, savings, amount="20.00",
            )
            transfer.name = f"To Savings {number}"
            db.session.flush()
            for definition, row in (
                (expense, generate_row_of(expense, seed_periods[0])),
                (transfer, generate_transfer_of(transfer, seed_periods[0])),
            ):
                asks.append(_ask(
                    definition, seed_user,
                    _of(row, seed_periods[0].id),
                    _at(
                        row.occurs_on + timedelta(days=14),
                        row.place_in_line + 1, seed_periods[1].id,
                    ),
                ))
        db.session.flush()
        answers, statements = capture_sql_statements(
            lambda: rows_claiming_each(asks),
        )
        assert [len(rows) for rows in answers] == [1] * len(asks)
        return len(statements)

    def test_two_definitions_of_each_kind_and_eight_read_in_two_statements(
        self, seed_user, seed_periods,
    ):
        """Two statements for 2 + 2 definitions, and two for 8 + 8."""
        savings = create_savings_account(
            seed_user, db.session, "Savings", Decimal("0.00"),
        )
        assert self._statements_for(seed_user, seed_periods, savings, 0, 2) == 2
        assert self._statements_for(seed_user, seed_periods, savings, 2, 8) == 2

    def test_no_occurrence_asked_runs_no_statement(self, seed_user, seed_periods):
        """Definitions asked about no occurrence are answered ``[]`` with no query."""
        rent = make_expense_template(db.session, seed_user, name="Rent")
        generate_row_of(rent, seed_periods[0])

        answers, statements = capture_sql_statements(
            lambda: rows_claiming_each([_ask(rent, seed_user)]),
        )

        assert answers == [[]]
        assert statements == EMPTY_LIST

    def test_a_batch_past_the_two_parameter_ceiling_runs(
        self, seed_user, seed_periods,
    ):
        """40,000 occurrences in one statement, which 80,000 bound pairs could not be.

        PostgreSQL takes at most 65,535 parameters in one statement.  A list of
        (definition, date) pairs binds two a pair, so it fails past 32,767
        occurrences; the pairs sent as two arrays bind two in all.  The
        definition's one engine row answers the first asked occurrence, so the
        read must find exactly it.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        row = generate_row_of(rent, seed_periods[0])
        placements = [
            _at(
                row.occurs_on + timedelta(days=offset),
                row.place_in_line + offset, None,
            )
            for offset in range(40_000)
        ]

        (rows,), statements = capture_sql_statements(
            lambda: rows_claiming_each([_ask(rent, seed_user, *placements)]),
        )

        assert _ids(rows) == [row.id]
        assert len(statements) == 1
        # Six parameters: the scenario, the asked definitions' ids (one
        # array, which lets the template index serve the read), and each of
        # the two arms' two arrays (the definitions and their places; the
        # definitions and their paychecks), 1 + 1 + 2 * 2.
        assert len(statements[0][1]) == 6, statements[0][1].keys()

    def test_one_definition_asked_twice_is_refused(self, seed_user, seed_periods):
        """Two asks for Rent in one batch raise, naming the template."""
        rent = make_expense_template(db.session, seed_user, name="Rent")
        row = generate_row_of(rent, seed_periods[0])
        ask = _ask(rent, seed_user, _of(row, seed_periods[0].id))

        with pytest.raises(ValueError, match=f"template {rent.id} was asked about twice"):
            rows_claiming_each([ask, ask])


def _plan_nodes(node):
    """Yield *node* of an ``EXPLAIN (FORMAT JSON)`` plan and every node under it."""
    yield node
    for child in node.get("Plans", []):
        yield from _plan_nodes(child)


class TestTheTemplateIndexServesTheRead:
    """The transaction read names its definitions alone, so the template index serves it."""

    def test_the_transaction_read_is_planned_through_the_template_index(
        self, seed_user, seed_periods,
    ):
        """EXPLAIN of Rent's read, sequential scans off, scans ``idx_transactions_template``.

        Neither arm's row comparison states ``template_id`` by itself, and the
        planner reaches the template index only through a condition that
        does.  Without the read's ``template_id = ANY(...)`` the one index it
        could take was ``idx_transactions_period_scenario``, its condition on
        ``scenario_id`` alone: every row of the owner's scenario (measured
        2026-12-18).  Sequential scans are off so the plan does not turn on
        how many rows the table holds: the question is whether the template
        index CAN serve the read.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        row = generate_row_of(rent, seed_periods[0])
        _answers, statements = capture_sql_statements(
            lambda: rows_claiming_each([
                _ask(rent, seed_user, _of(row, seed_periods[0].id)),
            ]),
        )
        assert len(statements) == 1
        statement, parameters = statements[0]
        connection = db.session.connection()
        connection.execute(text("SET LOCAL enable_seqscan = off"))

        explained = connection.exec_driver_sql(
            "EXPLAIN (FORMAT JSON) " + statement, parameters,
        ).scalar_one()

        assert any(
            node.get("Index Name") == "idx_transactions_template"
            and "template_id = ANY" in node.get("Index Cond", "")
            for node in _plan_nodes(explained[0]["Plan"])
        ), explained


class TestTheDecision:
    """Each definition's occurrences to write are decided by its own claims."""

    def test_each_definition_writes_what_nothing_of_its_own_answers(
        self, seed_user, seed_periods,
    ):
        """Rent writes its unanswered paycheck-1 occurrence; Phone writes none.

        Rent's paycheck-0 row answers paycheck 0's occurrence; Phone's rows
        answer paychecks 0 and 1.  Both are asked about paychecks 0 and 1.
        Rent writes paycheck 1's occurrence only.  Phone writes nothing.  The
        batch decides exactly what each one-definition call decides.
        """
        rent = make_expense_template(db.session, seed_user, name="Rent")
        phone = make_expense_template(
            db.session, seed_user, amount="80.00", name="Phone",
        )
        rent_0 = generate_row_of(rent, seed_periods[0])
        phone_0 = generate_row_of(phone, seed_periods[0])
        phone_1 = generate_row_of(phone, seed_periods[1])
        assert rent_0.occurs_on == phone_0.occurs_on
        first = _of(phone_0, seed_periods[0].id)
        second = _of(phone_1, seed_periods[1].id)

        rent_writes, phone_writes = occurrences_to_write_each([
            _ask(rent, seed_user, first, second),
            _ask(phone, seed_user, first, second),
        ])

        assert rent_writes == [second]
        assert phone_writes == EMPTY_LIST
        assert occurrences_to_write(
            row_selector_for(rent, seed_user["scenario"].id), [first, second],
        ) == [second]
        assert occurrences_to_write(
            row_selector_for(phone, seed_user["scenario"].id), [first, second],
        ) == EMPTY_LIST

    def test_the_one_definition_read_is_the_batch_of_one(
        self, seed_user, seed_periods,
    ):
        """``rows_claiming`` answers what a one-ask batch answers: Rent's paycheck-0 row."""
        rent = make_expense_template(db.session, seed_user, name="Rent")
        rent_0 = generate_row_of(rent, seed_periods[0])
        placement = _of(rent_0, seed_periods[0].id)
        selector = row_selector_for(rent, seed_user["scenario"].id)

        assert _ids(rows_claiming(selector, [placement])) == [rent_0.id]
        assert rows_claiming(selector, []) == EMPTY_LIST
