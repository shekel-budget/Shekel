"""an amount suggested for an item and turned down, and the one kept

Revision ID: 5b1e7d94c2a8
Revises: 818982c430f8
Create Date: 2026-12-31

step#7650, task#7912::

    budget.transaction_templates.amount_turned_down    NEW, NULL
    budget.transaction_templates.amount_kept           NEW, NULL

**Why.**  The Budgets tab suggests an amount for a budget that is clearly too low or too high.
One its owner turned down must not come back every paycheck, so the item keeps the amount
suggested and the amount it would have replaced.  Neither says anything without the other.

**No figure moves.**  Every item starts with neither, nothing prices a row from them, and no
balance reads them.

**The downgrade drops both**, and with them what an owner had turned down: it is suggested again.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "5b1e7d94c2a8"
down_revision = "818982c430f8"
branch_labels = None
depends_on = None

_COLUMNS = ("amount_turned_down", "amount_kept")
_TOGETHER = "ck_transaction_templates_turned_down_beside_kept"


def upgrade():
    """Add the two amounts, both or neither, and never below zero."""
    for column in _COLUMNS:
        op.add_column(
            "transaction_templates",
            sa.Column(column, sa.Numeric(12, 2), nullable=True),
            schema="budget",
        )
        op.create_check_constraint(
            f"ck_transaction_templates_nonneg_{column}", "transaction_templates",
            f"{column} >= 0", schema="budget",
        )
    op.create_check_constraint(
        _TOGETHER, "transaction_templates",
        "(amount_turned_down IS NULL) = (amount_kept IS NULL)", schema="budget",
    )


def downgrade():
    """Drop the two amounts, their CHECKs first."""
    op.drop_constraint(_TOGETHER, "transaction_templates", schema="budget", type_="check")
    for column in _COLUMNS:
        op.drop_constraint(
            f"ck_transaction_templates_nonneg_{column}", "transaction_templates",
            schema="budget", type_="check",
        )
        op.drop_column("transaction_templates", column, schema="budget")
