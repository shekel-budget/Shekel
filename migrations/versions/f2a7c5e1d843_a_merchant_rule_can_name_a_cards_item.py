"""A merchant rule can name a card's Interest or Fees item: merchant_rules.card_item_kind_id

step#1247, task#6725, **ruling#6720** ("You could also set a rule so later ones
file themselves").  The sixth answer a standing merchant rule may give: *money
from this merchant is the card's own interest*, or *a fee it charged*, recorded
under that item of the card (``budget.card_items``)::

    budget.merchant_rules
      + card_item_kind_id    NULL, onto ref.card_item_kinds (RESTRICT)
      + ck_merchant_rules_card_item_alone

**It names the KIND and not the item's definition.**  An item goes with its last
row and is made again by the next charge (ruling R-BAL27), so a rule naming the
definition would go with it, and undoing one charge would take the owner's
answer (the decision on step#1247's card).

**One check is added and none is remade.**  ``ck_merchant_rules_one_answer``
says which of the OTHER answer columns may stand together, and a row naming a
kind has none of them, which is its last shape: *ask me every time*'s.  So the
new check is what keeps a kind from standing beside another answer, and the
flag from standing beside a kind.

Every stored rule keeps the answer it holds: the column is NULL on each.

**The downgrade REFUSES while any rule names a kind.**  The column is the whole
of that answer, so dropping it would turn a stated answer into *ask me every
time* and report success.  ``e2d7a94f61c3`` refuses for the same reason.

Revision ID: f2a7c5e1d843
Revises: c4d8f1a6e925
Create Date: 2026-12-24
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = 'f2a7c5e1d843'
down_revision = 'c4d8f1a6e925'
branch_labels = None
depends_on = None


_KIND_KEY = 'fk_merchant_rules_card_item_kind_id'
_ALONE = 'ck_merchant_rules_card_item_alone'

#: The check as this revision installs it, frozen here so a later change to the
#: model cannot change what this revision made.
_ALONE_SQL = (
    "card_item_kind_id IS NULL "
    "OR (template_id IS NULL AND envelope_name IS NULL "
    "AND category_id IS NULL AND income_category_id IS NULL "
    "AND NOT never_a_purchase)"
)


def upgrade():
    """Add the kind a rule may name, its key and the check that keeps it alone."""
    op.add_column(
        'merchant_rules',
        sa.Column('card_item_kind_id', sa.Integer(), nullable=True),
        schema='budget',
    )
    op.create_foreign_key(
        _KIND_KEY, 'merchant_rules', 'card_item_kinds',
        ['card_item_kind_id'], ['id'],
        source_schema='budget', referent_schema='ref', ondelete='RESTRICT',
    )
    op.create_check_constraint(
        _ALONE, 'merchant_rules', _ALONE_SQL, schema='budget',
    )


def downgrade():
    """Drop the kind, refusing while any rule still names one.

    Raises:
        RuntimeError: When a stored rule names a kind (the module docstring).
    """
    held = op.get_bind().execute(sa.text(
        "SELECT count(*) FROM budget.merchant_rules "
        "WHERE card_item_kind_id IS NOT NULL"
    )).scalar()
    if held:
        raise RuntimeError(
            f"{held} standing merchant rule(s) file a card's interest or fees, "
            f"and this revision's column is the whole of that answer: dropping "
            f"it would turn each into \"ask me every time\" without a word.  "
            f"Restate them first, then downgrade."
        )
    op.drop_constraint(_ALONE, 'merchant_rules', schema='budget', type_='check')
    op.drop_constraint(
        _KIND_KEY, 'merchant_rules', schema='budget', type_='foreignkey',
    )
    op.drop_column('merchant_rules', 'card_item_kind_id', schema='budget')
