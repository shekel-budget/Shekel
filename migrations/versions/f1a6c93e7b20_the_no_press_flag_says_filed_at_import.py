"""the flag of an act no press performed is named filed_at_import

Revision ID: f1a6c93e7b20
Revises: 3da1e00ab010
Create Date: 2026-12-22

step#1038, task#5737, finding#5736; **ruling#6042**.
``budget.statement_matches.applied_by_rule`` was added when a standing rule
was the one thing that recorded a bank line with no press (ruling **R-GT**,
migration ``e6b2c07d3f19``).  Since ruling#5675 an import records a card's
cash back with no press too, and no rule files it, so the column is true of
acts no rule performed.  It is renamed for what it holds, in the words both
pages already use for the list it selects ("Filed at import", ruling#5726).

**A rename and nothing else.**  The type, NOT NULL and the absence of a
default carry over, and so does every value: an act filed with no press before
this revision was filed at an import, the one door that writes ``TRUE``
(``statement_match.file_new_swipes``).  No index, constraint or view names the
column.  The audit trigger writes each row whole (``to_jsonb``), so the
``system.audit_log`` rows of ``budget.statement_matches`` written before the
release carry the old name and those after it the new one.

**The downgrade renames it back, and loses nothing**: a rename carries every
value.

**An image from before this revision cannot read the column**, so undoing the
release that carries it is a restore of the dump its deploy took, never a
re-pin of the older image.

Review: Josh, 2026-12-22 -- APPROVED: ruling#6042, his pick of the rename by
this name, is his approval of this destructive migration.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = 'f1a6c93e7b20'
down_revision = '3da1e00ab010'
branch_labels = None
depends_on = None


#: The column's name before this revision and after it.  Stated once because
#: the upgrade and the downgrade take both.
_OLD_NAME = 'applied_by_rule'
_NEW_NAME = 'filed_at_import'


def _rename(old: str, new: str) -> None:
    """Rename ``budget.statement_matches``' column *old* to *new*, all else kept."""
    op.alter_column(
        'statement_matches', old,
        new_column_name=new,
        existing_type=sa.Boolean(),
        existing_nullable=False,
        schema='budget',
    )


def upgrade():
    """Rename the column for what it holds: the act was filed at an import."""
    _rename(_OLD_NAME, _NEW_NAME)


def downgrade():
    """Rename the column back."""
    _rename(_NEW_NAME, _OLD_NAME)
