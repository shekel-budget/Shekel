"""Invariants 1 and 4: the migrated database holds each index and each renamed key,
and the rate history's index sorts newest first.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.extensions import db

from ._helpers import (
    _M_C42,
    _assert_sorts_desc,
    _index_exists,
    _index_definition,
    _constraint_exists,
    _constraint_definition,
    _drop_index,
)


# ---------------------------------------------------------------------------
# 1. Post-upgrade DB shape
# ---------------------------------------------------------------------------


class TestPostUpgradeDbShape:
    """The per-worker test DB carries every C-42 artifact by default.

    The test template runs the migration chain to head when built
    (see ``scripts/build_test_template.py``), so every per-worker
    clone inherits the post-C-42 state -- under the rewinds the
    module's autouse fixture applies, which restore the two
    deduction-table artifacts' names and the payback link step#1034
    dropped.  These tests are the
    template-state precondition for the rest of the suite -- if any
    fail, the template was built without the C-42 migration and
    needs to be rebuilt with
    ``python -m scripts.build_test_template``.
    """

    @pytest.mark.parametrize(
        "name, schema",
        [spec[:2] for spec in _M_C42.INDEX_SPECS],
        ids=[spec[0] for spec in _M_C42.INDEX_SPECS],
    )
    def test_index_present(self, app, name, schema):
        """Each of the six C-42 indexes exists in pg_indexes."""
        with app.app_context():
            assert _index_exists(db.session, schema, name), (
                f"Test template precondition broken: "
                f"{schema}.{name} is missing.  Rebuild the template "
                f"via `python -m scripts.build_test_template`."
            )

    @pytest.mark.parametrize(
        "schema, old_name, new_name",
        [(spec[0], *spec[2:]) for spec in _M_C42.FK_RENAME_SPECS],
        ids=[spec[3] for spec in _M_C42.FK_RENAME_SPECS],
    )
    def test_fk_renamed(self, app, schema, old_name, new_name):
        """Each of the three C-42 FKs carries the new ``fk_*`` name.

        Two-step assertion: the new name is present AND the legacy
        name is absent.  A partial-rename state (both present, or
        new absent + legacy still there) is reported independently
        so the failure message tells the operator which half of the
        invariant broke.
        """
        with app.app_context():
            new_present = _constraint_exists(db.session, schema, new_name)
            old_present = _constraint_exists(db.session, schema, old_name)
            assert new_present, (
                f"Post-upgrade constraint {schema}.{new_name} is "
                f"missing -- the C-42 rename did not run.  Rebuild "
                f"the template via "
                f"`python -m scripts.build_test_template`."
            )
            assert not old_present, (
                f"Legacy constraint {schema}.{old_name} is still "
                f"present alongside the new {new_name} -- the C-42 "
                f"rename produced a duplicate constraint."
            )

    def test_rate_history_index_has_desc_ordering(self, app):
        """The composite rate_history index encodes DESC on effective_date.

        The DESC ordering is the load-bearing detail for the
        ``app/routes/loan/escrow_rates.py`` query that filters
        ``WHERE account_id = ? ORDER BY effective_date DESC``.  An
        ascending recreation would still serve correctness (B-tree
        scans backward) but would obscure the canonical query shape.
        """
        with app.app_context():
            definition = _index_definition(
                db.session, "budget", "idx_rate_history_account",
            )
            assert definition is not None, (
                "idx_rate_history_account is missing -- the C-42 "
                "create pass did not run."
            )
            assert " DESC" in definition, (
                f"idx_rate_history_account exists but does not "
                f"encode DESC ordering on effective_date.  Actual "
                f"indexdef: {definition!r}"
            )

    def test_renamed_fks_preserve_ondelete_semantics(self, app):
        """ALTER ... RENAME CONSTRAINT preserved every FK's ondelete behavior.

        The migration's rename pass is metadata-only -- the column
        list, referenced table, and ondelete behavior must survive
        verbatim.  This test asserts the post-rename
        ``pg_get_constraintdef`` output for each of the three FKs
        carries the expected ondelete clause.

        The three FKs have intentionally different ondelete behaviors:
          * fk_interest_params_account: CASCADE (interest params are
            owned by their account; deleting the account deletes the
            params).
          * fk_transactions_credit_payback_for: RESTRICT since plan step
            ``balance:X-bi-7d-2`` (it was SET NULL through C-42's rename:
            a payback whose source was deleted lost its backlink and
            stood as a zero-link row; ``ck_transactions_one_pricing_link``
            reads ``= 1`` now, so the source cannot go alone -- finding
            **CC-352**'s disclosed window).
          * fk_scenarios_cloned_from: SET NULL (a clone outlives its
            parent).
        """
        expected = {
            ("budget", "fk_interest_params_account"): "ON DELETE CASCADE",
            ("budget", "fk_transactions_credit_payback_for"): "ON DELETE RESTRICT",
            ("budget", "fk_scenarios_cloned_from"): "ON DELETE SET NULL",
        }
        with app.app_context():
            for (schema, name), expected_clause in expected.items():
                definition = _constraint_definition(db.session, schema, name)
                assert definition is not None, (
                    f"Post-rename constraint {schema}.{name} is missing."
                )
                assert expected_clause in definition, (
                    f"Constraint {schema}.{name} lost its ondelete "
                    f"clause through the rename.\n"
                    f"  Expected: {expected_clause!r}\n"
                    f"  Actual:   {definition!r}"
                )


# ---------------------------------------------------------------------------
# 4. DESC ordering shape check
# ---------------------------------------------------------------------------


class TestRateHistoryDescShapeCheck:
    """The ``_assert_rate_history_index_has_desc`` helper guards DESC.

    Without DESC the loan-rate-change route's
    ``ORDER BY effective_date DESC`` would require a sort step
    despite the index covering both filter and order columns.
    """

    def test_shape_check_passes_for_canonical_index(self, app):
        """The canonical post-upgrade DB passes the shape check."""
        with app.app_context():
            bind = db.session.connection()
            # No raise = pass.
            _assert_sorts_desc(bind)

    @pytest.mark.usefixtures("restore_c42_state")
    def test_shape_check_raises_when_index_missing(self, app):
        """The shape check raises RuntimeError if the index is absent.

        Sets up the failure mode the helper guards against: the
        index never materialised (e.g., the create pass silently
        rolled back).  The error message must say "is missing"
        so an operator can recognise the cause.
        """
        with app.app_context():
            _drop_index(
                db.session, "budget", "idx_rate_history_account",
            )
            db.session.commit()

            bind = db.session.connection()
            with pytest.raises(RuntimeError, match="is missing"):
                _assert_sorts_desc(bind)

    @pytest.mark.usefixtures("restore_c42_state")
    def test_shape_check_raises_when_desc_missing(self, app):
        """The shape check raises if the index is ASC-only.

        Simulates a hand-recreation that forgot the DESC keyword.
        The helper must refuse rather than silently accepting the
        degraded shape.
        """
        with app.app_context():
            _drop_index(
                db.session, "budget", "idx_rate_history_account",
            )
            # Recreate without DESC.
            db.session.execute(text(
                "CREATE INDEX idx_rate_history_account "
                "ON budget.rate_history (account_id, effective_date)"
            ))
            db.session.commit()

            bind = db.session.connection()
            with pytest.raises(RuntimeError, match="does not.*include the DESC"):
                _assert_sorts_desc(bind)
