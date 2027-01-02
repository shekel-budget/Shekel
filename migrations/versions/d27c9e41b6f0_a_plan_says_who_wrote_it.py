"""a plan says for itself whether a schedule wrote it

Revision ID: d27c9e41b6f0
Revises: 3c8e5a1f7d29
Create Date: 2027-01-01

step#6532, task#8006 (ruling#7985, ruling#8004)::

    ck_transactions_occurrence_is_a_schedules        NEW
    idx_transactions_template_scenario_occurrence    DROPPED
    idx_transactions_template_scenario_undated       DROPPED

Review: Josh, 2027-01-01 -- APPROVED (ruling#8004, "6 yes"): the two rules that stop
a one-time item from having two purchases on one date or in one paycheck come off,
since two purchases of one name are two purchases (ruling#7985).  Approved to be run
on a copy of production first, and to stop if any balance, paycheck total or amount
left moves.

**Why.**  An item that repeats is to hold purchases somebody added beside its
schedule's bills, so whether a schedule wrote a row is asked of the row:
``first_due_on``, the day its schedule gave it, is set on one it wrote and empty on
any other.  The day somebody gave a row was stored twice, as the day it is due and as
a day of a schedule it answers (``occurs_on``), and no schedule named it.  It is now
stored once, and a CHECK says only a schedule's row answers a day of one.

What it does
------------

1. Gives ``first_due_on`` to each row a schedule wrote that holds none, the day it
   answers or, answering none, the day it is due: on the 2027-01-01 production copy 6
   paid bills and 52 transfers, 51 of them hidden.  **Not to a row Carry Forward
   made** to hold money left over, which no schedule wrote: on a repeating item, changed
   by hand, its own amount $0.00 and answering no day.
2. Empties ``occurs_on`` on each one-time item's row, 4 there, whose day stays in
   ``due_date``.  A row whose two days differ stops the upgrade: nothing writes one.
3. Drops the two indexes and adds the CHECK.

**No figure moves.**  No amount, due date, paycheck, status or price is written.

**The downgrade** writes ``occurs_on`` back from ``due_date`` and makes the two indexes
again.  It stops where an item holds two purchases one of them refuses, and says which:
one of the two has to be moved or deleted first.  The days step 1 gave stay, since the
older code reads them as it reads any other schedule's row.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "d27c9e41b6f0"
down_revision = "3c8e5a1f7d29"
branch_labels = None
depends_on = None

_CHECK = "ck_transactions_occurrence_is_a_schedules"

_REPEATS = (
    "EXISTS (SELECT 1 FROM budget.recurrence_rules rule "
    "WHERE rule.{owner} = plan.{owner_on_the_row})"
)
_TRANSACTION_REPEATS = _REPEATS.format(
    owner="transaction_template_id", owner_on_the_row="template_id",
)
_TRANSFER_REPEATS = _REPEATS.format(
    owner="transfer_template_id", owner_on_the_row="transfer_template_id",
)

_GIVE_ITS_FIRST_DAY = (
    "UPDATE budget.{table} plan "
    "SET first_due_on = COALESCE(plan.occurs_on, plan.due_date, paycheck.start_date) "
    "FROM budget.pay_periods paycheck "
    "WHERE paycheck.id = plan.pay_period_id "
    "AND plan.first_due_on IS NULL AND {is_its_schedules}"
)

_TWO_DAYS = (
    "SELECT plan.id, plan.occurs_on, plan.due_date FROM budget.transactions plan "
    "WHERE plan.first_due_on IS NULL AND plan.occurs_on IS NOT NULL "
    "AND plan.due_date IS DISTINCT FROM plan.occurs_on ORDER BY plan.id"
)

# Each index of the two, and the rows the older code lets an item hold one of.
_ONE_A_DAY = (
    "template_id IS NOT NULL AND occurs_on IS NOT NULL AND place_in_line IS NULL "
    "AND first_due_on IS NULL AND is_deleted = FALSE"
)
_ONE_A_PAYCHECK = (
    "template_id IS NOT NULL AND occurs_on IS NULL AND is_deleted = FALSE "
    "AND (is_override = FALSE OR due_date IS NULL)"
)
_KEYS = (
    ("idx_transactions_template_scenario_occurrence", "occurs_on", _ONE_A_DAY),
    ("idx_transactions_template_scenario_undated", "pay_period_id", _ONE_A_PAYCHECK),
)


def upgrade():
    """Date what a schedule wrote, store a given day once, and drop the two indexes."""
    connection = op.get_bind()
    for name, _column, _rows in _KEYS:
        op.drop_index(name, table_name="transactions", schema="budget")
    connection.execute(sa.text(_GIVE_ITS_FIRST_DAY.format(
        table="transactions", is_its_schedules=(
            f"{_TRANSACTION_REPEATS} AND NOT (plan.is_override "
            "AND plan.occurs_on IS NULL AND plan.estimated_amount IS NOT DISTINCT FROM 0)"
        ),
    )))
    connection.execute(sa.text(_GIVE_ITS_FIRST_DAY.format(
        table="transfers", is_its_schedules=_TRANSFER_REPEATS,
    )))
    apart = connection.execute(sa.text(_TWO_DAYS)).all()
    if apart:
        raise RuntimeError(
            f"{len(apart)} one-time rows are due another day than the one they answer, "
            f"the first {tuple(apart[0])}: {_TWO_DAYS}"
        )
    connection.execute(sa.text(
        "UPDATE budget.transactions SET occurs_on = NULL "
        "WHERE first_due_on IS NULL AND occurs_on IS NOT NULL"
    ))
    op.create_check_constraint(
        _CHECK, "transactions", "occurs_on IS NULL OR first_due_on IS NOT NULL",
        schema="budget",
    )


def downgrade():
    """Write each given day back as the one the row answers, and make the two indexes again."""
    connection = op.get_bind()
    op.drop_constraint(_CHECK, "transactions", schema="budget", type_="check")
    connection.execute(sa.text(
        "UPDATE budget.transactions plan SET occurs_on = plan.due_date "
        "WHERE plan.first_due_on IS NULL AND plan.due_date IS NOT NULL "
        f"AND NOT {_TRANSACTION_REPEATS}"
    ))
    for name, column, rows in _KEYS:
        _refuse_two_of_one(connection, column, rows)
        op.create_index(
            name, "transactions", ["template_id", "scenario_id", column],
            unique=True, schema="budget", postgresql_where=sa.text(rows),
        )


def _refuse_two_of_one(connection, column, rows):
    """Stop where an item holds two rows that *column*'s index would refuse, naming them."""
    asked = (
        f"SELECT template_id, {column}, array_agg(id ORDER BY id) "
        f"FROM budget.transactions WHERE {rows} "
        f"GROUP BY template_id, scenario_id, {column} HAVING count(*) > 1"
    )
    held = connection.execute(sa.text(asked)).all()
    if held:
        raise RuntimeError(
            f"{len(held)} items hold two purchases the older code allows one of, "
            f"the first {tuple(held[0])}.  Move or delete one of each: {asked}"
        )
