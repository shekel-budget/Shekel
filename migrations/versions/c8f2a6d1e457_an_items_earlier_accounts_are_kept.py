"""an item's earlier accounts are kept, each with the last occurrence it held

Revision ID: c8f2a6d1e457
Revises: b3e7d14a9c52
Create Date: 2026-12-25

Step#5218, task#7041 (**ruling#5374**, and the card's Decisions on where an item's accounts
live and on the key of an ended set)::

    budget.bill_ended_accounts       NEW, audited: a bill's account up to one occurrence
    budget.transfer_ended_accounts   NEW, audited: a transfer's two, the same
    budget.recurrence_rules          the bill's and the transfer's unique index each become
                                     a unique constraint of the same name

**Why.**  An item names one account, so moving it to another wrote over the last.  After that
only an earlier occurrence's own row said which account it was on: $1,200.00 of rent moved
to Savings "from Mar 1" leaves January and February on Checking, and their paychecks removed
and added back put both on Savings.  Each earlier account is a row here, under the item's
schedule, with the last occurrence it held; the newest stays on the item.

**No bill, date, paycheck or amount moves.**  Both tables start empty.  No item in production
had changed account since its audit log begins on 2026-05-06, and no saved row, paid or not,
was on another account than its item (measured 2026-12-25 on a copy of that day's dump), so
there is no earlier account to write.

What it does
------------

1. Drops the two partial unique indexes and adds each as a unique constraint: a foreign key
   can only name one.  Both refuse the same rows, a second schedule for one item.
2. Creates the two tables, their keys, their CHECKs and their audit triggers.

The downgrade drops the tables and puts the partial indexes back.  **An earlier account then
goes back to being the word of the item's own rows**, as it was before this revision: every
row keeps the account it is on.

DESTRUCTIVE: two unique indexes are dropped and made again as constraints.
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "c8f2a6d1e457"
down_revision = "b3e7d14a9c52"
branch_labels = None
depends_on = None

_RULES = "recurrence_rules"

#: Each new table, the column that names its item, and the accounts it keeps.
_TABLES = (
    ("bill_ended_accounts", "transaction_template_id", ("account_id",)),
    (
        "transfer_ended_accounts", "transfer_template_id",
        ("from_account_id", "to_account_id"),
    ),
)


def _create(table: str, item: str, accounts: tuple[str, ...]) -> None:
    """Create one of the tables, with its keys, its CHECKs, its indexes and its audit trigger.

    Args:
        table: Its name.
        item: The column that names its item, a unique column of ``recurrence_rules``.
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
        sa.Column("until_place", sa.Integer(), nullable=False),
        sa.Column(item, sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in accounts),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(item, "until_place", name=f"uq_{table}_{item}_until_place"),
        sa.CheckConstraint("until_place >= 1", name=f"ck_{table}_positive_until_place"),
        *pair,
        sa.ForeignKeyConstraint(
            [item], [f"budget.{_RULES}.{item}"],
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
    """Make each item's column of the schedule one a key can name, then create the tables."""
    for table, item, accounts in _TABLES:
        op.drop_index(f"uq_{_RULES}_{item}", table_name=_RULES, schema="budget")
        op.create_unique_constraint(f"uq_{_RULES}_{item}", _RULES, [item], schema="budget")
        _create(table, item, accounts)


def downgrade():
    """Drop the tables, and make each unique constraint a partial index again."""
    for table, item, _accounts in reversed(_TABLES):
        op.drop_table(table, schema="budget")
        op.drop_constraint(f"uq_{_RULES}_{item}", _RULES, schema="budget", type_="unique")
        op.create_index(
            f"uq_{_RULES}_{item}", _RULES, [item], unique=True, schema="budget",
            postgresql_where=sa.text(f"{item} IS NOT NULL"),
        )
