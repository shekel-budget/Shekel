"""Migration ``93610f087ad4``: the stored ledger's tables are gone.

Plan step balance:X-ew's last leaf (card step#2915, task#4783),
ruling#2911's part 3.  The upgrade drops ``budget.account_postings``,
``budget.journal_entries``, ``budget.ledger_accounts``, their four ``ref``
tables and the balanced-entry trigger's function; the same change deletes the
models, the enums and ref cache entries only they used, the seeds and the three
``AUDITED_TABLES`` rows.
"""
from __future__ import annotations


import pytest
from sqlalchemy import text

from app import enums, models, ref_cache
from app.audit_infrastructure import AUDITED_TABLES, EXPECTED_TRIGGER_COUNT
from app.extensions import db
from tests._empty import EMPTY_LIST
from tests._test_helpers import load_migration_module

_MIGRATION = load_migration_module("93610f087ad4_the_stored_ledger_s_tables_go.py")

#: The seven tables.
_TABLES = (
    "budget.account_postings", "budget.journal_entries", "budget.ledger_accounts",
    "ref.ledger_account_classes", "ref.ledger_account_kinds", "ref.posting_kinds",
    "ref.posting_sources",
)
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
