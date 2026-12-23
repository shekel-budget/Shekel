"""Credit leaves the status list: a row holds one of four statuses

Revision ID: 41dcb2a1f33f
Revises: b7bf7238c785
Create Date: 2026-12-22
Review: Josh, 2026-12-22 (ruling#5810: Credit leaves ``ref.statuses``, and the
screen works it out from the payment's account; destructive: one reference row
deleted)

**step#1034's fourth migration** (its task#5818).  Credit was the status a
purchase bought on a card was stored in before a card could be an account: the
row moved no money and a CC Payback repaid it.  A Credit press stores the row
Paid with its payment on the card now (ruling#2888), ``3dc073ccf390`` put every
row still in Credit there, and "Credit" is what the screen says of a row Paid
on a card (``grid_view_service.drawn_status``), worked out from two stored
facts.  So the status names nothing, and a row in it could only be a mistake:
excluded from every balance, with no payback and no payment.  With its row
gone none can be stored, the status key being the whole rule.

**The keys do the refusing.**  ``transactions_status_id_fkey`` and
``transfers_status_id_fkey`` are the only keys naming ``ref.statuses``, both
``ON DELETE RESTRICT``, so a row of either table still in Credit, soft-deleted
or not, refuses the delete and rolls the upgrade back (``f2a9c4d7e310``'s
argument, which deleted the archive's row).  ``3dc073ccf390`` proved no
transaction is left in it, and the transfer workflow never admitted it.

**No money moves**: no row is written.  ``StatusEnum.CREDIT``, its seed and its
place in ``balance_predicates.balance_excluded_status_ids`` go in the same
commit, so nothing puts the row back.

**The downgrade puts the row back by name**, with the three flags it had.  Its
id is a new one from the sequence: nothing stores it but the audit log, and
``3dc073ccf390``'s HAND_REVERT_SQL, which puts the converted rows back in
Credit from that log, finds them without reading the old id.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "41dcb2a1f33f"
down_revision = "b7bf7238c785"
branch_labels = None
depends_on = None


_DELETE_CREDIT = sa.text("DELETE FROM ref.statuses WHERE name = 'Credit'")

#: Credit's flags, as ``e138e6f55bf0`` and the seed gave them: not settled,
#: locked against edits, left out of every balance.
_RESTORE_CREDIT = sa.text(
    "INSERT INTO ref.statuses "
    "  (name, is_settled, is_immutable, excludes_from_balance) "
    "VALUES ('Credit', false, true, true) "
    "ON CONFLICT (name) DO NOTHING"
)


def upgrade():
    """Delete Credit's row; a row still in it refuses the delete by its key."""
    op.get_bind().execute(_DELETE_CREDIT)


def downgrade():
    """Put Credit's row back by name, under a new id (the module docstring says why)."""
    op.get_bind().execute(_RESTORE_CREDIT)
