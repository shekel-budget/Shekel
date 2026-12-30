"""one recurring expense may take a paycheck's one-time expenses, and each says if it does

Revision ID: a7c4e19d5b26
Revises: a27c4e9b1f83
Create Date: 2026-12-29

step#6129, task#7576 (ruling#7565, ruling#7566, and the card's decisions)::

    ref.one_time_answers            NEW, seeded (three rows)
    budget.transaction_templates    + takes_one_time_expenses, false on every item
    budget.transactions             + one_time_answer_id
                                    + comes_out_of_period_id

**Why.**  The look ahead plans nothing for spending nobody has typed yet, so later balances
come out too high.  An owner may set money aside for it in every paycheck, his Unplanned
expense, and his one-time expenses come out of that money.  What is stored is which item
that is, whether each one-time expense takes from it, and, for one still unpaid when its
paycheck ended, the paycheck it still takes from.

**No figure moves**: no item takes one-time expenses until an owner makes one that does.

**What the expenses there are now say** (:data:`_ANSWERS`), as one typed today would: on top
of the paycheck's Unplanned money where the row was made before that paycheck's first day,
by the owner's clock, else out of it.  ``created_at`` is the one record of when a row was
typed, and an import wrote some later than that, which can only give the usual answer.  A
repeating item's row, income and a card's own item say nothing.  A row that moved on from an
ended paycheck says the one it is in: which one it left is on no row, and no paycheck ended
before today holds an Unplanned expense for it to take from.

**The downgrade** drops all of it.  An item that took one-time expenses goes on as the plain
recurring expense it also is, at its whole amount, and what each expense had said is lost
with the column, though each row's last state stays in ``system.audit_log``.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "a7c4e19d5b26"
# ``dev``'s newest when this was written, 2026-12-29 (one head).  Another lane landing a
# revision first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses:
# re-point this at the measured head as the last edit before the pull request.
down_revision = "a27c4e9b1f83"
branch_labels = None
depends_on = None


#: The catalogue's rows, identical to ``app/ref_seeds.py``'s and to
#: :class:`app.enums.OneTimeAnswerEnum`'s values.  Seeded here so ``ref_cache`` resolves the
#: enum after a bare ``flask db upgrade``, and because the statement below reads them.
_SEED_ANSWERS = """
INSERT INTO ref.one_time_answers (name) VALUES
    ('comes_out'),
    ('on_top'),
    ('left_out')
"""

#: What each one-time expense there is says of its paycheck's Unplanned money.
_ANSWERS = """
UPDATE budget.transactions AS expense
SET one_time_answer_id = answer.id
FROM ref.one_time_answers AS answer,
     ref.transaction_types AS kind,
     budget.pay_periods AS paycheck
WHERE kind.id = expense.transaction_type_id
  AND kind.name = 'Expense'
  AND paycheck.id = expense.pay_period_id
  AND answer.name = CASE
      WHEN (expense.created_at AT TIME ZONE 'America/New_York')::date < paycheck.start_date
      THEN 'on_top' ELSE 'comes_out'
  END
  AND NOT EXISTS (
      SELECT 1 FROM budget.recurrence_rules AS schedule
      WHERE schedule.transaction_template_id = expense.template_id
  )
  AND NOT EXISTS (
      SELECT 1 FROM budget.card_items AS own
      WHERE own.transaction_template_id = expense.template_id
  )
"""


def upgrade():
    """Create the answers, add the three facts, and answer for the expenses there are."""
    op.create_table(
        "one_time_answers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        schema="ref",
    )
    op.execute(_SEED_ANSWERS)

    op.add_column(
        "transaction_templates",
        sa.Column(
            "takes_one_time_expenses", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        schema="budget",
    )
    op.create_index(
        "uq_transaction_templates_one_takes_one_time_expenses",
        "transaction_templates", ["user_id"], unique=True, schema="budget",
        postgresql_where=sa.text("takes_one_time_expenses AND archived_on IS NULL"),
    )

    op.add_column(
        "transactions",
        sa.Column("one_time_answer_id", sa.Integer(), nullable=True),
        schema="budget",
    )
    op.add_column(
        "transactions",
        sa.Column("comes_out_of_period_id", sa.Integer(), nullable=True),
        schema="budget",
    )
    op.execute(_ANSWERS)
    op.create_foreign_key(
        "fk_transactions_one_time_answer", "transactions", "one_time_answers",
        ["one_time_answer_id"], ["id"],
        source_schema="budget", referent_schema="ref", ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_transactions_comes_out_of_period", "transactions", "pay_periods",
        ["comes_out_of_period_id", "user_id"], ["id", "user_id"],
        source_schema="budget", referent_schema="budget",
        ondelete="SET NULL (comes_out_of_period_id)",
    )
    op.create_check_constraint(
        "ck_transactions_comes_out_of_needs_an_answer", "transactions",
        "comes_out_of_period_id IS NULL OR one_time_answer_id IS NOT NULL",
        schema="budget",
    )
    op.create_index(
        "idx_transactions_comes_out_of_period",
        "transactions", ["comes_out_of_period_id"], schema="budget",
        postgresql_where=sa.text("comes_out_of_period_id IS NOT NULL"),
    )


def downgrade():
    """Drop the three facts and the answers' catalogue."""
    op.drop_index(
        "idx_transactions_comes_out_of_period", "transactions", schema="budget",
    )
    op.drop_constraint(
        "ck_transactions_comes_out_of_needs_an_answer", "transactions",
        schema="budget", type_="check",
    )
    op.drop_constraint(
        "fk_transactions_comes_out_of_period", "transactions",
        schema="budget", type_="foreignkey",
    )
    op.drop_constraint(
        "fk_transactions_one_time_answer", "transactions",
        schema="budget", type_="foreignkey",
    )
    op.drop_column("transactions", "comes_out_of_period_id", schema="budget")
    op.drop_column("transactions", "one_time_answer_id", schema="budget")
    op.drop_index(
        "uq_transaction_templates_one_takes_one_time_expenses",
        "transaction_templates", schema="budget",
    )
    op.drop_column("transaction_templates", "takes_one_time_expenses", schema="budget")
    op.drop_table("one_time_answers", schema="ref")
