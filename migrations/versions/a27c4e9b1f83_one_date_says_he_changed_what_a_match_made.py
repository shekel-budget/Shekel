"""one date says he changed what a match made, in place of two version numbers

Revision ID: a27c4e9b1f83
Revises: e94b7c1d5a38
Create Date: 2026-12-29

Step#7253, tasks #7559 and #7560 (Decision 6538)::

    budget.statement_match_creations   + changed_by_hand_at
                                       - created_version_id, created_definition_version_id
                                       - inherited

**Why.**  Undoing a match takes away what the match made, unless the owner has changed it.  The
record told that by the version the thing had when it was made, and the app's own writes move a
version too: a later bank line filed into the same envelope closed it again, so an envelope
several lines filled outlived every undo.  The date is set by a person's save alone
(``app/services/money_writer/_by_hand.py``).

**What past changes get a date** (:data:`_CHANGED_SO_FAR`), and with each everything else its
match made, which is one thing:

* a purchase, a transfer, or a transfer's own item whose version moved, or an item given a
  repeat.  Nothing but his save moves those;
* a plan the audit log shows changed by somebody signed in, after the save that made it, in a
  field the bill's popup writes (:data:`_HIS_FIELDS`).  Its version is no guide, being what a later
  line moved.  A name or category counts only where the plan is its item's one row, since one
  shared by several is the item's; there the item's own version moving counts too;
* a record this downgrade had given the version no subject reaches.

The dates are the log's where it has one, else the moment of this upgrade.

**Whether a record was handed from one match to another goes too** (``inherited``, migration
``b5e1d8c3a7f2``).  It told the screens to say a transfer was made by a Transfer press and not by
the match holding the record.  What a match made now goes with the last line that shows it,
whichever match that is, and the screens say that instead.

**The downgrade gives each record its subject's present version**, which the older app reads as
unchanged, or for a dated one a version no subject reaches, which it reads as changed.  It says
of every record that its own match made the thing, as that app did before the flag.

Review: Josh, 2026-12-29 -- APPROVED (ruling#7602): it drops three columns and their four checks,
and one date takes their place.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "a27c4e9b1f83"
down_revision = "e94b7c1d5a38"
branch_labels = None
depends_on = None

_TABLE = "statement_match_creations"
_DATE = "changed_by_hand_at"
_VERSION = "created_version_id"
_ITEM_VERSION = "created_definition_version_id"
_HANDED = "inherited"
_ONLY_A_TRANSFERS = "ck_statement_match_creations_inherited_transfer"

#: The checks on the two versions, each with its rule.
_VERSION_CHECKS = {
    "ck_statement_match_creations_version_positive": f"{_VERSION} > 0",
    "ck_statement_match_creations_transfer_definition_version":
        f"(transfer_id IS NULL) = ({_ITEM_VERSION} IS NULL)",
    "ck_statement_match_creations_definition_version_positive": f"{_ITEM_VERSION} > 0",
}

#: The largest a version can be, which no subject's reaches.
_NEVER_REACHED = 2147483647

#: What the bill's popup writes on a plan, less what is its item's.
_HIS_FIELDS = """ARRAY[
    'pay_period_id', 'due_date', 'occurs_on', 'notes', 'estimated_amount', 'amount_source_id',
    'is_override', 'transaction_type_id', 'account_id'
]"""
_THE_ITEMS_FIELDS = "ARRAY['name', 'category_id']"

#: Each match somebody has changed what it made of, with when.
_CHANGED_SO_FAR = f"""
    SELECT made.match_id, min(coalesce(logged.at, now())) AS at
      FROM budget.statement_match_creations AS made
      LEFT JOIN budget.transaction_entries AS bought ON bought.id = made.transaction_entry_id
      LEFT JOIN budget.transfers AS moved ON moved.id = made.transfer_id
      LEFT JOIN budget.transfer_templates AS item ON item.id = moved.transfer_template_id
      LEFT JOIN budget.recurrence_rules AS repeat ON repeat.transfer_template_id = item.id
      LEFT JOIN budget.transactions AS plan ON plan.id = made.transaction_id
      LEFT JOIN LATERAL (
          SELECT NOT EXISTS (
              SELECT 1 FROM budget.transactions AS other
               WHERE other.template_id = plan.template_id AND other.id <> plan.id
          ) AS alone
      ) AS on_its_item ON true
      LEFT JOIN LATERAL (
          SELECT min(log.executed_at) AS at
            FROM system.audit_log AS log
           WHERE log.table_schema = 'budget' AND log.operation = 'UPDATE'
             AND log.user_id IS NOT NULL AND log.executed_at > plan.created_at
             AND (
                 (log.table_name = 'transactions' AND log.row_id = plan.id
                  AND (log.changed_fields && {_HIS_FIELDS}
                       OR (on_its_item.alone AND log.changed_fields && {_THE_ITEMS_FIELDS})))
                 OR (log.table_name = 'transaction_templates' AND log.row_id = plan.template_id
                     AND on_its_item.alone AND 'version_id' = ANY (log.changed_fields))
             )
      ) AS logged ON true
     WHERE made.{_VERSION} = {_NEVER_REACHED}
        OR bought.version_id <> made.{_VERSION}
        OR moved.version_id <> made.{_VERSION}
        OR item.version_id <> made.{_ITEM_VERSION}
        OR repeat.id IS NOT NULL
        OR logged.at IS NOT NULL
     GROUP BY made.match_id
"""

_DATE_THEM = f"""
    UPDATE budget.statement_match_creations AS made
       SET {_DATE} = changed.at
      FROM ({_CHANGED_SO_FAR}) AS changed
     WHERE changed.match_id = made.match_id
"""

_VERSION_THEM = f"""
    UPDATE budget.statement_match_creations AS made
       SET {_VERSION} = CASE WHEN made.{_DATE} IS NULL THEN now_at.version_id
                             ELSE {_NEVER_REACHED} END,
           {_ITEM_VERSION} = CASE WHEN made.transfer_id IS NULL THEN NULL
                                  WHEN made.{_DATE} IS NULL THEN now_at.item_version_id
                                  ELSE {_NEVER_REACHED} END
      FROM (
          SELECT record.id,
                 coalesce(plan.version_id, bought.version_id, moved.version_id) AS version_id,
                 item.version_id AS item_version_id
            FROM budget.statement_match_creations AS record
            LEFT JOIN budget.transactions AS plan ON plan.id = record.transaction_id
            LEFT JOIN budget.transaction_entries AS bought
              ON bought.id = record.transaction_entry_id
            LEFT JOIN budget.transfers AS moved ON moved.id = record.transfer_id
            LEFT JOIN budget.transfer_templates AS item ON item.id = moved.transfer_template_id
      ) AS now_at
     WHERE now_at.id = made.id
"""


def upgrade():
    """Add the date, give it to what somebody has changed so far, and drop what it replaces."""
    bind = op.get_bind()
    op.add_column(_TABLE, sa.Column(_DATE, sa.DateTime(timezone=True)), schema="budget")
    dated = bind.execute(sa.text(_DATE_THEM)).rowcount
    for name in _VERSION_CHECKS:
        op.drop_constraint(name, _TABLE, schema="budget", type_="check")
    op.drop_column(_TABLE, _ITEM_VERSION, schema="budget")
    op.drop_column(_TABLE, _VERSION, schema="budget")
    op.drop_constraint(_ONLY_A_TRANSFERS, _TABLE, schema="budget", type_="check")
    op.drop_column(_TABLE, _HANDED, schema="budget")
    print(f"step#7253: {dated} record(s) of what a match made hold a change by hand.")


def downgrade():
    """Put back the versions, a dated record's as one its subject has left, and the flag."""
    bind = op.get_bind()
    op.add_column(_TABLE, sa.Column(_VERSION, sa.Integer()), schema="budget")
    op.add_column(_TABLE, sa.Column(_ITEM_VERSION, sa.Integer()), schema="budget")
    bind.execute(sa.text(_VERSION_THEM))
    op.alter_column(_TABLE, _VERSION, nullable=False, schema="budget")
    for name, rule in _VERSION_CHECKS.items():
        op.create_check_constraint(name, _TABLE, rule, schema="budget")
    op.drop_column(_TABLE, _DATE, schema="budget")
    op.add_column(
        _TABLE,
        sa.Column(_HANDED, sa.Boolean(), nullable=False, server_default=sa.text("false")),
        schema="budget",
    )
    op.create_check_constraint(
        _ONLY_A_TRANSFERS, _TABLE, f"transfer_id IS NOT NULL OR NOT {_HANDED}", schema="budget",
    )
