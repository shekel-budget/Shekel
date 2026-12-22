"""The schema of the days an import no longer covers: ``budget.coverage_withdrawals``.

step#1241, task#5440, **ruling#5438**.  What the DATABASE refuses and keeps,
independently of the door that writes a row: one row per import and day
(``uq_coverage_withdrawals_import_day``), the row's account is its import's
(``fk_coverage_withdrawals_import_account``), the rows go when their import
does and at no other time, the table is audit-logged, and the model matches what
the migration built.  Every case arranges through the ORM and reads the database
back.
"""

from __future__ import annotations

from datetime import date

import pytest
import sqlalchemy.exc
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

from app.models.coverage_withdrawal import CoverageWithdrawal
from tests.test_services.test_statement_import.test_record._helpers import (
    _second_account,
)
from tests.test_services.test_statement_match._builders import an_import

_DAY = date(2026, 3, 5)


def _withdraw(statement, day=_DAY, account_id=None):
    """Return one withdrawal of *statement*'s coverage of *day*, not yet staged."""
    return CoverageWithdrawal(
        account_id=statement.account_id if account_id is None else account_id,
        import_id=statement.id,
        uncovered_on=day,
    )


def _count(db):
    """How many withdrawals the database holds, bypassing the identity map."""
    return db.session.execute(
        text("SELECT count(*) FROM budget.coverage_withdrawals"),
    ).scalar()


class TestOneRowPerImportAndDay:
    """``uq_coverage_withdrawals_import_day``."""

    def test_a_second_row_for_one_import_and_day_is_refused(
        self, app, db, seed_user,
    ):
        """A plain insert is refused; the door writes with ``ON CONFLICT DO NOTHING``."""
        statement = an_import(seed_user)
        db.session.add(_withdraw(statement))
        db.session.flush()
        db.session.add(_withdraw(statement))

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            db.session.flush()

        assert "uq_coverage_withdrawals_import_day" in str(caught.value)

    def test_two_imports_may_each_stop_covering_one_day(
        self, app, db, seed_user,
    ):
        """Per import, never per day: both imports that showed a line write one."""
        first = an_import(seed_user)
        second = an_import(seed_user)
        db.session.add_all([_withdraw(first), _withdraw(second)])
        db.session.flush()

        assert _count(db) == 2


class TestTheAccountIsTheImports:
    """``fk_coverage_withdrawals_import_account``, both halves."""

    def test_a_row_naming_another_account_than_its_imports_is_refused(
        self, app, db, seed_user,
    ):
        """The composite key holds the two equal, so no reader has to."""
        statement = an_import(seed_user)
        other = _second_account(db, seed_user)
        db.session.add(_withdraw(statement, account_id=other.id))

        with pytest.raises(sqlalchemy.exc.IntegrityError) as caught:
            db.session.flush()

        assert "fk_coverage_withdrawals_import_account" in str(caught.value)

    def test_deleting_the_import_takes_its_rows_and_no_other(
        self, app, db, seed_user,
    ):
        """CASCADE: the window a row narrowed is gone with its import."""
        doomed = an_import(seed_user)
        kept = an_import(seed_user)
        db.session.add_all([
            _withdraw(doomed), _withdraw(doomed, date(2026, 3, 6)),
            _withdraw(kept),
        ])
        db.session.flush()

        db.session.execute(
            text("DELETE FROM budget.statement_imports WHERE id = :i"),
            {"i": doomed.id},
        )

        assert db.session.execute(text(
            "SELECT import_id FROM budget.coverage_withdrawals",
        )).scalars().all() == [kept.id]


class TestTheTable:
    """The audit trail, and the model against what the migration built."""

    def test_a_withdrawal_is_audit_logged(self, app, db, seed_user):
        """``budget.coverage_withdrawals`` is in ``AUDITED_TABLES`` and its trigger fires."""
        row = _withdraw(an_import(seed_user))
        db.session.add(row)
        db.session.flush()

        logged = db.session.execute(text(
            "SELECT operation FROM system.audit_log "
            "WHERE table_schema = 'budget' "
            "AND table_name = 'coverage_withdrawals' AND row_id = :r"
        ), {"r": row.id}).scalars().all()

        assert logged == ["INSERT"]

    def test_autogenerate_sees_no_drift_on_the_table(self, app, db):
        """The migrated table matches the model: columns, keys and types."""
        ctx = MigrationContext.configure(
            connection=db.session.connection(),
            opts={
                "compare_type": True,
                "compare_server_default": True,
                "include_schemas": True,
                "include_object": lambda obj, name, type_, *_: (
                    type_ != "table"
                    or (obj.schema, name) == ("budget", "coverage_withdrawals")
                ),
            },
        )

        assert compare_metadata(ctx, db.metadata) == []
