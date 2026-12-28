"""a match names the record that takes the rest of its bank line

Revision ID: a7c41e9b5d20
Revises: d3a86f1c5e92
Create Date: 2026-12-27

Step#7250, task#7258 (step#6237's Decision on the amount of a matched record)::

    budget.statement_matches         GAINS rest_entry_id, one of the match's own records
    budget.statement_match_members   GAINS UNIQUE (match_id, transaction_entry_id), what the
                                     key above names

**Why.**  A matched record's amount is to be read from its bank line and not from a copy of it.
Where one line is several records, the line says what they come to together and not what each was,
so one of them takes what the others leave.

**Which record it is, for a match already made.**  The only one, where there is one.  Of several,
the one whose amount says the bank stated it: a match writes the bank's figure on the record a
difference landed on, and on no other.  Where none says so, or more than one, the newest record:
every line equals its records today, so whichever is named reads the amount it already has.
Measured 2026-12-27 on a copy of that day's dump, production holds 609 matches; of the 11 with
several records, 9 have one the bank stated and 2 have none.

**It is required**, so a match that explains a line by no record cannot be stored; the upgrade
refuses one by name.

**No balance, date or amount moves**: every line equals its records on the day this runs, so the
record named here reads the amount it stores.

The downgrade drops both.  What it loses is worked out again by the upgrade.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "a7c41e9b5d20"
down_revision = "d3a86f1c5e92"
branch_labels = None
depends_on = None

_MATCHES = "statement_matches"
_MEMBERS = "statement_match_members"
_COLUMN = "rest_entry_id"
_KEY = "fk_statement_matches_rest_member"
_TARGET = "uq_statement_match_members_match_entry"

#: A match, and the one of its records whose amount is the bank's.  A transfer's amount is on the
#: transfer, so its record is asked through it.
_THE_BANKS = """
    SELECT member.match_id, max(entry.id) AS entry_id
      FROM budget.statement_match_members AS member
      JOIN budget.transaction_entries AS entry ON entry.id = member.transaction_entry_id
      LEFT JOIN budget.transfers AS transfer
        ON transfer.id = coalesce(entry.expense_transfer_id, entry.income_transfer_id)
      JOIN ref.movement_figure_sources AS source
        ON source.id = coalesce(entry.figure_source_id, transfer.settled_figure_source_id)
       AND source.name = 'observed'
     GROUP BY member.match_id
    HAVING count(*) = 1
"""

_NAME_THE_REST = f"""
    UPDATE budget.statement_matches AS act
       SET rest_entry_id = coalesce(
           (SELECT stated.entry_id FROM ({_THE_BANKS}) AS stated
             WHERE stated.match_id = act.id),
           (SELECT max(member.transaction_entry_id)
              FROM budget.statement_match_members AS member
             WHERE member.match_id = act.id)
       )
"""

_STILL_UNNAMED = """
    SELECT act.id FROM budget.statement_matches AS act
     WHERE act.rest_entry_id IS NULL ORDER BY act.id
"""


def upgrade():
    """Add the column, fill it for every match, require it, and key it to the match's member.

    Raises:
        RuntimeError: A match names no record, so nothing in it can take the rest.  No door
            makes one.
    """
    op.add_column(
        _MATCHES, sa.Column(_COLUMN, sa.Integer(), nullable=True), schema="budget",
    )
    op.execute(_NAME_THE_REST)
    unnamed = [row[0] for row in op.get_bind().execute(sa.text(_STILL_UNNAMED))]
    if unnamed:
        raise RuntimeError(
            f"These matches name no payment or purchase, so none can take the rest of the "
            f"bank line: {unnamed}. Diagnose with:\n{_STILL_UNNAMED}"
        )
    op.alter_column(_MATCHES, _COLUMN, nullable=False, schema="budget")
    op.create_unique_constraint(
        _TARGET, _MEMBERS, ["match_id", "transaction_entry_id"], schema="budget",
    )
    op.create_foreign_key(
        _KEY, _MATCHES, _MEMBERS,
        ["id", _COLUMN], ["match_id", "transaction_entry_id"],
        source_schema="budget", referent_schema="budget",
        ondelete="NO ACTION", deferrable=True, initially="DEFERRED",
    )


def downgrade():
    """Drop the key, what it names and the column."""
    op.drop_constraint(_KEY, _MATCHES, schema="budget", type_="foreignkey")
    op.drop_constraint(_TARGET, _MEMBERS, schema="budget", type_="unique")
    op.drop_column(_MATCHES, _COLUMN, schema="budget")
