"""a card's spending is budgeted on checking: two keys move to the owner

**task#5051** under plan step **bank_import:X-hf** (card step#1242),
closing **finding#1511**.  A credit card's statement line is money on the
card and comes out of an envelope on Checking (design
``docs/design/credit_card_from_scratch.md`` 3.2).  Two keys said the envelope
and the statement are on ONE account, and refused both things a card's
statement has to store:

* ``fk_merchant_rules_template_account``: a merchant's standing answer on the
  card naming a recurring envelope on Checking;
* ``fk_statement_match_creations_transaction_account``: the record that an act
  on the card's statement made an envelope on Checking, which is what its undo
  takes back.

**What this does.**  Each key holds its row to the same OWNER instead:

* ``fk_merchant_rules_template_owner``, ``(template_id, user_id)`` onto the new
  superkey ``uq_transaction_templates_id_user``.  The rule already carries its
  owner.
* ``fk_statement_match_creations_transaction_owner``, ``(transaction_id,
  user_id)`` onto ``uq_transactions_id_user``.  The creation had no owner, so it
  gains ``user_id``: nullable, backfilled from its own act, checked, then NOT
  NULL, and held to its account's owner by
  ``fk_statement_match_creations_owner``.

Both cascade on delete, as the keys they replace did.  Another owner's envelope
stays unwritable.  A created PURCHASE keeps its key to the statement's account:
it is the money the bank showed.

**The two superkeys go with their last key.**
``uq_transaction_templates_id_account`` and ``uq_transactions_id_account``
existed only for the keys dropped here; ``id`` is each table's primary key, so
neither can reject a row.

**No row moves and no figure changes.**  Every stored rule and creation names an
envelope on its own account, whose owner is the same person.

**The downgrade REFUSES while a stored row needs the new keys**: a rule naming
an envelope on another account, or an act that made one there.  The old keys
cannot hold those rows, and dropping them would take away an answer the owner
gave, or leave an undo that no longer knows what it made.  Which one goes is the
owner's act, and the message says where to do it.

**Locking.**  Each ADD CONSTRAINT scans one small table once.  The backfill
rewrites each creation once.

Review: Josh, 2026-12-20 (asked whether to commit this change, its two keys
moved to the owner, its two superkeys dropped and its refusing downgrade:
"Approve both").

Revision ID: c6e1d4f8a27b
Revises: a7c3e15d9b42
Create Date: 2026-12-20 22:45:00.000000
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'c6e1d4f8a27b'
down_revision = 'a7c3e15d9b42'
branch_labels = None
depends_on = None

#: Every creation's owner, taken from the act it belongs to.  ``match_id`` is
#: NOT NULL with a key onto the act and the act's ``user_id`` is NOT NULL, so
#: every creation is reached and none is left NULL.
_BACKFILL_OWNER_SQL = (
    "UPDATE budget.statement_match_creations c "
    "   SET user_id = m.user_id "
    "  FROM budget.statement_matches m "
    " WHERE m.id = c.match_id"
)

_UNOWNED_SQL = (
    "SELECT count(*) FROM budget.statement_match_creations "
    "WHERE user_id IS NULL"
)

#: The rules ``fk_merchant_rules_template_account`` cannot hold.
_CROSS_ACCOUNT_RULES_SQL = (
    "SELECT count(*) FROM budget.merchant_rules r "
    "  JOIN budget.transaction_templates t ON t.id = r.template_id "
    " WHERE t.account_id <> r.account_id"
)

#: The creations ``fk_statement_match_creations_transaction_account`` cannot.
_CROSS_ACCOUNT_CREATIONS_SQL = (
    "SELECT count(*) FROM budget.statement_match_creations c "
    "  JOIN budget.transactions t ON t.id = c.transaction_id "
    " WHERE t.account_id <> c.account_id"
)


def _refuse_unowned_creations(bind: sa.Connection) -> None:
    """Refuse to set NOT NULL while a creation has no owner.

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: With the count and the diagnostic query.
    """
    count = bind.execute(sa.text(_UNOWNED_SQL)).scalar()
    if count:
        raise RuntimeError(
            f"{count} budget.statement_match_creations row(s) were left with "
            f"no owner by the backfill, so user_id cannot be NOT NULL.  "
            f"Diagnose with: {_UNOWNED_SQL}"
        )


def _refuse_rows_the_old_keys_cannot_hold(bind: sa.Connection) -> None:
    """Refuse the downgrade while an envelope sits off its statement's account.

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: With both counts, what to do about each, and the two
            diagnostic queries.
    """
    rules = bind.execute(sa.text(_CROSS_ACCOUNT_RULES_SQL)).scalar()
    creations = bind.execute(sa.text(_CROSS_ACCOUNT_CREATIONS_SQL)).scalar()
    if rules or creations:
        raise RuntimeError(
            f"{rules} merchant answer(s) name an envelope on another account "
            f"than their statement's, and {creations} statement match(es) made "
            f"an envelope on one; the keys this downgrade restores hold "
            f"neither.  In the app, on the card's own pages, change each such "
            f"merchant's answer and undo each such match, then downgrade.  "
            f"Diagnose with: {_CROSS_ACCOUNT_RULES_SQL}; "
            f"{_CROSS_ACCOUNT_CREATIONS_SQL}"
        )


def _key_the_rules_to_their_owner() -> None:
    """Hold a merchant rule's template to the rule's owner, not its account."""
    op.create_unique_constraint(
        'uq_transaction_templates_id_user', 'transaction_templates',
        ['id', 'user_id'], schema='budget',
    )
    op.drop_constraint(
        'fk_merchant_rules_template_account', 'merchant_rules',
        schema='budget', type_='foreignkey',
    )
    op.create_foreign_key(
        'fk_merchant_rules_template_owner',
        'merchant_rules', 'transaction_templates',
        ['template_id', 'user_id'], ['id', 'user_id'],
        source_schema='budget', referent_schema='budget',
        ondelete='CASCADE',
    )
    op.drop_constraint(
        'uq_transaction_templates_id_account', 'transaction_templates',
        schema='budget', type_='unique',
    )


def _key_the_creations_to_their_owner() -> None:
    """Give a creation its owner and hold the row it made to that owner."""
    bind = op.get_bind()
    # NULLABLE first: a NOT NULL column with no default cannot be added to a
    # populated table at all.
    op.add_column(
        'statement_match_creations',
        sa.Column('user_id', sa.Integer(), nullable=True),
        schema='budget',
    )
    op.execute(_BACKFILL_OWNER_SQL)
    _refuse_unowned_creations(bind)
    op.alter_column(
        'statement_match_creations', 'user_id',
        existing_type=sa.Integer(), nullable=False, schema='budget',
    )
    op.create_foreign_key(
        'fk_statement_match_creations_owner',
        'statement_match_creations', 'accounts',
        ['account_id', 'user_id'], ['id', 'user_id'],
        source_schema='budget', referent_schema='budget',
        ondelete='CASCADE',
    )
    op.drop_constraint(
        'fk_statement_match_creations_transaction_account',
        'statement_match_creations', schema='budget', type_='foreignkey',
    )
    op.create_foreign_key(
        'fk_statement_match_creations_transaction_owner',
        'statement_match_creations', 'transactions',
        ['transaction_id', 'user_id'], ['id', 'user_id'],
        source_schema='budget', referent_schema='budget',
        ondelete='CASCADE',
    )
    op.drop_constraint(
        'uq_transactions_id_account', 'transactions',
        schema='budget', type_='unique',
    )


def upgrade():
    """Move both keys from the statement's account to its owner."""
    _key_the_rules_to_their_owner()
    _key_the_creations_to_their_owner()


def downgrade():
    """Put both keys back on the account, refusing while a row needs the owner.

    Raises:
        RuntimeError: While a rule or a creation names an envelope on another
            account than its statement's.
    """
    _refuse_rows_the_old_keys_cannot_hold(op.get_bind())
    op.create_unique_constraint(
        'uq_transactions_id_account', 'transactions',
        ['id', 'account_id'], schema='budget',
    )
    op.drop_constraint(
        'fk_statement_match_creations_transaction_owner',
        'statement_match_creations', schema='budget', type_='foreignkey',
    )
    op.create_foreign_key(
        'fk_statement_match_creations_transaction_account',
        'statement_match_creations', 'transactions',
        ['transaction_id', 'account_id'], ['id', 'account_id'],
        source_schema='budget', referent_schema='budget',
        ondelete='CASCADE',
    )
    op.drop_constraint(
        'fk_statement_match_creations_owner', 'statement_match_creations',
        schema='budget', type_='foreignkey',
    )
    op.drop_column('statement_match_creations', 'user_id', schema='budget')
    op.create_unique_constraint(
        'uq_transaction_templates_id_account', 'transaction_templates',
        ['id', 'account_id'], schema='budget',
    )
    op.drop_constraint(
        'fk_merchant_rules_template_owner', 'merchant_rules',
        schema='budget', type_='foreignkey',
    )
    op.create_foreign_key(
        'fk_merchant_rules_template_account',
        'merchant_rules', 'transaction_templates',
        ['template_id', 'account_id'], ['id', 'account_id'],
        source_schema='budget', referent_schema='budget',
        ondelete='CASCADE',
    )
    op.drop_constraint(
        'uq_transaction_templates_id_user', 'transaction_templates',
        schema='budget', type_='unique',
    )
