"""the day a repeat first gave its row

Revision ID: b3d7f1a9c5e2
Revises: f6d3a9c1e7b4
Create Date: 2026-12-21

Plan step **credit_card:CC-6**, its task plan#5092 (ruling **plan#5109**: "Each
repeating bill and transfer saves the day its schedule first gave it, and later
edits never change that")::

    budget.transactions    + first_due_on DATE NULL
    budget.transfers       + first_due_on DATE NULL

An edit keeps an unpaid row left over from a paycheck that has ended (ruling
plan#4960), so it has to know which paycheck funded the row when it was written.
The repeat that placed it is overwritten by the edit, and on a card ``due_date``
moves with the row, so the day is kept on the row.  The models' comments say more.

**The backfill.**  A row answering an occurrence of a definition that repeats takes:

* off a card, the due date it holds, which is its repeat's own day;
* on a card (``on_card_from`` is set), the day its repeat gives the occurrence, read
  from how the repeat is funded: the occurrence itself where the paycheck containing it
  funds it, else the first payday on or after it, or the due date where the schedule
  ends before one.

Every other row stays NULL: no repeat wrote it, and its own due date stands for it.

**One thing it cannot recover**: a row whose repeat was funded another way AFTER it was
written takes today's answer.  In production on 2026-12-21 every projected repeating row
was funded by the paycheck containing its date and was due on its occurrence (measured
read-only), so there the backfill is exact for every row an edit can reach.

**The downgrade** drops both columns.  It moves no date.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = 'b3d7f1a9c5e2'
down_revision = 'f6d3a9c1e7b4'
branch_labels = None
depends_on = None


#: Each table a repeating definition's rows live in, with the column naming a row's
#: definition and the one naming a rule's.
_TABLES = (
    ('transactions', 'template_id', 'transaction_template_id'),
    ('transfers', 'transfer_template_id', 'transfer_template_id'),
)

_BACKFILL = (
    "UPDATE budget.{table} t "
    "SET first_due_on = CASE "
    "WHEN t.on_card_from IS NULL THEN t.due_date "
    "WHEN p.name = 'containing_date' THEN t.occurs_on "
    "ELSE COALESCE(("
    "SELECT MIN(pp.start_date) FROM budget.pay_periods pp "
    "WHERE pp.user_id = t.user_id AND pp.start_date >= t.occurs_on"
    "), t.due_date) END "
    "FROM budget.recurrence_rules r, ref.period_placements p "
    "WHERE r.{rule_link} = t.{row_link} AND p.id = r.placement_id "
    "AND t.occurs_on IS NOT NULL"
)


def upgrade():
    """Add the saved day to both tables, then state it for the rows already written."""
    for table, row_link, rule_link in _TABLES:
        op.add_column(
            table, sa.Column('first_due_on', sa.Date(), nullable=True),
            schema='budget',
        )
        op.execute(_BACKFILL.format(
            table=table, row_link=row_link, rule_link=rule_link,
        ))


def downgrade():
    """Drop the saved day from both tables."""
    for table, _row_link, _rule_link in reversed(_TABLES):
        op.drop_column(table, 'first_due_on', schema='budget')
