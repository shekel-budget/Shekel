"""Invariants 2, 3 and 5: upgrade is a no-op, recreates what is missing, and downgrade
reverses it.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from alembic import op
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

from ._helpers import (
    _M_C42,
    _create_index_if_missing,
    _rename_if_legacy,
    _index_exists,
    _constraint_exists,
    _drop_index,
    _rename_constraint_raw,
)


# ---------------------------------------------------------------------------
# 2. Idempotency
# ---------------------------------------------------------------------------


class TestUpgradeIdempotent:
    """``upgrade()`` is a strict no-op against an already-migrated DB.

    The per-worker template comes up post-C-42, so a second upgrade
    must leave every artifact untouched.  Two assertion levels:
    (a) the helper return values report False (no DDL ran), and
    (b) the live catalog still reflects the post-upgrade shape.
    """

    def test_create_index_if_missing_returns_false_for_each_index(
        self, app, db,
    ):
        """Every ``_create_index_if_missing`` call returns False.

        False is the no-op signal: the index already exists, no DDL
        was issued.  True would indicate the test template is in an
        unexpected pre-migration state.

        The helper uses ``op.create_index`` on the True path, so the
        call must run inside an Alembic Operations context even
        though the False path never touches ``op``.  Wrapping all
        calls uniformly keeps the test code path identical to the
        helper's production call site.
        """
        with app.app_context():
            bind = db.session.connection()
            ctx = MigrationContext.configure(connection=bind)
            with Operations.context(ctx):
                with patch.object(op, "get_bind", return_value=bind):
                    for name, schema, table, columns in _M_C42.INDEX_SPECS:
                        result = _create_index_if_missing(
                            bind, name, schema, table, columns,
                        )
                        assert result is False, (
                            f"_create_index_if_missing reported True "
                            f"(DDL ran) for {schema}.{name} against a "
                            f"template that should already carry the "
                            f"index."
                        )

    def test_rename_constraint_if_legacy_returns_false_for_each_fk(
        self, app, db,
    ):
        """Every ``_rename_constraint_if_legacy`` call returns False.

        False indicates the legacy name is absent -- the FK has
        already been renamed.  True would mean the test template
        carries the pre-C-42 FK name, which would be a template-
        rebuild bug.

        The helper uses ``op.execute`` on the True path, so the
        call must run inside an Alembic Operations context even
        though the False path never touches ``op``.
        """
        with app.app_context():
            bind = db.session.connection()
            ctx = MigrationContext.configure(connection=bind)
            with Operations.context(ctx):
                with patch.object(op, "get_bind", return_value=bind):
                    for schema, table, old_name, new_name in _M_C42.FK_RENAME_SPECS:
                        result = _rename_if_legacy(
                            bind, schema, table, old_name, new_name,
                        )
                        assert result is False, (
                            f"_rename_constraint_if_legacy reported True "
                            f"(DDL ran) for {schema}.{old_name} -> "
                            f"{new_name} against a template that should "
                            f"already carry the new name."
                        )

    def test_full_upgrade_is_noop_on_already_migrated_db(self, app, db):
        """Running ``upgrade()`` against an already-migrated DB succeeds.

        Asserts the round-trip: every artifact present before,
        upgrade() runs without raising, every artifact still present
        after.  Catches a regression where the migration's idempotency
        helpers report no-op but the upgrade() body issues DDL anyway.
        """
        with app.app_context():
            # Pre-condition: every artifact in place.
            for name, schema, _table, _columns in _M_C42.INDEX_SPECS:
                assert _index_exists(db.session, schema, name)
            for schema, _table, _old, new_name in _M_C42.FK_RENAME_SPECS:
                assert _constraint_exists(db.session, schema, new_name)

            ctx = MigrationContext.configure(
                connection=db.session.connection(),
            )
            with Operations.context(ctx):
                with patch.object(
                    op, "get_bind",
                    return_value=db.session.connection(),
                ):
                    _M_C42.upgrade()
            db.session.commit()

            # Post-condition: every artifact still in place.
            for name, schema, _table, _columns in _M_C42.INDEX_SPECS:
                assert _index_exists(db.session, schema, name), (
                    f"upgrade() dropped {schema}.{name} on a no-op run."
                )
            for schema, _table, old_name, new_name in _M_C42.FK_RENAME_SPECS:
                assert _constraint_exists(db.session, schema, new_name), (
                    f"upgrade() removed {schema}.{new_name} on a no-op run."
                )
                assert not _constraint_exists(db.session, schema, old_name), (
                    f"upgrade() resurrected {schema}.{old_name} on a "
                    f"no-op run."
                )


# ---------------------------------------------------------------------------
# 3. Recreate-on-missing
# ---------------------------------------------------------------------------


class TestUpgradeRecreatesMissingArtifacts:
    """``upgrade()`` restores artifacts that have been removed.

    Simulates the production-drift state F-071 / F-072 documented
    (indexes dropped by 22b3dd9d9ed3, FK left under the legacy name)
    by tearing down each artifact then running the upgrade against
    the otherwise-clean DB.
    """

    @pytest.mark.parametrize(
        "name, schema, _table, _columns",
        list(_M_C42.INDEX_SPECS),
        ids=[spec[0] for spec in _M_C42.INDEX_SPECS],
    )
    @pytest.mark.usefixtures("restore_c42_state")
    def test_upgrade_recreates_each_dropped_index(
        self, app, db, name, schema, _table, _columns,
    ):
        """Dropping an index then upgrading restores it."""
        with app.app_context():
            _drop_index(db.session, schema, name)
            db.session.commit()
            assert not _index_exists(db.session, schema, name), (
                "Pre-test setup did not drop the index."
            )

            ctx = MigrationContext.configure(
                connection=db.session.connection(),
            )
            with Operations.context(ctx):
                with patch.object(
                    op, "get_bind",
                    return_value=db.session.connection(),
                ):
                    _M_C42.upgrade()
            db.session.commit()

            assert _index_exists(db.session, schema, name), (
                f"upgrade() did not recreate {schema}.{name} after "
                f"it was dropped."
            )

    @pytest.mark.parametrize(
        "renamed",
        list(_M_C42.FK_RENAME_SPECS),
        ids=[spec[3] for spec in _M_C42.FK_RENAME_SPECS],
    )
    @pytest.mark.usefixtures("restore_c42_state")
    def test_upgrade_renames_legacy_fk(self, app, db, renamed):
        """Renaming a FK back to its legacy name and upgrading restores it."""
        schema, table, old_name, new_name = renamed
        with app.app_context():
            # Set up the legacy-FK state.
            _rename_constraint_raw(
                db.session, schema, table, new_name, old_name,
            )
            db.session.commit()
            assert _constraint_exists(db.session, schema, old_name)
            assert not _constraint_exists(db.session, schema, new_name)

            ctx = MigrationContext.configure(
                connection=db.session.connection(),
            )
            with Operations.context(ctx):
                with patch.object(
                    op, "get_bind",
                    return_value=db.session.connection(),
                ):
                    _M_C42.upgrade()
            db.session.commit()

            assert _constraint_exists(db.session, schema, new_name), (
                f"upgrade() did not rename {schema}.{old_name} -> "
                f"{new_name}."
            )
            assert not _constraint_exists(db.session, schema, old_name), (
                f"upgrade() left {schema}.{old_name} in place after "
                f"the rename."
            )


# ---------------------------------------------------------------------------
# 5. Downgrade round-trip
# ---------------------------------------------------------------------------


class TestDowngradeReversesUpgrade:
    """``downgrade()`` reverses every C-42 change symmetrically."""

    @pytest.mark.usefixtures("restore_c42_state")
    def test_downgrade_drops_every_index(self, app, db):
        """After downgrade, every C-42 index is absent."""
        with app.app_context():
            ctx = MigrationContext.configure(
                connection=db.session.connection(),
            )
            with Operations.context(ctx):
                with patch.object(
                    op, "get_bind",
                    return_value=db.session.connection(),
                ):
                    _M_C42.downgrade()
            db.session.commit()

            for name, schema, _table, _columns in _M_C42.INDEX_SPECS:
                assert not _index_exists(db.session, schema, name), (
                    f"downgrade() left {schema}.{name} in place."
                )

    @pytest.mark.usefixtures("restore_c42_state")
    def test_downgrade_restores_legacy_fk_names(self, app, db):
        """After downgrade, every C-42 FK carries the pre-C-42 name."""
        with app.app_context():
            ctx = MigrationContext.configure(
                connection=db.session.connection(),
            )
            with Operations.context(ctx):
                with patch.object(
                    op, "get_bind",
                    return_value=db.session.connection(),
                ):
                    _M_C42.downgrade()
            db.session.commit()

            for schema, _table, old_name, new_name in _M_C42.FK_RENAME_SPECS:
                assert _constraint_exists(db.session, schema, old_name), (
                    f"downgrade() did not restore {schema}.{old_name}."
                )
                assert not _constraint_exists(db.session, schema, new_name), (
                    f"downgrade() left {schema}.{new_name} in place."
                )

    @pytest.mark.usefixtures("restore_c42_state")
    def test_full_round_trip_upgrade_downgrade_upgrade(self, app, db):
        """Upgrade -> downgrade -> upgrade leaves the DB in the post-upgrade state.

        End-to-end round trip: starting from the post-upgrade state,
        run downgrade (now pre-C-42), then upgrade (back to
        post-C-42).  The DB shape after the second upgrade matches
        the original.
        """
        with app.app_context():
            ctx = MigrationContext.configure(
                connection=db.session.connection(),
            )
            with Operations.context(ctx):
                with patch.object(
                    op, "get_bind",
                    return_value=db.session.connection(),
                ):
                    _M_C42.downgrade()
                    _M_C42.upgrade()
            db.session.commit()

            for name, schema, _table, _columns in _M_C42.INDEX_SPECS:
                assert _index_exists(db.session, schema, name), (
                    f"After round trip, {schema}.{name} is missing."
                )
            for schema, _table, old_name, new_name in _M_C42.FK_RENAME_SPECS:
                assert _constraint_exists(db.session, schema, new_name), (
                    f"After round trip, {schema}.{new_name} is missing."
                )
                assert not _constraint_exists(db.session, schema, old_name), (
                    f"After round trip, legacy {schema}.{old_name} "
                    f"is still present."
                )
