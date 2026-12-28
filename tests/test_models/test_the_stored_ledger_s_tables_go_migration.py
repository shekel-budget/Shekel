"""Migration ``93610f087ad4``: the stored ledger's tables go, with a tested way back.

Plan step balance:X-ew's last leaf (card step#2915, task#4783),
ruling#2911's part 3.  The upgrade drops ``budget.account_postings``,
``budget.journal_entries``, ``budget.ledger_accounts``, their four ``ref``
tables and the balanced-entry trigger's function; the same change deletes the
models, the enums and ref cache entries only they used, the seeds and the three
``AUDITED_TABLES`` rows.

**Both directions are EXECUTED here**, each through
:func:`tests._test_helpers.run_migration_callable`, which commits, against the
test database, built at head, one clone per test.  The downgrade is graded
against production's own catalogue
(``_production_ledger_tables_2026_12_16.py``), never against the revision's
text.  The suite's login is a superuser; that both directions run as
``shekel_owner``, in one transaction with ``d913d743c78c``, is in the revision's
docstring and the commit that adds it.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import enums, models, ref_cache
from app.audit_infrastructure import AUDITED_TABLES, EXPECTED_TRIGGER_COUNT
from app.extensions import db
from app.models.account import Account
from app.models.ref import AccountType
from app.services.ledger_lines import linked_ledger_class
from tests._empty import EMPTY_LIST
from tests._test_helpers import (
    create_account_of_type,
    load_migration_module,
    refused_by_database_rule,
    run_migration_callable,
)
from tests.test_models._production_ledger_tables_2026_12_16 import (
    PRODUCTION_BALANCE_FUNCTION_MD5,
    PRODUCTION_COLUMNS,
    PRODUCTION_CONSTRAINTS,
    PRODUCTION_INDEXES,
    PRODUCTION_REF_ROWS,
    PRODUCTION_TRIGGERS,
)

_MIGRATION = load_migration_module("93610f087ad4_the_stored_ledger_s_tables_go.py")
#: The revision below, whose downgrade restores each account's own chart row.
_EMPTIED = load_migration_module("d913d743c78c_the_stored_ledger_s_tables_are_emptied.py")

#: The seven tables, as production's catalogue names them.
_TABLES = tuple(PRODUCTION_COLUMNS)
#: The three that held rows of the owner's, each with an audit trigger.
_BUDGET_TABLES = tuple(table for table in _TABLES if table.startswith("budget."))


def _left(session) -> list[str]:
    """Return which of the seven tables exist."""
    return [
        table for table in _TABLES
        if session.execute(
            text("SELECT to_regclass(:table)"), {"table": table},
        ).scalar_one() is not None
    ]


def _balance_functions(session) -> list[str]:
    """Return the md5 of each balance function's body: one, or none once it is dropped."""
    return session.execute(text(
        "SELECT md5(p.prosrc) FROM pg_proc p "
        "  JOIN pg_namespace n ON n.oid = p.pronamespace "
        " WHERE n.nspname = 'budget' AND p.proname = 'assert_journal_entry_balanced'"
    )).scalars().all()


def _audit_trigger_count(session) -> int:
    """Count the ``audit_*`` triggers, as the deploy's check does."""
    return session.execute(text(
        "SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'audit\\_%' AND NOT tgisinternal"
    )).scalar_one()


class TestTheRevision:
    """Where the revision sits and what it owes the rules."""

    def test_revision_and_down_revision(self):
        """revision / down_revision pin the migration into the chain."""
        assert _MIGRATION.revision == "93610f087ad4"
        assert _MIGRATION.down_revision == "d913d743c78c"

    def test_it_is_reviewed_under_its_ruling(self):
        """A destructive migration carries the ``Review:`` line, naming ruling#2911."""
        review = [
            line for line in _MIGRATION.__doc__.splitlines()
            if line.startswith("Review:")
        ]
        assert len(review) == 1
        assert "ruling#2911" in review[0]


class TestTheyAreGoneAtHead:
    """What a database at head, and the code beside it, no longer holds."""

    def test_no_table_and_no_function_is_left(self):
        """None of the seven tables exists, nor the function dropping a table leaves."""
        assert _left(db.session) == EMPTY_LIST
        assert _balance_functions(db.session) == EMPTY_LIST

    def test_the_audited_list_names_none_and_the_count_agrees(self):
        """``AUDITED_TABLES`` holds none of them, and head's triggers are exactly its own.

        A forgotten entry would leave the deploy expecting a trigger no table
        carries, and it would refuse.
        """
        named = {f"{schema}.{table}" for schema, table in AUDITED_TABLES}
        assert named.isdisjoint(_BUDGET_TABLES)
        assert _audit_trigger_count(db.session) == EXPECTED_TRIGGER_COUNT

    @pytest.mark.parametrize("name", [
        "JournalEntry", "Posting", "LedgerAccount",
        "PostingKind", "PostingSource", "LedgerAccountKind", "LedgerAccountClass",
    ])
    def test_the_model_is_gone(self, name):
        """No model of the store is exported, nor mapped onto a table."""
        assert not hasattr(models, name)
        assert not hasattr(models.ref, name)

    @pytest.mark.parametrize("name", [
        "posting_kind_id", "posting_source_id",
        "ledger_account_kind_id", "ledger_account_class_id",
    ])
    def test_the_ref_cache_accessor_is_gone(self, name):
        """The ref cache resolves no id of a table that is not there."""
        assert not hasattr(ref_cache, name)

    def test_the_chart_s_own_vocabulary_stays(self):
        """The two enums the worked-out chart keys on stay; the stored leg's two go.

        The kinds are spelled by hand: every one a chart key can carry, and
        not ``orphan``, which only a stored row could be.
        """
        assert not hasattr(enums, "PostingKindEnum")
        assert not hasattr(enums, "PostingSourceEnum")
        assert {member.value for member in enums.LedgerAccountClassEnum} == {
            "Asset", "Liability", "Income", "Expense", "Equity", "Unrealized",
        }
        assert {member.value for member in enums.LedgerAccountKindEnum} == {
            "linked", "category", "fallback", "transit",
            "loan_interest", "loan_escrow", "loan_refund", "equity_opening",
            "anchor_equity", "interest_income", "unrealized_change",
        }


class TestTheDowngradeRecreatesThem:
    """The downgrade brings the seven back in production's shape, empty."""

    @pytest.mark.parametrize("table", _TABLES)
    def test_the_columns_are_production_s(self, table):
        """Each column in production's order, with its type, nullability and default."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        schema, name = table.split(".")
        columns = db.session.execute(text(
            "SELECT column_name, data_type, numeric_precision, numeric_scale, "
            "       character_maximum_length, is_nullable, column_default "
            "  FROM information_schema.columns "
            " WHERE table_schema = :schema AND table_name = :name ORDER BY ordinal_position"
        ), {"schema": schema, "name": name}).all()
        assert [tuple(row) for row in columns] == PRODUCTION_COLUMNS[table]

    @pytest.mark.parametrize("table", _TABLES)
    def test_the_constraints_are_production_s(self, table):
        """Every key, CHECK and NOT NULL, by production's names and definitions."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        constraints = db.session.execute(text(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
            ' WHERE conrelid = CAST(:t AS regclass) ORDER BY conname COLLATE "C"'
        ), {"t": table}).all()
        assert [tuple(row) for row in constraints] == PRODUCTION_CONSTRAINTS[table]

    @pytest.mark.parametrize("table", _TABLES)
    def test_the_indexes_are_production_s(self, table):
        """Every index, by production's names and definitions."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        schema, name = table.split(".")
        indexes = db.session.execute(text(
            "SELECT indexname, indexdef FROM pg_indexes "
            ' WHERE schemaname = :schema AND tablename = :name ORDER BY indexname COLLATE "C"'
        ), {"schema": schema, "name": name}).all()
        assert [tuple(row) for row in indexes] == PRODUCTION_INDEXES[table]

    @pytest.mark.parametrize("table", _TABLES)
    def test_the_triggers_are_production_s(self, table):
        """The audit trigger an earlier image's deploy asks for, and the balance trigger."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        triggers = db.session.execute(text(
            "SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger "
            " WHERE tgrelid = CAST(:t AS regclass) AND NOT tgisinternal "
            ' ORDER BY tgname COLLATE "C"'
        ), {"t": table}).all()
        assert [tuple(row) for row in triggers] == PRODUCTION_TRIGGERS[table]

    def test_the_earlier_image_s_trigger_count_is_met(self):
        """Three more audit triggers than head: what the earlier image's deploy counts."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        assert _audit_trigger_count(db.session) == EXPECTED_TRIGGER_COUNT + 3

    @pytest.mark.parametrize("table", tuple(PRODUCTION_REF_ROWS))
    def test_the_reference_rows_are_production_s(self, table):
        """Every row under production's id, and the next insert takes the id after the last.

        The audit log's deleted rows name their kinds and classes by these ids.
        """
        run_migration_callable(_MIGRATION.downgrade, db.session)
        columns = ", ".join(row[0] for row in PRODUCTION_COLUMNS[table])
        rows = db.session.execute(text(f"SELECT {columns} FROM {table} ORDER BY id")).all()
        assert [tuple(row) for row in rows] == PRODUCTION_REF_ROWS[table]
        following = db.session.execute(text(
            "SELECT nextval(pg_get_serial_sequence(:table, 'id'))"
        ), {"table": table}).scalar_one()
        assert following == PRODUCTION_REF_ROWS[table][-1][0] + 1

    def test_the_three_come_back_empty(self, seed_user):
        """No entry, leg or chart row is restored, though the owner has an account."""
        assert seed_user["account"].id is not None
        run_migration_callable(_MIGRATION.downgrade, db.session)
        for table in _BUDGET_TABLES:
            assert db.session.execute(
                text(f"SELECT count(*) FROM {table}"),
            ).scalar_one() == 0, table

    def test_the_web_login_may_add_to_the_journal_and_not_rewrite_it(self):
        """``shekel_app`` gets INSERT and SELECT on the journal, never UPDATE or DELETE.

        The default privileges ``scripts/init_db_role.sql`` sets, set here
        first, hand every new table all four: ``ledger_accounts``, the
        control, keeps them, which is what shows the revoke closed the two.
        """
        db.session.execute(text(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA budget "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO shekel_app"
        ))
        run_migration_callable(_MIGRATION.downgrade, db.session)
        held = {
            table: tuple(db.session.execute(text(
                "SELECT has_table_privilege('shekel_app', :table, 'SELECT'), "
                "       has_table_privilege('shekel_app', :table, 'INSERT'), "
                "       has_table_privilege('shekel_app', :table, 'UPDATE'), "
                "       has_table_privilege('shekel_app', :table, 'DELETE')"
            ), {"table": table}).one())
            for table in _BUDGET_TABLES
        }
        assert held == {
            "budget.account_postings": (True, True, False, False),
            "budget.journal_entries": (True, True, False, False),
            "budget.ledger_accounts": (True, True, True, True),
        }


class TestTheRestoredBalanceRule:
    """The balance trigger that comes back is the one production ran, and it fires."""

    @staticmethod
    def _entry(session, seed_user, amounts) -> None:
        """Write one journal entry holding a leg of each of *amounts*, on one chart row.

        The trigger is deferred, so the caller's commit is what it judges.
        """
        ids = {
            "user": seed_user["user"].id,
            "scenario": seed_user["scenario"].id,
            "period": seed_user["bootstrap_period"].id,
            "day": date(2026, 1, 15),
        }
        chart_row = session.execute(text(
            "INSERT INTO budget.ledger_accounts (user_id, class_id, kind_id, name, "
            "                                    is_owner_bucket) "
            "VALUES (:user, (SELECT id FROM ref.ledger_account_classes WHERE name = 'Asset'), "
            "        (SELECT id FROM ref.ledger_account_kinds WHERE name = 'transit'), "
            "        'Transfers in transit', TRUE) RETURNING id"
        ), {"user": ids["user"]}).scalar_one()
        entry = session.execute(text(
            "INSERT INTO budget.journal_entries (user_id, scenario_id, pay_period_id, "
            "                                    entry_date, source_kind_id, description) "
            "VALUES (:user, :scenario, :period, :day, "
            "        (SELECT id FROM ref.posting_sources WHERE name = 'transfer_movement'), "
            "        'Restored') RETURNING id"
        ), ids).scalar_one()
        for amount in amounts:
            session.execute(text(
                "INSERT INTO budget.account_postings (journal_entry_id, ledger_account_id, "
                "                                     amount, posting_kind_id) "
                "VALUES (:entry, :chart_row, :amount, "
                "        (SELECT id FROM ref.posting_kinds WHERE name = 'transfer'))"
            ), {"entry": entry, "chart_row": chart_row, "amount": amount})

    def test_the_function_s_body_is_production_s(self):
        """Its source's md5 is the one production's ``pg_proc`` held."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        assert _balance_functions(db.session) == [PRODUCTION_BALANCE_FUNCTION_MD5]

    def test_a_balanced_entry_commits(self, seed_user):
        """Two legs summing to zero: 42.17 against -42.17."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        self._entry(db.session, seed_user, (Decimal("42.17"), Decimal("-42.17")))
        db.session.commit()
        assert db.session.execute(
            text("SELECT count(*) FROM budget.account_postings"),
        ).scalar_one() == 2

    def test_an_unbalanced_entry_is_refused_at_commit(self, seed_user):
        """42.17 against -42.16 sums to 0.01, which the deferred rule refuses."""
        run_migration_callable(_MIGRATION.downgrade, db.session)
        self._entry(db.session, seed_user, (Decimal("42.17"), Decimal("-42.16")))
        with refused_by_database_rule(r"postings sum to 0\.01; must be 0"):
            db.session.commit()
        db.session.rollback()


class TestTheWayBack:
    """Down through the revision below, and up again, as a rollback and re-deploy run."""

    def test_down_through_the_emptying_restores_each_account_s_own_row(self, seed_user):
        """The recreated tables and reference rows are what ``d913d743c78c``'s downgrade needs.

        It looks the classes and the ``linked`` kind up by name and writes one
        chart row per account: the seeded Checking's an Asset, a Mortgage's a
        Liability (by hand, and the app's own rule for every account).  Both
        upgrades then run over those rows, and nothing is left.
        """
        mortgage = create_account_of_type(
            seed_user, db.session, "Mortgage", "Way Back Mortgage",
        )
        by_hand = {seed_user["account"].id: "Asset", mortgage.id: "Liability"}
        expected = {
            account.id: linked_ledger_class(
                db.session.get(AccountType, account.account_type_id).category_id,
            ).value
            for account in db.session.query(Account)
        }
        assert expected.items() >= by_hand.items()

        run_migration_callable(_MIGRATION.downgrade, db.session)
        run_migration_callable(_EMPTIED.downgrade, db.session)
        rows = db.session.execute(text(
            "SELECT l.account_id, c.name, k.name FROM budget.ledger_accounts l "
            "  JOIN ref.ledger_account_classes c ON c.id = l.class_id "
            "  JOIN ref.ledger_account_kinds k ON k.id = l.kind_id"
        )).all()
        assert len(rows) == len(expected)
        assert {row[0]: row[1] for row in rows} == expected
        assert {row[2] for row in rows} == {"linked"}

        run_migration_callable(_EMPTIED.upgrade, db.session)
        run_migration_callable(_MIGRATION.upgrade, db.session)
        assert _left(db.session) == EMPTY_LIST
        assert _balance_functions(db.session) == EMPTY_LIST
        assert _audit_trigger_count(db.session) == EXPECTED_TRIGGER_COUNT

    @pytest.mark.parametrize("table", _TABLES)
    def test_a_key_added_later_refuses_the_drop(self, table):
        """No CASCADE: a key onto any of the seven from outside stops the upgrade whole.

        A CASCADE would drop the key and say nothing.
        """
        run_migration_callable(_MIGRATION.downgrade, db.session)
        db.session.execute(text(
            f"CREATE TABLE budget.a_later_table (held_id INTEGER REFERENCES {table} (id))"
        ))
        with pytest.raises(DBAPIError, match="other objects depend on it"):
            run_migration_callable(_MIGRATION.upgrade, db.session)
        db.session.rollback()
        assert _left(db.session) == list(_TABLES)
