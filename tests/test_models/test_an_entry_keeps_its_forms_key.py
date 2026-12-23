"""``budget.transaction_entries.form_key``: one form records one entry.

step#1038, task#6169 (migration ``bcb2baec925e``).  The key a form was drawn
with is kept on the entry it recorded, unique per owner, so the database holds
at most one entry for a form.  The Redeem door looks the key up before it
writes (``tests/test_routes/test_card_cash_back_redeem.py``); these grade the
backstop under it, and the migration both ways.
"""

from decimal import Decimal
from uuid import uuid4

import pytest
import sqlalchemy
import sqlalchemy.exc

from app.extensions import db
from app.models.transaction_entry import TransactionEntry
from app.utils.dates import display_today
from tests._test_helpers import (
    add_txn,
    figure_source_columns,
    load_migration_module,
    run_migration_callable,
)

_MIGRATION = load_migration_module(
    "bcb2baec925e_an_entry_keeps_the_key_of_its_form.py",
)

_INDEX = "uq_transaction_entries_owner_form_key"


def _a_row(owner, periods):
    """An expense row of *owner*'s in their first period, for entries to go under."""
    return add_txn(
        db.session, owner, periods[0], "Groceries", Decimal("100.00"),
        due_date=periods[0].start_date,
    )


def _an_entry(row, form_key):
    """Flush a $5.00 entry under *row*, recorded by the form keyed *form_key*."""
    entry = TransactionEntry(
        **figure_source_columns(),
        transaction_id=row.id, account_id=row.account_id, owner_id=row.user_id,
        user_id=row.user_id, amount=Decimal("5.00"), description="Kroger",
        purchased_on=display_today(), form_key=form_key,
    )
    db.session.add(entry)
    db.session.flush()
    return entry


def _the_column():
    """``(type, nullable, default)`` of the column as the database holds it, or ``None``."""
    return db.session.execute(sqlalchemy.text(
        "SELECT data_type, is_nullable, column_default "
        "FROM information_schema.columns "
        "WHERE table_schema = 'budget' AND table_name = 'transaction_entries' "
        "AND column_name = 'form_key'"
    )).one_or_none()


def _the_index():
    """The index's definition as the database holds it, or ``None``."""
    return db.session.execute(sqlalchemy.text(
        "SELECT indexdef FROM pg_indexes "
        "WHERE schemaname = 'budget' AND indexname = :name"
    ), {"name": _INDEX}).scalar()


class TestOneFormOneEntry:
    """At most one entry of an owner's carries a key."""

    def test_a_second_entry_with_the_key_is_refused(self, seed_user, seed_periods):
        """The same key twice for one owner: the index refuses the second, by name."""
        row = _a_row(seed_user, seed_periods)
        key = uuid4()
        _an_entry(row, key)

        with pytest.raises(sqlalchemy.exc.IntegrityError, match=_INDEX):
            _an_entry(row, key)
        db.session.rollback()

    def test_two_keys_and_no_key_are_as_many_entries(self, seed_user, seed_periods):
        """Two forms, and two entries no form recorded: four entries of $5.00."""
        row = _a_row(seed_user, seed_periods)

        for key in (uuid4(), uuid4(), None, None):
            _an_entry(row, key)

        assert db.session.query(TransactionEntry).filter_by(
            transaction_id=row.id, amount=Decimal("5.00"),
        ).count() == 4

    def test_one_owners_key_refuses_no_other_owner(
        self, seed_user, seed_periods, seed_second_user, seed_second_periods,
    ):
        """The same key for two owners is two entries: the index is per owner."""
        key = uuid4()

        first = _an_entry(_a_row(seed_user, seed_periods), key)
        second = _an_entry(_a_row(seed_second_user, seed_second_periods), key)

        assert first.owner_id != second.owner_id
        assert first.form_key == second.form_key == key


@pytest.mark.usefixtures("db")
class TestTheMigration:
    """Both directions run on this test's own database (the ``db`` fixture's clone)."""

    def test_down_drops_both_and_up_restores_them(self, seed_user, seed_periods):
        """Down: no column, no index, the entry whole.  Up: both as the head build has them."""
        entry = _an_entry(_a_row(seed_user, seed_periods), uuid4())
        db.session.commit()
        entry_id, column, index = entry.id, _the_column(), _the_index()
        assert column == ("uuid", "YES", None)
        assert index.startswith(f"CREATE UNIQUE INDEX {_INDEX} ")
        assert index.endswith("(owner_id, form_key) WHERE (form_key IS NOT NULL)")

        run_migration_callable(_MIGRATION.downgrade, db.session)

        assert _the_column() is None
        assert _the_index() is None
        assert db.session.execute(sqlalchemy.text(
            "SELECT amount FROM budget.transaction_entries WHERE id = :id"
        ), {"id": entry_id}).scalar() == Decimal("5.00")

        run_migration_callable(_MIGRATION.upgrade, db.session)

        assert _the_column() == column
        assert _the_index() == index
        db.session.expire_all()
        assert db.session.get(TransactionEntry, entry_id).form_key is None
