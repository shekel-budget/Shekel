"""A card owns its interest and its fees: budget.card_cash_back_items becomes budget.card_items

step#1247, task#6696, **ruling#6719** ("One table and one set of rules for all
three").  A card's cash back has had an item of its own since step#1038: the
definition each redemption is an entry under.  Its interest and its fees each
get one too, told from it by a kind::

    ref.card_item_kinds                   NEW, seeded (three rows)
    budget.card_cash_back_items           RENAMED budget.card_items
      + kind_id                           NOT NULL, every row Cash back
      uq (card_account_id)                becomes uq (card_account_id, kind_id)
    budget.check_cash_back_card_revolves(integer)
    budget.cash_back_card_revolves()      DROPPED, with their three attachments
    budget.check_card_item_card_revolves(integer)
    budget.card_item_card_revolves()      NEW, three attachments

**What moves.**

* The table and all that carries its name: its primary key, its three foreign
  keys, its definition key, its sequence and its audit trigger.  A trigger
  stays on a renamed table under its old name, and the deploy's census counts
  by name, so it is dropped and created.  ``system.audit_log`` keeps its past
  rows under ``card_cash_back_items``: a history is not rewritten.
* ``kind_id`` -- which of the card's items the definition is.  NOT NULL, in the
  three steps a populated table takes.  The table held Cash back items alone,
  so every row's kind is Cash back, and that is exact.
* The one-per-card key becomes one of each kind per card.
* The rule that only a credit card holds one
  (:mod:`app.card_only_infrastructure`): its functions name the table, so
  ``CASH_BACK_RULE`` goes and ``CARD_ITEM_RULE`` takes its place.

**No row of the owner's is added or removed and no figure moves.**  Every Cash
back item, its key, its definition and its entries are what they were; giving
each its kind adds one line to ``system.audit_log``, as any change to it does.
No card gets an Interest or a Fees item here: the app makes each the first time
a charge is recorded under it.

``ref.card_item_kinds`` is a read-only seed catalogue and is not audited, as
``ref.card_payment_modes`` is not.

**The downgrade REFUSES, naming the cards, while any card holds an Interest or
a Fees item.**  The table it restores keeps one item per card and has no place
for which kind it is, so such a row would come back as a second Cash back item,
or be lost while its charges stay behind under a definition nothing names.
With the refusal it drops only what the upgrade made: the kinds, and a column
that says Cash back on every row.

**One import from ``app``**: :mod:`app.card_only_infrastructure`, so the
trigger's SQL has ONE home shared with ``scripts/init_database.py`` and the
test template, as ``b5c8e2d7f914`` has it.

Review: Josh, 2026-12-24 -- APPROVED as ruling#6719, in these words: "Yes, rename
it and add one column (recommended). One table and one set of rules for all
three. It can be undone until a card has an Interest or Fees item."

Revision ID: c4d8f1a6e925
Revises: a3e58c0d7b16
Create Date: 2026-12-24
"""
from alembic import op
import sqlalchemy as sa

from app.card_only_infrastructure import (
    CARD_ITEM_RULE,
    CASH_BACK_RULE,
    apply_card_only_rule,
    remove_card_only_rule,
)


# Revision identifiers, used by Alembic.
revision = 'c4d8f1a6e925'
# The head of ``card/1247`` at authoring, 2026-12-24, ``dev`` merged at
# ``ddacd440a`` (one head).  Another lane landing a revision first makes two
# heads, which git merges cleanly and ``flask db upgrade`` refuses: re-point
# this at the measured head as the last edit before the pull request.
down_revision = 'a3e58c0d7b16'
branch_labels = None
depends_on = None


_OLD_TABLE = 'card_cash_back_items'
_NEW_TABLE = 'card_items'

#: Each kept constraint's name, ``{table}`` the one part the rename changes.
_KEPT_CONSTRAINTS = (
    '{table}_pkey',
    '{table}_user_id_fkey',
    'fk_{table}_definition',
    'fk_{table}_owner',
    'uq_{table}_transaction_template_id',
)

_ONE_PER_CARD = 'uq_card_cash_back_items_card_account_id'
_ONE_OF_EACH_KIND = 'uq_card_items_card_account_id_kind_id'
_KIND_KEY = 'fk_card_items_kind_id'

#: The one kind the table held before this revision.
_CASH_BACK = 'cash_back'

#: The catalogue's rows, identical to ``app/ref_seeds.py``'s and to
#: :class:`app.enums.CardItemKindEnum`'s values.
_SEED_CARD_ITEM_KINDS_SQL = (
    "INSERT INTO ref.card_item_kinds (name) VALUES "
    "('cash_back'), "
    "('interest'), "
    "('fee') "
    "ON CONFLICT (name) DO NOTHING"
)


def _create_card_item_kinds() -> None:
    """Create and seed ``ref.card_item_kinds``.

    Its single-column primary key and ``UNIQUE (name)`` take PostgreSQL's
    generated names, the exemption every ``ref`` lookup table has (developer
    ruling 2026-08-14, ledger row ``recurrence:F-3``).
    """
    op.create_table(
        'card_item_kinds',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name'),
        schema='ref',
    )
    op.execute(_SEED_CARD_ITEM_KINDS_SQL)


def _rename_everything(old: str, new: str) -> None:
    """Rename the table from *old* to *new*, with all that carries its name.

    Args:
        old: The table's current name.
        new: The name it takes.
    """
    op.rename_table(old, new, schema='budget')
    for name in _KEPT_CONSTRAINTS:
        op.execute(
            f"ALTER TABLE budget.{new} RENAME CONSTRAINT "
            f"{name.format(table=old)} TO {name.format(table=new)}"
        )
    op.execute(f"ALTER SEQUENCE budget.{old}_id_seq RENAME TO {new}_id_seq")
    op.execute(f"DROP TRIGGER IF EXISTS audit_{old} ON budget.{new}")
    op.execute(
        f"CREATE TRIGGER audit_{new} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{new} "
        "FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def _say_each_items_kind() -> None:
    """Add ``kind_id``, Cash back on every row there is, and its key.

    Raises:
        RuntimeError: When a row has no kind after the backfill.
    """
    op.add_column(
        _NEW_TABLE, sa.Column('kind_id', sa.Integer(), nullable=True),
        schema='budget',
    )
    op.execute(
        f"UPDATE budget.{_NEW_TABLE} SET kind_id = "
        f"(SELECT id FROM ref.card_item_kinds WHERE name = '{_CASH_BACK}')"
    )
    unfilled = op.get_bind().execute(sa.text(
        f"SELECT count(*) FROM budget.{_NEW_TABLE} WHERE kind_id IS NULL"
    )).scalar()
    if unfilled:
        raise RuntimeError(
            f"{unfilled} card item(s) kept no kind after the backfill: "
            f"SELECT id FROM budget.{_NEW_TABLE} WHERE kind_id IS NULL"
        )
    op.alter_column(
        _NEW_TABLE, 'kind_id', schema='budget', nullable=False,
        existing_type=sa.Integer(),
    )
    op.create_foreign_key(
        _KIND_KEY, _NEW_TABLE, 'card_item_kinds', ['kind_id'], ['id'],
        source_schema='budget', referent_schema='ref', ondelete='RESTRICT',
    )


def upgrade():
    """Create the kinds, rename the table, say each row's kind, and re-cut its rule.

    Order is load-bearing: the old rule's functions name the old table, so it
    goes before the rename and the new one comes last, over the new table.
    """
    _create_card_item_kinds()
    remove_card_only_rule(op.execute, CASH_BACK_RULE)
    _rename_everything(_OLD_TABLE, _NEW_TABLE)
    _say_each_items_kind()
    op.drop_constraint(
        _ONE_PER_CARD, _NEW_TABLE, schema='budget', type_='unique',
    )
    op.create_unique_constraint(
        _ONE_OF_EACH_KIND, _NEW_TABLE, ['card_account_id', 'kind_id'],
        schema='budget',
    )
    apply_card_only_rule(op.execute, CARD_ITEM_RULE)


def _refuse_while_a_card_holds_another_kind() -> None:
    """Refuse the downgrade while any item is an Interest or a Fees item.

    Raises:
        RuntimeError: Naming each card, the kind of item it holds and its
            definition, and the statement that lists them.
    """
    held = op.get_bind().execute(sa.text(
        "SELECT i.card_account_id, k.name, i.transaction_template_id "
        "FROM budget.card_items i "
        "JOIN ref.card_item_kinds k ON k.id = i.kind_id "
        "WHERE k.name <> :cash_back "
        "ORDER BY i.card_account_id, k.name"
    ), {"cash_back": _CASH_BACK}).all()
    if not held:
        return
    named = ", ".join(
        f"card {card} ({kind}, definition {definition})"
        for card, kind, definition in held
    )
    raise RuntimeError(
        f"Cannot downgrade past c4d8f1a6e925: {len(held)} item(s) hold a "
        f"card's interest or fees ({named}), and the table it restores has a "
        f"place for a Cash back item alone.  List them with: SELECT "
        f"i.card_account_id, k.name, i.transaction_template_id FROM "
        f"budget.card_items i JOIN ref.card_item_kinds k ON k.id = i.kind_id "
        f"WHERE k.name <> '{_CASH_BACK}';  The way back past a held item is "
        f"restoring a dump taken at or before a3e58c0d7b16."
    )


def downgrade():
    """Refuse while a card holds an Interest or a Fees item; else put the old table back."""
    _refuse_while_a_card_holds_another_kind()
    remove_card_only_rule(op.execute, CARD_ITEM_RULE)
    op.drop_constraint(
        _ONE_OF_EACH_KIND, _NEW_TABLE, schema='budget', type_='unique',
    )
    op.create_unique_constraint(
        _ONE_PER_CARD, _NEW_TABLE, ['card_account_id'], schema='budget',
    )
    op.drop_constraint(
        _KIND_KEY, _NEW_TABLE, schema='budget', type_='foreignkey',
    )
    op.drop_column(_NEW_TABLE, 'kind_id', schema='budget')
    _rename_everything(_NEW_TABLE, _OLD_TABLE)
    apply_card_only_rule(op.execute, CASH_BACK_RULE)
    op.drop_table('card_item_kinds', schema='ref')
