"""the day a repeating row came onto its card

Revision ID: f6d3a9c1e7b4
Revises: e2b8c4f1a9d3
Create Date: 2026-12-19

Plan step **credit_card:CC-6**, its task plan#4810 (ruling **plan#4836**:
"Each row saves the day it came onto the card, and its date is worked out from
that")::

    budget.transactions    + on_card_from DATE NULL
    budget.transfers       + on_card_from DATE NULL

A card counts a row from its date (ruling plan#2926), and a regeneration works
a repeating row's date out again from its rule, so the day a bill came onto the
card has to be kept on the row or the next rename loses it.  NULL is a value:
no card counts the row from a date its rule gives it.  The models' comments say
which rows those are.

**The backfill, and why it moves no date.**  A repeating row already on a card
takes the earlier of its own due date and the day it was created, read in the
owner's display timezone (``America/New_York``, spelled here because a
migration imports nothing from ``app``).  A row is due the later of this day
and its rule's, so a saved day no later than the due date it holds leaves that
date where it is.  Left NULL, the row would read as one that came on at the
next edit and be re-dated to that day.

Two kinds stay NULL on a card: an envelope's row, and a transfer its card works
out (``budget.card_payment_settings``), because no card counts either from such
a day.  So does a row whose definition has no rule.

Production held no credit card account, no templated transaction on one and no
templated transfer into one when this was written (measured read-only
2026-12-19), so the backfill writes nothing there; it is for the development
databases that hold a card.

**The downgrade** drops both columns.  It loses the saved days and moves no due
date: each row keeps the date it has, and the code before this revision works
the next regeneration's dates out from the rule alone.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = 'f6d3a9c1e7b4'
down_revision = 'e2b8c4f1a9d3'
branch_labels = None
depends_on = None


#: The two tables a repeating definition's rows live in.
_TABLES = ('transactions', 'transfers')

#: A bill's rows on a card, its definition repeating and no envelope.
_BACKFILL_TRANSACTIONS = (
    "UPDATE budget.transactions t "
    "SET on_card_from = LEAST("
    "t.due_date, (t.created_at AT TIME ZONE 'America/New_York')::date) "
    "FROM budget.transaction_templates d, budget.accounts a, "
    "ref.account_types k "
    "WHERE d.id = t.template_id AND a.id = t.account_id "
    "AND k.id = a.account_type_id AND k.has_revolving_credit "
    "AND NOT d.is_envelope "
    "AND EXISTS (SELECT 1 FROM budget.recurrence_rules r "
    "WHERE r.transaction_template_id = d.id)"
)

#: A standing transfer's rows into a card, all but the payment a card works out.
_BACKFILL_TRANSFERS = (
    "UPDATE budget.transfers t "
    "SET on_card_from = LEAST("
    "t.due_date, (t.created_at AT TIME ZONE 'America/New_York')::date) "
    "FROM budget.accounts a, ref.account_types k "
    "WHERE a.id = t.to_account_id "
    "AND k.id = a.account_type_id AND k.has_revolving_credit "
    "AND EXISTS (SELECT 1 FROM budget.recurrence_rules r "
    "WHERE r.transfer_template_id = t.transfer_template_id) "
    "AND NOT EXISTS (SELECT 1 FROM budget.card_payment_settings s "
    "WHERE s.transfer_template_id = t.transfer_template_id)"
)


def upgrade():
    """Add the saved day to both tables, then state it for rows already on a card."""
    for table in _TABLES:
        op.add_column(
            table, sa.Column('on_card_from', sa.Date(), nullable=True),
            schema='budget',
        )
    op.execute(_BACKFILL_TRANSACTIONS)
    op.execute(_BACKFILL_TRANSFERS)


def downgrade():
    """Drop the saved day from both tables."""
    for table in reversed(_TABLES):
        op.drop_column(table, 'on_card_from', schema='budget')
