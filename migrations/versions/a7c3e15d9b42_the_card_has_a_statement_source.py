"""the credit card's statements have a source of their own

Plan task **plan#5050** under plan step **bank_import:X-hf** (card plan#1242),
ruling **plan#5045**: the card's statements come in by Capital One's OFX
download.  ``ref.statement_sources`` holds one row per adapter, and this adds the
second, ``capital_one_card_ofx``.

**Data, never schema.**  No table is created or altered; every import, account
pairing and line id already names its source by this table's id.

**Seeded here and in** ``app/ref_seeds.py`` **alike**, the project's dual seed
(``e6b4a2d8c713`` says why): the migration states what happens to a database that
already exists, so ``ref_cache.init()`` finds the row the moment the upgrade
ends, and the seeder states what a new one is born with.  ``ON CONFLICT (name)
DO NOTHING`` keeps the two from meeting.

**The downgrade REFUSES while anything was imported from the card.**  Those
imports name this row, and removing it would mean deleting what the bank said
and releasing every match made against it.  That is the owner's act, on the
card's statements page, and the message says so.

Revision ID: a7c3e15d9b42
Revises: 5d7c1e9a3b84
Create Date: 2026-12-20 22:20:00.000000
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'a7c3e15d9b42'
down_revision = '5d7c1e9a3b84'
branch_labels = None
depends_on = None

#: The ``name`` MUST be ``StatementSourceEnum.CAPITAL_ONE_CARD_OFX``'s value, or
#: ``ref_cache.init()`` refuses to start; the label is ``app/ref_seeds.py``'s.
_SEED_SQL = (
    "INSERT INTO ref.statement_sources (name, display_name) VALUES "
    "('capital_one_card_ofx', 'Capital One card -- OFX download') "
    "ON CONFLICT (name) DO NOTHING"
)

#: How many rows name the source: every table with a key to it.
_HELD_SQL = sa.text(
    "SELECT (SELECT count(*) FROM budget.statement_imports i "
    "        WHERE i.source_id = s.id) "
    "     + (SELECT count(*) FROM budget.account_external_identities a "
    "        WHERE a.source_id = s.id) "
    "     + (SELECT count(*) FROM budget.line_source_ids l "
    "        WHERE l.source_id = s.id) "
    "FROM ref.statement_sources s WHERE s.name = 'capital_one_card_ofx'"
)

_DROP_SQL = (
    "DELETE FROM ref.statement_sources WHERE name = 'capital_one_card_ofx'"
)


def upgrade():
    """Add the card's statement source."""
    op.execute(_SEED_SQL)


def downgrade():
    """Remove the source, refusing while a recorded statement still names it.

    Raises:
        RuntimeError: When an import, an account pairing or a line id names it.
    """
    held = op.get_bind().execute(_HELD_SQL).scalar()
    if held:
        raise RuntimeError(
            f"{held} row(s) recorded from the credit card's statements name "
            f"the 'capital_one_card_ofx' source, so it cannot be removed.  "
            f"Delete the card's imports on its statements page first, then "
            f"run the downgrade again."
        )
    op.execute(_DROP_SQL)
