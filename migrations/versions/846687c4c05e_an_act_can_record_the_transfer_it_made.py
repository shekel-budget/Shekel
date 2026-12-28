"""an act can record the transfer it made: a third subject for its creations

**task#5267** under card **step#5047** (the Transfer button, ruling#5048).  A
press of TRANSFER on a bank line makes a one-time transfer and matches the line
to it in one act, and an undo of that act has to know the transfer is one the
act made (the card's item 6, settled by its root-cause check of 2026-12-21).
``budget.statement_match_creations`` is that record, and until now it could
name a budget row or a purchase and nothing else.

**What this does.**

* ``uq_transfers_id_user``: a superkey ``(id, user_id)`` on
  ``budget.transfers``, the construction ``uq_transactions_id_user`` has.  It
  constrains nothing, ``id`` being the primary key: PostgreSQL requires a
  UNIQUE over exactly the referenced columns before a composite key may target
  them.
* ``statement_match_creations.transfer_id``, nullable, the third arm of the
  exclusive arc: no existing creation names a transfer, so every row is NULL in
  it and no backfill is owed.
* ``fk_statement_match_creations_transfer_owner``: ``(transfer_id, user_id)``
  onto that superkey, so a created transfer is the act's owner's, as
  ``fk_statement_match_creations_transaction_owner`` holds a created row.
  ``ON DELETE CASCADE``, as its two siblings: a transfer the owner deletes takes
  the record of who made it with it.
* ``ck_statement_match_creations_one_subject`` counts three columns rather than
  two: still exactly one subject per record.
* ``uq_statement_match_creations_transfer``: a transfer is made by at most one
  act, partial on ``transfer_id IS NOT NULL`` as the other two are.

**No row moves and no figure changes.**  Every stored creation names a row or a
purchase, and the widened CHECK holds every row the narrow one did.

**The downgrade REFUSES while a creation names a transfer.**  The two-column
CHECK it restores cannot hold one, and dropping the record would leave an undo
that no longer knows the act made that transfer.  Undoing the match is the
owner's act, on the account's Reconcile page, and the message says so.

**Locking.**  Each ADD CONSTRAINT scans one table once; the new column takes no
default, so adding it rewrites nothing.

Review: Josh, 2026-12-21 (asked whether to commit this change, its column,
key, superkey, widened CHECK, index and refusing downgrade: "Approve").

Revision ID: 846687c4c05e
Revises: 0def88754ef5
Create Date: 2026-12-21 16:31:40.000000
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = '846687c4c05e'
down_revision = '0def88754ef5'
branch_labels = None
depends_on = None

_CHECK = 'ck_statement_match_creations_one_subject'

#: The exclusive arc before and after: exactly one subject per record.
_TWO_SUBJECTS = (
    "(transaction_id IS NOT NULL)::int "
    "+ (transaction_entry_id IS NOT NULL)::int = 1"
)
_THREE_SUBJECTS = (
    "(transaction_id IS NOT NULL)::int "
    "+ (transaction_entry_id IS NOT NULL)::int "
    "+ (transfer_id IS NOT NULL)::int = 1"
)

#: The creations the two-subject CHECK cannot hold.
_TRANSFER_CREATIONS_SQL = (
    "SELECT count(*) FROM budget.statement_match_creations "
    "WHERE transfer_id IS NOT NULL"
)


def _refuse_transfer_creations(bind: sa.Connection) -> None:
    """Refuse the downgrade while an act's record names a transfer it made.

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: With the count, what to do about it, and the
            diagnostic query.
    """
    count = bind.execute(sa.text(_TRANSFER_CREATIONS_SQL)).scalar()
    if count:
        raise RuntimeError(
            f"{count} statement match(es) made a transfer, which the record "
            f"this downgrade restores cannot name.  In the app, on each "
            f"account's Reconcile page, undo each match its Transfer button "
            f"made, then downgrade.  Diagnose with: {_TRANSFER_CREATIONS_SQL}"
        )


def upgrade():
    """Let a creation record name a transfer, held to the act's owner."""
    op.create_unique_constraint(
        'uq_transfers_id_user', 'transfers', ['id', 'user_id'],
        schema='budget',
    )
    op.add_column(
        'statement_match_creations',
        sa.Column('transfer_id', sa.Integer(), nullable=True),
        schema='budget',
    )
    op.create_foreign_key(
        'fk_statement_match_creations_transfer_owner',
        'statement_match_creations', 'transfers',
        ['transfer_id', 'user_id'], ['id', 'user_id'],
        source_schema='budget', referent_schema='budget',
        ondelete='CASCADE',
    )
    op.drop_constraint(
        _CHECK, 'statement_match_creations', schema='budget', type_='check',
    )
    op.create_check_constraint(
        _CHECK, 'statement_match_creations', _THREE_SUBJECTS, schema='budget',
    )
    op.create_index(
        'uq_statement_match_creations_transfer',
        'statement_match_creations', ['transfer_id'],
        unique=True, schema='budget',
        postgresql_where=sa.text('transfer_id IS NOT NULL'),
    )


def downgrade():
    """Take the transfer arm away, refusing while a record uses it.

    Raises:
        RuntimeError: While a creation names a transfer.
    """
    _refuse_transfer_creations(op.get_bind())
    op.drop_index(
        'uq_statement_match_creations_transfer',
        table_name='statement_match_creations', schema='budget',
    )
    op.drop_constraint(
        _CHECK, 'statement_match_creations', schema='budget', type_='check',
    )
    op.create_check_constraint(
        _CHECK, 'statement_match_creations', _TWO_SUBJECTS, schema='budget',
    )
    op.drop_constraint(
        'fk_statement_match_creations_transfer_owner',
        'statement_match_creations', schema='budget', type_='foreignkey',
    )
    op.drop_column('statement_match_creations', 'transfer_id', schema='budget')
    op.drop_constraint(
        'uq_transfers_id_user', 'transfers', schema='budget', type_='unique',
    )
