"""a rule says where the way it repeats now began in its line

Revision ID: a4c81f0e6d25
Revises: 9d4e6a2b7c31
Create Date: 2026-12-23

Step#5216, task#6405 (its Decision "where the current repeat begins in its
line").  A change of how often a bill repeats leaves the old repeat's unpaid
bills due (ruling#5684), at places before the new repeat's first.  The rule
stored only where its latest DATES start (``starts_at_place``), which every
re-dating moves, so the next edit took the old bills for the new repeat's:
$50.00 a week made $200.00 a month, then "the 17th" typed, moved a $50.00 bill to
the 17th and started the $200.00 ones a month late.

What it does
------------

``budget.recurrence_rules.rhythm_starts_at_place``: ``NOT NULL``, 1 on every
rule, and a CHECK that it is at least 1 and never past ``starts_at_place``: every
date from there on is the current repeat's.

**1 is a fact, not a guess**: ``6b51949c2c1b`` starts every rule at place 1, and no
code before this step's can change how often one repeats without ending its line.
The default stays, as ``starts_at_place``'s does: a new rule's repeat begins at its
line's first place.  Added with a constant default, so no row is rewritten and no
audit row is made.

Downgrade
---------

Drops the CHECK and the column.  **Down and up again forgets where a repeat that
has changed began**: each is 1, and an old repeat's unpaid bills are read as the
current one's, which is how the code at ``9d4e6a2b7c31`` reads them.
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "a4c81f0e6d25"
down_revision = "9d4e6a2b7c31"
branch_labels = None
depends_on = None

_TABLE = "recurrence_rules"
_COLUMN = "rhythm_starts_at_place"
_CHECK = "ck_recurrence_rules_rhythm_starts_at_place_range"


def upgrade():
    """Add where each rule's current repeat began, its line's first place."""
    op.add_column(
        _TABLE,
        sa.Column(
            _COLUMN, sa.Integer(), nullable=False, server_default=sa.text("1"),
        ),
        schema="budget",
    )
    op.create_check_constraint(
        _CHECK, _TABLE, f"{_COLUMN} BETWEEN 1 AND starts_at_place", schema="budget",
    )


def downgrade():
    """Drop the CHECK and the column."""
    op.drop_constraint(_CHECK, _TABLE, schema="budget", type_="check")
    op.drop_column(_TABLE, _COLUMN, schema="budget")
