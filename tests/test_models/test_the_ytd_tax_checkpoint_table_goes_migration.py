"""Migration ``d5f91700da2e``: the YTD tax checkpoint table goes, with a tested way back.

Step#2637's task#5254, ruling#5256.  The upgrade refuses while
``salary.ytd_tax_checkpoints`` holds a row and otherwise drops it; the same
change deletes the model and the table's ``AUDITED_TABLES`` row.

**Both directions are EXECUTED here**, each through
:func:`tests._test_helpers.run_migration_callable`, which commits, against the
test database, built at head, one clone per test.  The downgrade is graded
against production's own catalogue
(``_production_ytd_tax_checkpoints_2026_12_21.py``), never against the
revision's text.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import models
from app.audit_infrastructure import AUDITED_TABLES, EXPECTED_TRIGGER_COUNT
from tests._test_helpers import (
    load_migration_module,
    make_salary_profile,
    run_migration_callable,
)
from tests.test_models._production_ytd_tax_checkpoints_2026_12_21 import (
    PRODUCTION_COLUMNS,
    PRODUCTION_CONSTRAINTS,
    PRODUCTION_INDEXES,
    PRODUCTION_TRIGGERS,
)

_MIGRATION = load_migration_module("d5f91700da2e_the_ytd_tax_checkpoint_table_goes.py")

#: The table, as production's catalogue names it.
_TABLE = "salary.ytd_tax_checkpoints"


def _exists(session) -> bool:
    """Return whether the table exists."""
    return session.execute(
        text("SELECT to_regclass(:table)"), {"table": _TABLE},
    ).scalar_one() is not None


def _audit_trigger_count(session) -> int:
    """Count the ``audit_*`` triggers, as the deploy's check does."""
    return session.execute(text(
        "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'audit\\_%' AND NOT tgisinternal"
    )).scalar_one()


def _a_checkpoint_row(session, profile_id: int) -> None:
    """Write one checkpoint row on the recreated table, as the deleted form saved one.

    Figures well inside every CHECK: gross 50,000.00 and each tax under it.
    """
    session.execute(text(
        "INSERT INTO salary.ytd_tax_checkpoints (salary_profile_id, as_of_date, ytd_gross, "
        "    ytd_federal, ytd_state, ytd_social_security, ytd_medicare) "
        "VALUES (:profile, :day, :gross, :federal, :state, :ss, :medicare)"
    ), {
        "profile": profile_id,
        "day": date(2026, 6, 30),
        "gross": Decimal("50000.00"),
        "federal": Decimal("5000.00"),
        "state": Decimal("2000.00"),
        "ss": Decimal("3100.00"),
        "medicare": Decimal("725.00"),
    })


class TestTheRevision:
    """Where the revision sits and what it owes the rules."""

    def test_revision_and_down_revision(self):
        """revision / down_revision pin the migration into the chain."""
        assert _MIGRATION.revision == "d5f91700da2e"
        assert _MIGRATION.down_revision == "59ed0a8d3ea0"

    def test_it_is_reviewed_under_its_ruling(self):
        """A destructive migration carries the ``Review:`` line, naming ruling#5256."""
        review = [
            line for line in _MIGRATION.__doc__.splitlines()
            if line.startswith("Review:")
        ]
        assert len(review) == 1
        assert "ruling#5256" in review[0]


class TestItIsGoneAtHead:
    """What a database at head, and the code beside it, no longer holds."""

    def test_the_table_and_its_sequence_are_gone(self, db):
        """Neither the table nor the id sequence it owned exists."""
        assert not _exists(db.session)
        assert db.session.execute(
            text("SELECT to_regclass('salary.ytd_tax_checkpoints_id_seq')"),
        ).scalar_one() is None

    def test_the_audited_list_omits_it_and_the_count_agrees(self, db):
        """``AUDITED_TABLES`` does not name it, and head's triggers are exactly its own.

        A forgotten entry would leave the deploy expecting a trigger no table
        carries, and it would refuse.
        """
        assert ("salary", "ytd_tax_checkpoints") not in AUDITED_TABLES
        assert _audit_trigger_count(db.session) == EXPECTED_TRIGGER_COUNT

    def test_the_model_is_gone(self):
        """No model of the table is exported."""
        assert not hasattr(models, "YtdTaxCheckpoint")


class TestTheDowngradeRecreatesIt:
    """The downgrade brings the table back in production's shape, empty."""

    def test_the_columns_are_production_s(self, db):
        """Each column in production's order, with its type, nullability and default."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        columns = db.session.execute(text(
            "SELECT column_name, data_type, numeric_precision, numeric_scale, "
            "       character_maximum_length, is_nullable, column_default "
            "  FROM information_schema.columns "
            " WHERE table_schema = 'salary' AND table_name = 'ytd_tax_checkpoints' "
            " ORDER BY ordinal_position"
        )).all()
        assert [tuple(row) for row in columns] == PRODUCTION_COLUMNS

    def test_the_constraints_are_production_s(self, db):
        """Every key, CHECK and NOT NULL, by production's names and definitions."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        constraints = db.session.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            ' WHERE conrelid = CAST(:t AS regclass) ORDER BY conname COLLATE "C"'
        ), {"t": _TABLE}).all()
        assert [tuple(row) for row in constraints] == PRODUCTION_CONSTRAINTS

    def test_the_indexes_are_production_s(self, db):
        """Every index, by production's names and definitions."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        indexes = db.session.execute(text(
            "SELECT indexname, indexdef FROM pg_indexes "
            " WHERE schemaname = 'salary' AND tablename = 'ytd_tax_checkpoints' "
            ' ORDER BY indexname COLLATE "C"'
        )).all()
        assert [tuple(row) for row in indexes] == PRODUCTION_INDEXES

    def test_the_audit_trigger_is_production_s(self, db):
        """The audit trigger an earlier image's deploy asks for, and no other."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        triggers = db.session.execute(text(
            "SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger "
            " WHERE tgrelid = CAST(:t AS regclass) AND NOT tgisinternal "
            ' ORDER BY tgname COLLATE "C"'
        ), {"t": _TABLE}).all()
        assert [tuple(row) for row in triggers] == PRODUCTION_TRIGGERS

    def test_the_earlier_image_s_trigger_count_is_met(self, db):
        """One more audit trigger than head: what the earlier image's deploy counts."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        assert _audit_trigger_count(db.session) == EXPECTED_TRIGGER_COUNT + 1


class TestTheUpgrade:
    """The drop runs only over an empty table, and stops whole otherwise."""

    def test_down_and_up_again_leaves_nothing(self, db):
        """A rollback and re-deploy: the recreated empty table drops again."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        assert _exists(db.session)
        run_migration_callable(_MIGRATION.upgrade, db.session)
        assert not _exists(db.session)
        assert _audit_trigger_count(db.session) == EXPECTED_TRIGGER_COUNT

    def test_a_checkpoint_row_refuses_the_drop(self, db, seed_user):
        """A row stops the upgrade, naming its job and date, and the row stays.

        The refusal comes before any statement, so the table and the row are
        both there after it.
        """
        profile = make_salary_profile(seed_user, db.session)
        db.session.commit()
        run_migration_callable(_MIGRATION.downgrade, db.session)
        _a_checkpoint_row(db.session, profile.id)
        with pytest.raises(
            RuntimeError,
            match=(
                rf"1 YTD tax checkpoint row\(s\) .* salary profile {profile.id} "
                r"as of 2026-06-30\..*Nothing was written"
            ),
        ):
            run_migration_callable(_MIGRATION.upgrade, db.session)
        db.session.rollback()
        assert db.session.execute(
            text("SELECT count(*) FROM salary.ytd_tax_checkpoints"),
        ).scalar_one() == 1

    def test_a_key_added_later_refuses_the_drop(self, db):
        """No CASCADE: a key onto the table from outside stops the upgrade whole.

        A CASCADE would drop the key and say nothing.
        """
        run_migration_callable(_MIGRATION.downgrade, db.session)
        db.session.execute(text(
            f"CREATE TABLE salary.a_later_table (held_id INTEGER REFERENCES {_TABLE} (id))"
        ))
        with pytest.raises(DBAPIError, match="other objects depend on it"):
            run_migration_callable(_MIGRATION.upgrade, db.session)
        db.session.rollback()
        assert _exists(db.session)
