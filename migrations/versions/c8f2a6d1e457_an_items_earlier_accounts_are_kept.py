"""an item's earlier accounts are kept, each with the last day it held

Revision ID: c8f2a6d1e457
Revises: b3e7d14a9c52
Create Date: 2026-12-25

Step#5218, task#7041 and task#7044 (**ruling#5374**, and the card's Decisions on where an
item's accounts live and on what each earlier one is kept by)::

    budget.bill_ended_accounts       NEW, audited: a bill's account up to one day
    budget.transfer_ended_accounts   NEW, audited: a transfer's two, the same

**Why.**  An item names one account, so moving it to another wrote over the last.  After that
only an earlier bill's own row said which account it was on: $1,200.00 of rent moved to
Savings "from Mar 1" leaves January and February on Checking, and their paychecks removed and
added back put both on Savings.  Each account an item leaves on a day its owner typed is a row
here, under the item, with the last day it held; the newest stays on the item.

**No bill, date, paycheck or amount moves.**  Both tables start empty.  No item in production
had changed account since its audit log begins on 2026-05-06, and no saved row, paid or not,
was on another account than its item (measured 2026-12-25 on a copy of that day's dump), so
there is no earlier account to write.

The upgrade creates the two tables, their keys, their CHECK and their audit triggers, and
touches no other.  The downgrade drops them.  **An earlier account then goes back to being the
word of the item's own rows**, as it was before this revision: every row keeps the account it
is on.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "c8f2a6d1e457"
down_revision = "b3e7d14a9c52"
branch_labels = None
depends_on = None

#: Each new table, the column that names its item, the item's table, and the accounts it keeps.
_TABLES = (
    (
        "bill_ended_accounts", "transaction_template_id", "transaction_templates",
        ("account_id",),
    ),
    (
        "transfer_ended_accounts", "transfer_template_id", "transfer_templates",
        ("from_account_id", "to_account_id"),
    ),
)


def _create(table: str, item: str, items: str, accounts: tuple[str, ...]) -> None:
    """Create one of the tables, with its keys, its CHECK, its indexes and its audit trigger.

    Args:
        table: Its name.
        item: The column that names its item.
        items: The table of those items.
        accounts: The columns that name an account.
    """
    pair = () if len(accounts) == 1 else (
        sa.CheckConstraint(
            f"{accounts[0]} != {accounts[1]}", name=f"ck_{table}_different_accounts",
        ),
    )
    op.create_table(
        table,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("until_day", sa.Date(), nullable=False),
        sa.Column(item, sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in accounts),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(item, "until_day", name=f"uq_{table}_{item}_until_day"),
        *pair,
        sa.ForeignKeyConstraint(
            [item], [f"budget.{items}.id"],
            name=f"fk_{table}_{item}", ondelete="CASCADE",
        ),
        *(
            sa.ForeignKeyConstraint(
                [name], ["budget.accounts.id"],
                name=f"fk_{table}_{name}", ondelete="RESTRICT",
            )
            for name in accounts
        ),
        schema="budget",
    )
    for name in accounts:
        op.create_index(f"ix_{table}_{name}", table, [name], schema="budget")
    # ``audit_<table>``, the name the entrypoint's trigger count enumerates.
    op.execute(f"DROP TRIGGER IF EXISTS audit_{table} ON budget.{table}")
    op.execute(
        f"CREATE TRIGGER audit_{table} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{table} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def upgrade():
    """Create the two tables."""
    for described in _TABLES:
        _create(*described)


def downgrade():
    """Drop them."""
    for table, *_rest in reversed(_TABLES):
        op.drop_table(table, schema="budget")
