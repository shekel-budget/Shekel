"""an entry keeps the one-time key of the form that recorded it

Revision ID: bcb2baec925e
Revises: f1a6c93e7b20
Create Date: 2026-12-22

step#1038, task#6169 (the card's Decision of 2026-12-22)::

    budget.transaction_entries    + form_key UUID NULL
                                  + uq_transaction_entries_owner_form_key
                                      UNIQUE (owner_id, form_key)
                                      WHERE form_key IS NOT NULL

**What the column holds.**  The key a form was drawn with, on the entry that
form recorded, so the same form sent twice (a double click, a page reloaded
after it timed out) is known for one press and records one entry.  Two forms
carry two keys, so two entries of one amount on one day stay two.  The card
page's Redeem form is the one form that carries one.

**NULL is "no such form recorded it"**: every other door's entry, the
statement import's and the settlement records among them.

**No backfill**: no form carried a key before this revision, so NULL is what
every stored entry is.  The column has no default, so adding it rewrites no
row and fires no audit trigger; an entry written from here on carries it into
``system.audit_log`` with the rest of its row (``to_jsonb``).

**The index is per owner**, so one owner's key can never refuse another's,
and partial, so it holds only the entries that have a key.  It is a backstop:
the door looks the key up before it writes, after the owner's write lock.

**The downgrade drops both.**  It loses which form recorded an entry and no
figure, day or link: a form drawn before it and sent again after it is the
only thing that would have read a key.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision = "bcb2baec925e"
down_revision = "f1a6c93e7b20"
branch_labels = None
depends_on = None


def upgrade():
    """Add the key, NULL on every stored entry, and hold it unique per owner."""
    op.add_column(
        "transaction_entries",
        sa.Column("form_key", sa.Uuid(), nullable=True),
        schema="budget",
    )
    op.create_index(
        "uq_transaction_entries_owner_form_key",
        "transaction_entries",
        ["owner_id", "form_key"],
        unique=True,
        schema="budget",
        postgresql_where=sa.text("form_key IS NOT NULL"),
    )


def downgrade():
    """Drop the index, then the key."""
    op.drop_index(
        "uq_transaction_entries_owner_form_key",
        table_name="transaction_entries",
        schema="budget",
    )
    op.drop_column("transaction_entries", "form_key", schema="budget")
