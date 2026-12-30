"""a category has no order of its own

Revision ID: b8e3f1a6c274
Revises: a7c4e19d5b26
Create Date: 2026-12-29

step#1928, task#7643 (ruling#1933, and the card's second decision)::

    budget.categories    - sort_order

**Why.**  It led every list of categories and no screen could set it: 0, 1, 2 and on for the
categories an owner starts with, and 0 for each one added since, so a list read in no order
anybody could follow.  Each list is sorted by the words it draws now, where it is drawn, and
nothing reads this.

**No figure moves**: the column holds a place in a list and no money.

**The downgrade** puts the column back at 0 on every category.  The older app then lists them by
group and then item, as it listed every category added after sign-up.  The numbers a sign-up gave
are not put back: they are the order of a list in the older app's code, and no owner chose one.

Review: Josh, 2026-12-29 -- APPROVED (ruling#7667): it drops one column, and the Categories
settings page reads A to Z.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "b8e3f1a6c274"
# ``dev``'s newest when this was written, 2026-12-29 (one head).  Another lane landing a
# revision first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses:
# re-point this at the measured head as the last edit before the pull request.
down_revision = "a7c4e19d5b26"
branch_labels = None
depends_on = None


def upgrade():
    """Drop the stored order."""
    op.drop_column("categories", "sort_order", schema="budget")


def downgrade():
    """Put the column back, 0 on every category."""
    op.add_column(
        "categories",
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        schema="budget",
    )
