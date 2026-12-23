"""a record an act was handed says so: the creations' inherited flag

**task#5650** under card **step#5047** (the Transfer button), fixing
**finding#5644**.  An undo of the act whose Transfer press made a transfer,
while another act names the transfer's other side, passes the act's record of
the transfer to that act (ruling#5259), so the transfer goes with the last
bank line matched to it.  Nothing recorded the pass: the act taking the record
over then read as the one that made the transfer, its Explained card opening
on *Transferred* and its Undo saying it removes a row *this match created*,
though it only matched the transfer.  Who made a record's subject is history,
not state: after the pass, the two acts' rows are the same as if the other
line's press had made the transfer, so it is stored.

**What this does.**

* ``statement_match_creations.inherited``, ``boolean NOT NULL DEFAULT false``:
  whether this act was handed the record rather than making its subject.
* ``ck_statement_match_creations_inherited_transfer``: only a record of a
  TRANSFER can be inherited, the transfer's being the one record that passes.

**The default fits every existing row, so no backfill is owed.**  A record of
a row or a purchase is never handed on, so ``false`` is right for each.  A
record of a transfer exists only where ``846687c4c05e``, this revision's
parent, has run: it ships in the same release, so production holds none, and
none of the dev databases on this machine had it (read 2026-12-21, the column
absent from each).  The default stays after the upgrade, since every new
record is born its act's own.

**Locking.**  ``ADD COLUMN`` with a constant default rewrites nothing in
PostgreSQL 11 and later; the ``ADD CONSTRAINT`` scans the table once.

**The downgrade drops the flag and refuses nothing.**  The older code reads an
inherited record as made by the act holding it, which is the wording this
revision corrects: what an undo removes is unchanged either way, since the
record's place, not the flag, decides that.

Revision ID: b5e1d8c3a7f2
Revises: 846687c4c05e
Create Date: 2026-12-21 23:28:28.000000
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'b5e1d8c3a7f2'
down_revision = '846687c4c05e'
branch_labels = None
depends_on = None

_CHECK = 'ck_statement_match_creations_inherited_transfer'


def upgrade():
    """Add the inherited flag, false for every record, held to transfers."""
    op.add_column(
        'statement_match_creations',
        sa.Column(
            'inherited', sa.Boolean(), nullable=False,
            server_default=sa.text('false'),
        ),
        schema='budget',
    )
    op.create_check_constraint(
        _CHECK, 'statement_match_creations',
        'transfer_id IS NOT NULL OR NOT inherited', schema='budget',
    )


def downgrade():
    """Drop the flag and its CHECK."""
    op.drop_constraint(
        _CHECK, 'statement_match_creations', schema='budget', type_='check',
    )
    op.drop_column('statement_match_creations', 'inherited', schema='budget')
