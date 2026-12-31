"""an item can be a tax return's refund, or the tax owed on it

Revision ID: e5b7c2d94a18
Revises: c7d41f0a9b36
Create Date: 2026-12-30

step#7648, task#7777 (the card's decisions)::

    ref.tax_return_kinds            NEW, seeded (two rows)
    budget.transaction_templates    + tax_return_kind_id, NULL on every item

**Why.**  The Taxes tab works out each year's refund and nothing counted it in checking's later
balances.  An owner may have it stand in his plan, as an item whose amount is that year's figure
and never a typed one, so what is stored is which return the item's money comes from.

**No figure moves**: every item there is names no return, and an item that names one is made
only when an owner asks for it.

**The downgrade** drops both, and an item that named a return goes on as the plain yearly item it
also is, at $0.00 (:data:`_PRICE_AT_NOTHING`): what the application counted for a refund before
this.  It states no price while it names one, and an item with neither has no amount, which
takes down every page that adds its rows up.  What was recorded of a refund stays with its row.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "e5b7c2d94a18"
# ``dev``'s newest when this was written, 2026-12-30 (one head).  Another lane landing a
# revision first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses:
# re-point this at the measured head as the last edit before the pull request.
down_revision = "c7d41f0a9b36"
branch_labels = None
depends_on = None


#: The catalogue's rows, identical to ``app/ref_seeds.py``'s and to
#: :class:`app.enums.TaxReturnKindEnum`'s values.  Seeded here so ``ref_cache`` resolves the
#: enum after a bare ``flask db upgrade``.
_SEED_KINDS = """
INSERT INTO ref.tax_return_kinds (name) VALUES
    ('federal'),
    ('state')
"""

#: The first price of each item the way down leaves without its return: no date, as every first
#: price, in the first series.  An item that names a return never holds one of its own.
_PRICE_AT_NOTHING = """
INSERT INTO budget.template_amount_versions (transaction_template_id, series_number, amount)
SELECT id, 1, 0.00 FROM budget.transaction_templates WHERE tax_return_kind_id IS NOT NULL
"""

_INDEX = "uq_transaction_templates_one_live_item_of_a_tax_return"
_KEY = "fk_transaction_templates_tax_return_kind"


def upgrade():
    """Create the returns' catalogue and let an item name one."""
    op.create_table(
        "tax_return_kinds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        schema="ref",
    )
    op.execute(_SEED_KINDS)
    op.add_column(
        "transaction_templates",
        sa.Column("tax_return_kind_id", sa.Integer(), nullable=True),
        schema="budget",
    )
    op.create_foreign_key(
        _KEY, "transaction_templates", "tax_return_kinds",
        ["tax_return_kind_id"], ["id"],
        source_schema="budget", referent_schema="ref", ondelete="RESTRICT",
    )
    op.create_index(
        _INDEX, "transaction_templates",
        ["user_id", "tax_return_kind_id", "transaction_type_id"],
        unique=True, schema="budget",
        postgresql_where=sa.text("tax_return_kind_id IS NOT NULL AND archived_on IS NULL"),
    )


def downgrade():
    """Leave each item that named a return at $0.00, then drop the column and the catalogue."""
    op.execute(_PRICE_AT_NOTHING)
    op.drop_index(_INDEX, "transaction_templates", schema="budget")
    op.drop_constraint(_KEY, "transaction_templates", schema="budget", type_="foreignkey")
    op.drop_column("transaction_templates", "tax_return_kind_id", schema="budget")
    op.drop_table("tax_return_kinds", schema="ref")
