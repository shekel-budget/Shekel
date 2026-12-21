"""the balance a card payment came after

Revision ID: a7c4e9b2d6f1
Revises: b3d7f1a9c5e2
Create Date: 2026-12-21

Plan step **credit_card:CC-6**, its task plan#5093::

    budget.transfers    + after_balance_id INTEGER NULL
                        + fk_transfers_after_balance
                            (to_account_id, after_balance_id)
                            -> budget.account_anchor_history (account_id, id)
                        + idx_transfers_after_balance

Whether a payment is inside a balance typed for the card was worked out from two days,
and a balance closes its own day.  So a payment sent after the balance was typed, on the
same day, read as already in it: the card went on owing the money and the next payment
asked for it again.  The payment now names the last balance it is not in.

**No backfill.**  NULL is the rule every stored payment is read by today, so nothing
stored moves.  Which balance an old payment came after was never recorded, and its dates
cannot say.

**The downgrade** drops the column, and a payment that named a balance goes by its dates
again.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = 'a7c4e9b2d6f1'
down_revision = 'b3d7f1a9c5e2'
branch_labels = None
depends_on = None


def upgrade():
    """Add the balance a payment came after, held to the account the payment goes into."""
    op.add_column(
        'transfers', sa.Column('after_balance_id', sa.Integer(), nullable=True),
        schema='budget',
    )
    op.create_foreign_key(
        'fk_transfers_after_balance', 'transfers', 'account_anchor_history',
        ['to_account_id', 'after_balance_id'], ['account_id', 'id'],
        source_schema='budget', referent_schema='budget', ondelete='RESTRICT',
    )
    op.create_index(
        'idx_transfers_after_balance', 'transfers', ['after_balance_id'],
        schema='budget',
    )


def downgrade():
    """Drop the index, the key and the column."""
    op.drop_index(
        'idx_transfers_after_balance', table_name='transfers', schema='budget',
    )
    op.drop_constraint(
        'fk_transfers_after_balance', 'transfers', schema='budget',
        type_='foreignkey',
    )
    op.drop_column('transfers', 'after_balance_id', schema='budget')
