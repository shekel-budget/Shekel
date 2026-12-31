"""an item says which way a closed bank sends it

Revision ID: 8b2d5f7a1c64
Revises: 4a9e6c1d7b35
Create Date: 2026-12-30

step#1253, task#7751 (ruling#7743, ruling#7744)::

    budget.transaction_templates    + business_day_before
    budget.transfer_templates       + business_day_before

**Why.**  A bill due on a day its bank is closed is taken on another: the mortgage the business
day before, every other bill the business day after.  Nothing said which, so the forecast took
each on its due day and the balance was wrong between the two.

**Every item starts at no**, "the business day after", a static default that fits every row there
is: it is what the bank's own lines show of every payee but one, and the owner sets that one on
its form.

**No figure moves with the column alone**: a day is worked out from it and never stored
(:mod:`app.utils.money_day`).

**The downgrade** drops the column from both, and with it every answer.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "8b2d5f7a1c64"
# This branch's own, one before it.
down_revision = "4a9e6c1d7b35"
branch_labels = None
depends_on = None


def upgrade():
    """Give both kinds of item the answer, no on each."""
    for table in ("transaction_templates", "transfer_templates"):
        op.add_column(
            table,
            sa.Column(
                "business_day_before", sa.Boolean(), nullable=False,
                server_default=sa.text("false"),
            ),
            schema="budget",
        )


def downgrade():
    """Drop it from both."""
    for table in ("transaction_templates", "transfer_templates"):
        op.drop_column(table, "business_day_before", schema="budget")
