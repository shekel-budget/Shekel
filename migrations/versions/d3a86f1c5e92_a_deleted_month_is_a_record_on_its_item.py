"""a month deleted from an item is a record on the item

Revision ID: d3a86f1c5e92
Revises: fbd22e3dc59d
Create Date: 2026-12-27

Step#5217, task#7222 (the card's Decision "A month you delete is remembered by the bill
itself")::

    budget.deleted_occurrences   NEW, audited: one month its owner deleted, by its place in the
                                 item's line, or by its date where it has no place; and the card
                                 it was on, with the day it came onto it
    budget.transactions          LOSES the hidden rows that said so
    budget.transfers             LOSES the same

**Why.**  A month deleted by hand and one its item's archive put away were both a hidden row, so
nothing told them apart, and a hidden row went with its paycheck: removed and added back, the
paycheck owed the month again.  From here a hidden row says only that its item is archived.

**Which hidden rows are a deletion.**  Every one of an item that is not archived; and of one that
is, every one no longer a plan, since an archive hides plans alone.  A plan hidden on an archived
item is the archive's: whether its owner deleted it first cannot be told, and it comes back with
the item, as it did before this revision.  A deletion becomes a record and its row goes, with the
link of any envelope whose leftover was carried into it, as a delete lets one go.  Where another
row holds the month, that row is the month and no record is written.  Measured 2026-12-26 on a
copy of that day's dump, production holds one such row, in an item that is not archived.

**One with neither a place nor a date is left as it is**: nothing says which month it was.
Production has none on an item that is not archived.

**No balance, date or amount moves.**  A hidden row is in no balance, and the month it stood for is
owed by nobody on either side.

The downgrade puts each deletion's row back, hidden, out of the audit log, where the delete that
wrote the record left it, on the place or the date the record has now.  A paid transfer comes back
as a plan, as the older delete left it, and a paid bill or income still paid, saying the day its
payment said (``closed_on``).  **One whose paycheck or account is gone since has no row to
come back to**, nor has one older than the audit log keeps: the older code then owes that month
again, as it always did once a deleted month's paycheck was removed.

Review: Josh, 2026-12-27 -- APPROVED: ruling#7239, his approval of removing each deleted month's
hidden row once its item holds the record.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "d3a86f1c5e92"
down_revision = "fbd22e3dc59d"
branch_labels = None
depends_on = None

_TABLE = "deleted_occurrences"

#: Each kind of item: the record's column that names it, its table, its rows' table, the column
#: by which a row names it, and the accounts a row is on.
_KINDS = (
    (
        "transaction_template_id", "transaction_templates", "transactions", "template_id",
        ("account_id",),
    ),
    (
        "transfer_template_id", "transfer_templates", "transfers", "transfer_template_id",
        ("from_account_id", "to_account_id"),
    ),
)


def _create_the_table() -> None:
    """Create the table, with its keys, its CHECKs, its indexes and its audit trigger."""
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("transaction_template_id", sa.Integer(), nullable=True),
        sa.Column("transfer_template_id", sa.Integer(), nullable=True),
        sa.Column("place_in_line", sa.Integer(), nullable=True),
        sa.Column("occurs_on", sa.Date(), nullable=True),
        sa.Column("on_card_id", sa.Integer(), nullable=True),
        sa.Column("on_card_from", sa.Date(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "(transaction_template_id IS NULL) <> (transfer_template_id IS NULL)",
            name="ck_deleted_occurrences_one_owner",
        ),
        sa.CheckConstraint(
            "(place_in_line IS NULL) <> (occurs_on IS NULL)",
            name="ck_deleted_occurrences_a_place_or_a_date",
        ),
        sa.CheckConstraint(
            "place_in_line >= 1", name="ck_deleted_occurrences_positive_place_in_line",
        ),
        sa.CheckConstraint(
            "on_card_id IS NULL OR on_card_from IS NOT NULL",
            name="ck_deleted_occurrences_a_card_has_its_day",
        ),
        *(
            sa.ForeignKeyConstraint(
                [owner], [f"budget.{items}.id"],
                name=f"fk_{_TABLE}_{owner}", ondelete="CASCADE",
            )
            for owner, items, *_rest in _KINDS
        ),
        sa.ForeignKeyConstraint(
            ["on_card_id"], ["budget.accounts.id"],
            name=f"fk_{_TABLE}_on_card_id", ondelete="SET NULL",
        ),
        schema="budget",
    )
    for owner, *_rest in _KINDS:
        op.create_index(
            f"uq_{_TABLE}_{owner}", _TABLE, [owner, "place_in_line", "occurs_on"],
            unique=True, schema="budget",
            postgresql_where=sa.text(f"{owner} IS NOT NULL"),
            postgresql_nulls_not_distinct=True,
        )
    # ``audit_<table>``, the name the entrypoint's trigger count enumerates.  Before the first
    # row goes in: the downgrade reads each one's INSERT back.
    op.execute(f"DROP TRIGGER IF EXISTS audit_{_TABLE} ON budget.{_TABLE}")
    op.execute(
        f"CREATE TRIGGER audit_{_TABLE} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{_TABLE} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )


def _deletions(items: str, rows: str, names_it: str) -> str:
    """Return a SELECT of the hidden rows that are a deletion.

    Each as ``(id, item, place, day, card, card_from)``.
    """
    on = "account_id" if rows == "transactions" else "to_account_id"
    return (
        f"SELECT r.id, r.{names_it} AS item, r.place_in_line AS place, r.occurs_on AS day,"
        f"       CASE WHEN r.on_card_from IS NOT NULL THEN r.{on} END AS card,"
        "       r.on_card_from AS card_from"
        f"  FROM budget.{rows} AS r"
        f"  JOIN budget.{items} AS i ON i.id = r.{names_it}"
        "  JOIN ref.statuses AS s ON s.id = r.status_id"
        " WHERE r.is_deleted"
        "   AND (r.place_in_line IS NOT NULL OR r.occurs_on IS NOT NULL)"
        "   AND (i.archived_on IS NULL OR s.name <> 'Projected')"
    )


def upgrade():
    """Create the table, write each deletion into it, and delete the row that said so."""
    _create_the_table()
    for owner, items, rows, names_it, _accounts in _KINDS:
        deletions = _deletions(items, rows, names_it)
        op.execute(
            f"INSERT INTO budget.{_TABLE} "
            f"({owner}, place_in_line, occurs_on, on_card_id, on_card_from) "
            "SELECT DISTINCT ON (1, 2, 3) "
            "       d.item, d.place, CASE WHEN d.place IS NULL THEN d.day END, "
            "       d.card, d.card_from "
            f"  FROM ({deletions}) AS d "
            f" WHERE NOT EXISTS (SELECT 1 FROM budget.{rows} AS other"
            f"    WHERE other.{names_it} = d.item"
            f"      AND other.id NOT IN (SELECT id FROM ({deletions}) AS going)"
            "      AND (other.place_in_line = d.place"
            "           OR d.place IS NULL AND other.occurs_on = d.day))"
            " ORDER BY 1, 2, 3, d.id DESC"
        )
        if rows == "transactions":
            op.execute(
                "UPDATE budget.transactions SET rolled_into_id = NULL "
                f"WHERE rolled_into_id IN (SELECT id FROM ({deletions}) AS going)"
            )
        op.execute(
            f"DELETE FROM budget.{rows} WHERE id IN (SELECT id FROM ({deletions}) AS going)"
        )


def _as_it_was_hidden(rows: str) -> str:
    """Return the JSON laid over a deleted row of *rows* to put it back hidden.

    Args:
        rows: The rows' table.
    """
    day = "COALESCE(m.occurs_on, (went.old_data->>'occurs_on')::date)"
    laid_over = (
        "went.old_data || jsonb_build_object("
        "'is_deleted', TRUE, "
        "'place_in_line', m.place_in_line, "
        f"'occurs_on', {day}, "
        "'first_due_on', COALESCE((went.old_data->>'first_due_on')::date,"
        f" (went.old_data->>'due_date')::date, {day}), "
        "'category_id', (SELECT c.id FROM budget.categories AS c"
        " WHERE c.id = (went.old_data->>'category_id')::integer))"
    )
    if rows == "transactions":
        # A hidden row is carried nowhere (ck_transactions_carry_not_from_a_deleted_row), and
        # one that is settled says its day itself where no payment does (step#6236): the delete
        # took its payment in the same transaction.
        return (
            f"{laid_over} || jsonb_build_object('rolled_into_id', NULL, 'closed_on',"
            " CASE WHEN (SELECT s.is_settled FROM ref.statuses AS s"
            "   WHERE s.id = (went.old_data->>'status_id')::integer)"
            " THEN COALESCE((went.old_data->>'closed_on')::date,"
            "   (SELECT max((paid.old_data->>'settled_on')::date) FROM system.audit_log AS paid"
            "     WHERE paid.table_schema = 'budget'"
            "       AND paid.table_name = 'transaction_entries'"
            "       AND paid.operation = 'DELETE' AND paid.executed_at = went.executed_at"
            "       AND (paid.old_data->>'transaction_id')::integer = went.row_id)) END)"
        )
    return (
        f"{laid_over} || CASE WHEN (went.old_data->>'settled_figure')::numeric > 0"
        " THEN jsonb_build_object('settled_figure', NULL, 'settled_figure_source_id', NULL,"
        " 'after_balance_id', NULL,"
        " 'status_id', (SELECT s.id FROM ref.statuses AS s WHERE s.name = 'Projected'))"
        " ELSE '{\"after_balance_id\": null}'::jsonb END"
    )


def _written_columns(rows: str) -> list[str]:
    """Return the columns of *rows* a row is written with, those the database works out left out.

    Args:
        rows: The rows' table.
    """
    return [
        column["name"] for column in sa.inspect(op.get_bind()).get_columns(rows, schema="budget")
        if "computed" not in column
    ]


def downgrade():
    """Put each deletion's row back, hidden, and drop the table."""
    for owner, _items, rows, names_it, accounts in _KINDS:
        still_there = " AND ".join(
            f"EXISTS (SELECT 1 FROM budget.{table} AS k WHERE k.id = back.{column})"
            for table, column in (
                ("pay_periods", "pay_period_id"), ("scenarios", "scenario_id"),
                *(("accounts", account) for account in accounts),
            )
        )
        columns = _written_columns(rows)
        # One transaction wrote the record and took the row away, so both carry its instant.
        op.execute(
            f"INSERT INTO budget.{rows} ({', '.join(columns)}) "
            f"SELECT {', '.join(f'back.{column}' for column in columns)}"
            f"  FROM budget.{_TABLE} AS m"
            "  JOIN system.audit_log AS made"
            f"    ON made.table_schema = 'budget' AND made.table_name = '{_TABLE}'"
            "   AND made.operation = 'INSERT' AND made.row_id = m.id"
            "  JOIN system.audit_log AS went"
            f"    ON went.table_schema = 'budget' AND went.table_name = '{rows}'"
            "   AND went.operation = 'DELETE' AND went.executed_at = made.executed_at"
            f"   AND (went.old_data->>'{names_it}')::integer = m.{owner}"
            "   AND (went.old_data->>'place_in_line' = made.new_data->>'place_in_line'"
            "        OR made.new_data->>'place_in_line' IS NULL"
            "           AND went.old_data->>'occurs_on' = made.new_data->>'occurs_on')"
            " CROSS JOIN LATERAL jsonb_populate_record("
            f"NULL::budget.{rows}, {_as_it_was_hidden(rows)}) AS back"
            f" WHERE {still_there}"
            " ON CONFLICT DO NOTHING"
        )
    op.drop_table(_TABLE, schema="budget")
