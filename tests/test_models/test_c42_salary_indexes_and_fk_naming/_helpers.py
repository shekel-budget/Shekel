"""The helpers and constants every part of this package shares: the module-level helpers of
``tests/test_models/test_c42_salary_indexes_and_fk_naming.py``, moved verbatim by
``tools/split``.
"""

from __future__ import annotations

import importlib.util

from sqlalchemy import text

from tests._repo_root import REPO_ROOT


# ---------------------------------------------------------------------------
# Migration module loader
# ---------------------------------------------------------------------------


_MIGRATIONS_DIR = REPO_ROOT / "migrations" / "versions"


def _load_migration(filename: str):
    """Load an Alembic migration file as a Python module via importlib.

    The ``migrations/versions`` directory has no ``__init__.py`` so
    standard ``import`` would fail; alembic itself loads scripts via
    importlib at runtime.  We mirror that behaviour to access module-
    level constants (``INDEX_SPECS``, ``FK_RENAME_SPECS``), helper
    functions, and the ``upgrade`` / ``downgrade`` callables directly.
    """
    path = _MIGRATIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(path.stem, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_M_C42 = _load_migration(
    "c42b1d9a4e8f_c42_repair_salary_indexes_and_fk_naming.py"
)


# The migration's own helpers, whose answers and refusals are graded here.
# Pylint: ``protected-access`` -- a migration names its helpers private and exports none.
_create_index_if_missing = _M_C42._create_index_if_missing  # pylint: disable=protected-access


# Pylint: ``protected-access`` -- as above.
_rename_if_legacy = _M_C42._rename_constraint_if_legacy  # pylint: disable=protected-access


# Pylint: ``protected-access`` -- as above.
_assert_sorts_desc = _M_C42._assert_rate_history_index_has_desc  # pylint: disable=protected-access


# Pylint: ``protected-access`` -- as above.
_assert_renamed = _M_C42._assert_constraint_present_post_rename  # pylint: disable=protected-access


# ---------------------------------------------------------------------------
# Index / constraint inspection helpers
# ---------------------------------------------------------------------------


def _index_exists(session, schema: str, name: str) -> bool:
    """Return True iff ``schema.name`` is in ``pg_indexes``."""
    return bool(session.execute(text(
        "SELECT EXISTS ("
        "  SELECT 1 FROM pg_indexes "
        "  WHERE schemaname = :schema AND indexname = :name"
        ")"
    ), {"schema": schema, "name": name}).scalar())


def _index_definition(session, schema: str, name: str) -> str | None:
    """Return ``pg_indexes.indexdef`` for the named index or None."""
    return session.execute(text(
        "SELECT indexdef FROM pg_indexes "
        "WHERE schemaname = :schema AND indexname = :name"
    ), {"schema": schema, "name": name}).scalar()


def _constraint_exists(session, schema: str, name: str) -> bool:
    """Return True iff the named constraint exists in ``schema``."""
    return bool(session.execute(text(
        "SELECT EXISTS ("
        "  SELECT 1 FROM pg_constraint cn "
        "  JOIN pg_class c ON c.oid = cn.conrelid "
        "  JOIN pg_namespace n ON n.oid = c.relnamespace "
        "  WHERE cn.conname = :name AND n.nspname = :schema"
        ")"
    ), {"schema": schema, "name": name}).scalar())


def _constraint_definition(session, schema: str, name: str) -> str | None:
    """Return ``pg_get_constraintdef`` for the named constraint, or None.

    Used by the rename round-trip tests to verify the constraint's
    referenced-table / ondelete behavior survived the rename (a
    rename is metadata-only, but the round-trip test asserts that
    invariant against the live catalog rather than trusting the
    PostgreSQL docs in isolation).
    """
    return session.execute(text(
        "SELECT pg_get_constraintdef(cn.oid) "
        "FROM pg_constraint cn "
        "JOIN pg_class c ON c.oid = cn.conrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE cn.conname = :name AND n.nspname = :schema"
    ), {"schema": schema, "name": name}).scalar()


def _drop_index(session, schema: str, name: str) -> None:
    """Drop an index via raw SQL with IF EXISTS guard."""
    session.execute(text(f"DROP INDEX IF EXISTS {schema}.{name}"))


def _rename_constraint_raw(
    session, schema: str, table: str, old_name: str, new_name: str,
) -> None:
    """Issue ALTER TABLE ... RENAME CONSTRAINT via raw SQL.

    Used by the recreate-on-missing test to set up the pre-C-42 state
    (legacy FK name) before running the upgrade.  No idempotency
    check; callers are responsible for ensuring the source name
    exists.
    """
    session.execute(text(
        f"ALTER TABLE {schema}.{table} "
        f"RENAME CONSTRAINT {old_name} TO {new_name}"
    ))
