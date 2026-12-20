"""Each door loads the money carried into a row, to the end of its chain, before it prices.

Plan step balance:X-ax, ruling plan#4052: the envelopes a carry-forward rolled
into a row (``Transaction.carried_from``) are an input of the row's amount, so
they are a node of the amount model's declared graph
(``cash_ledger._input_graph``) and each set door loads them as it loads the
row's definition (rulings plan#4121, plan#4594).  Three things are particular to
this input, and each is a case here: the chain is followed through sources
priced by different rules, a row can be an item of the set AND a source of
another item, and a deleted source carries nothing so nothing of it is read.
The figures themselves are ``test_the_carried_amount``'s subject.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.orm import selectinload

from app.models.transaction import Transaction
from app.models.transaction_template import TransactionTemplate
from app.services import transaction_service
from app.services.cash_ledger import (
    amounts_by_key,
    carries_by_key,
    own_amounts_by_key,
)
from app.services.cash_ledger._input_graph import DEFINITION, _load_options
from tests._test_helpers import (
    add_entry,
    capture_sql_statements,
    generate_row_of,
    make_expense_template,
    repriced_by_the_owner,
)

from ._helpers import _basis_for
from .test_the_door_loads_what_it_prices import _DOORS, _lazy_loads, _tables


def _envelope(db_session, seed_user, name="Spending Money"):
    """Return an every-paycheck envelope definition budgeting `$100.00`."""
    return make_expense_template(
        db_session, seed_user, "100.00",
        name=name, category_key="Groceries", is_envelope=True,
    )


def _source(db_session, seed_user, row, spent, day):
    """Settle *row* through the envelope's own close, holding one *spent* purchase.

    *spent* ``None`` records no purchase, so the whole budget is unspent.
    """
    if spent is not None:
        add_entry(db_session, seed_user, row, Decimal(spent), day)
    db_session.flush()
    db_session.expire(row, ["entries"])
    transaction_service.settle_from_entries(row)
    db_session.flush()
    return row


def _loaded_but_for_the_purchases(db_session, ids):
    """Return rows *ids*, ascending, holding every input of their price but their purchases.

    Each row's definition and its inputs, and the envelopes carried into it, in
    an emptied session; no row's ``entries``, which a row's own price does not
    read and a SOURCE's carry does.
    """
    db_session.expunge_all()
    return (
        db_session.query(Transaction)
        .options(
            selectinload(Transaction.template).options(
                *_load_options(DEFINITION[TransactionTemplate]),
            ),
            selectinload(Transaction.carried_from),
        )
        .filter(Transaction.id.in_(ids))
        .order_by(Transaction.id)
        .all()
    )


class TestTheWholeChainIsLoaded:
    """After a door's own load, pricing a row at the end of a chain fetches nothing."""

    @pytest.mark.parametrize("door", sorted(_DOORS))
    def test_a_chain_through_every_kind_of_source_prices_with_no_fetch(
        self, app, db, seed_user, seed_periods, door,
    ):
        """Three carries through sources priced two ways: `$330.00`, with no lazy load.

        One `$100.00` envelope, carried paycheck to paycheck::

            first:  its definition's 100            spent 30, unspent  70
            second: re-priced 150 +  70 = 220,      spent 50, unspent 170
            third:  its definition's 100 + 170 = 270, spent 20, unspent 250
            fourth: re-priced 80 + 250 = 330

        The fourth row owns its figure, so nothing but the chain leads to the
        definition its sources are priced by.  The own-amount doors answer its
        `$80.00` and never reach the chain; the plan door signs an expense.
        """
        template = _envelope(db.session, seed_user)
        rows = [generate_row_of(template, period) for period in seed_periods[:4]]
        repriced_by_the_owner(rows[1], "150.00")
        repriced_by_the_owner(rows[3], "80.00")
        for row, spent, day in zip(
            rows, ("30.00", "50.00", "20.00"),
            (date(2026, 1, 5), date(2026, 1, 20), date(2026, 2, 2)),
        ):
            _source(db.session, seed_user, row, spent, day)
        for source, target in zip(rows, rows[1:]):
            source.rolled_into = target
        target_id = rows[-1].id
        db.session.commit()
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        target = db.session.get(Transaction, target_id)
        price, load = _DOORS[door]

        load([target])
        with _lazy_loads() as fetched:
            [figure] = price([target], basis).values()

        assert fetched == []
        expected = {"own": "80.00", "own_or_none": "80.00", "plan": "-330.00"}
        assert figure == Decimal(expected.get(door, "330.00"))


class TestTheCarriesDoorLoadsWhatTheAmountDoes:
    """``carries_by_key`` prices the same sources, so it loads the same inputs."""

    def test_bare_rows_cost_the_statements_one_does(
        self, app, db, seed_user, seed_periods,
    ):
        """Two bare rows, each carried into, read the tables one does: a batch, not a row.

        `$100.00` budgets spent by `$40.00` and `$25.00`: `$60.00` and `$75.00` carried.
        Loaded by the amount door's own load first, they are read with no fetch at all.
        """
        ids = []
        for name, spent in (("Groceries", "40.00"), ("Fuel", "25.00")):
            template = _envelope(db.session, seed_user, name)
            source = _source(
                db.session, seed_user,
                generate_row_of(template, seed_periods[0]), spent,
                date(2026, 1, 5),
            )
            source.rolled_into = generate_row_of(template, seed_periods[1])
            db.session.flush()
            ids.append(source.rolled_into_id)
        db.session.commit()
        basis = _basis_for(seed_user)

        def bare(row_ids):
            """Return rows *row_ids* in an emptied session, no input loaded."""
            db.session.expunge_all()
            return [db.session.get(Transaction, row_id) for row_id in row_ids]

        def priced(rows):
            """Return the carries of *rows*, and the tables read."""
            carries, statements = capture_sql_statements(
                lambda: carries_by_key(rows, basis),
            )
            return carries, _tables(statements)

        _one, tables_of_one = priced(bare(ids[:1]))
        both, tables_of_both = priced(bare(ids))

        assert tables_of_one and tables_of_one == tables_of_both
        rows = bare(ids)
        _price, load = _DOORS["amounts"]
        load(rows)
        with _lazy_loads() as fetched:
            assert carries_by_key(rows, basis).keys() == both.keys()
        assert fetched == []
        assert [
            [carry.amount for carry in both[row_id]] for row_id in ids
        ] == [[Decimal("60.00")], [Decimal("75.00")]]


class TestASourcesDefinitionIsItsOwnInput:
    """A source is priced by its definition whatever prices the row it landed in."""

    def test_it_loads_though_the_target_reads_no_definition(
        self, app, db, seed_user, seed_periods,
    ):
        """A re-priced target, its source held with its purchases alone: `80 + 60 = $140.00`.

        The target owns its `$80.00`, so it reads no definition; its source's
        budget is the definition's `$100.00`, less `$40.00` spent.  The source
        is loaded but for that definition, so the check must find it missing
        on the SOURCE, and the door re-select it before it prices.
        """
        template = _envelope(db.session, seed_user)
        source = _source(
            db.session, seed_user, generate_row_of(template, seed_periods[0]),
            "40.00", date(2026, 1, 5),
        )
        target = repriced_by_the_owner(
            generate_row_of(template, seed_periods[1]), "80.00",
        )
        source.rolled_into = target
        target_id = target.id
        db.session.commit()
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        row = db.session.get(
            Transaction, target_id,
            options=[
                selectinload(Transaction.carried_from, recursion_depth=-1)
                .options(selectinload(Transaction.entries)),
            ],
        )
        _price, load = _DOORS["amounts"]

        load([row])
        with _lazy_loads() as fetched:
            priced = amounts_by_key([row], basis)

        assert fetched == []
        assert priced == {target_id: Decimal("140.00")}


class TestASourceInTheSetIsJudgedAsASourceToo:
    """A row priced beside the row it was carried into is read under both graphs."""

    def test_its_purchases_load_though_its_own_price_reads_none(
        self, app, db, seed_user, seed_periods,
    ):
        """The source first in the set, its purchases unloaded: one batched re-select, `$160.00`.

        The source's own amount (`$100.00`) reads no purchase, so judged as an
        item it misses nothing; as a source it carries `100 - 40 = $60.00`, so
        its purchases are an input.  A check that judged each row once whatever
        asked would stop at the first answer and leave pricing to fetch them
        row by row.
        """
        template = _envelope(db.session, seed_user)
        source = _source(
            db.session, seed_user, generate_row_of(template, seed_periods[0]),
            "40.00", date(2026, 1, 5),
        )
        target = generate_row_of(template, seed_periods[1])
        source.rolled_into = target
        ids = [source.id, target.id]
        db.session.commit()
        basis = _basis_for(seed_user)
        rows = _loaded_but_for_the_purchases(db.session, ids)
        assert [row.id for row in rows] == ids

        priced, statements = capture_sql_statements(
            lambda: amounts_by_key(rows, basis),
        )

        assert _tables(statements) == [
            "budget.transactions", "budget.transaction_entries",
        ]
        assert priced == {
            ids[0]: Decimal("100.00"), ids[1]: Decimal("160.00"),
        }


class TestNothingIsLoadedThatNoPriceReads:
    """A deleted source carries nothing, and a row's own amount reads no carry."""

    def test_a_deleted_sources_purchases_are_no_input(
        self, app, db, seed_user, seed_periods,
    ):
        """A target whose one source is deleted prices at `$100.00` with no statement.

        The source's `$100.00` budget left the plan with it, and so did its
        link (plan task plan#3993): the target's loaded relation holds nothing
        to read a purchase of.  Until that task a deleted source kept its link
        and each reader asked whether it still carried.
        """
        template = _envelope(db.session, seed_user)
        source = _source(
            db.session, seed_user, generate_row_of(template, seed_periods[0]),
            None, None,
        )
        target = generate_row_of(template, seed_periods[1])
        source.rolled_into = target
        target_id = target.id
        db.session.commit()
        transaction_service.delete_transaction(source, seed_user["user"].id)
        db.session.commit()
        basis = _basis_for(seed_user)
        rows = _loaded_but_for_the_purchases(db.session, [target_id])
        assert rows[0].carried_from == []

        priced, statements = capture_sql_statements(
            lambda: amounts_by_key(rows, basis),
        )

        assert statements == [], _tables(statements)
        assert priced == {target_id: Decimal("100.00")}

    def test_a_bare_re_priced_rows_own_amount_reads_nothing(
        self, app, db, seed_user, seed_periods,
    ):
        """The own-amount door prices a re-priced row loaded bare with no statement.

        Its own amount is the column's alone (rule 1), so neither its
        definition nor the `$60.00` carried into it is an input.
        """
        template = _envelope(db.session, seed_user)
        source = _source(
            db.session, seed_user, generate_row_of(template, seed_periods[0]),
            "40.00", date(2026, 1, 5),
        )
        target = repriced_by_the_owner(
            generate_row_of(template, seed_periods[1]), "80.00",
        )
        source.rolled_into = target
        target_id = target.id
        db.session.commit()
        basis = _basis_for(seed_user)
        db.session.expunge_all()
        row = db.session.get(Transaction, target_id)

        priced, statements = capture_sql_statements(
            lambda: own_amounts_by_key([row], basis),
        )

        assert statements == [], _tables(statements)
        assert priced == {target_id: Decimal("80.00")}
