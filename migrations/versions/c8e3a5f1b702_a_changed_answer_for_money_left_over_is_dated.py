"""a changed answer for money left over is dated, so no earlier paycheck moves

Revision ID: c8e3a5f1b702
Revises: b7d2f4a91c58
Create Date: 2026-12-24

step#6530, task#6653; ``docs/design/envelopes.md`` section 2::

    budget.transaction_templates     + uq_transaction_templates_id_type
    budget.leftover_answer_changes   NEW, EMPTY, audited

**Why.**  An item's answer for money left over
(``transaction_templates.leftover_answer_id``) was one value for every paycheck,
so changing it changed what earlier paychecks said too.  Each later answer is a
row here, dated the first day of the paycheck it starts from, and a paycheck
reads the latest dated on or before its own first day.  The column stays the
first answer, true before any change.

**The type rides on the row** so the pair of type and answer is one key onto
``ref.leftover_answers_by_type``, as it is on the item: only an expense goes back
or carries over.  ``fk_leftover_answer_changes_definition`` holds it to the
item's own type, onto the new superkey.  The superkey is unique by construction
(``id`` is the key), so it cannot fail on any database and changes no row.

**No figure moves**: the table is created empty, and an item with no change reads
its first answer, as every item does today.

**The downgrade REFUSES while any change is held**, naming the items.  The schema
it restores has one answer for every paycheck, so dropping a change would move
what the paychecks after it say, some of them already closed.  With the refusal
it drops only what the upgrade made empty, so it loses no stated fact and no
``Review:`` line is owed.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = "c8e3a5f1b702"
down_revision = "b7d2f4a91c58"
branch_labels = None
depends_on = None


#: The table gaining an audit trigger here; ``AUDITED_TABLES`` carries the row.
_AUDITED_NEW_TABLE = "leftover_answer_changes"

_HELD = """
SELECT d.name, c.effective_date
FROM budget.leftover_answer_changes c
JOIN budget.transaction_templates d ON d.id = c.transaction_template_id
ORDER BY d.name, c.effective_date
"""


def _create_leftover_answer_changes() -> None:
    """Create ``budget.leftover_answer_changes`` with its keys and its audit trigger."""
    op.create_table(
        "leftover_answer_changes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("transaction_template_id", sa.Integer(), nullable=False),
        sa.Column("transaction_type_id", sa.Integer(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("leftover_answer_id", sa.Integer(), nullable=False),
        # The mixin-carried columns render after the model's own; order is
        # load-bearing nowhere (``app/models/mixins.py``).
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.CheckConstraint(
            "effective_date >= DATE '2000-01-01' "
            "AND effective_date <= DATE '2100-12-31'",
            name="ck_leftover_answer_changes_effective_date_range",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_template_id", "transaction_type_id"],
            ["budget.transaction_templates.id",
             "budget.transaction_templates.transaction_type_id"],
            name="fk_leftover_answer_changes_definition",
            ondelete="CASCADE", onupdate="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_type_id", "leftover_answer_id"],
            ["ref.leftover_answers_by_type.transaction_type_id",
             "ref.leftover_answers_by_type.leftover_answer_id"],
            name="fk_leftover_answer_changes_answer", ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        # Also the index an item's changes are loaded by: it leads with the item.
        sa.UniqueConstraint(
            "transaction_template_id", "effective_date",
            name="uq_leftover_answer_changes_definition_date",
        ),
        schema="budget",
    )
    # ``audit_<table>``, the name the entrypoint's trigger count enumerates.
    op.execute(
        f"DROP TRIGGER IF EXISTS audit_{_AUDITED_NEW_TABLE} "
        f"ON budget.{_AUDITED_NEW_TABLE}"
    )
    op.execute(
        f"CREATE TRIGGER audit_{_AUDITED_NEW_TABLE} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{_AUDITED_NEW_TABLE} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def upgrade():
    """Create the superkey, then the table whose key needs it."""
    op.create_unique_constraint(
        "uq_transaction_templates_id_type", "transaction_templates",
        ["id", "transaction_type_id"], schema="budget",
    )
    _create_leftover_answer_changes()


def downgrade():
    """Refuse while any change is held; else drop the table, then the superkey.

    Raises:
        RuntimeError: When any item holds a change, naming each and its day, and
            the statement that lists them.
    """
    held = op.get_bind().execute(sa.text(_HELD)).all()
    if held:
        named = ", ".join(f"{name} from {day}" for name, day in held)
        raise RuntimeError(
            f"Cannot downgrade past c8e3a5f1b702: {len(held)} change(s) of what "
            f"happens to money left over are held ({named}), and the schema it "
            f"restores has one answer for every paycheck.  List them with:{_HELD}"
            f"The way back past them is restoring a dump taken before the first."
        )
    op.drop_table("leftover_answer_changes", schema="budget")
    op.drop_constraint(
        "uq_transaction_templates_id_type", "transaction_templates",
        schema="budget", type_="unique",
    )
