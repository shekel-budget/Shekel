"""The partial unique index itself: its shape in the catalog, the rows it refuses and permits, and
the migration that makes it.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models.transaction import Transaction

from ._helpers import UNIQUE_INDEX_NAME, _make_projected_expense, _insert_payback_directly


# ---------------------------------------------------------------------------
# Layer 1: Partial unique index existence and predicate
# ---------------------------------------------------------------------------


class TestPartialUniqueIndexShape:
    """The partial unique index is present in the live schema with the
    documented predicate."""

    def test_index_exists_in_pg_catalog(self, app, db):
        """``pg_indexes`` carries ``uq_transactions_credit_payback_unique``
        scoped to the budget schema."""
        with app.app_context():
            row = db.session.execute(text(
                "SELECT indexname, indexdef "
                "FROM pg_indexes "
                "WHERE schemaname = 'budget' "
                "  AND indexname = :name"
            ), {"name": UNIQUE_INDEX_NAME}).fetchone()
            assert row is not None, (
                f"Index {UNIQUE_INDEX_NAME} not found in pg_indexes -- the "
                "C-19 model declaration / migration was not applied."
            )
            indexdef = row[1].lower()
            assert "unique" in indexdef, (
                f"Index {UNIQUE_INDEX_NAME} is not UNIQUE: {indexdef}"
            )
            assert "credit_payback_for_id" in indexdef, indexdef
            # Partial predicate references both columns we care about.
            assert "is_deleted" in indexdef, indexdef
            assert "is not null" in indexdef, indexdef

    def test_index_predicate_excludes_null_and_deleted(self, app, db):
        """The pg_index predicate matches the C-19 specification.

        Reads back the predicate via ``pg_get_expr`` so the test
        is robust against PostgreSQL's normalisation of the WHERE
        clause -- the rendered form may differ slightly from the
        migration's input string but must mention both columns and
        the matching booleans.
        """
        with app.app_context():
            predicate = db.session.execute(text(
                "SELECT pg_get_expr(indpred, indrelid) "
                "FROM pg_index "
                "WHERE indexrelid = ("
                "  SELECT c.oid FROM pg_class c "
                "  JOIN pg_namespace n ON c.relnamespace = n.oid "
                "  WHERE n.nspname = 'budget' AND c.relname = :name"
                ")"
            ), {"name": UNIQUE_INDEX_NAME}).scalar()
            assert predicate is not None, (
                f"Index {UNIQUE_INDEX_NAME} has no partial predicate -- the "
                "migration created a full unique index instead."
            )
            normalised = predicate.lower()
            assert "credit_payback_for_id" in normalised, predicate
            assert "is not null" in normalised, predicate
            assert "is_deleted" in normalised, predicate
            assert "false" in normalised, predicate


class TestPartialUniqueIndexEnforcement:
    """The index actually rejects forbidden rows and accepts permitted ones."""

    def test_blocks_duplicate_active_payback_via_direct_insert(
        self, app, db, seed_user, seed_periods,
    ):
        """Two active paybacks for the same source row hit the index."""
        with app.app_context():
            source = _make_projected_expense(seed_user, seed_periods)
            _insert_payback_directly(
                source, seed_periods[1],
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                category_id=seed_user["categories"]["Payback"].id,
            )
            db.session.commit()

            with pytest.raises(IntegrityError) as excinfo:
                _insert_payback_directly(
                    source, seed_periods[1],
                    account_id=seed_user["account"].id,
                    scenario_id=seed_user["scenario"].id,
                    category_id=seed_user["categories"]["Payback"].id,
                )
                db.session.commit()
            # The IntegrityError must name the C-19 partial unique index
            # so the route handler's discriminator catches the right
            # constraint and not, say, a coincidental FK violation.
            assert UNIQUE_INDEX_NAME in str(excinfo.value.orig)

    def test_allows_two_paybacks_when_first_is_soft_deleted(
        self, app, db, seed_user, seed_periods,
    ):
        """The partial predicate excludes soft-deleted rows.

        Re-marking a transaction as credit after the previous payback
        was soft-deleted is a legal user flow (the deleted payback
        stays in the table for the audit trail; the new one takes
        over).  The index must permit this even though both rows
        share the same ``credit_payback_for_id``.
        """
        with app.app_context():
            source = _make_projected_expense(seed_user, seed_periods)
            old_payback = _insert_payback_directly(
                source, seed_periods[1],
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                category_id=seed_user["categories"]["Payback"].id,
                is_deleted=True,
            )
            db.session.commit()
            new_payback = _insert_payback_directly(
                source, seed_periods[1],
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                category_id=seed_user["categories"]["Payback"].id,
                is_deleted=False,
            )
            db.session.commit()
            assert old_payback.is_deleted is True
            assert new_payback.is_deleted is False
            assert old_payback.id != new_payback.id

            # Both rows persist; the unique index treats only the
            # active row as occupying the slot.
            count = (
                db.session.query(Transaction)
                .filter_by(credit_payback_for_id=source.id)
                .count()
            )
            assert count == 2

    def test_allows_paybacks_for_different_sources(
        self, app, db, seed_user, seed_periods,
    ):
        """Active paybacks for different source rows are independent."""
        with app.app_context():
            source_a = _make_projected_expense(seed_user, seed_periods, period_index=0)
            source_b = _make_projected_expense(seed_user, seed_periods, period_index=0)
            _insert_payback_directly(
                source_a, seed_periods[1],
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                category_id=seed_user["categories"]["Payback"].id,
            )
            _insert_payback_directly(
                source_b, seed_periods[1],
                account_id=seed_user["account"].id,
                scenario_id=seed_user["scenario"].id,
                category_id=seed_user["categories"]["Payback"].id,
            )
            db.session.commit()
            # Both paybacks survived -- the index keys on
            # credit_payback_for_id, not on (source, period).
            count = (
                db.session.query(Transaction)
                .filter(
                    Transaction.credit_payback_for_id.in_(
                        [source_a.id, source_b.id]
                    )
                )
                .count()
            )
            assert count == 2

    def test_index_does_not_block_regular_transactions(
        self, app, db, seed_user, seed_periods,
    ):
        """Regular transactions (NULL credit_payback_for_id) are unaffected.

        ``credit_payback_for_id IS NOT NULL`` excludes the
        overwhelming majority of rows from the index, so the
        constraint never fires when ordinary expenses are inserted.
        """
        with app.app_context():
            for i in range(5):
                _make_projected_expense(
                    seed_user, seed_periods, amount=f"{10 * (i + 1)}.00",
                )
            db.session.commit()
            null_count = (
                db.session.query(Transaction)
                .filter(Transaction.credit_payback_for_id.is_(None))
                .count()
            )
            # 5 expenses + 0 paybacks; all NULL credit_payback_for_id.
            assert null_count == 5


# ---------------------------------------------------------------------------
# Layer 1: the migration that makes the index
# ---------------------------------------------------------------------------


class TestMigrationPreFlightCheck:
    """The C-19 migration's upgrade() refuses to run when duplicates
    exist in the live data."""

    def test_upgrade_and_downgrade_round_trip(self, app, db):
        """``upgrade()`` creates the index, ``downgrade()`` drops it.

        Smoke test for the migration's reversibility: starting from
        the post-``db.create_all()`` state where the index exists,
        run ``downgrade()`` (drops the index), assert the catalog no
        longer carries it, then run ``upgrade()`` (recreates the
        index against an empty data set, so the pre-flight passes
        trivially), and assert the catalog carries it again.

        Bootstraps an Alembic ``MigrationContext`` against the test
        database connection so the migration's ``op.create_index`` /
        ``op.drop_index`` calls reach a real schema-mutation backend
        rather than the unbound proxy that Alembic installs at
        import time.
        """
        # pylint: disable=import-outside-toplevel
        from alembic.operations import Operations
        from alembic.runtime.migration import MigrationContext

        from migrations.versions.b3d8f4a01c92_add_partial_unique_index_for_credit_ import (
            INDEX_NAME, downgrade, upgrade,
        )

        with app.app_context():
            # Sanity: index exists before we start (created by
            # db.create_all() in setup_database fixture).
            present = db.session.execute(text(
                "SELECT EXISTS ("
                "  SELECT 1 FROM pg_indexes "
                "  WHERE schemaname = 'budget' AND indexname = :name"
                ")"
            ), {"name": INDEX_NAME}).scalar()
            assert present is True, (
                f"Pre-condition failed: {INDEX_NAME} missing from "
                "schema before round-trip test ran."
            )

            try:
                # Bind a fresh MigrationContext against the test
                # session's connection so ``op.drop_index`` /
                # ``op.create_index`` resolve to real DDL through
                # Alembic's Operations proxy.
                # ``Operations.context(migration_context)`` is the
                # classmethod that registers the proxy for the
                # duration of the ``with`` block.
                ctx = MigrationContext.configure(
                    connection=db.session.connection(),
                )
                with Operations.context(ctx):
                    # 1. Drop via the migration's downgrade().
                    downgrade()

                    after_downgrade = db.session.execute(text(
                        "SELECT EXISTS ("
                        "  SELECT 1 FROM pg_indexes "
                        "  WHERE schemaname = 'budget' "
                        "    AND indexname = :name"
                        ")"
                    ), {"name": INDEX_NAME}).scalar()
                    assert after_downgrade is False, (
                        f"downgrade() failed to drop {INDEX_NAME}."
                    )

                    # 2. Recreate via the migration's upgrade().
                    upgrade()

                    after_upgrade = db.session.execute(text(
                        "SELECT EXISTS ("
                        "  SELECT 1 FROM pg_indexes "
                        "  WHERE schemaname = 'budget' "
                        "    AND indexname = :name"
                        ")"
                    ), {"name": INDEX_NAME}).scalar()
                    assert after_upgrade is True, (
                        f"upgrade() failed to re-create {INDEX_NAME}."
                    )
                db.session.commit()
            finally:
                # Restore the partial unique index even if the test
                # raised mid-run.  ``IF NOT EXISTS`` makes this a
                # no-op when the round trip completed cleanly.
                db.session.rollback()
                db.session.execute(text(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS {INDEX_NAME} "
                    "ON budget.transactions (credit_payback_for_id) "
                    "WHERE credit_payback_for_id IS NOT NULL "
                    "  AND is_deleted = FALSE"
                ))
                db.session.commit()

    def test_upgrade_raises_when_duplicates_present(
        self, app, db, seed_user, seed_periods,
    ):
        """Pre-flight raises a clear error listing the offending rows.

        Simulates the production-data state that would have existed
        before C-19: two active paybacks pointing at the same source
        transaction.  Drops the partial unique index first (since
        ``db.create_all()`` already installed it as part of the test
        fixture) so the duplicate insert can succeed and the
        migration's pre-flight check has something to detect.
        Restores the index afterwards so subsequent tests run against
        the normal schema.
        """
        # pylint: disable=import-outside-toplevel
        from migrations.versions.b3d8f4a01c92_add_partial_unique_index_for_credit_ import (
            INDEX_NAME, upgrade,
        )

        with app.app_context():
            # 1. Drop the partial unique index so we can sneak duplicates in.
            db.session.execute(text(
                f"DROP INDEX IF EXISTS budget.{INDEX_NAME}"
            ))
            db.session.commit()

            try:
                # 2. Insert two active paybacks for the same source.
                source = _make_projected_expense(seed_user, seed_periods)
                _insert_payback_directly(
                    source, seed_periods[1],
                    account_id=seed_user["account"].id,
                    scenario_id=seed_user["scenario"].id,
                    category_id=seed_user["categories"]["Payback"].id,
                )
                _insert_payback_directly(
                    source, seed_periods[1],
                    account_id=seed_user["account"].id,
                    scenario_id=seed_user["scenario"].id,
                    category_id=seed_user["categories"]["Payback"].id,
                )
                db.session.commit()

                # 3. Run the migration's upgrade() against the dirty DB.
                #    The pre-flight should raise with a clear message.
                with pytest.raises(RuntimeError) as excinfo:
                    # The migration's upgrade() uses op.get_bind() which
                    # requires an Alembic migration context.  Patch
                    # op.get_bind to return our test connection so the
                    # pre-flight query runs against the live test DB.
                    from alembic import op  # pylint: disable=import-outside-toplevel
                    with patch.object(op, "get_bind", return_value=db.session.connection()):
                        # Patch op.create_index too -- if the
                        # pre-flight passed (it must not), the
                        # subsequent CREATE INDEX would raise its
                        # own IntegrityError that would mask the
                        # cleaner pre-flight failure we expect.
                        with patch.object(op, "create_index"):
                            upgrade()
                # 4. Error message must name the index and the
                #    offending source transaction id.
                msg = str(excinfo.value)
                assert INDEX_NAME in msg, msg
                assert f"source_txn_id={source.id}" in msg, msg
                assert "count=2" in msg, msg
            finally:
                # Restore the partial unique index for subsequent tests.
                # First clean up the duplicate we inserted so the
                # CREATE UNIQUE INDEX succeeds.
                db.session.rollback()
                db.session.execute(text(
                    "DELETE FROM budget.transactions "
                    "WHERE credit_payback_for_id IS NOT NULL"
                ))
                db.session.execute(text(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS {INDEX_NAME} "
                    "ON budget.transactions (credit_payback_for_id) "
                    "WHERE credit_payback_for_id IS NOT NULL "
                    "  AND is_deleted = FALSE"
                ))
                db.session.commit()
