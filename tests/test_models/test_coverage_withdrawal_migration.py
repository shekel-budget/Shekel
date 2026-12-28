"""Migration ``21ee71039006`` -- a removed bank line's imports stop covering its day.

step#1241, task#5440, **ruling#5438**.  Both directions are driven through the
revision's own shipped callables, and every assertion reads the DATABASE.  The
claims graded are the ones the revision makes about itself: the downgrade drops
the table and every row in it while every import, line and level stays; the
upgrade builds it back empty, with the same columns, keys and audit trigger the
head schema has.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.extensions import db
from app.models.coverage_withdrawal import CoverageWithdrawal
from tests._test_helpers import (
    load_migration_module,
    run_migration_callable as _run,
)
from tests.test_services.test_statement_import._placement_builder import (
    _seed_import,
)

_MIGRATION = load_migration_module(
    "21ee71039006_a_removed_lines_imports_stop_covering_its_day.py",
)


def _sql(statement):
    """Run one statement and return every row."""
    return db.session.execute(text(statement)).all()


def _shape():
    """The table's columns, constraints and triggers, from the catalogue."""
    return {
        "columns": _sql(
            "SELECT column_name, data_type, is_nullable, column_default "
            "  FROM information_schema.columns "
            " WHERE table_schema = 'budget' "
            "   AND table_name = 'coverage_withdrawals' ORDER BY 1"
        ),
        "constraints": _sql(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            " WHERE conrelid = 'budget.coverage_withdrawals'::regclass "
            " ORDER BY 1"
        ),
        "triggers": _sql(
            "SELECT tgname, tgenabled FROM pg_trigger "
            " WHERE tgrelid = 'budget.coverage_withdrawals'::regclass "
            "   AND NOT tgisinternal ORDER BY 1"
        ),
    }


def _everything_else():
    """Every import, line and level, which neither direction may touch."""
    return {
        "imports": _sql(
            "SELECT id, declared_start, declared_end "
            "  FROM budget.statement_imports ORDER BY id"
        ),
        "lines": _sql(
            "SELECT id, posted_on, amount FROM budget.bank_statement_lines "
            " ORDER BY id"
        ),
        "levels": _sql(
            "SELECT id, anchor_balance, observed_on "
            "  FROM budget.account_anchor_history ORDER BY id"
        ),
    }


class TestTheRoundTrip:
    """Head -> down -> up, over an account holding a withdrawal."""

    def test_down_drops_the_rows_and_up_builds_the_same_table_empty(self, seed_user):
        """The withdrawal goes with the table; nothing else moves either way."""
        statement = _seed_import(
            seed_user["account"], stated="100.00",
            effective_on=date(2026, 3, 10),
            lines=[(date(2026, 3, 5), "-10.00"), (date(2026, 3, 10), "-5.00")],
        )
        db.session.add(CoverageWithdrawal(
            account_id=statement.account_id, import_id=statement.id,
            uncovered_on=date(2026, 3, 7),
        ))
        db.session.commit()
        head = _shape()
        kept = _everything_else()
        assert kept["levels"][-1][1] == Decimal("100.00")
        assert head["triggers"] == [("audit_coverage_withdrawals", "O")]

        _run(_MIGRATION.downgrade, db.session)

        assert _sql(
            "SELECT to_regclass('budget.coverage_withdrawals')",
        ) == [(None,)]
        assert _everything_else() == kept

        _run(_MIGRATION.upgrade, db.session)

        assert _shape() == head
        assert _sql(
            "SELECT count(*) FROM budget.coverage_withdrawals",
        ) == [(0,)]
        assert _everything_else() == kept
