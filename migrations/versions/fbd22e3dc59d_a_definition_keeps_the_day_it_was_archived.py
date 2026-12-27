"""a bill's or a transfer's definition keeps the day it was archived

Revision ID: fbd22e3dc59d
Revises: f2d8b6a4c935
Create Date: 2026-12-27

Step#5217, task#7220 (the card's Decision "The app keeps the day you archived an item")::

    budget.transaction_templates.archived_on   NEW, a date, NULL while it is not archived
    budget.transfer_templates.archived_on      NEW, the same
    budget.transaction_templates.is_active     DROPPED: read off the day
    budget.transfer_templates.is_active        DROPPED: the same

**Why.**  A month due while its item was archived is not owed once the item is brought back
(**ruling#5206**), and a yes or no cannot say when it was put away.  Kept beside the day it would
be one fact in two columns.

**What an item archived before this revision takes**: the last day one of its hidden unpaid rows
changed, since the archive is what hid them, read in the owner's time zone; with no such row, the
last day the definition itself changed.  A month deleted by hand while the item was active was
hidden before the rows the archive hid, so it is not the last of them; where the archive hid none,
its day is taken, which is earlier than the archive's.  Measured 2026-12-26 on a copy of that
day's dump, production holds one archived item, and all of its hidden rows were put away in one press.

**No row, date, paycheck or amount moves.**

The downgrade puts ``is_active`` back, false where there is a day, and drops the day.  The day an
item archived AFTER this revision stated is lost by it: a second upgrade works it out from the
item's rows, as the first one did.

Review: Josh, 2026-12-27 -- APPROVED: ruling#7239, his approval of dropping ``is_active`` from both
tables, told that undoing it later loses the exact days.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "fbd22e3dc59d"
down_revision = "f2d8b6a4c935"
branch_labels = None
depends_on = None

#: Each definition table, the table of its rows, and the column by which a row names it.
_DEFINITIONS = (
    ("transaction_templates", "transactions", "template_id"),
    ("transfer_templates", "transfers", "transfer_template_id"),
)


def _day(column: str) -> str:
    """Return the owner's own day of the instant in *column*, as SQL.

    The time zone is ``app.utils.dates.DISPLAY_TIMEZONE``, written out because a migration
    has to run the same after that constant moves.
    """
    return f"({column} AT TIME ZONE 'America/New_York')::date"


def upgrade():
    """Add the day, fill it for each archived definition, and drop the yes or no."""
    for table, rows, names_it in _DEFINITIONS:
        op.add_column(table, sa.Column("archived_on", sa.Date()), schema="budget")
        op.execute(
            f"UPDATE budget.{table} AS item SET archived_on = COALESCE("
            f"(SELECT max({_day('r.updated_at')}) FROM budget.{rows} AS r"
            "   JOIN ref.statuses AS s ON s.id = r.status_id"
            f"  WHERE r.{names_it} = item.id AND r.is_deleted AND s.name = 'Projected'), "
            f"{_day('item.updated_at')}) "
            "WHERE NOT item.is_active"
        )
        op.drop_column(table, "is_active", schema="budget")


def downgrade():
    """Put the yes or no back, false where there is a day, and drop the day."""
    for table, _rows, _names_it in _DEFINITIONS:
        op.add_column(
            table,
            sa.Column(
                "is_active", sa.Boolean(), nullable=False, server_default=sa.text("true"),
            ),
            schema="budget",
        )
        op.execute(
            f"UPDATE budget.{table} SET is_active = FALSE WHERE archived_on IS NOT NULL"
        )
        op.drop_column(table, "archived_on", schema="budget")
