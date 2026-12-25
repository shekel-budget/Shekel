"""an end date may come before a schedule's current dates once they have moved

Revision ID: d35977b39d66
Revises: a4c81f0e6d25
Create Date: 2026-12-24

Step#5216, task#6411 (its Decision "an end date is stored as typed and never moves
the dates").  ``ck_recurrence_rules_valid_window`` read ``starts_on`` as the
schedule's first bill.  Since ``6b51949c2c1b`` it is where the CURRENT dates begin,
at the place ``starts_at_place`` says, and the bills before it are the line's too.
Rent of $1,200.00 paid for January and February and made $600.00 every paycheck
from Mar 6 is stopped by "ends Feb 25": nothing more is due.  The CHECK refused
that pair, so the application moved the start back to an old bill to satisfy it,
and planned $600.00 on Feb 6 and Feb 20, which nobody owed.

What it does
------------

Drops ``ck_recurrence_rules_valid_window`` and creates it again as::

    end_date IS NULL OR end_date >= starts_on OR starts_at_place > 1

A schedule whose dates never moved begins at place 1 and is held as it was: an end
before its first bill names no bill at all.  **Every stored row passes**, because
each already meets the first two arms.  No row is written.

**Locking.**  The two statements hold the table exclusively while PostgreSQL checks
each rule, one small table read once.

Downgrade
---------

Puts the narrower CHECK back.  **Refused, by name and with nothing written, while a
rule ends before its current dates begin**, which the narrower CHECK cannot hold.
Moving that end or that start here would plan or drop bills, so it is the owner's
to change first.

Review: Josh, 2026-12-24 -- APPROVED (ruling#6587): it removes a rule of
production's and puts it back with one exception, and its undo stops while an item
ends before its moved dates.
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "d35977b39d66"
down_revision = "a4c81f0e6d25"
branch_labels = None
depends_on = None

_TABLE = "recurrence_rules"
_CHECK = "ck_recurrence_rules_valid_window"
_FROM_THE_FIRST_BILL = "end_date IS NULL OR end_date >= starts_on"

#: The downgrade's refusal predicate: each rule the narrower CHECK cannot hold.
ENDS_BEFORE_ITS_DATES = (
    "SELECT id, transaction_template_id, transfer_template_id, paycheck_line_id, "
    "end_date, starts_on "
    "FROM budget.recurrence_rules WHERE end_date < starts_on ORDER BY id"
)


def _put_the_check(condition: str) -> None:
    """Replace the window CHECK with one of *condition*.

    Args:
        condition: The SQL each rule must meet.
    """
    op.drop_constraint(_CHECK, _TABLE, schema="budget", type_="check")
    op.create_check_constraint(_CHECK, _TABLE, condition, schema="budget")


def upgrade():
    """Hold the end to the start only where the dates begin at the first place."""
    _put_the_check(f"{_FROM_THE_FIRST_BILL} OR starts_at_place > 1")


def downgrade():
    """Hold every end to the start again.

    Raises:
        RuntimeError: A rule ends before its current dates begin (the module docstring).
    """
    held = op.get_bind().execute(sa.text(ENDS_BEFORE_ITS_DATES)).all()
    if held:
        raise RuntimeError(
            f"{len(held)} recurrence rule(s) end before their current dates begin, "
            f"which the schema below d35977b39d66 cannot hold.  Change each one's end "
            f"date on its edit page, to that day or later or to never, then run this "
            f"again.  (id, transaction_template_id, transfer_template_id, "
            f"paycheck_line_id, end_date, starts_on): "
            f"{[(*row[:4], *map(str, row[4:])) for row in held]}.  "
            f"Inspect: {ENDS_BEFORE_ITS_DATES};"
        )
    _put_the_check(_FROM_THE_FIRST_BILL)
