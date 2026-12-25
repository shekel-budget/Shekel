"""The amount model loads what it prices (step#4093, ruling#4121, ruling#4122, ruling#4124).

Each set door -- what an item's amount IS (``amounts_by_key``), what it is
WORTH (``contributions_by_key``), what a settle would BOOK
(``transaction_service.settle_amounts_by_key``) and what a still-planned
item MOVES its account by (``planned_deltas``, ruling#4568), and each
one's per-item form (``..._or_none``, ruling#4557) -- re-selects each
object the declared graph says pricing would fetch for, from its own table and
for what it misses alone (ruling#4594), before it prices.  These are the
controls on what that claims of itself: one row, or one transfer leg, costs the
statements forty do, loaded bare and expired by a commit; a set already loaded
costs none; an input an object holds is never read again, and a saved
definition beneath a pending row is loaded too; after the load no rule arm
fetches anything; and a dirty attribute survives the load.
"""

import re
from contextlib import contextmanager
from decimal import Decimal
from functools import partial

import pytest
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session, make_transient, selectinload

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
    own_amounts_by_key,
    own_amounts_by_key_or_none,
    planned_deltas,
)
from app.services.cash_ledger._inputs import _load_inputs
from app.services.transfer_legs import parent_of
from app.services.cash_ledger._input_graph import (
    DEFINITION,
    OWN_PRICING,
    PRICING,
    PROJECTION,
    VALUATION,
    _inputs_missing,
    _load_options,
)
from tests._events import planted
from tests._test_helpers import (
    add_txn,
    capture_sql_statements,
)

from ._helpers import (
    _NEW_PRICE,
    _NOT_AN_ANSWER,
    _OLD_PRICE,
    _PAYCHECK_UNDER_OLD_PRICE,
    _basis_for,
    _legs_of,
    _loan_payment,
    _mortgage,
    _priced_template,
    _priced_transfer_template,
    _salary_template,
    _template_row,
    _template_transfer,
)


def _load_for_the_amounts(items):
    """The amounts door's own load, alone (:data:`PRICING`)."""
    _load_inputs([parent_of(item) for item in items], PRICING)


def _load_for_the_own_amounts(items):
    """The own-amount door's own load, alone (:data:`OWN_PRICING`)."""
    _load_inputs([parent_of(item) for item in items], OWN_PRICING)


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
#: door's per-item form is one more entry (ruling#4557): the same body
#: and the same load, so it is held to the same costs.  The plan door
#: (ruling#4568) has no per-item form: no caller asks it for one.
_DOORS = {
    "amounts": (amounts_by_key, _load_for_the_amounts),
    "amounts_or_none": (amounts_by_key_or_none, _load_for_the_amounts),
    "own": (own_amounts_by_key, _load_for_the_own_amounts),
    "own_or_none": (own_amounts_by_key_or_none, _load_for_the_own_amounts),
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


def _forty_legs(seed_user, seed_periods):
    """Forty legs of twenty DERIVED transfers over two definitions, committed; the transfers' ids.

    Rule 3 transfers, each definition's in each paycheck: each prices off its
    definition's series, so the inputs are the definition, its settings row
    (whether rule 4 prices it) and its series, and no live derivation runs.
    Loaded bare, a transfer's pay period loads too, counted unasked while its
    definition is missing (``_inputs_missing``).  A leg is priced as its
    transfer (ruling#1983): forty items over twenty parents.
    """
    ids = set()
    for number in range(2):
        template = _priced_transfer_template(seed_user, name=f"Fund {number}")
        ids.update(
            _template_transfer(period, template).id for period in seed_periods
        )
    _db.session.commit()
    assert len(ids) == 20
    return sorted(ids)


def _statements_for(door, items, basis, *, expired):
    """Return the tables *door* reads pricing *items*, loaded as asked.

    *items* were loaded BARE (no options) into an emptied session, so
    nothing a previous measurement loaded is in its identity map; *expired*
    commits first, which expires every attribute of every one.
    """
    if expired:
        _db.session.commit()
    _priced, statements = capture_sql_statements(lambda: door(items, basis))
    return _tables(statements)


def _loaded(table, ids, *options):
    """The *table* objects *ids* loaded afresh with *options* alone, ascending by id.

    The session is emptied first, so nothing a previous step loaded is in
    its identity map; the caller holds the list, as a caller pricing it does.
    """
    _db.session.expunge_all()
    return (
        _db.session.query(table)
        .options(*options)
        .filter(table.id.in_(ids))
        .order_by(table.id)
        .all()
    )


def _legs_loaded(ids, *options):
    """Both legs of each transfer *ids*, loaded as :func:`_loaded` loads, by transfer."""
    return [leg for xfer in _loaded(Transfer, ids, *options) for leg in _legs_of(xfer)]


#: Each kind of item a door prices, rows and, since task#4591, transfer
#: legs: the builder of forty, committed, which returns their parents' ids;
#: the loader of those parents' items with the options it is handed alone;
#: the parents' table; and every table pricing them may read.
_SETS = {
    "rows": (_forty_rows, partial(_loaded, Transaction), Transaction, {
        "budget.transactions",
        "budget.transaction_entries",
        "budget.transaction_templates",
        "salary.salary_profiles",
        "budget.template_amount_versions",
    }),
    "legs": (_forty_legs, _legs_loaded, Transfer, {
        "budget.transfers",
        "budget.transfer_templates",
        "budget.loan_payment_settings",
        "budget.template_amount_versions",
        "budget.pay_periods",
    }),
}


class TestOneRowCostsWhatFortyDo:
    """Per door, a set of 40 issues the same statements as a set of 1.

    The control ruling#4124 puts where the ``<= 3`` cap stood: not a
    bound on a cost the design permits, but the property the design is --
    one batched statement per input, whatever the set's size.  A door that
    loaded per item, or pricing that still fetched an input lazily, issues
    statements in proportion to the items and fails it.  Rows and transfer
    legs each, since a transfer's inputs are tables of their own.
    """

    @pytest.mark.parametrize("expired", [False, True], ids=["bare", "expired"])
    @pytest.mark.parametrize("kind", sorted(_SETS))
    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_forty_items_cost_the_statements_one_does(
        self, app, db, seed_user, seed_periods, door, kind, expired,
    ):
        """Forty items read the same tables, in the same order, as one.

        The one is the first parent's first item: its row, or its transfer's
        from-side leg.
        """
        build, loaded, _table, read = _SETS[kind]
        ids = build(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        price, _load = _DOORS[door]

        one = _statements_for(price, loaded(ids[:1])[:1], basis, expired=expired)
        forty = _statements_for(price, loaded(ids), basis, expired=expired)

        assert one == forty
        assert one and set(one) <= read, one


class TestALoadedSetCostsNothing:
    """A set loaded with the options issues no statement through any door.

    ruling#4122: a set missing nothing is not re-selected, so it never
    flushes, exactly as before the door existed -- which is what lets a write
    door price rows it has loaded partway through its write.
    """

    @pytest.mark.parametrize("kind", sorted(_SETS))
    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_a_loaded_set_prices_with_no_statement(
        self, app, db, seed_user, seed_periods, door, kind,
    ):
        """Rows, or legs, loaded with the valuation's options price with no statement."""
        build, loaded, table, _read = _SETS[kind]
        ids = build(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        items = loaded(ids, *_load_options(VALUATION[table]))
        price, _load = _DOORS[door]

        priced, statements = capture_sql_statements(lambda: price(items, basis))

        assert statements == [], _tables(statements)
        # Each definition's ten rows or transfers fall on the paychecks of
        # 2026-01-02 to 2026-05-08: the five before the price fell on
        # 2026-03-01 at $178.00, the five after at $165.30, signed by the door.
        assert sorted(abs(figure) for figure in priced.values()) == (
            [_NEW_PRICE] * 20 + [_OLD_PRICE] * 20
        )


def _every_arm(seed_user, seed_periods):
    """One item per rule arm the three doors reach, committed.

    Rows: rule 3 (a definition's series), rule 1 (a row the owner re-priced,
    still linked to its definition), rule 2 (a paycheck a salary profile
    prices) and a SETTLED row, worth its record.  Transfers, as legs: rule 3,
    rule 1 (a generated transfer the owner re-priced) and rule 4's two arms:
    derive (a loan payment the loan prices) and manual (one its definition's
    stated series prices, into a loan of its own).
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
    template = _priced_transfer_template(seed_user)
    generated = _template_transfer(seed_periods[_PAYCHECK_UNDER_OLD_PRICE], template)
    owned = _template_transfer(seed_periods[1], template, owns=True)
    payment = _loan_payment(seed_user, derive=True)
    manual = _loan_payment(
        seed_user, derive=False,
        to_account=_mortgage(seed_user, name="Manual Mortgage"),
    )
    _db.session.commit()
    legs = [
        leg for xfer in (generated, owned, payment, manual)
        for leg in _legs_of(xfer)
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

    ruling#4122: a set missing nothing costs no statement and so never
    flushes, exactly as before the door existed.  "Missing" is therefore
    what reading the input would FETCH, which these cases pin from the
    three ways it can be nothing: an object the identity map already holds,
    a relationship the item's rule never reads (a re-priced row's
    definition; since ruling#4594 a rule 3 transfer's pay period and
    the price series of a paycheck's and of a derive-mode payment's
    definition), and a valuation input of a status that never reads it.
    The last case pins the check itself fetching nothing on the way.
    """

    def test_a_definition_the_session_holds_is_not_fetched_again(
        self, app, db, seed_user, seed_periods,
    ):
        """Rows loaded but for their definitions, beside them, cost no statement.

        Each row's ``template`` attribute is unloaded, but the definition is
        in the identity map with its collections loaded, so reading it is a
        lookup, not a query -- and the door must not re-select the rows.
        The envelopes carried into each row (none here) are loaded: they are
        an input of every row's price (plan step balance:X-ax,
        ruling#4052), and a collection, which the identity map cannot answer.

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
            .options(selectinload(Transaction.carried_from))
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

        Rule 1 answers it off its own columns (task#4125's census), so its
        unloaded definition is no input, and re-selecting it would be a
        statement -- and a flush -- pricing never needed.  The envelopes
        carried into it (none) are loaded, since they are an input of its
        amount whoever set its price (plan step balance:X-ax,
        ruling#4052); its OWN amount needs no input at all, which
        ``test_the_doors_load_what_was_carried_in`` pins on a bare row.
        """
        template = _priced_template(seed_user)
        row_id = _template_row(seed_periods[0], template, owns=True).id
        db.session.commit()
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        row = db.session.get(
            Transaction, row_id,
            options=[selectinload(Transaction.carried_from)],
        )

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
        (ruling#4594): the staged edit flushed, then five reads (the
        transfer, its period, its definition, the series, the settings row).
        The edit is staged on the transfer itself, so a flush writes it and
        takes the transfer out of the dirty set.
        """
        xfer = _template_transfer(
            seed_periods[_PAYCHECK_UNDER_OLD_PRICE],
            _priced_transfer_template(seed_user),
        )
        db.session.commit()
        basis = _basis_for(seed_user)
        [xfer] = _loaded(
            Transfer, [xfer.id],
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
                selectinload(Transaction.carried_from),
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
        is resolved first, as the paycheck projection is above.  Both of the
        definition's settings rows are loaded, the card's (empty) beside the
        loan's, since the rules ask both of every transfer definition
        (ruling#5017).
        """
        payment = _loan_payment(seed_user, derive=True)
        db.session.commit()
        installment = (
            payment.due_date, payment.pay_period.start_date,
            payment.to_account_id, Decimal("0.00"),
        )
        basis = _basis_for(seed_user)
        [payment] = _loaded(
            Transfer, [payment.id],
            selectinload(Transfer.template).selectinload(
                TransferTemplate.settings,
            ),
            selectinload(Transfer.template).selectinload(
                TransferTemplate.card_payment_settings,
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
        """Two transfers over a definition missing its settings rows: the check fetches nothing.

        Whether rule 4 prices a transfer -- the question its pay period's
        node asks -- reads the definition's settings rows.  The first
        transfer's walk finds them unloaded, so the definition is reported,
        for the loan's settings row and the card's (ruling#5017) and,
        counted unasked since the series' condition reads them, its series;
        the transfer then counts its period unasked, and the second
        transfer's walk, reaching the same definition already judged, must
        too, rather than read the settings rows through it, a statement (and
        a flush) of the check's own.  Both periods are loaded, so neither
        transfer misses anything of its own: the report is the definition
        alone, which is where its missing inputs are (ruling#4594).
        """
        template = _priced_transfer_template(seed_user)
        first = _template_transfer(seed_periods[0], template)
        second = _template_transfer(seed_periods[1], template)
        db.session.commit()
        rows = _loaded(
            Transfer, [first.id, second.id],
            selectinload(Transfer.template),
            selectinload(Transfer.pay_period),
        )

        missing, statements = capture_sql_statements(
            lambda: _inputs_missing(rows, PRICING),
        )

        assert statements == [], _tables(statements)
        assert [
            (miss.obj, [node.key for node in miss.inputs]) for miss in missing
        ] == [(
            rows[0].template,
            ["settings", "card_payment_settings", "amount_versions"],
        )]
        assert rows[1].template is rows[0].template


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
        """Forty expenses loaded with the pricing options are re-selected for their entries alone.

        Their definitions and price series are loaded, so the one input
        missing is each row's entries, and the door re-selects the rows for
        them and nothing else: the definitions, salary links and series the
        rows hold are not read again.  Until task#4597 the re-select
        applied every option of the table's graph, reading each of them
        beside the entries (finding#4577).  That it costs the same for
        one row as for forty is :class:`TestOneRowCostsWhatFortyDo`'s
        subject.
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

        assert _tables(statements) == [
            "budget.transactions", "budget.transaction_entries",
        ]
        assert len(deltas) == 40

    def test_a_projected_incomes_entries_are_no_input(
        self, app, db, seed_user, seed_periods,
    ):
        """An income row loaded with the pricing options moves the plan with no statement.

        The row carries a purchase, so its entries are a relationship with
        something to fetch: had the door asked for them, the re-select would
        show here.  Its figure is its contribution, +2000.00.  No door puts a
        purchase on income: this one is written past them, for that reason.
        """
        paycheck = add_txn(
            db.session, seed_user, seed_periods[1], "Paycheck", "2000.00",
            is_income=True, category_key="Salary",
        )
        planted(
            paycheck, Decimal("500.00"), seed_periods[1].start_date,
            reason="the app records no purchase on an income row",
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


def _pending_copy(row):
    """A pending copy of the saved row *row*, holding its saved definition.

    The row's columns read back, then the row taken out of the session and
    added again with no id: pending, with every column the engine wrote,
    and its definition set on the relationship, as a write door building a
    row on a saved definition holds it.  Asked under ``no_autoflush``: the
    reads here would otherwise insert a copy made before them.
    """
    _db.session.refresh(row)
    template = row.template
    _db.session.expunge(row)
    make_transient(row)
    row.id = None
    _db.session.add(row)
    row.template = template
    return row


def _forty_rows_of_their_own(seed_user, seed_periods):
    """Forty saved rows, each of a definition of its own, committed.

    The engine's row of each definition on the paycheck of 2026-01-02, for
    :func:`_pending_copy` to copy once the caller has read what it needs
    under autoflush: a query after the copies exist would insert them.

    Returns:
        The rows, in the order their definitions were made.
    """
    saved = [
        _template_row(
            seed_periods[0], _priced_template(seed_user, name=f"Bill {number}"),
        )
        for number in range(40)
    ]
    _db.session.commit()
    return saved


def _expire_the_definitions_of(rows):
    """Expire the definition each of *rows* holds, and nothing else.

    The definitions alone: a :func:`_pending_copy` holds its status too, and
    the app never builds a pending row holding one (it writes the status
    id), so expiring it would grade a state no door meets.
    """
    for row in rows:
        _db.session.expire(row.template)


class TestTheDoorFetchesOnlyWhatIsMissingWhereItIsMissing:
    """Each object is re-selected from its own table, for the inputs it misses alone.

    ruling#4594 (finding#4577, task#4597).  Until the check
    reported each object with what IT misses, a row missing any input was
    re-selected with every option of its table's graph, so an input the row
    held was read again: /grid re-read the entries and the definitions its
    own loader held, one statement each per render.  And an object beneath
    a pending row was never judged, so pricing fetched a saved definition's
    inputs lazily, three statements per definition.
    """

    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_a_definition_missing_its_series_alone_is_re_selected_alone(
        self, app, db, seed_user, seed_periods, door,
    ):
        """Rows holding everything but their definitions' series cost the series alone.

        /grid's shape: each row's entries and definition loaded by the
        page's own loader, here with the definition's salary link too, so
        the one input missing is each definition's series.  The door
        re-selects the four definitions, from their own table, for their
        series: no row is read again, nor an entry or a salary link.
        """
        ids = _forty_rows(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        rows = (
            db.session.query(Transaction)
            .options(
                selectinload(Transaction.entries),
                selectinload(Transaction.carried_from),
                selectinload(Transaction.template).selectinload(
                    TransactionTemplate.salary_profiles,
                ),
            )
            .filter(Transaction.id.in_(ids))
            .all()
        )
        price, _load = _DOORS[door]

        priced, statements = capture_sql_statements(lambda: price(rows, basis))

        assert _tables(statements) == [
            "budget.transaction_templates", "budget.template_amount_versions",
        ]
        # Each definition's ten rows fall on the paychecks of 2026-01-02 to
        # 2026-05-08: the five before the price fell on 2026-03-01 at
        # $178.00, the five after at $165.30, signed by the door.
        assert sorted(abs(figure) for figure in priced.values()) == (
            [_NEW_PRICE] * 20 + [_OLD_PRICE] * 20
        )

    def test_forty_pending_rows_over_forty_expired_definitions_cost_what_one_does(
        self, app, db, seed_user, seed_periods,
    ):
        """Saved definitions beneath pending rows load in one statement per input, for any count.

        A pending row is never re-selected, but the definition it holds is
        saved, and expired by a commit, so pricing reads through the row into
        a definition whose columns, salary link and series are unloaded.
        Measured before task#4597, the check judged such a row missing
        nothing and pricing loaded each definition, its salary link and its
        series lazily, three statements per definition.  The door re-selects
        the definitions themselves now: the same three statements for one
        and for forty, and pricing after its load fetches nothing.

        Under ``no_autoflush``, as a write door holds a row it has not
        flushed: each row is a copy of a saved one, which a flush would
        insert beside it.
        """
        saved = _forty_rows_of_their_own(seed_user, seed_periods)
        basis = _basis_for(seed_user)
        with db.session.no_autoflush:
            rows = [_pending_copy(row) for row in saved]

        def _measured(subset):
            _expire_the_definitions_of(rows)
            with db.session.no_autoflush:
                return capture_sql_statements(
                    lambda: planned_deltas(subset, basis),
                )

        _one, one = _measured(rows[:1])
        deltas, forty = _measured(rows)
        _expire_the_definitions_of(rows)
        with db.session.no_autoflush:
            _load_for_the_plan(rows)
            with _lazy_loads() as fetched:
                priced = planned_deltas(rows, basis)

        assert all(inspect(row).pending for row in rows)
        # The definitions' own select, then the two loads beneath it, whose
        # order SQLAlchemy takes from a frozenset of the mapper's properties
        # (``Mapper._prop_set``): fixed within a process, so one and forty
        # agree, but not from one process to the next.
        assert _tables(one) == _tables(forty)
        assert _tables(one)[0] == "budget.transaction_templates"
        assert sorted(_tables(one)[1:]) == [
            "budget.template_amount_versions", "salary.salary_profiles",
        ]
        assert fetched == []
        # Each is a projected expense on the paycheck of 2026-01-02, under
        # its definition's first stated price: it moves the account by
        # -$178.00.
        assert priced == deltas
        assert list(deltas.values()) == [-_OLD_PRICE] * 40
