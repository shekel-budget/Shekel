"""The four tables are audited, and the migration that made them round-trips, triggers and all."""

from decimal import Decimal

import pytest

from app.audit_infrastructure import AUDITED_TABLES
from app.enums import WithholdingKindEnum
from app.extensions import db
from app.models.ref import WithholdingKind
from tests._empty import EMPTY_LIST

from ._helpers import (
    _MIGRATION,
    _KIND_MIGRATION,
    _YTD_MIGRATION,
    _DEDUCTIONS_YTD_MIGRATION,
    _STUB_TABLES,
    _profile,
    _line,
    _amount,
    _stub,
    _whole_stub,
    _scalar,
    _statements_sent,
    _writes,
    _run,
    _trigger_definitions,
    _schema_objects,
)


class TestTheTablesAreAudited:
    """The four tables are in the audited set and each write lands in the log."""

    def test_the_four_tables_are_in_the_audited_set(self):
        """``AUDITED_TABLES`` names each, so the deploy's trigger count includes them."""
        for table in _STUB_TABLES:
            assert ("salary", table) in AUDITED_TABLES, table

    def test_a_whole_stub_leaves_one_insert_per_row(self, app, seed_user):
        """One stub, two line amounts, four taxes, one one-off: 1 / 2 / 4 / 1 INSERT rows."""
        with app.app_context():
            profile = _profile(seed_user)
            health = _line(profile, "Health")
            dental = _line(profile, "Dental", "40.00")
            _whole_stub(profile, {health: Decimal("310.00"), dental: Decimal("40.00")})
            expected = {
                "pay_stubs": 1,
                "pay_stub_line_amounts": 2,
                "pay_stub_withholdings": 4,
                "pay_stub_one_offs": 1,
            }
            for table, rows in expected.items():
                assert _scalar(
                    "SELECT COUNT(*) FROM system.audit_log "
                    "WHERE table_schema = 'salary' AND table_name = :table "
                    "AND operation = 'INSERT'",
                    table=table,
                ) == rows, table


class TestTheMigrationRoundTrips:
    """``5641f7729b68``'s two steps, driven over this test's own clone."""

    def test_the_downgrade_removes_everything_and_the_upgrade_restores_it(
        self, app, seed_user,
    ):
        """Down: every object gone.  Up: all back, each trigger as the tree defines it, and usable.

        The template this test starts from re-applies the audit triggers and
        the refusal family from the in-code definitions AFTER the migration
        chain, so only the downgrade-then-upgrade here grades what the
        MIGRATION installs -- which is all production ever gets.  Each
        re-installed trigger is compared by definition, not by name: an audit
        trigger firing on INSERT alone would pass a name check and lose fork
        4's "the audit log keeps the old figures".

        The stub stored after the upgrade carries a line amount, so the
        restored superkey and both composite keys are exercised, not merely
        present.  It carries no withholding: the recreated catalogue's ids are
        assigned afresh, and this process's ref cache still holds the ones it
        read at start.

        The chain is driven IN ORDER: ``9b64df71cc34`` (the stub line's own
        kind, ruling R-SAL58) is this revision's child, so it is stepped down
        first and back up last, and the stored amount carries the kind the
        model now requires.  Three revisions follow it, and none is stepped:
        ``cddb15ffba5f`` (recurrence:R23) and ``1c569c51b449``
        (recurrence:R5-a) touch no salary object, and ``9b2c5656eed9``
        (salary:X-av-1) adds only a unique key over
        ``salary.salary_profiles``' own ``scenario_id`` and ``template_id``,
        which nothing the two stepped revisions create or drop depends on.
        ``59ed0a8d3ea0`` (step#2637, the stub's year-to-date column) adds a
        column and a CHECK to two of the four tables, and the model writes
        both columns, so it is stepped too: down before the others and back
        up after them.  ``3c7f0e5b91ad`` (step#7663, the pre-tax deductions'
        year to date) does the same to the other two, and is stepped down
        before it and up after it.  The stub here records no year-to-date
        figure, so neither downgrade has anything to refuse.
        """
        with app.app_context():
            assert all(_schema_objects().values()), _schema_objects()
            applied = _trigger_definitions()
            audit_shape = _scalar(
                "SELECT pg_get_triggerdef(oid) FROM pg_trigger "
                "WHERE tgname = 'audit_paycheck_lines'"
            )

            _run(_DEDUCTIONS_YTD_MIGRATION.downgrade)
            _run(_YTD_MIGRATION.downgrade)
            _run(_KIND_MIGRATION.downgrade)
            _run(_MIGRATION.downgrade)
            db.session.commit()
            assert not any(_schema_objects().values()), _schema_objects()

            _run(_MIGRATION.upgrade)
            _run(_KIND_MIGRATION.upgrade)
            _run(_YTD_MIGRATION.upgrade)
            _run(_DEDUCTIONS_YTD_MIGRATION.upgrade)
            db.session.commit()
            assert all(_schema_objects().values()), _schema_objects()
            installed = _trigger_definitions()
            assert installed == applied
            for table in _STUB_TABLES:
                assert installed[(f"audit_{table}", f"salary.{table}")] == (
                    audit_shape
                    .replace("audit_paycheck_lines", f"audit_{table}")
                    .replace("salary.paycheck_lines", f"salary.{table}")
                ), table
            assert {
                row.name for row in db.session.query(WithholdingKind).all()
            } == {member.value for member in WithholdingKindEnum}

            profile = _profile(seed_user)
            health = _line(profile, "Health")
            stub = _stub(profile)
            stub.line_amounts.append(
                _amount(health, Decimal("310.00")),
            )
            db.session.commit()
            assert _scalar(
                "SELECT COUNT(*) FROM salary.pay_stub_line_amounts "
                "WHERE pay_stub_id = :id",
                id=stub.id,
            ) == 1

    def test_the_downgrade_refuses_while_a_stub_exists(self, app, seed_user):
        """R-SAL47: with one stub stored the downgrade raises, naming the count, sending nothing.

        The schema the downgrade returns to has nowhere to hold a stub, so a
        rollback after the owner has transcribed one would destroy it.  That
        the refusal comes before any DDL is read off the connection -- it sends
        no statement but a ``SELECT`` -- since the rollback after it would
        restore a dropped object either way; every object and the stub are
        still there afterwards.
        """
        with app.app_context():
            profile = _profile(seed_user)
            _stub(profile)
            db.session.commit()
            with _statements_sent() as sent, pytest.raises(
                RuntimeError, match=r"1 transcribed pay stub\(s\) exist",
            ):
                _run(_MIGRATION.downgrade)
            db.session.rollback()
            assert _writes(sent) == EMPTY_LIST
            assert all(_schema_objects().values()), _schema_objects()
            assert _scalar("SELECT COUNT(*) FROM salary.pay_stubs") == 1
