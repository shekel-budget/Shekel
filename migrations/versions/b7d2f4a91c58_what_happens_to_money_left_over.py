"""each expense says what happens to money left over, in place of the envelope yes or no

Revision ID: b7d2f4a91c58
Revises: a3e58c0d7b16
Create Date: 2026-12-24
Review: Josh, 2026-12-24 (ruling#6646, "6A": the stored "Track individual
purchases" yes or no may be deleted from production once each item has its new
setting.  Destructive: one column dropped)

step#6530, task#6652; ``docs/design/envelopes.md`` sections 2, 3 and 10::

    ref.leftover_answers                 NEW, seeded (three rows)
    ref.leftover_answers_by_type         NEW, seeded (four rows)
    budget.transaction_templates         + leftover_answer_id, NOT NULL
                                         - is_envelope

**Why.**  ``is_envelope`` said whether an expense takes purchases, and Carry
Forward read it as the answer to another question: what the owner wants done
with money left over.  The answer is stored now, and whether an expense takes
purchases is read off it (``leftover_answers.is_pooled``).

**The starting values** are the owner's (ruling#6448): the envelopes named Gas
and Groceries go back to checking, every other envelope carries over, and
everything else is unpaid until paid.  An envelope that is not an expense
becomes unpaid until paid, the one answer its type may have: no form ever let
one be made.  **No figure moves**: an answer is pooled exactly where
``is_envelope`` was true, and nothing reads which pooled answer it is yet.

**Only an expense may go back or carry over, and the database holds it**
(step#6530's Decision): ``ref.leftover_answers_by_type`` lists the pairs, and a
definition's type and answer are one key onto it.

**No default**, so every writer of a definition states the answer (step#6530's
Decision).  The column is added nullable, filled, counted, then made NOT NULL.

**The downgrade** rebuilds the yes or no from ``is_pooled``.  Which envelopes
went back and which carried over is lost with the column, though each row's
last state stays in ``system.audit_log``.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = "b7d2f4a91c58"
# ``dev``'s newest when this was written, 2026-12-24 (one head).  Another lane
# landing a revision first makes two heads, which git merges cleanly and
# ``flask db upgrade`` refuses: re-point this at the measured head as the last
# edit before the pull request.
down_revision = "a3e58c0d7b16"
branch_labels = None
depends_on = None


#: The catalogue's rows, identical to ``app/ref_seeds.py``'s and to
#: :class:`app.enums.LeftoverAnswerEnum`'s values.  Seeded here so
#: ``ref_cache.init()`` resolves the enum after a bare ``flask db upgrade``,
#: and because the backfill below reads them.
_SEED_ANSWERS = """
INSERT INTO ref.leftover_answers (name, is_pooled) VALUES
    ('Back to checking', true),
    ('Carries over', true),
    ('Unpaid until paid', false)
"""

#: Which answers each type may have: an expense any, income the one.
_SEED_PAIRS = """
INSERT INTO ref.leftover_answers_by_type (transaction_type_id, leftover_answer_id)
SELECT t.id, a.id
FROM ref.transaction_types t CROSS JOIN ref.leftover_answers a
WHERE t.name = 'Expense' OR NOT a.is_pooled
"""

#: The owner's starting values (ruling#6448).
_BACKFILL = """
UPDATE budget.transaction_templates d
SET leftover_answer_id = a.id
FROM ref.leftover_answers a, ref.transaction_types t
WHERE t.id = d.transaction_type_id
  AND a.name = CASE
      WHEN NOT d.is_envelope OR t.name <> 'Expense' THEN 'Unpaid until paid'
      WHEN d.name IN ('Gas', 'Groceries') THEN 'Back to checking'
      ELSE 'Carries over'
  END
"""

_LEFT_UNSTATED = """
SELECT id, name FROM budget.transaction_templates
WHERE leftover_answer_id IS NULL ORDER BY id
"""

_REBUILD_YES_OR_NO = """
UPDATE budget.transaction_templates d
SET is_envelope = a.is_pooled
FROM ref.leftover_answers a
WHERE a.id = d.leftover_answer_id
"""


def _create_the_answers() -> None:
    """Create and seed the two catalogues.

    ``ref.leftover_answers``' single-column keys take PostgreSQL's generated
    names, the exemption every ``ref`` lookup table has.
    """
    op.create_table(
        "leftover_answers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.Column("is_pooled", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        schema="ref",
    )
    op.execute(_SEED_ANSWERS)
    op.create_table(
        "leftover_answers_by_type",
        sa.Column("transaction_type_id", sa.Integer(), nullable=False),
        sa.Column("leftover_answer_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint(
            "transaction_type_id", "leftover_answer_id",
            name="pk_leftover_answers_by_type",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_type_id"], ["ref.transaction_types.id"],
            name="fk_leftover_answers_by_type_type", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["leftover_answer_id"], ["ref.leftover_answers.id"],
            name="fk_leftover_answers_by_type_answer", ondelete="RESTRICT",
        ),
        schema="ref",
    )
    op.execute(_SEED_PAIRS)


def upgrade():
    """Give every definition its answer, then drop the yes or no it replaces.

    Raises:
        RuntimeError: When a definition is left with no answer, naming it.
    """
    _create_the_answers()
    op.add_column(
        "transaction_templates",
        sa.Column("leftover_answer_id", sa.Integer(), nullable=True),
        schema="budget",
    )
    op.execute(_BACKFILL)
    unstated = op.get_bind().execute(sa.text(_LEFT_UNSTATED)).all()
    if unstated:
        raise RuntimeError(
            "These definitions were left with no answer for money left over: "
            f"{[tuple(row) for row in unstated]}.  Read them with:{_LEFT_UNSTATED}"
        )
    op.alter_column(
        "transaction_templates", "leftover_answer_id",
        existing_type=sa.Integer(), nullable=False, schema="budget",
    )
    op.create_foreign_key(
        "fk_transaction_templates_leftover_answer",
        "transaction_templates", "leftover_answers_by_type",
        ["transaction_type_id", "leftover_answer_id"],
        ["transaction_type_id", "leftover_answer_id"],
        source_schema="budget", referent_schema="ref", ondelete="RESTRICT",
    )
    op.drop_column("transaction_templates", "is_envelope", schema="budget")


def downgrade():
    """Rebuild the yes or no from the answer, then drop the answer."""
    op.add_column(
        "transaction_templates",
        sa.Column(
            "is_envelope", sa.Boolean(), nullable=False,
            server_default=sa.text("false"),
        ),
        schema="budget",
    )
    op.execute(_REBUILD_YES_OR_NO)
    op.drop_constraint(
        "fk_transaction_templates_leftover_answer", "transaction_templates",
        schema="budget", type_="foreignkey",
    )
    op.drop_column("transaction_templates", "leftover_answer_id", schema="budget")
    op.drop_table("leftover_answers_by_type", schema="ref")
    op.drop_table("leftover_answers", schema="ref")
