"""a schedule's terms hold no shift

Revision ID: 4a9e6c1d7b35
Revises: a3f6c8e1d527
Create Date: 2026-12-30

step#1253, task#7750 (ruling#7746)::

    budget.recurrence_stretches    - shift_id    (fk_recurrence_stretches_shift_id)

**Why.**  The column was made to say what a bill does when its day is one the bank is closed on,
and no door ever wrote anything but ``none`` in it: the resolver answered ``none`` for every rule
and the walk refused the rest.  Which way a bill goes is a fact about the bill, for every month it
has not paid, and not about one dated set of its schedule's terms, so it is kept on the bill
(step#1253's Decision) and this column has nothing to say.

``ref.business_day_shifts`` stays: a pay schedule's stretch reads it
(``budget.pay_eras.shift_id``).

**No figure moves**: nothing read the column but the refusal of a value no row held.

**The downgrade** puts it back holding ``none`` on every row, which is what every row held.

Review: Josh, 2026-12-30 -- APPROVED (ruling#7746).
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "4a9e6c1d7b35"
# ``dev``'s newest when this was written, 2026-12-30 (one head).  Another lane landing a
# revision first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses:
# re-point this at the measured head as the last edit before the pull request.
down_revision = "e1098f65e4e1"
branch_labels = None
depends_on = None

_TABLE = "recurrence_stretches"
_KEY = "fk_recurrence_stretches_shift_id"


def upgrade():
    """Drop the column, and with it the key to the three shifts."""
    op.drop_constraint(_KEY, _TABLE, schema="budget", type_="foreignkey")
    op.drop_column(_TABLE, "shift_id", schema="budget")


def downgrade():
    """Put it back at ``none`` on every row, NOT NULL and keyed as it was."""
    op.add_column(_TABLE, sa.Column("shift_id", sa.Integer(), nullable=True), schema="budget")
    op.execute(
        "UPDATE budget.recurrence_stretches SET shift_id = "
        "(SELECT id FROM ref.business_day_shifts WHERE name = 'none')"
    )
    unfilled = op.get_bind().execute(sa.text(
        "SELECT count(*) FROM budget.recurrence_stretches WHERE shift_id IS NULL"
    )).scalar_one()
    if unfilled:
        raise RuntimeError(
            f"{unfilled} budget.recurrence_stretches row(s) have no shift_id: "
            "ref.business_day_shifts holds no 'none' row.  See them with "
            "SELECT id FROM budget.recurrence_stretches WHERE shift_id IS NULL"
        )
    op.alter_column(_TABLE, "shift_id", nullable=False, schema="budget")
    op.create_foreign_key(
        _KEY, _TABLE, "business_day_shifts", ["shift_id"], ["id"],
        source_schema="budget", referent_schema="ref", ondelete="RESTRICT",
    )
