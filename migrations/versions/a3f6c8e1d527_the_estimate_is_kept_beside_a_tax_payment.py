"""what a tax return was estimated to come to is kept beside the payment that recorded it

Revision ID: a3f6c8e1d527
Revises: e5b7c2d94a18
Create Date: 2026-12-30

step#7648, task#7778 (the card's decisions)::

    budget.tax_return_estimates    NEW, EMPTY, audited

**Why.**  An owner wants to see how close the Taxes tab's estimate was once the refund has come.
The tab's figure goes on moving after that, with a pay stub or a tax rule corrected, so what it
said that day is kept, on the payment, and goes with it when the payment is undone.

**No figure moves**: the table is created empty, and only an item whose money is a tax return's
ever gets a row, which no owner has yet.

**The downgrade REFUSES while any estimate is held**, naming the payments: the schema it restores
has nowhere to keep one, and none can be worked out again.  With the refusal it drops only what
the upgrade made empty, so it loses nothing and no ``Review:`` line is owed.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "a3f6c8e1d527"
# The same card's, so the pair moves together.
down_revision = "e5b7c2d94a18"
branch_labels = None
depends_on = None


#: The table gaining an audit trigger here; ``AUDITED_TABLES`` carries the row.
_TABLE = "tax_return_estimates"

_HELD = """
SELECT t.name, t.occurs_on
FROM budget.tax_return_estimates e
JOIN budget.financial_event_shares s ON s.id = e.share_id
JOIN budget.transactions t ON t.id = s.transaction_id
ORDER BY t.occurs_on, t.name
"""


def upgrade():
    """Create the table with its keys and its audit trigger."""
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("share_id", sa.Integer(), nullable=False),
        sa.Column("refund", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.CheckConstraint(
            "refund < 'NaN'::numeric", name="ck_tax_return_estimates_refund_is_a_number",
        ),
        sa.ForeignKeyConstraint(
            ["share_id"], ["budget.financial_event_shares.id"],
            name="fk_tax_return_estimates_share", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_tax_return_estimates"),
        sa.UniqueConstraint("share_id", name="uq_tax_return_estimates_share"),
        schema="budget",
    )
    # ``audit_<table>``, the name the entrypoint's trigger count enumerates.
    op.execute(
        f"CREATE TRIGGER audit_{_TABLE} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{_TABLE} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def downgrade():
    """Refuse while any estimate is held; else drop the table.

    Raises:
        RuntimeError: When any payment holds an estimate, naming each and its day, and the
            statement that lists them.
    """
    held = op.get_bind().execute(sa.text(_HELD)).all()
    if held:
        named = ", ".join(f"{name} on {day}" for name, day in held)
        raise RuntimeError(
            f"Cannot downgrade past {revision}: {len(held)} payment(s) hold what their tax "
            f"return was estimated to come to ({named}), and the schema it restores keeps "
            f"none.  List them with:{_HELD}"
            f"The way back past them is restoring a dump taken before the first."
        )
    op.drop_table(_TABLE, schema="budget")
