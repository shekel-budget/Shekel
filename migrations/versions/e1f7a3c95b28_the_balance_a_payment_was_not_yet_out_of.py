"""the balance a payment was not yet out of

Revision ID: e1f7a3c95b28
Revises: d4b7e1a90c36
Create Date: 2026-12-24

step#6528, task#6765 (**ruling#6763**)::

    budget.transaction_entries
        + after_balance_id INTEGER NULL
        + fk_transaction_entries_after_balance
            (account_id, after_balance_id) -> budget.account_anchor_history (account_id, id)
        + idx_transaction_entries_after_balance
        + ck_transaction_entries_after_balance_paying_side
            after_balance_id IS NULL OR expense_transfer_id IS NOT NULL
        + ck_transaction_entries_after_balance_not_shown
            after_balance_id <> reconciled_by_id

A card's website drops as soon as a payment is sent, and the paying account's bank can take
the money days later.  A balance typed for that account in between still held the money, and a
balance closes its own day, so no day can say so.  The payment's record on that account now
names the last such balance.

**No backfill.**  NULL is the rule every stored payment is read by today, so nothing stored
moves.  Whether a bank had taken an old payment by a balance was never recorded.

**The downgrade** drops the column, and a payment that named a balance goes by its day again.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = 'e1f7a3c95b28'
down_revision = 'd4b7e1a90c36'
branch_labels = None
depends_on = None


def upgrade():
    """Add the balance a paying side's money was not yet out of, held to its account."""
    op.add_column(
        'transaction_entries', sa.Column('after_balance_id', sa.Integer(), nullable=True),
        schema='budget',
    )
    op.create_foreign_key(
        'fk_transaction_entries_after_balance',
        'transaction_entries', 'account_anchor_history',
        ['account_id', 'after_balance_id'], ['account_id', 'id'],
        source_schema='budget', referent_schema='budget', ondelete='RESTRICT',
    )
    op.create_index(
        'idx_transaction_entries_after_balance', 'transaction_entries',
        ['after_balance_id'], schema='budget',
    )
    op.create_check_constraint(
        'ck_transaction_entries_after_balance_paying_side', 'transaction_entries',
        'after_balance_id IS NULL OR expense_transfer_id IS NOT NULL', schema='budget',
    )
    op.create_check_constraint(
        'ck_transaction_entries_after_balance_not_shown', 'transaction_entries',
        'after_balance_id <> reconciled_by_id', schema='budget',
    )


def downgrade():
    """Drop the checks, the index, the key and the column."""
    for check in (
        'ck_transaction_entries_after_balance_not_shown',
        'ck_transaction_entries_after_balance_paying_side',
    ):
        op.drop_constraint(
            check, 'transaction_entries', schema='budget', type_='check',
        )
    op.drop_index(
        'idx_transaction_entries_after_balance', table_name='transaction_entries',
        schema='budget',
    )
    op.drop_constraint(
        'fk_transaction_entries_after_balance', 'transaction_entries', schema='budget',
        type_='foreignkey',
    )
    op.drop_column('transaction_entries', 'after_balance_id', schema='budget')
