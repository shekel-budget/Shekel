"""The fixtures every part of this package shares: the module-level fixtures of
``tests/test_models/test_c42_salary_indexes_and_fk_naming.py``, moved verbatim by
``tools/split``.  A fixture here reaches exactly the tests that module held, at the scope it
declared.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from alembic import op
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import text

from app.extensions import db
from tests._rewind_tax_tables import rewind_the_per_user_tax_tables
from tests._test_helpers import rewind_paycheck_lines_rename, step_down_through_the_old_credit_drop

from ._helpers import _M_C42


# ---------------------------------------------------------------------------
# The schema this revision was written against
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _c42_schema(app, seed_user):  # pylint: disable=unused-argument
    """Run every case here under plan step ``salary:R18-a``'s downgrade.

    Two of the six C-42 indexes and two of its four FK renames live on
    ``salary.paycheck_deductions``, which head renamed to
    ``salary.paycheck_lines`` (ruling **R-SAL38**) along with the kind
    FK's name -- so ``INDEX_SPECS`` / ``FK_RENAME_SPECS``, read straight
    off the migration module, name objects the head template no longer
    carries, and ``upgrade()`` would create an index on a table that is
    not there.  :func:`~tests._test_helpers.rewind_paycheck_lines_rename`
    puts the old names back first (the stacked, newest-first shape of
    :func:`~tests._test_helpers.rewind_pay_schedule_rhythm`); every case
    then reads and drives C-42 against the schema it was written for.
    The owner is built before the rewind, since the app builds one at head:
    recording a payday reads the payroll lines (step#5216).

    Pylint: ``unused-argument`` -- *seed_user* is asked for only so it is built first.

    Nothing is replayed: the ``own_database`` fixture re-clones the per-worker
    database for every test, and no case here reads a line through the
    models.

    One more index, ``idx_tax_brackets_bracket_set``, is on a table plan step
    salary:X-at-2 dropped, so its downgrade runs first, newest first
    (:func:`~tests._rewind_tax_tables.rewind_the_per_user_tax_tables`,
    ruling#3235).

    And one of the four FKs, ``fk_transactions_credit_payback_for``, went with
    its column at step#1034 (migration ``b7bf7238c785``), whose downgrade, the
    newest, runs before both
    (:func:`~tests._test_helpers.step_down_through_the_old_credit_drop`).
    """
    with app.app_context():
        step_down_through_the_old_credit_drop(db.session)
        rewind_the_per_user_tax_tables(db.session)
        rewind_paycheck_lines_rename(db.session)


# ---------------------------------------------------------------------------
# Restoration fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def restore_c42_state():
    """Ensure every C-42 artifact is restored after the test.

    Several tests in this module drop indexes or rename FKs back to
    their pre-C-42 names to simulate the production-drift state.
    This fixture guarantees the post-C-42 state is back in place
    once the test exits, even if the body raised -- otherwise every
    subsequent C-42 invariant test running in the same per-worker
    DB would silently pass against a degraded schema.

    Cleanup is two-stage:

      1. Drop every C-42 index outright (idempotent via IF EXISTS).
         This clears any malformed recreations from tests that
         deliberately created an ASC-only index to exercise the
         DESC shape check.
      2. Re-run the migration's ``upgrade()`` to recreate every
         index with the canonical shape and rename every FK back
         to the ``fk_*`` form.
    """
    yield
    db.session.rollback()
    # Stage 1: drop every C-42 index so the canonical recreate can
    # run regardless of the shape the test left the index in.
    for name, schema, _table, _columns in _M_C42.INDEX_SPECS:
        db.session.execute(text(f"DROP INDEX IF EXISTS {schema}.{name}"))
    db.session.commit()

    # Stage 2: re-run upgrade.  Recreates every dropped index and
    # restores any FK that was renamed back to a legacy name.
    ctx = MigrationContext.configure(connection=db.session.connection())
    with Operations.context(ctx):
        with patch.object(
            op, "get_bind",
            return_value=db.session.connection(),
        ):
            _M_C42.upgrade()
    db.session.commit()
