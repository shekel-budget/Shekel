"""a card owns one cash back item

Revision ID: b5c8e2d7f914
Revises: 3141e81d0aae
Create Date: 2026-12-21

step#1038, task#5575; **ruling#5568** ("The card owns one 'Cash back' item,
and every redemption is an entry under it")::

    budget.transaction_templates          + uq_transaction_templates_id_account
    budget.card_cash_back_items           NEW, EMPTY, audited
    budget.check_cash_back_card_revolves(integer)
    budget.cash_back_card_revolves()      NEW, three attachments

**The row names the card's Cash back item**: the definition every redemption
on the card is an entry under, so an entry is a redemption by its row's
definition's id and never by a name.  One per card
(``uq_card_cash_back_items_card_account_id``); the definition's unique key
(``uq_card_cash_back_items_transaction_template_id``) is the index a lookup by
definition reads.

**The card is named once.**  ``card_account_id`` is held equal to the
definition's ``account_id`` by ``fk_card_cash_back_items_definition``, a
composite key onto the new ``uq_transaction_templates_id_account`` superkey.
The superkey is unique by construction (``id`` is the key), so it cannot fail
on any database and changes no row; it is the transaction twin of
``uq_transfer_templates_id_to_account``.  The owner key
``fk_card_cash_back_items_owner`` is ``pay_calendar:C13-c``'s shape, onto
``uq_accounts_id_user``.  Both cascade: the row goes with its card and with its
definition.

**Only a credit card can hold one**: :mod:`app.card_only_infrastructure`'s
Cash back rule (``CASH_BACK_RULE``), attached to the new table and
``budget.accounts`` (deferred) and ``ref.account_types`` (at the end of its
statement), the backstop behind the doors' refusals.

**No figure moves.**  The table is created EMPTY and this revision puts no row
in it.  The next one, ``d98d419b349b``, does: it makes the item of each card
whose recorded cash back it moves under one.

**The audit trigger** ``audit_card_cash_back_items`` is attached here, the
``97f92340fffc`` shape; ``AUDITED_TABLES`` carries the matching row.

**One import from ``app``**: :mod:`app.card_only_infrastructure`, so the
trigger's SQL has ONE home shared with ``scripts/init_database.py`` and the
test template -- the construction ``d1f4a7c2b8e5`` uses for the payment's
rule.

**The downgrade drops the rule, the table and the superkey, and REFUSES,
naming the cards, while any card holds a Cash back item.**  The schema it
restores has no place for which definition is a card's Cash back item, so
dropping a row would lose that fact while its redemptions stay behind as rows
of a definition nothing names.  With the refusal, the downgrade drops only
what the upgrade made empty, so it loses no stated fact: no ``Review:`` line
is owed.
"""
from alembic import op
import sqlalchemy as sa

from app.card_only_infrastructure import (
    CASH_BACK_RULE,
    apply_card_only_rule,
    remove_card_only_rule,
)


# Revision identifiers, used by Alembic.
revision = 'b5c8e2d7f914'
# The head of ``card/1038`` at authoring, 2026-12-21 (one head).  Another
# lane landing a revision first makes two heads, which git merges cleanly and
# ``flask db upgrade`` refuses: re-point this at the measured head as the last
# edit before the pull request.
down_revision = '3141e81d0aae'
branch_labels = None
depends_on = None


#: The table gaining an audit trigger here (see the docstring).
_AUDITED_NEW_TABLE = "card_cash_back_items"


def _create_card_cash_back_items() -> None:
    """Create ``budget.card_cash_back_items`` with its four keys and its audit trigger."""
    op.create_table(
        'card_cash_back_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('card_account_id', sa.Integer(), nullable=False),
        sa.Column('transaction_template_id', sa.Integer(), nullable=False),
        # The mixin-carried columns render after the model's own; order is
        # load-bearing nowhere (``app/models/mixins.py``).
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True),
            server_default=sa.text('now()'), nullable=False,
        ),
        sa.Column(
            'updated_at', sa.DateTime(timezone=True),
            server_default=sa.text('now()'), nullable=False,
        ),
        # The mixin's single-column owner key, convention-named by
        # PostgreSQL as ``card_payment_settings``' is.
        sa.ForeignKeyConstraint(
            ['user_id'], ['auth.users.id'], ondelete='CASCADE',
        ),
        # The definition and the card it is on, in one key.
        sa.ForeignKeyConstraint(
            ['transaction_template_id', 'card_account_id'],
            ['budget.transaction_templates.id',
             'budget.transaction_templates.account_id'],
            name='fk_card_cash_back_items_definition', ondelete='CASCADE',
        ),
        # The row's owner is its card's.
        sa.ForeignKeyConstraint(
            ['card_account_id', 'user_id'],
            ['budget.accounts.id', 'budget.accounts.user_id'],
            name='fk_card_cash_back_items_owner', ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'card_account_id', name='uq_card_cash_back_items_card_account_id',
        ),
        sa.UniqueConstraint(
            'transaction_template_id',
            name='uq_card_cash_back_items_transaction_template_id',
        ),
        schema='budget',
    )
    # Trigger name ``audit_<table>`` matches the convention the entrypoint
    # trigger-count health check enumerates (``tgname LIKE 'audit_%'``).  The
    # shared ``system.audit_trigger_func`` already exists.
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
    """Create the superkey, the table and its rule.

    Order is load-bearing: the table's definition key needs the superkey,
    and the trigger needs all three tables it attaches to.
    """
    op.create_unique_constraint(
        'uq_transaction_templates_id_account', 'transaction_templates',
        ['id', 'account_id'], schema='budget',
    )
    _create_card_cash_back_items()
    apply_card_only_rule(op.execute, CASH_BACK_RULE)


def downgrade():
    """Refuse while any card holds an item; else drop the rule, the table and the superkey.

    The table's audit trigger and its own constraints go with it; the
    superkey can go only once the key onto it has.

    Raises:
        RuntimeError: When any card holds a Cash back item, naming each card
            and its definition, and the statement that lists them.
    """
    held = op.get_bind().execute(sa.text(
        "SELECT card_account_id, transaction_template_id "
        "FROM budget.card_cash_back_items ORDER BY card_account_id"
    )).all()
    if held:
        named = ", ".join(
            f"card {card} (definition {definition})"
            for card, definition in held
        )
        raise RuntimeError(
            f"Cannot downgrade past b5c8e2d7f914: {len(held)} card(s) hold a "
            f"Cash back item ({named}), and the schema it restores has no "
            f"place for which definition is a card's Cash back item.  List "
            f"them with: SELECT card_account_id, transaction_template_id FROM "
            f"budget.card_cash_back_items;  The way back past a held item is "
            f"restoring a dump taken at or before 3141e81d0aae."
        )
    remove_card_only_rule(op.execute, CASH_BACK_RULE)
    op.drop_table('card_cash_back_items', schema='budget')
    op.drop_constraint(
        'uq_transaction_templates_id_account', 'transaction_templates',
        schema='budget', type_='unique',
    )
