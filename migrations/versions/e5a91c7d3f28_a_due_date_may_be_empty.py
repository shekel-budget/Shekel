"""a due date is empty where nobody gave one

Revision ID: e5a91c7d3f28
Revises: f2a7c5e1d843
Create Date: 2026-12-24
Review: Josh, 2026-12-24 (ruling#6883: the release clears the due dates the app
filled in and drops the rule that every item has one, keeping any the change log
shows typed; destructive: one NOT NULL, one CHECK and one index dropped, two indexes
remade, and two dates cleared on each row it names)

step#6536, task#6886::

    budget.transactions   due_date NULL allowed
                          - idx_transactions_due_date
    budget.transfers      - ck_transfers_template_row_needs_due_date
    both                  idx_<table>_template_scenario_undated covers every live
                          row with no due date and no occurrence
    one-time rows         due_date and occurs_on cleared where the app chose the date

**Why.**  A one-time item given no due date was saved with its paycheck's first day,
and nothing said whether that day was the owner's.  Empty now says nobody gave one,
and ``app/models/_due_date.py`` works out the day the row shows.

**Why an index goes.**  ``idx_transactions_due_date`` served a search by a range of days,
and the app's searches ask for the day a row SHOWS, which an empty date leaves to the
row's paycheck.  No search can use it (a Decision on step#6536).

**What is cleared.**  A row of a definition with no repeat, deleted ones included, due on
its paycheck's first day, unless somebody gave that day or the row would show another
without it.  ``system.audit_log`` says who:

* **The last act that changed the date**, where one did.  The day was given if the act was
  a user's and was not a move into the paycheck that day begins.  Asked of the whole ACT,
  one ``executed_at``, because the app wrote a move's paycheck and its date as two
  statements.
* **How the row was made**, where nothing has changed its date.  No form that adds a
  one-time item has offered a due date, so only two makers gave a day.  One is a bank line:
  a bill it made on a card is dated the day it posted, as is any transfer it made.  (The
  row of a card's own item, its Cash back, Interest or Fees, is not such a bill: no day
  was passed for it.)  The other is a payment planned toward a card's statement, dated its
  due date.  Both make a transfer with
  no category, which the form that adds one by hand refuses, so a transfer into a card is
  cleared where the log holds its definition made WITH one.  One older than the log keeps
  its date.

``occurs_on`` stays on a transfer whose definition once repeated: it is the date the
schedule gave that row, and says so if the repeat is put back.

**No figure moves, and no date a page shows.**  A row is cleared only where the day it
shows afterwards, the later of its paycheck's first day and the day it came onto its card,
is the day it held.  A row that came onto a card after the payday it is due on keeps that
date, whatever the log says: it cannot tell a payday typed in the save that moved a row from
one the move wrote.

**Measured** on 2026-12-24 on a copy of production's dump of that day: the upgrade
clears 134 rows and 4 transfers.

**The downgrade writes the day each row shows into both columns**, the later of its
paycheck's first day and the day it came onto its card, and puts both rules back.  A row
whose day another row of its item already answers takes no occurrence, which the
schema below allows.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = "e5a91c7d3f28"
down_revision = "f2a7c5e1d843"
branch_labels = None
depends_on = None


#: Each table with its column naming the definition.
_TABLES = (
    ("transactions", "template_id"),
    ("transfers", "transfer_template_id"),
)

#: The rows the app dated by the schedule of a definition that still has one.
_REPEATS_SQL = {
    "transactions": (
        "EXISTS (SELECT 1 FROM budget.recurrence_rules r "
        "WHERE r.transaction_template_id = t.template_id)"
    ),
    "transfers": (
        "EXISTS (SELECT 1 FROM budget.recurrence_rules r "
        "WHERE r.transfer_template_id = t.transfer_template_id)"
    ),
}

#: Whether the row was made with a day somebody gave (the docstring's second list).
_MADE_WITH_A_DAY_SQL = {
    "transactions": """
        EXISTS (
            SELECT 1 FROM budget.accounts a
            JOIN ref.account_types k ON k.id = a.account_type_id
            WHERE a.id = t.account_id AND k.has_revolving_credit
        )
        AND EXISTS (
            SELECT 1 FROM budget.statement_match_creations c
            WHERE c.transaction_id = t.id
        )
        AND NOT EXISTS (
            SELECT 1 FROM budget.card_items i
            WHERE i.transaction_template_id = t.template_id
        )
    """,
    "transfers": """
        EXISTS (
            SELECT 1 FROM budget.accounts a
            JOIN ref.account_types k ON k.id = a.account_type_id
            WHERE a.id = t.to_account_id AND k.has_revolving_credit
        )
        AND NOT EXISTS (
            SELECT 1 FROM system.audit_log h
            WHERE h.table_schema = 'budget' AND h.table_name = 'transfer_templates'
              AND h.operation = 'INSERT' AND h.row_id = t.transfer_template_id
              AND h.new_data->>'category_id' IS NOT NULL
        )
        OR EXISTS (
            SELECT 1 FROM budget.statement_match_creations c
            WHERE c.transfer_id = t.id
        )
    """,
}

#: Whether the last act that changed the row's date was a user giving it one, and not a
#: move into the paycheck that day begins.  NULL where nothing has changed it.
_GIVEN_SINCE_SQL = """
    (
        SELECT last.user_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM system.audit_log m
            JOIN budget.pay_periods q
              ON q.id = (m.new_data->>'pay_period_id')::int
            WHERE m.table_schema = 'budget' AND m.table_name = '{table}'
              AND m.row_id = t.id AND m.operation = 'UPDATE'
              AND m.executed_at = last.executed_at
              AND m.old_data->>'pay_period_id'
                  IS DISTINCT FROM m.new_data->>'pay_period_id'
              AND q.start_date = (last.new_data->>'due_date')::date
        )
        FROM (
            SELECT h.user_id, h.executed_at, h.new_data
            FROM system.audit_log h
            WHERE h.table_schema = 'budget' AND h.table_name = '{table}'
              AND h.row_id = t.id AND h.operation = 'UPDATE'
              AND h.old_data->>'due_date' IS DISTINCT FROM h.new_data->>'due_date'
            ORDER BY h.id DESC LIMIT 1
        ) last
    )
"""

#: What a cleared row's ``occurs_on`` becomes.
_OCCURRENCE_KEPT_SQL = {
    "transactions": "NULL",
    "transfers": """
        CASE WHEN EXISTS (
            SELECT 1 FROM system.audit_log h
            WHERE h.table_schema = 'budget' AND h.table_name = 'recurrence_rules'
              AND h.operation = 'DELETE'
              AND (h.old_data->>'transfer_template_id')::int = t.transfer_template_id
        ) THEN t.occurs_on END
    """,
}


def _clear_sql(table: str, definition: str) -> str:
    """Return the statement that clears the dates the app chose on *table*."""
    return f"""
        UPDATE budget.{table} t
        SET due_date = NULL, occurs_on = {_OCCURRENCE_KEPT_SQL[table]}
        FROM budget.pay_periods p
        WHERE p.id = t.pay_period_id
          AND t.{definition} IS NOT NULL
          AND t.due_date = p.start_date
          AND t.due_date = {_shown_day_sql("t")}
          AND NOT {_REPEATS_SQL[table]}
          AND NOT COALESCE(
              {_GIVEN_SINCE_SQL.format(table=table)}, {_MADE_WITH_A_DAY_SQL[table]}
          )
    """


def _shown_day_sql(row: str) -> str:
    """Return the day *row* (a table alias) shows, for a row stating none."""
    return (
        f"GREATEST((SELECT p.start_date FROM budget.pay_periods p "
        f"WHERE p.id = {row}.pay_period_id), {row}.on_card_from)"
    )


def _answer_again_sql(table: str, definition: str) -> str:
    """Return the statement giving each undated row of *table* the occurrence it shows."""
    return f"""
        UPDATE budget.{table} t SET occurs_on = {_shown_day_sql("t")}
        WHERE t.{definition} IS NOT NULL
          AND t.due_date IS NULL AND t.occurs_on IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM budget.{table} s
              WHERE s.{definition} = t.{definition}
                AND s.scenario_id = t.scenario_id AND s.id <> t.id
                AND COALESCE(s.occurs_on, s.due_date, {_shown_day_sql("s")})
                    = {_shown_day_sql("t")}
          )
    """


def _remake_the_undated_index(table: str, definition: str, unpriced_only: str) -> None:
    """Drop and create *table*'s one-undated-row-per-paycheck index.

    Args:
        table: ``transactions`` or ``transfers``.
        definition: Its column naming the definition.
        unpriced_only: The predicate's last clause, which says whether a row the owner
            changed is covered.
    """
    name = f"idx_{table}_template_scenario_undated"
    op.drop_index(name, table_name=table, schema="budget")
    op.create_index(
        name, table, [definition, "scenario_id", "pay_period_id"],
        unique=True, schema="budget",
        postgresql_where=sa.text(
            f"{definition} IS NOT NULL AND occurs_on IS NULL "
            f"AND is_deleted = FALSE AND {unpriced_only}"
        ),
    )


def upgrade():
    """Let a due date be empty, then clear the ones the app chose.

    The schema goes first: PostgreSQL refuses an ``ALTER TABLE`` on a table whose
    deferred rules still wait on an ``UPDATE``.
    """
    op.alter_column("transactions", "due_date", nullable=True, schema="budget")
    op.drop_constraint(
        "ck_transfers_template_row_needs_due_date", "transfers",
        schema="budget", type_="check",
    )
    op.drop_index(
        "idx_transactions_due_date", table_name="transactions", schema="budget",
    )
    cleared = []
    for table, definition in _TABLES:
        _remake_the_undated_index(
            table, definition, "(is_override = FALSE OR due_date IS NULL)",
        )
        cleared.append(
            op.get_bind().execute(sa.text(_clear_sql(table, definition))).rowcount
        )
    print(
        f"step#6536: cleared the due date the app chose on {cleared[0]} row(s) and "
        f"{cleared[1]} transfer(s)."
    )


def downgrade():
    """Write the day each undated row shows, then require one again."""
    bind = op.get_bind()
    for table, definition in _TABLES:
        bind.execute(sa.text(_answer_again_sql(table, definition)))
        bind.execute(sa.text(
            f"UPDATE budget.{table} t SET due_date = {_shown_day_sql('t')} "
            f"WHERE t.{definition} IS NOT NULL AND t.due_date IS NULL"
        ))
    # Every rule deferred to the commit answers now, so the tables can be altered.
    bind.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
    for table, definition in _TABLES:
        _remake_the_undated_index(table, definition, "is_override = FALSE")
    op.create_index(
        "idx_transactions_due_date", "transactions", ["due_date"], schema="budget",
        postgresql_where=sa.text("due_date IS NOT NULL"),
    )
    op.create_check_constraint(
        "ck_transfers_template_row_needs_due_date", "transfers",
        "transfer_template_id IS NULL OR due_date IS NOT NULL", schema="budget",
    )
    op.alter_column("transactions", "due_date", nullable=False, schema="budget")
