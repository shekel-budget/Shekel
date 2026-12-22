"""A removed bank line's imports stop covering its day.

step#1241 (``bank_import``), task#5440, on **ruling#5438** (Josh, 2026-12-21:
each import that showed a removed line stops counting as covering that day,
until a file covering it is imported).  MOVES NO MONEY: no line, amount, day,
level or release is written, and the table starts empty.

What changes:

1. NEW ``budget.coverage_withdrawals (id, account_id, import_id,
   uncovered_on)``: one row per import and day
   (``uq_coverage_withdrawals_import_day``), its import held to the same
   account by ``fk_coverage_withdrawals_import_account`` (CASCADE: a
   withdrawal goes with its import).  Audit-logged like its siblings.

**Nothing to backfill**: no line had been removed on its own before this card,
so no import's coverage was ever withdrawn, and no stored or derived figure
changes on the day this runs.

**The downgrade drops the table and every row in it**, which is exactly the
older rule: below this revision an import covers its whole declared window for
as long as it stands.  A day a removed line's imports stopped covering is then
covered again, and the bank's balance is walked across it without the line,
which is what the older code did; every figure that reads is derived, so
nothing stored is rewritten.

Revision ID: 21ee71039006
Revises: d1d2e5807413
Create Date: 2026-12-21 19:13:12
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "21ee71039006"
down_revision = "d1d2e5807413"
branch_labels = None
depends_on = None

_TABLE = "coverage_withdrawals"


def _attach_audit_trigger() -> None:
    """Attach ``system.audit_trigger_func`` to the table this revision creates.

    The idempotent pair :mod:`app.audit_infrastructure` writes, spelled here
    because the table did not exist when the audit revision ran and the
    deploy's trigger-count assertion expects it -- the shape ``6534c1bfeeb1``
    uses for ``budget.line_source_ids``.
    """
    op.execute(f"DROP TRIGGER IF EXISTS audit_{_TABLE} ON budget.{_TABLE}")
    op.execute(
        f"CREATE TRIGGER audit_{_TABLE} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{_TABLE} "
        "FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def upgrade():
    """Create the table of days an import no longer covers, empty."""
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("import_id", sa.Integer(), nullable=False),
        sa.Column("uncovered_on", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "import_id", "uncovered_on",
            name="uq_coverage_withdrawals_import_day",
        ),
        sa.ForeignKeyConstraint(
            ["import_id", "account_id"],
            ["budget.statement_imports.id",
             "budget.statement_imports.account_id"],
            name="fk_coverage_withdrawals_import_account",
            ondelete="CASCADE",
        ),
        schema="budget",
    )
    _attach_audit_trigger()


def downgrade():
    """Drop the table and its rows: every import covers its whole window again.

    Its audit trigger, its keys and its index go with it.
    """
    op.drop_table(_TABLE, schema="budget")
