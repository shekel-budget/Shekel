"""Invariants 6 and 7: what the migration's helpers return, and what a rename refuses."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from alembic import op
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

from app.extensions import db

from ._helpers import (
    _create_index_if_missing,
    _rename_if_legacy,
    _assert_renamed,
    _index_exists,
    _drop_index,
    _rename_constraint_raw,
)


# ---------------------------------------------------------------------------
# 6. Helper return-value contracts
# ---------------------------------------------------------------------------


class TestHelperReturnValueContracts:
    """The migration's idempotency helpers return True iff DDL ran."""

    @pytest.mark.usefixtures("restore_c42_state")
    def test_create_index_returns_true_when_creating(self, app):
        """``_create_index_if_missing`` returns True on real DDL.

        Drops the index, calls the helper, asserts True.  The
        boolean drives the regression-test idempotency claim --
        without it tests cannot distinguish "the index was already
        there" from "the helper actually ran the CREATE".
        """
        with app.app_context():
            _drop_index(db.session, "salary", "idx_deductions_profile")
            db.session.commit()
            bind = db.session.connection()
            ctx = MigrationContext.configure(connection=bind)
            with Operations.context(ctx):
                with patch.object(op, "get_bind", return_value=bind):
                    result = _create_index_if_missing(
                        bind, "idx_deductions_profile", "salary",
                        "paycheck_deductions", ["salary_profile_id"],
                    )
            db.session.commit()
            assert result is True, (
                "_create_index_if_missing returned False when the "
                "index was absent -- the helper's True/False contract "
                "is broken."
            )
            assert _index_exists(
                db.session, "salary", "idx_deductions_profile",
            )

    @pytest.mark.usefixtures("restore_c42_state")
    def test_rename_constraint_returns_true_when_renaming(self, app):
        """``_rename_constraint_if_legacy`` returns True on real DDL."""
        with app.app_context():
            _rename_constraint_raw(
                db.session, "budget", "scenarios",
                "fk_scenarios_cloned_from",
                "scenarios_cloned_from_id_fkey",
            )
            db.session.commit()
            bind = db.session.connection()
            ctx = MigrationContext.configure(connection=bind)
            with Operations.context(ctx):
                with patch.object(op, "get_bind", return_value=bind):
                    result = _rename_if_legacy(
                        bind, "budget", "scenarios",
                        "scenarios_cloned_from_id_fkey",
                        "fk_scenarios_cloned_from",
                    )
            db.session.commit()
            assert result is True, (
                "_rename_constraint_if_legacy returned False when the "
                "legacy name was present -- the helper's True/False "
                "contract is broken."
            )

    def test_rename_constraint_returns_false_when_no_legacy(self, app):
        """``_rename_constraint_if_legacy`` returns False when the source is absent.

        Confirms the no-op signal.  Calls the helper against a DB
        where the legacy name does not exist (the canonical post-
        upgrade state).  The False path never touches ``op``, but
        the helper API requires a bind regardless.
        """
        with app.app_context():
            bind = db.session.connection()
            ctx = MigrationContext.configure(connection=bind)
            with Operations.context(ctx):
                with patch.object(op, "get_bind", return_value=bind):
                    result = _rename_if_legacy(
                        bind, "budget", "scenarios",
                        "scenarios_cloned_from_id_fkey",
                        "fk_scenarios_cloned_from",
                    )
            assert result is False, (
                "_rename_constraint_if_legacy returned True when the "
                "legacy name was absent -- the helper's True/False "
                "contract is broken."
            )


# ---------------------------------------------------------------------------
# 7. Post-rename shape check refuses missing constraints
# ---------------------------------------------------------------------------


class TestPostRenameShapeCheck:
    """``_assert_constraint_present_post_rename`` refuses degraded states."""

    def test_shape_check_passes_when_new_present_and_old_absent(self, app):
        """The canonical post-upgrade state passes the shape check."""
        with app.app_context():
            bind = db.session.connection()
            # No raise = pass.
            _assert_renamed(
                bind, "budget",
                new_name="fk_scenarios_cloned_from",
                old_name="scenarios_cloned_from_id_fkey",
            )

    def test_shape_check_raises_when_new_is_missing(self, app):
        """The shape check raises when the new name is absent.

        Simulates a degraded state where the rename helper believes
        it succeeded but the catalog disagrees -- e.g., the constraint
        was dropped out-of-band.
        """
        with app.app_context():
            bind = db.session.connection()
            with pytest.raises(RuntimeError, match="is missing"):
                _assert_renamed(
                    bind, "budget",
                    new_name="fk_does_not_exist_anywhere",
                    old_name="scenarios_cloned_from_id_fkey",
                )

    @pytest.mark.usefixtures("restore_c42_state")
    def test_shape_check_raises_when_both_present(self, app):
        """The shape check raises when both names exist simultaneously.

        Simulates a state where the rename helper short-circuited
        (legacy absent in its lookup) but a duplicate FK with the
        legacy name was created out-of-band.  This is an ambiguous
        catalog and the helper must refuse to silently accept it.
        """
        with app.app_context():
            # Add a second FK with the legacy name -- on a different
            # column to avoid collision with the existing unique FK.
            # The transactions table has plenty of FK columns; we
            # piggyback on ``template_id`` which has its own ondelete
            # already and won't collide with the canonical
            # transactions_credit_payback_for_id_fkey logic.  (It was
            # ``transfer_id`` until plan step ``balance:X-bi-6-5`` dropped
            # that column; only the catalog entry is read.  The referenced
            # table must be one the seed's idle session holds no lock on,
            # or the ``DROP`` below waits on it: ``budget.categories``
            # timed out, measured 2026-10-27.)
            db.session.execute(text(
                "ALTER TABLE budget.transactions "
                "ADD CONSTRAINT transactions_credit_payback_for_id_fkey "
                "FOREIGN KEY (template_id) "
                "REFERENCES budget.transaction_templates (id) "
                "ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED"
            ))
            db.session.commit()

            try:
                bind = db.session.connection()
                with pytest.raises(RuntimeError, match="is still present"):
                    _assert_renamed(
                        bind, "budget",
                        new_name="fk_transactions_credit_payback_for",
                        old_name="transactions_credit_payback_for_id_fkey",
                    )
            finally:
                db.session.execute(text(
                    "ALTER TABLE budget.transactions "
                    "DROP CONSTRAINT IF EXISTS "
                    "transactions_credit_payback_for_id_fkey"
                ))
                db.session.commit()
