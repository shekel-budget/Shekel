"""an item says whether its owner pays it by hand

Revision ID: c7d41f0a9b36
Revises: 3c7f0e5b91ad
Create Date: 2026-12-30

step#7066, task#7635 (ruling#7664, ruling#7694, ruling#7700)::

    budget.transaction_templates    + paid_by_hand
    budget.transfer_templates       + paid_by_hand

**Why.**  Nothing said which bills their owner has to go and pay, so a bill that pays itself and
one that waits for them looked alike, and nothing could call out the second.  The owner ticks the
ones they pay on the item's form.

**Every item starts at no**, a static default that fits every row there is: nobody has said yes of
one yet, and an item nobody has ticked is never called out.

**No figure moves**: the column says who pays, and no amount, balance or paycheck reads it.

**The downgrade** drops the column from both, and with it every tick.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "c7d41f0a9b36"
# ``dev``'s newest when this was written, 2026-12-30 (one head).  Another lane landing a
# revision first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses:
# re-point this at the measured head as the last edit before the pull request.
down_revision = "3c7f0e5b91ad"
branch_labels = None
depends_on = None


def upgrade():
    """Give both kinds of item the answer, no on each."""
    for table in ("transaction_templates", "transfer_templates"):
        op.add_column(
            table,
            sa.Column(
                "paid_by_hand", sa.Boolean(), nullable=False, server_default=sa.text("false"),
            ),
            schema="budget",
        )


def downgrade():
    """Drop it from both."""
    for table in ("transaction_templates", "transfer_templates"):
        op.drop_column(table, "paid_by_hand", schema="budget")
