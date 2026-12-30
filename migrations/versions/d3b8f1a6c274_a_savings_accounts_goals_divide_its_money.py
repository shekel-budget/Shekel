"""a savings account's goals divide its money

Revision ID: d3b8f1a6c274
Revises: a7c4e19d5b26
Create Date: 2026-12-30

Step#7072, task#7656 (**ruling#7654**, and the card's Decisions on what a goal has and where a
split is kept)::

    budget.savings_goals            takes_the_rest, put_in_by_hand   NEW
    budget.goal_splits              NEW, audited: which goals of an account a transfer is for
    budget.goal_split_parts         NEW, audited: what one goal gets of it
    budget.transfers                from_goal_split_id, to_goal_split_id   NEW
    budget.transfer_templates       the same two   NEW
    budget.transfer_ended_accounts  the same two   NEW

**Why.**  A goal named an account and nothing said which of its money was the goal's, so two
goals on one account each counted all of it.

**What the goals there are now become.**  The oldest active savings goal of each account takes
the rest: with no other goal there and no transfer naming one, the rest is the whole account, so
it reads as it did, to the cent.  Every other goal starts with 0.00, since nothing says what was
its own: a second goal on the account, which counted the whole of it; one retired by its flag; and
one on a debt, which holds no money.  Production has one goal, alone on its account (measured
2026-12-29 on a copy of that night's dump), so none there starts at 0.00.

**No balance, transfer, date or amount moves.**  Every new key starts NULL.

**The downgrade** drops all of it: each goal counts its whole account again, and what was given
to each by hand or marked on a transfer is lost with the columns, though each row's last state
stays in ``system.audit_log``.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "d3b8f1a6c274"
down_revision = "a7c4e19d5b26"
branch_labels = None
depends_on = None

#: The tables whose two sides name a split, and the account of each side.
_SIDED = ("transfers", "transfer_templates", "transfer_ended_accounts")
_SIDES = ("from", "to")

#: The oldest active goal of each account that is not a debt's takes the rest.
_THE_OLDEST_TAKES_THE_REST = """
    UPDATE budget.savings_goals SET takes_the_rest = (id IN (
        SELECT min(goal.id)
          FROM budget.savings_goals goal
          JOIN budget.accounts account ON account.id = goal.account_id
          JOIN ref.account_types kind ON kind.id = account.account_type_id
          JOIN ref.account_type_categories category ON category.id = kind.category_id
         WHERE goal.is_active AND category.name <> 'Liability'
         GROUP BY goal.account_id
    ))
"""

_UNSAID = "SELECT count(*) FROM budget.savings_goals WHERE takes_the_rest IS NULL"


def _what_a_goal_has() -> None:
    """Add a goal's two columns, say them of each goal there is, and hold them to their rules."""
    op.add_column(
        "savings_goals", sa.Column("takes_the_rest", sa.Boolean(), nullable=True),
        schema="budget",
    )
    op.add_column(
        "savings_goals",
        sa.Column(
            "put_in_by_hand", sa.Numeric(12, 2), server_default="0.00", nullable=False,
        ),
        schema="budget",
    )
    op.execute(_THE_OLDEST_TAKES_THE_REST)
    unsaid = op.get_bind().execute(sa.text(_UNSAID)).scalar_one()
    if unsaid:
        raise RuntimeError(
            f"{unsaid} savings goals say nothing of the rest of their account: {_UNSAID}"
        )
    op.alter_column(
        "savings_goals", "takes_the_rest", nullable=False,
        server_default=sa.text("true"), schema="budget",
    )
    op.create_check_constraint(
        "ck_savings_goals_the_rest_holds_no_figure", "savings_goals",
        "NOT takes_the_rest OR put_in_by_hand = 0", schema="budget",
    )
    op.create_index(
        "uq_savings_goals_account_takes_the_rest", "savings_goals", ["account_id"],
        unique=True, schema="budget",
        postgresql_where=sa.text("takes_the_rest AND is_active"),
    )
    op.create_unique_constraint(
        "uq_savings_goals_id_account", "savings_goals", ["id", "account_id"],
        schema="budget",
    )


def _audited(table: str) -> None:
    """Put the audit trigger on *table*, by the name the deploy's trigger count reads."""
    op.execute(f"DROP TRIGGER IF EXISTS audit_{table} ON budget.{table}")
    op.execute(
        f"CREATE TRIGGER audit_{table} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{table} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def _splits() -> None:
    """Create a split and its parts."""
    op.create_table(
        "goal_splits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("id", "account_id", name="uq_goal_splits_id_account"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["auth.users.id"],
            name="goal_splits_user_id_fkey", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"], ["budget.accounts.id"],
            name="goal_splits_account_id_fkey", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["account_id", "user_id"],
            ["budget.accounts.id", "budget.accounts.user_id"],
            name="fk_goal_splits_owner_account", ondelete="CASCADE",
        ),
        schema="budget",
    )
    op.create_index(
        "ix_goal_splits_account_id", "goal_splits", ["account_id"], schema="budget",
    )
    op.create_table(
        "goal_split_parts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("goal_split_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("goal_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "goal_split_id", "goal_id", name="uq_goal_split_parts_split_goal",
        ),
        sa.CheckConstraint("amount > 0", name="ck_goal_split_parts_positive_amount"),
        sa.ForeignKeyConstraint(
            ["goal_split_id", "account_id"],
            ["budget.goal_splits.id", "budget.goal_splits.account_id"],
            name="fk_goal_split_parts_split", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["goal_id", "account_id"],
            ["budget.savings_goals.id", "budget.savings_goals.account_id"],
            name="fk_goal_split_parts_goal", ondelete="CASCADE",
        ),
        schema="budget",
    )
    op.create_index(
        "uq_goal_split_parts_what_is_left", "goal_split_parts", ["goal_split_id"],
        unique=True, schema="budget", postgresql_where=sa.text("amount IS NULL"),
    )
    op.create_index(
        "ix_goal_split_parts_goal_id", "goal_split_parts", ["goal_id"], schema="budget",
    )
    _audited("goal_splits")
    _audited("goal_split_parts")


def _what_a_transfer_is_for() -> None:
    """Give a transfer, its definition and what that was a split a side, held to its account."""
    for table in _SIDED:
        for side in _SIDES:
            column = f"{side}_goal_split_id"
            op.add_column(
                table, sa.Column(column, sa.Integer(), nullable=True), schema="budget",
            )
            op.create_foreign_key(
                f"fk_{table}_{side}_goal_split", table, "goal_splits",
                [column, f"{side}_account_id"], ["id", "account_id"],
                source_schema="budget", referent_schema="budget", ondelete="RESTRICT",
            )
            op.create_index(f"ix_{table}_{column}", table, [column], schema="budget")


def upgrade():
    """Say what each goal has, and let a transfer say which goals it is for."""
    _what_a_goal_has()
    _splits()
    _what_a_transfer_is_for()


def downgrade():
    """Drop all of it."""
    for table in _SIDED:
        for side in _SIDES:
            op.drop_column(table, f"{side}_goal_split_id", schema="budget")
    op.drop_table("goal_split_parts", schema="budget")
    op.drop_table("goal_splits", schema="budget")
    op.drop_constraint(
        "uq_savings_goals_id_account", "savings_goals", type_="unique", schema="budget",
    )
    op.drop_column("savings_goals", "put_in_by_hand", schema="budget")
    op.drop_column("savings_goals", "takes_the_rest", schema="budget")
