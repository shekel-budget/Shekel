"""how firmly a balance is held is worked out, not stored

Plan task **task#5054** under plan step **bank_import:X-hf** (step#1242), on
**ruling#5086** (Josh, 2026-12-21).

``budget.account_anchor_history.evidence_id`` said how firmly a balance is held:
proved by its own file, agreed with by another statement, or confirmed by
nothing.  It was written at the import, and what it says turns on which OTHER
balances stand, so it went on reading *corroborated* after the balance it had
agreed with was deleted (finding#4894).  It is now worked out from the standing
balances each time it is read (:mod:`app.services.statement_import._evidence`),
and nothing reads the column.

**What this does.**  It drops the column with its foreign key, and
``ref.statement_balance_evidence``, which only that key referenced.  No balance,
day or release changes.

**What is lost is a copy.**  Everything the column said is worked out from rows
that stay.

**The downgrade puts both back and writes what can be known without the rule**:

* every row takes ``uncorroborated`` by a fast default, which rewrites no row;
* a bank level whose file states a running balance beside its lines takes
  ``file_chain``, read off those lines.

A level that read ``corroborated`` comes back ``uncorroborated``.  That was a
statement about another balance as it stood on some earlier day, and nothing
stored says which day.  The older code then walks from the latest such balance
where it would have walked from the agreeing one, on the bank-comparison pages
and at the import, which checks the next file's balance against that walk; no
cash balance reads it.

**The table refuses an UPDATE** (``ck_append_only``), so the downgrade disables
that one trigger for its one statement.  The audit trigger stays on and records
each row it changes.

**Locking.**  Dropping a column rewrites nothing.  The downgrade's UPDATE touches
the bank levels alone.

Review: Josh, 2026-12-21 (ruling#5086: asked whether to keep the saved label in
step or delete it and work the answer out, he chose to delete it).

Revision ID: e7b4a91d05c2
Revises: c6e1d4f8a27b
Create Date: 2026-12-21 13:45:00.000000
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "e7b4a91d05c2"
down_revision = "c6e1d4f8a27b"
branch_labels = None
depends_on = None

_FOREIGN_KEY = "fk_account_anchor_history_evidence"

# The three rows as ``4c1f8b7e2a90`` seeded them.
_SEED_EVIDENCE_SQL = (
    "INSERT INTO ref.statement_balance_evidence (name) VALUES "
    "('file_chain'), "
    "('corroborated'), "
    "('uncorroborated')"
)

# A bank level whose own file states a balance beside its lines proves itself.
_PROVED_LEVELS_SQL = """
UPDATE budget.account_anchor_history AS level
SET evidence_id = (
    SELECT id FROM ref.statement_balance_evidence WHERE name = 'file_chain'
)
WHERE EXISTS (
    SELECT 1 FROM budget.statement_line_sightings AS sighting
    WHERE sighting.import_id = level.statement_import_id
      AND sighting.running_balance IS NOT NULL
)
"""


def upgrade():
    """Drop the stored label and the lookup table only it referenced."""
    op.drop_constraint(
        _FOREIGN_KEY, "account_anchor_history",
        schema="budget", type_="foreignkey",
    )
    op.drop_column("account_anchor_history", "evidence_id", schema="budget")
    op.drop_table("statement_balance_evidence", schema="ref")


def downgrade():
    """Put both back: the bottom rung for every row, then what a file proves."""
    op.create_table(
        "statement_balance_evidence",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        schema="ref",
    )
    op.execute(_SEED_EVIDENCE_SQL)
    bottom_rung = op.get_bind().execute(sa.text(
        "SELECT id FROM ref.statement_balance_evidence "
        "WHERE name = 'uncorroborated'"
    )).scalar_one()
    # A constant default fills every existing row without rewriting one, and is
    # dropped at once: the older model supplies the value for a new row.
    op.execute(
        "ALTER TABLE budget.account_anchor_history "
        f"ADD COLUMN evidence_id INTEGER NOT NULL DEFAULT {int(bottom_rung)}"
    )
    op.execute(
        "ALTER TABLE budget.account_anchor_history "
        "ALTER COLUMN evidence_id DROP DEFAULT"
    )
    op.execute(
        "ALTER TABLE budget.account_anchor_history "
        "DISABLE TRIGGER ck_append_only"
    )
    op.execute(_PROVED_LEVELS_SQL)
    op.execute(
        "ALTER TABLE budget.account_anchor_history "
        "ENABLE TRIGGER ck_append_only"
    )
    op.create_foreign_key(
        _FOREIGN_KEY,
        "account_anchor_history", "statement_balance_evidence",
        ["evidence_id"], ["id"],
        source_schema="budget", referent_schema="ref",
        ondelete="RESTRICT",
    )
