"""one paycheck can differ from what its item says of money left over

Revision ID: d4b7e1a90c36
Revises: c8e3a5f1b702
Create Date: 2026-12-24

step#6530, task#6655; ``docs/design/envelopes.md`` section 2::

    ref.leftover_answers               + uq_leftover_answers_id_pooled
    budget.paycheck_leftover_choices   NEW, EMPTY, audited

**Why.**  The setting says what an item's leftover money normally does.  The owner
may want one paycheck to do the other thing, without changing the rest: a row here
is that choice, for one item in one paycheck of one scenario.  No row means the
setting.

**What the keys hold.**  The item and the paycheck belong to one owner.  The answer is
one the item's type may have.  And it is one of the two an envelope has:
``is_pooled`` is the answer's own flag, carried by the key onto the new superkey, and
``ck_paycheck_leftover_choices_is_pooled`` asks for true.  The superkey is unique by
construction (``id`` is the key), so it cannot fail on any database.

**No figure moves**: the table is created empty.

**The downgrade REFUSES while any choice is held**, naming the items and paychecks,
since the schema it restores has nowhere to keep one.  With the refusal it drops only
what the upgrade made empty, so it loses no stated fact and no ``Review:`` line is
owed.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = "d4b7e1a90c36"
down_revision = "c8e3a5f1b702"
branch_labels = None
depends_on = None


#: The table gaining an audit trigger here; ``AUDITED_TABLES`` carries the row.
_AUDITED_NEW_TABLE = "paycheck_leftover_choices"

_HELD = """
SELECT d.name, p.start_date
FROM budget.paycheck_leftover_choices c
JOIN budget.transaction_templates d ON d.id = c.transaction_template_id
JOIN budget.pay_periods p ON p.id = c.pay_period_id
ORDER BY d.name, p.start_date
"""


def _create_paycheck_leftover_choices() -> None:
    """Create ``budget.paycheck_leftover_choices`` with its keys and its audit trigger."""
    op.create_table(
        "paycheck_leftover_choices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("transaction_template_id", sa.Integer(), nullable=False),
        sa.Column("transaction_type_id", sa.Integer(), nullable=False),
        sa.Column("scenario_id", sa.Integer(), nullable=False),
        sa.Column("pay_period_id", sa.Integer(), nullable=False),
        sa.Column("leftover_answer_id", sa.Integer(), nullable=False),
        sa.Column("is_pooled", sa.Boolean(), nullable=False),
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
            "is_pooled", name="ck_paycheck_leftover_choices_is_pooled",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_template_id", "user_id"],
            ["budget.transaction_templates.id",
             "budget.transaction_templates.user_id"],
            name="fk_paycheck_leftover_choices_owner_item", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_template_id", "transaction_type_id"],
            ["budget.transaction_templates.id",
             "budget.transaction_templates.transaction_type_id"],
            name="fk_paycheck_leftover_choices_item_type",
            ondelete="CASCADE", onupdate="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["scenario_id"], ["budget.scenarios.id"],
            name="fk_paycheck_leftover_choices_scenario", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["pay_period_id", "user_id"],
            ["budget.pay_periods.id", "budget.pay_periods.user_id"],
            name="fk_paycheck_leftover_choices_owner_period", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_type_id", "leftover_answer_id"],
            ["ref.leftover_answers_by_type.transaction_type_id",
             "ref.leftover_answers_by_type.leftover_answer_id"],
            name="fk_paycheck_leftover_choices_answer", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["leftover_answer_id", "is_pooled"],
            ["ref.leftover_answers.id", "ref.leftover_answers.is_pooled"],
            name="fk_paycheck_leftover_choices_pooled_answer", ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        # Also the index a row's own choice is read by: it leads with the item.
        sa.UniqueConstraint(
            "transaction_template_id", "scenario_id", "pay_period_id",
            name="uq_paycheck_leftover_choices_item_paycheck",
        ),
        schema="budget",
    )
    op.create_index(
        "idx_paycheck_leftover_choices_period", "paycheck_leftover_choices",
        ["pay_period_id"], schema="budget",
    )
    op.create_index(
        "idx_paycheck_leftover_choices_scenario", "paycheck_leftover_choices",
        ["scenario_id"], schema="budget",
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
        "uq_leftover_answers_id_pooled", "leftover_answers",
        ["id", "is_pooled"], schema="ref",
    )
    _create_paycheck_leftover_choices()


def downgrade():
    """Refuse while any choice is held; else drop the table, then the superkey.

    Raises:
        RuntimeError: When any item holds a choice, naming each and its paycheck,
            and the statement that lists them.
    """
    held = op.get_bind().execute(sa.text(_HELD)).all()
    if held:
        named = ", ".join(f"{name} in {day}" for name, day in held)
        raise RuntimeError(
            f"Cannot downgrade past d4b7e1a90c36: {len(held)} choice(s) for one "
            f"paycheck's money left over are held ({named}), and the schema it "
            f"restores keeps none.  List them with:{_HELD}"
            f"The way back past them is restoring a dump taken before the first."
        )
    op.drop_table("paycheck_leftover_choices", schema="budget")
    op.drop_constraint(
        "uq_leftover_answers_id_pooled", "leftover_answers",
        schema="ref", type_="unique",
    )
