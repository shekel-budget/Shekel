"""Migration ``9d4e6a2b7c31``: a price names the series it is in, and so does each row it prices.

step#5216's task#6205, **ruling#6328**.  What is pinned, on this test's own clone, each
direction EXECUTED over rows the application wrote:

* the UPGRADE numbers every price, every transaction and every transfer of a definition
  1, and an ad-hoc transfer nothing, while no price moves and no price or transaction
  gains an audit row;
* a writer that states no number is refused after it, and one definition may hold one
  price a day in EACH series;
* the DOWNGRADE gives the prices back their old key, and is refused by name, with nothing
  written, while a definition holds a second series.

That the models build the same tables is ``test_schema_parity``'s case.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.template_amount_version import TemplateAmountVersion
from tests._test_helpers import (
    constraint_name_from,
    create_savings_account,
    generate_row_of,
    generate_transfer_of,
    load_migration_module,
    make_expense_template,
    make_transfer_template,
    run_migration_callable,
    stored_transfer_of_no_item,
)

_MIGRATION = load_migration_module(
    "9d4e6a2b7c31_a_price_names_the_series_it_is_in.py",
)
#: The later revision that let a transaction's number be empty (step#6532).
_LET_IT_BE_EMPTY = load_migration_module(
    "8c3f5a7e19d4_a_plan_no_schedule_wrote_keeps_its_own_amount.py",
)

_TABLES = ("template_amount_versions", "transactions", "transfers")
_TRANSACTION_INDEX = "uq_template_amount_versions_transaction_effective"
_TRANSFER_INDEX = "uq_template_amount_versions_transfer_effective"

_JUN_1 = date(2026, 6, 1)


@pytest.fixture(name="planned")
def _planned(seed_user, seed_periods):
    """A bill and a standing transfer, a price change and a row of each, and an ad-hoc transfer.

    Returns:
        ``(bill, standing, ad_hoc transfer's id)``, committed.
    """
    savings = create_savings_account(
        seed_user, db.session, "Series Savings", Decimal("0.00"),
    )
    bill = make_expense_template(db.session, seed_user)
    standing = make_transfer_template(db.session, seed_user, savings)
    for definition in (bill, standing):
        definition.amount_versions.append(TemplateAmountVersion(
            series_number=1, effective_date=_JUN_1, amount=Decimal("175.00"),
        ))
    generate_row_of(bill, seed_periods[1])
    generate_transfer_of(standing, seed_periods[1])
    ad_hoc = stored_transfer_of_no_item(
        seed_user, savings,
        seed_periods[2], Decimal("40.00"),
    )
    db.session.commit()
    return bill, standing, ad_hoc.id


def _columns():
    """Return ``{table: (is_nullable, column_default)}`` of the number, where one has it.

    Of this revision's three tables: ``budget.recurrence_stretches`` (step#5218) has one too.
    """
    return {
        table: (nullable, default)
        for table, nullable, default in db.session.execute(text(
            "SELECT table_name, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_schema = 'budget' "
            "AND column_name = 'series_number' AND table_name = ANY(:tables)"
        ), {"tables": list(_TABLES)})
    }


def _keys_and_checks():
    """Return both price indexes' definitions and the three tables' CHECKs naming the number."""
    return dict(db.session.execute(text(
        "SELECT indexname, indexdef FROM pg_indexes "
        "WHERE schemaname = 'budget' AND indexname = ANY(:names) "
        "UNION ALL "
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE contype = 'c' AND connamespace = 'budget'::regnamespace "
        "AND conrelid = ANY(CAST(:tables AS regclass[])) "
        "AND pg_get_constraintdef(oid) LIKE '%series_number%'"
    ), {
        "names": [_TRANSACTION_INDEX, _TRANSFER_INDEX],
        "tables": [f"budget.{table}" for table in _TABLES],
    }).all())


def _prices():
    """Return every stored price, without its number."""
    return db.session.execute(text(
        "SELECT id, transaction_template_id, transfer_template_id, effective_date, "
        "amount, created_at FROM budget.template_amount_versions ORDER BY id"
    )).all()


def _audited():
    """Return ``{table: audit rows}`` for the three tables."""
    counted = dict(db.session.execute(text(
        "SELECT table_name, count(*) FROM system.audit_log "
        "WHERE table_name = ANY(:tables) GROUP BY table_name"
    ), {"tables": list(_TABLES)}).all())
    return {table: counted.get(table, 0) for table in _TABLES}


class TestTheUpgrade:
    """Everything a definition owns is in its first series; nothing else changes."""

    def test_every_price_and_row_of_a_definition_is_numbered_one(self, planned):
        """The ad-hoc transfer owns its figure, so it names no series."""
        _bill, _standing, ad_hoc_id = planned
        prices = _prices()
        assert len(prices) >= 4

        run_migration_callable(_MIGRATION.downgrade, db.session)
        assert not _columns()
        run_migration_callable(_MIGRATION.upgrade, db.session)

        for table in ("template_amount_versions", "transactions"):
            assert set(db.session.execute(text(
                f"SELECT series_number FROM budget.{table}"
            )).scalars()) == {1}, table
        numbered = dict(db.session.execute(text(
            "SELECT id, series_number FROM budget.transfers"
        )).all())
        assert numbered.pop(ad_hoc_id) is None
        assert numbered and set(numbered.values()) == {1}
        assert _prices() == prices

    @pytest.mark.usefixtures("planned")
    def test_no_price_and_no_transaction_gains_an_audit_row(self):
        """One definition's transfer is numbered by an UPDATE; the rest take the default."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        before = _audited()

        run_migration_callable(_MIGRATION.upgrade, db.session)

        assert _audited() == {**before, "transfers": before["transfers"] + 1}


class TestTheSchema:
    """The number is required of a definition's price and row, and keys its prices."""

    @pytest.mark.usefixtures("planned")
    def test_the_round_trip(self):
        """Down leaves the old key and no number; up puts back exactly what this one had."""
        run_migration_callable(_LET_IT_BE_EMPTY.downgrade, db.session)
        here = _columns(), _keys_and_checks()
        assert here[0] == {
            "template_amount_versions": ("NO", None),
            "transactions": ("NO", None),
            "transfers": ("YES", None),
        }
        # Two indexes, one positive CHECK a table, and the transfer's own rule.
        assert len(here[1]) == 6
        for index in (_TRANSACTION_INDEX, _TRANSFER_INDEX):
            assert "_id, series_number, effective_date) NULLS NOT DISTINCT" in here[1][index]

        run_migration_callable(_MIGRATION.downgrade, db.session)

        assert _keys_and_checks() == {
            index: here[1][index].replace(" series_number,", "")
            for index in (_TRANSACTION_INDEX, _TRANSFER_INDEX)
        }

        run_migration_callable(_MIGRATION.upgrade, db.session)

        assert (_columns(), _keys_and_checks()) == here

    @pytest.mark.parametrize("which, index", [
        (0, _TRANSACTION_INDEX), (1, _TRANSFER_INDEX),
    ])
    def test_one_price_a_day_in_each_series(self, planned, which, index):
        """Series 2 may state Jun 1 and a first price as series 1 does; neither twice."""
        definition = planned[which]
        for effective_date in (None, _JUN_1):
            definition.amount_versions.append(TemplateAmountVersion(
                series_number=2, effective_date=effective_date,
                amount=Decimal("80.00"),
            ))
        db.session.commit()

        for effective_date in (None, _JUN_1):
            definition.amount_versions.append(TemplateAmountVersion(
                series_number=2, effective_date=effective_date,
                amount=Decimal("90.00"),
            ))
            with pytest.raises(IntegrityError) as refused:
                db.session.flush()
            assert constraint_name_from(refused.value) == index
            db.session.rollback()

    @pytest.mark.parametrize("statement, constraint", [
        (
            "UPDATE budget.transfers SET series_number = NULL "
            "WHERE transfer_template_id IS NOT NULL",
            "ck_transfers_template_row_names_its_series",
        ),
        *(
            (
                f"UPDATE budget.{table} SET series_number = 0",
                f"ck_{table}_positive_series_number",
            )
            for table in _TABLES
        ),
    ])
    @pytest.mark.usefixtures("planned")
    def test_the_table_refuses_a_number_that_names_no_series(self, statement, constraint):
        """A definition's transfer with none, and a zero anywhere."""
        with pytest.raises(IntegrityError) as refused:
            db.session.execute(text(statement))
        assert constraint_name_from(refused.value) == constraint
        db.session.rollback()


class TestTheDowngradesRefusal:
    """Below this revision a definition cannot hold two series."""

    @pytest.mark.parametrize("which", [0, 1])
    def test_a_second_series_is_named_and_nothing_is_written(self, planned, which):
        """The bill's, then the transfer's: the message names the one that holds it."""
        definition = planned[which]
        definition.amount_versions.append(TemplateAmountVersion(
            series_number=2, effective_date=None, amount=Decimal("80.00"),
        ))
        db.session.commit()
        head = _columns(), _keys_and_checks(), _prices()
        named = (definition.id, None, 2) if which == 0 else (None, definition.id, 2)

        with pytest.raises(RuntimeError) as refused:
            run_migration_callable(_MIGRATION.downgrade, db.session)
        db.session.rollback()

        assert "1 definition(s) hold more than one price series" in str(refused.value)
        assert f"[{named}]" in str(refused.value)
        assert (_columns(), _keys_and_checks(), _prices()) == head
