"""The amount model loads what it prices (plan#4093, rulings plan#4121, plan#4122, plan#4124).

Each set door -- what an item's amount IS (``amounts_by_key``), what it is
WORTH (``contributions_by_key``), what a settle would BOOK
(``transaction_service.settle_amounts_by_key``) and what a still-planned
item MOVES its account by (``planned_deltas``, ruling plan#4568), and each
one's per-item form (``..._or_none``, ruling plan#4557) -- re-selects the rows the
declared graph says pricing would fetch for, before it prices.  These are the
controls on what that claims of itself: one row costs the statements forty do,
loaded bare and expired by a commit; a set already loaded costs none; after
the load no rule arm fetches anything; and a dirty attribute survives the load.
"""

import re
from contextlib import contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session, selectinload

from app.enums import StatusEnum
from app.exceptions import ValidationError
from app.extensions import db as _db
from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.models.transfer import Transfer
from app.models.transfer_template import TransferTemplate
from app.services import transaction_service
from app.services.cash_ledger import (
    amounts_by_key,
    amounts_by_key_or_none,
    contributions_by_key,
    contributions_by_key_or_none,
    load_settlement_inputs,
    planned_deltas,
)
from app.services.cash_ledger._inputs import _load_inputs
from app.services.transfer_legs import parent_of
from app.services.cash_ledger._input_graph import (
    DEFINITION,
    PRICING,
    PROJECTION,
    VALUATION,
    _load_options,
    _rows_missing_an_input,
)
from tests._test_helpers import (
    add_entry,
    add_txn,
    capture_sql_statements,
    create_savings_account,
    generate_transfer_of,
    transfer_repriced_by_the_owner,
)

from ._helpers import (
    _NOT_AN_ANSWER,
    _OLD_PRICE,
    _PAYCHECK_UNDER_OLD_PRICE,
    _basis_for,
    _generated_transfer,
    _legs_of,
    _loan_payment,
    _priced_template,
    _salary_template,
    _template_row,
)


def _load_for_the_amounts(items):
    """The amounts door's own load, alone (:data:`PRICING`)."""
    _load_inputs([parent_of(item) for item in items], PRICING)


def _load_for_the_contributions(items):
    """The contributions door's own load, alone (:data:`VALUATION`)."""
    _load_inputs([parent_of(item) for item in items], VALUATION)


def _load_for_the_plan(items):
    """The plan door's own load, alone (:data:`PROJECTION`)."""
    _load_inputs([parent_of(item) for item in items], PROJECTION)


def _load_for_the_settle(items):
    """The settle door's own load, alone, with its refusal."""
    load_settlement_inputs(
        items, refuse=transaction_service.reject_unsettleable,
    )


#: Each set door beside its load alone, so a case can load through a door's
#: own loader and then grade the pricing that follows it by itself.  Each
#: door's per-item form is one more entry (ruling plan#4557): the same body
#: and the same load, so it is held to the same costs.  The plan door
#: (ruling plan#4568) has no per-item form: no caller asks it for one.
_DOORS = {
    "amounts": (amounts_by_key, _load_for_the_amounts),
    "amounts_or_none": (amounts_by_key_or_none, _load_for_the_amounts),
    "contributions": (contributions_by_key, _load_for_the_contributions),
    "contributions_or_none": (
        contributions_by_key_or_none, _load_for_the_contributions,
    ),
    "settle": (
        transaction_service.settle_amounts_by_key, _load_for_the_settle,
    ),
    "settle_or_none": (
        transaction_service.settle_amounts_by_key_or_none,
        _load_for_the_settle,
    ),
    "plan": (planned_deltas, _load_for_the_plan),
}


_TABLE_READ = re.compile(r"\bFROM ([a-z_]+\.[a-z_]+)")

_TABLE_WRITTEN = re.compile(r"^(UPDATE|INSERT INTO|DELETE FROM) ([a-z_]+\.[a-z_]+)")


def _tables(statements):
    """Return the table each captured statement selects from, in order.

    A statement's text up to its ``WHERE`` names what it reads; the ``IN``
    list after it grows with the set, which is exactly the difference these
    controls allow.  A write -- a flush of a staged change, which a case
    asserting no statement exists to catch -- is named by its verb and
    table, so the message that reports it can render it.
    """
    found = []
    for text, _params in statements:
        written = _TABLE_WRITTEN.match(text)
        found.append(
            " ".join(written.groups()) if written
            else _TABLE_READ.search(text).group(1)
        )
    return found


@contextmanager
def _lazy_loads():
    """Collect every lazy load a session runs inside this block.

    A relationship load or an expired column's refresh, read off
    ``ORMExecuteState`` (``is_relationship_load`` / ``is_column_load``) --
    what reading an unloaded input does.
    """
    found = []

    def _record(orm_state):
        if orm_state.is_relationship_load or orm_state.is_column_load:
            found.append(str(orm_state.statement)[:120])

    event.listen(Session, "do_orm_execute", _record)
    try:
        yield found
    finally:
        event.remove(Session, "do_orm_execute", _record)


def _forty_rows(seed_user, seed_periods):
    """Forty DERIVED rows over four definitions, committed; their ids, ascending.

    Rule 3 rows: each prices off its definition's series, so the inputs are
    the definition, its price series and the salary-profile check, which is
    what the door loads, and no live derivation runs to blur the count.
    """
    ids = set()
    for number in range(4):
        template = _priced_template(seed_user, name=f"Bill {number}")
        ids.update(_template_row(period, template).id for period in seed_periods)
    _db.session.commit()
    assert len(ids) == 40
    return sorted(ids)


def _statements_for(door, ids, basis, *, expired):
    """Return the tables *door* reads pricing the rows *ids*, loaded as asked.

    The session is emptied first, so nothing a previous measurement loaded
    is in its identity map; the rows are loaded BARE (no options), and
    *expired* commits after, which expires every attribute of every row.
    """
    _db.session.expunge_all()
    rows = (
        _db.session.query(Transaction)
        .filter(Transaction.id.in_(ids))
        .order_by(Transaction.id)
        .all()
    )
    if expired:
        _db.session.commit()
    _priced, statements = capture_sql_statements(lambda: door(rows, basis))
    return _tables(statements)


def _transfers_loaded(ids, *options):
    """The transfers *ids* loaded afresh with *options* alone, ascending by id.

    The session is emptied first, so nothing a previous step loaded is in
    its identity map; the caller holds the list, as a caller pricing it does.
    """
    _db.session.expunge_all()
    return (
        _db.session.query(Transfer)
        .options(*options)
        .filter(Transfer.id.in_(ids))
        .order_by(Transfer.id)
        .all()
    )


class TestOneRowCostsWhatFortyDo:
    """Per door, a set of 40 issues the same statements as a set of 1.

    The control ruling plan#4124 puts where the ``<= 3`` cap stood: not a
    bound on a cost the design permits, but the property the design is --
    one batched statement per input, whatever the set's size.  A door that
    loaded per row, or pricing that still fetched an input lazily, issues
    statements in proportion to the rows and fails it.
    """

    @pytest.mark.parametrize("expired", [False, True], ids=["bare", "expired"])
    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_forty_rows_cost_the_statements_one_does(
        self, app, db, seed_user, seed_periods, door, expired,
    ):
        """Forty rows read the same tables, in the same order, as one."""
        ids = _forty_rows(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        price, _load = _DOORS[door]

        one = _statements_for(price, ids[:1], basis, expired=expired)
        forty = _statements_for(price, ids, basis, expired=expired)

        assert one == forty
        assert one and set(one) <= {
            "budget.transactions",
            "budget.transaction_entries",
            "budget.transaction_templates",
            "salary.salary_profiles",
            "budget.template_amount_versions",
        }, one


class TestALoadedSetCostsNothing:
    """A set loaded with the options issues no statement through any door.

    Ruling plan#4122: a set missing nothing is not re-selected, so it never
    flushes, exactly as before the door existed -- which is what lets a write
    door price rows it has loaded partway through its write.
    """

    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_a_loaded_set_prices_with_no_statement(
        self, app, db, seed_user, seed_periods, door,
    ):
        """Rows loaded with the valuation's options price with no statement."""
        ids = _forty_rows(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        rows = (
            db.session.query(Transaction)
            .options(*_load_options(VALUATION[Transaction]))
            .filter(Transaction.id.in_(ids))
            .all()
        )
        price, _load = _DOORS[door]

        priced, statements = capture_sql_statements(lambda: price(rows, basis))

        assert statements == [], _tables(statements)
        # Rows of the paycheck under the old price and later ones: every
        # figure is one of the definition's two stated prices.
        assert len(priced) == 40


def _every_arm(seed_user, seed_periods):
    """One item per rule arm the three doors reach, committed.

    Rows: rule 3 (a definition's series), rule 1 (a row the owner re-priced,
    still linked to its definition), rule 2 (a paycheck a salary profile
    prices) and a SETTLED row, worth its record.  Transfers, as legs: rule 3,
    rule 1 (a generated transfer the owner re-priced) and rule 4's derive
    arm (a loan payment the loan prices).
    """
    priced = _priced_template(seed_user)
    salary, _profile = _salary_template(seed_user)
    rows = [
        _template_row(seed_periods[0], priced),
        _template_row(seed_periods[1], priced, owns=True),
        _template_row(seed_periods[0], salary),
        add_txn(
            _db.session, seed_user, seed_periods[2], "Water", "40.00",
            status_enum=StatusEnum.DONE, settled_amount="41.00",
        ),
    ]
    savings = create_savings_account(
        seed_user, _db.session, "Money Market", Decimal("5000.00"),
    )
    generated, template = _generated_transfer(
        seed_user, seed_periods[_PAYCHECK_UNDER_OLD_PRICE], savings,
    )
    owned = generate_transfer_of(template, seed_periods[1])
    transfer_repriced_by_the_owner(owned, Decimal("111.11"))
    payment = _loan_payment(seed_user, derive=True)
    _db.session.commit()
    legs = [
        leg for xfer in (generated, owned, payment) for leg in _legs_of(xfer)
    ]
    paycheck = rows[2]
    derivations = (
        (paycheck.template_id, paycheck.pay_period_id),
        (
            payment.due_date, payment.pay_period.start_date,
            payment.to_account_id, Decimal("0.00"),
        ),
    )
    return [*rows, *legs], derivations


class TestAfterTheLoadNoRuleArmFetches:
    """After a door's own load, pricing every rule arm makes no lazy load.

    The control on the GRAPH rather than on the loader: a rule that starts
    reading a relationship the graph does not name is fetched lazily after
    the load, and shows here.  Every attribute is expired after the set is
    built, and a fresh basis's two live derivations -- the paycheck
    projection and the loan -- are resolved through the derivations
    themselves, which read their own objects (a profile's raises, a loan's
    escrow lines) and none of a row's inputs.  So the only thing that can
    load a row's inputs before the measured pricing is the door's loader.
    """

    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_pricing_after_the_load_fetches_nothing(
        self, app, db, seed_user, seed_periods, door,
    ):
        """Every arm prices with no relationship load and no column refresh."""
        items, (paycheck, installment) = _every_arm(seed_user, seed_periods)
        price, load = _DOORS[door]
        expected = price(items, _basis_for(seed_user))
        db.session.expire_all()
        basis = _basis_for(seed_user)
        assert basis.salary.net_for(*paycheck) is not None
        assert basis.loans.derive_cash(*installment) is not None

        load(items)
        with _lazy_loads() as fetched:
            priced = price(items, basis)

        assert fetched == []
        assert priced == expected


class TestADirtyAttributeSurvivesTheLoad:
    """The door's re-select fills what is unloaded and leaves a change alone."""

    def test_an_unsaved_edit_survives_the_re_select(
        self, app, db, seed_user, seed_periods,
    ):
        """A row edited in memory keeps its edit through the door's re-select.

        Under ``no_autoflush``, so the re-select reads the database's old
        value for the column rather than the edit flushed a moment before:
        the edit surviving is then the loader leaving a dirty attribute
        alone, not the database agreeing with it.
        """
        template = _priced_template(seed_user)
        row_id = _template_row(seed_periods[0], template).id
        db.session.commit()
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        row = db.session.get(Transaction, row_id)
        row.notes = "typed, not saved"

        with db.session.no_autoflush:
            priced, statements = capture_sql_statements(
                lambda: amounts_by_key([row], basis),
            )

        assert _tables(statements)[0] == "budget.transactions"
        assert row.notes == "typed, not saved"
        assert row in db.session.dirty
        assert priced == {row_id: _OLD_PRICE}


class TestTheSettleRefusesBeforeItLoads:
    """A refused settle set loads nothing that could flush a caller's staged state."""

    def test_a_deleted_row_is_refused_before_the_inputs_load(
        self, app, db, seed_user, seed_periods,
    ):
        """A soft-deleted row in the set is refused, and no input was loaded.

        The refusal reads the row's own column; the inputs the settle prices
        from (its entries, its definition's price series) load only once
        every parent has passed it, so none of their statements ran.
        """
        template = _priced_template(seed_user)
        row = _template_row(seed_periods[0], template)
        row.is_deleted = True
        db.session.commit()
        basis = _basis_for(seed_user)
        row_id = row.id
        db.session.expunge_all()
        row = db.session.get(Transaction, row_id)

        def _settle():
            with pytest.raises(ValidationError):
                transaction_service.settle_amounts_by_key([row], basis)

        _raised, statements = capture_sql_statements(_settle)

        read = set(_tables(statements))
        assert not read & {
            "budget.transaction_entries", "budget.template_amount_versions",
        }, read


class TestTheDoorLoadsOnlyWhatPricingWouldFetch:
    """The loader re-selects a row only where pricing it would have fetched.

    Ruling plan#4122: a set missing nothing costs no statement and so never
    flushes, exactly as before the door existed.  "Missing" is therefore
    what reading the input would FETCH, which these cases pin from the
    three ways it can be nothing: an object the identity map already holds,
    a relationship the item's rule never reads (a re-priced row's
    definition; since ruling plan#4594 a rule 3 transfer's pay period and
    the price series of a paycheck's and of a derive-mode payment's
    definition), and a valuation input of a status that never reads it.
    The last case pins the check itself fetching nothing on the way.
    """

    def test_a_definition_the_session_holds_is_not_fetched_again(
        self, app, db, seed_user, seed_periods,
    ):
        """Rows loaded bare beside their loaded definitions cost no statement.

        Each row's ``template`` attribute is unloaded, but the definition is
        in the identity map with its collections loaded, so reading it is a
        lookup, not a query -- and the door must not re-select the rows.

        The definitions are HELD, as a caller that loaded them for its own
        reads holds them: the identity map keeps weak references, so a
        definition nothing references is collected, and reading it then
        would be a query the door is right to make.
        """
        ids = _forty_rows(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        rows = (
            db.session.query(Transaction)
            .filter(Transaction.id.in_(ids))
            .all()
        )
        held = (
            db.session.query(TransactionTemplate)
            .options(*_load_options(DEFINITION[TransactionTemplate]))
            .filter(
                TransactionTemplate.id.in_({row.template_id for row in rows}),
            )
            .all()
        )

        priced, statements = capture_sql_statements(
            lambda: amounts_by_key(rows, basis),
        )

        assert statements == [], _tables(statements)
        assert len(priced) == 40
        assert len(held) == 4

    def test_a_row_that_owns_its_figure_is_missing_nothing(
        self, app, db, seed_user, seed_periods,
    ):
        """A re-priced row, still linked to its definition, costs no statement.

        Rule 1 answers it off its own columns (plan#4125's census), so its
        unloaded definition is no input, and re-selecting it would be a
        statement -- and a flush -- pricing never needed.
        """
        template = _priced_template(seed_user)
        row_id = _template_row(seed_periods[0], template, owns=True).id
        db.session.commit()
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        row = db.session.get(Transaction, row_id)

        priced, statements = capture_sql_statements(
            lambda: amounts_by_key([row], basis),
        )

        assert statements == [], _tables(statements)
        assert priced == {row_id: Decimal(_NOT_AN_ANSWER)}

    def test_a_projected_rows_entries_are_no_valuation_input(
        self, app, db, seed_user, seed_periods,
    ):
        """Projected rows loaded with the pricing options alone value with no statement.

        A valuation reads a row's entries only for a SETTLED row, its record;
        a projected row is worth its plan, so its unloaded entries are no
        input of the contributions door.
        """
        ids = _forty_rows(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        rows = (
            db.session.query(Transaction)
            .options(*_load_options(PRICING[Transaction]))
            .filter(Transaction.id.in_(ids))
            .all()
        )

        valued, statements = capture_sql_statements(
            lambda: contributions_by_key(rows, basis),
        )

        assert statements == [], _tables(statements)
        assert len(valued) == 40

    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_a_rule_3_transfers_pay_period_is_no_input(
        self, app, db, seed_user, seed_periods, door,
    ):
        """A rule 3 transfer loaded but for its pay period prices with no statement or flush.

        Only rule 4 reads a transfer's period (it dates a loan payment's
        installment), so the period of a transfer its definition's series
        prices is no input.  Measured with the period counted for every
        declared transfer, as before the check asked rule 4's question
        (ruling plan#4594): the staged edit flushed, then five reads (the
        transfer, its period, its definition, the series, the settings row).
        The edit is staged on the transfer itself, so a flush writes it and
        takes the transfer out of the dirty set.
        """
        savings = create_savings_account(
            seed_user, db.session, "Money Market", Decimal("5000.00"),
        )
        xfer, _template = _generated_transfer(
            seed_user, seed_periods[_PAYCHECK_UNDER_OLD_PRICE], savings,
        )
        db.session.commit()
        basis = _basis_for(seed_user)
        [xfer] = _transfers_loaded(
            [xfer.id],
            selectinload(Transfer.template).options(
                *_load_options(DEFINITION[TransferTemplate]),
            ),
        )
        xfer.notes = "typed, not saved"
        legs = _legs_of(xfer)
        price, _load = _DOORS[door]

        priced, statements = capture_sql_statements(lambda: price(legs, basis))

        assert statements == [], _tables(statements)
        assert xfer in db.session.dirty
        assert "pay_period" in inspect(xfer).unloaded
        # Each leg moves the definition's first stated price, $178.00,
        # signed by its side in the doors that sign it.
        assert sorted(abs(figure) for figure in priced.values()) == [
            _OLD_PRICE, _OLD_PRICE,
        ]

    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_a_paycheck_rows_price_series_is_no_input(
        self, app, db, seed_user, seed_periods, door,
    ):
        """A paycheck row loaded but for its definition's series prices with no statement.

        Rule 2 prices it from the salary projection, and its definition
        states no price of its own (``template_amount_service
        .owns_its_amount``), so its series -- two versions stated before the
        profile named it, dormant since -- is no input.  The projection is
        resolved first: a derivation's statements are its own, not a row's
        input.
        """
        template, _profile = _salary_template(seed_user)
        row = _template_row(seed_periods[0], template)
        db.session.commit()
        paycheck = (row.template_id, row.pay_period_id)
        row_id = row.id
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        [row] = (
            db.session.query(Transaction)
            .options(
                selectinload(Transaction.entries),
                selectinload(Transaction.template).selectinload(
                    TransactionTemplate.salary_profiles,
                ),
            )
            .filter(Transaction.id == row_id)
            .all()
        )
        net = basis.salary.net_for(*paycheck)
        price, _load = _DOORS[door]

        priced, statements = capture_sql_statements(lambda: price([row], basis))

        assert statements == [], _tables(statements)
        assert "amount_versions" in inspect(row.template).unloaded
        # An income row: what it is, is worth, would book and moves the plan
        # by are each the paycheck's net.
        assert net is not None
        assert list(priced.values()) == [net]

    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_a_derive_mode_payments_price_series_is_no_input(
        self, app, db, seed_user, seed_periods, door,
    ):
        """A derive-mode loan payment loaded but for its series prices with no statement.

        Rule 4's derive arm prices it from the loan, and its definition
        states no price of its own, so its series -- the $1,300.00 stated
        when it was made, dormant in derive mode -- is no input.  The loan
        is resolved first, as the paycheck projection is above.
        """
        payment = _loan_payment(seed_user, derive=True)
        db.session.commit()
        installment = (
            payment.due_date, payment.pay_period.start_date,
            payment.to_account_id, Decimal("0.00"),
        )
        basis = _basis_for(seed_user)
        [payment] = _transfers_loaded(
            [payment.id],
            selectinload(Transfer.template).selectinload(
                TransferTemplate.settings,
            ),
            selectinload(Transfer.pay_period),
        )
        # P&I $1,199.10 + escrow $300.00.
        assert basis.loans.derive_cash(*installment) == Decimal("1499.10")
        legs = _legs_of(payment)
        price, _load = _DOORS[door]

        priced, statements = capture_sql_statements(lambda: price(legs, basis))

        assert statements == [], _tables(statements)
        assert "amount_versions" in inspect(payment.template).unloaded
        # Each leg moves the payment's $1,499.10, signed by its side in the
        # doors that sign it.
        assert sorted(abs(figure) for figure in priced.values()) == [
            Decimal("1499.10"), Decimal("1499.10"),
        ]

    def test_the_check_reads_no_condition_through_a_definition_found_missing(
        self, app, db, seed_user, seed_periods,
    ):
        """Two transfers of one definition whose settings row is unloaded: the check fetches nothing.

        Whether rule 4 prices a transfer -- the question its pay period's
        node asks -- reads the definition's settings row.  The first
        transfer's walk finds that row unloaded, so the first transfer is
        missing an input; the second's reaches the same definition, already
        judged, and must count its period unasked rather than read the
        settings row through it, a statement (and a flush) of the check's
        own.  Both periods are loaded, so the second misses nothing.
        """
        savings = create_savings_account(
            seed_user, db.session, "Money Market", Decimal("5000.00"),
        )
        first, template = _generated_transfer(
            seed_user, seed_periods[0], savings,
        )
        second = generate_transfer_of(template, seed_periods[1])
        db.session.commit()
        rows = _transfers_loaded(
            [first.id, second.id],
            selectinload(Transfer.template),
            selectinload(Transfer.pay_period),
        )

        missing, statements = capture_sql_statements(
            lambda: _rows_missing_an_input(rows, PRICING),
        )

        assert statements == [], _tables(statements)
        assert missing == rows[:1]


class TestThePlanDoorReadsAnExpensesPurchases:
    """The plan door loads what its reservation reads, and nothing more.

    :data:`~app.services.cash_ledger._input_graph.PROJECTION` is the pricing graph
    plus a still-projected EXPENSE's entries, the reservation's input
    (``max(estimate - purchases, 0)``).  These two cases pin the
    ``read_when`` on that one input from both sides: an expense's unloaded
    entries are fetched in the door's batched re-select, and an income
    row's are not fetched at all, since its figure is its contribution.
    """

    def test_a_projected_expenses_entries_are_loaded_by_the_re_select(
        self, app, db, seed_user, seed_periods,
    ):
        """Forty expenses loaded with the pricing options are re-selected for their entries.

        Their definitions and price series are loaded, so the one input
        missing is each row's entries, and the door re-selects the rows.  The
        re-select applies the graph's every option for the table
        (``_inputs._reselect``), so it reads the pricing inputs again beside
        the entries; that it costs the same for one row as for forty is
        :class:`TestOneRowCostsWhatFortyDo`'s subject.
        """
        ids = _forty_rows(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        rows = (
            db.session.query(Transaction)
            .options(*_load_options(PRICING[Transaction]))
            .filter(Transaction.id.in_(ids))
            .all()
        )

        deltas, statements = capture_sql_statements(
            lambda: planned_deltas(rows, basis),
        )

        read = _tables(statements)
        assert read[0] == "budget.transactions", read
        assert "budget.transaction_entries" in read, read
        assert len(deltas) == 40

    def test_a_projected_incomes_entries_are_no_input(
        self, app, db, seed_user, seed_periods,
    ):
        """An income row loaded with the pricing options moves the plan with no statement.

        The row carries a purchase, so its entries are a relationship with
        something to fetch: had the door asked for them, the re-select would
        show here.  Its figure is its contribution, +2000.00.
        """
        paycheck = add_txn(
            db.session, seed_user, seed_periods[1], "Paycheck", "2000.00",
            is_income=True, category_key="Salary",
        )
        add_entry(
            db.session, seed_user, paycheck, Decimal("500.00"),
            seed_periods[1].start_date, is_credit=True,
        )
        db.session.commit()
        basis = _basis_for(seed_user)
        paycheck_id = paycheck.id
        db.session.expunge_all()
        [row] = (
            db.session.query(Transaction)
            .options(*_load_options(PRICING[Transaction]))
            .filter(Transaction.id == paycheck_id)
            .all()
        )

        deltas, statements = capture_sql_statements(
            lambda: planned_deltas([row], basis),
        )

        assert statements == [], _tables(statements)
        assert deltas == {row: Decimal("2000.00")}
