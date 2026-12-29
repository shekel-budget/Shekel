"""a No about the account a transfer leaves is kept before it is Paid

Revision ID: c8d15a7e3b90
Revises: b41f7e29d6c8
Create Date: 2026-12-28

Step#7251, task#7395 (its Decision that a No is kept)::

    budget.transfers  + paying_after_balance_id, onto a balance typed for the account the
                        money leaves (fk_transfers_paying_after_balance), and its index

**Why.**  The popup asks whether a transfer was already out of what an account was opened with
before it is Paid (ruling#7409), and only a paid one has a record to keep the answer on.  Money
coming in has had the same column for the account it reaches since task#5093.

**No row is written, and no figure moves.**  NULL is every transfer nobody has said it of, which
is every one there is.  Paid moves the value onto the record and Undo moves it back.

**The downgrade drops it**, so an unpaid transfer forgets what was said and the older code, which
does not ask, reads the same figures.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "c8d15a7e3b90"
down_revision = "b41f7e29d6c8"
branch_labels = None
depends_on = None

_TABLE = "transfers"
_COLUMN = "paying_after_balance_id"
_KEY = "fk_transfers_paying_after_balance"
_INDEX = "idx_transfers_paying_after_balance"


def upgrade():
    """Add the column, its key and its index."""
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.Integer(), nullable=True), schema="budget")
    op.create_foreign_key(
        _KEY, _TABLE, "account_anchor_history",
        ["from_account_id", _COLUMN], ["account_id", "id"],
        source_schema="budget", referent_schema="budget", ondelete="RESTRICT",
    )
    op.create_index(_INDEX, _TABLE, [_COLUMN], schema="budget")


def downgrade():
    """Drop all three."""
    op.drop_index(_INDEX, table_name=_TABLE, schema="budget")
    op.drop_constraint(_KEY, _TABLE, schema="budget", type_="foreignkey")
    op.drop_column(_TABLE, _COLUMN, schema="budget")
