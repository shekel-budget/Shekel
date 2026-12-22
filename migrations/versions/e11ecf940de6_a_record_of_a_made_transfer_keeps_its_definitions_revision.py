"""a record of a made transfer keeps its definition's revision too

**task#5699** under card **step#5047** (the Transfer button).  A transfer the
button made is a one-time definition plus the transfer it places (the card's
item 7), and ruling#5423 makes the transfer the owner's once they rename it,
give it a category or change its amount, so an undo frees the line and keeps
it.  The Transfers page makes each of those edits on the DEFINITION, and an
edit there reaches a settled transfer not at all
(``routes/transfers/_instances.non_repeating_live_transfers`` takes Projected
ones), so the transfer's own revision, the one the record held, never moved
and the undo removed the renamed definition with its transfer.  The
definition's ``version_id`` moves on each such edit, a price change included
(``template_amount_service._series_changed``), so the record keeps it as the
act left it, beside the transfer's.

**What this does.**

* ``statement_match_creations.created_definition_version_id``, nullable: the
  made transfer's definition's ``version_id`` as the act left it.  NULL on a
  record of a row or a purchase, which names no transfer definition.
* ``ck_statement_match_creations_transfer_definition_version``: set exactly
  when the record names a transfer, since every transfer the button makes has
  its definition (``one_time_transfer.place_one_time_transfer``).
* ``ck_statement_match_creations_definition_version_positive``: the column
  holds a revision, and a revision is positive, as
  ``ck_statement_match_creations_version_positive`` says of the other.

**No backfill is owed.**  A record of a transfer exists only where
``846687c4c05e`` has run: it ships in the same release as this revision, so
production holds none, and none of the dev databases on this machine had it
(read 2026-12-22, the column ``transfer_id`` absent from each).  So every
existing record is a row's or a purchase's, NULL here is right for each, and
the CHECK holds.

**Locking.**  The new column takes no default, so adding it rewrites
nothing; each ADD CONSTRAINT scans the table once.

**The downgrade drops the column and refuses nothing.**  The older code reads
the transfer's revision alone, which is the miss this revision closes: what
it removes after a definition edit is what it removed before this.

Revision ID: e11ecf940de6
Revises: b5e1d8c3a7f2
Create Date: 2026-12-22 09:11:07.000000
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'e11ecf940de6'
down_revision = 'b5e1d8c3a7f2'
branch_labels = None
depends_on = None

_TABLE = 'statement_match_creations'
_COLUMN = 'created_definition_version_id'
_WITH_TRANSFER = 'ck_statement_match_creations_transfer_definition_version'
_POSITIVE = 'ck_statement_match_creations_definition_version_positive'


def upgrade():
    """Add the definition's revision, held to a record of a transfer."""
    op.add_column(
        _TABLE, sa.Column(_COLUMN, sa.Integer(), nullable=True),
        schema='budget',
    )
    op.create_check_constraint(
        _WITH_TRANSFER, _TABLE,
        f'(transfer_id IS NULL) = ({_COLUMN} IS NULL)', schema='budget',
    )
    op.create_check_constraint(
        _POSITIVE, _TABLE, f'{_COLUMN} > 0', schema='budget',
    )


def downgrade():
    """Drop the definition's revision and its two CHECKs."""
    op.drop_constraint(_POSITIVE, _TABLE, schema='budget', type_='check')
    op.drop_constraint(_WITH_TRANSFER, _TABLE, schema='budget', type_='check')
    op.drop_column(_TABLE, _COLUMN, schema='budget')
