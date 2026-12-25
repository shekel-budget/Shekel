"""a price names the series it is in, and so does each row it prices

Revision ID: 9d4e6a2b7c31
Revises: 6b51949c2c1b
Create Date: 2026-12-23

Step#5216, task#6205 (its Decisions "How the price of a bill left from an old
schedule is stored" and "Which price a bill the line takes in reads").  A price
belongs to one schedule, $1,200.00 a month or $600.00 a paycheck, and it was
stored and read by date alone.  A change of how often a bill repeats leaves the
old schedule's unpaid bill due (ruling#5684), so rent of $1,200.00 due Dec 15,
made $600.00 every paycheck on Dec 10, read $600.00 on Dec 15.  Bills of the two
schedules can fall on interleaved dates, so no date tells them apart: a number on
each price and on each row says which series of prices it is in.

What it does
------------

1. ``budget.template_amount_versions.series_number``: ``NOT NULL``, 1 on every
   price.  Its two partial unique indexes gain it between the definition and the
   date, so a definition holds at most one price a day, and at most one first
   price with no date, IN EACH SERIES.
2. ``budget.transactions.series_number``: ``NOT NULL``, 1 on every row, each of
   which names a definition (``b7bf7238c785``).
3. ``budget.transfers.series_number``: 1 on every transfer naming a definition,
   NULL on one that names none, which owns its figure.  The CHECK is one way,
   because ``transfer_template_id`` is ``ON DELETE SET NULL``: a transfer may
   outlive the definition its number was about.
4. A CHECK on each: a number is at least 1.

**1 is a fact, not a guess**: every definition holds one series today, because
nothing before this revision could open a second.  So no price on any day moves
and no row reads another price than it did.  The two ``NOT NULL`` columns are
added with a default of 1, which every existing row takes with no UPDATE and so
no audit row, and the default is dropped in the same step: a writer that forgets
the number is refused rather than given one.

**Locking.**  Each statement takes its table exclusively, and the upgrade's one
transaction holds all three tables until it commits.  Little is done while they are
held: a column added with a constant default rewrites nothing, and the tables hold
hundreds of rows (171 prices, 808 transactions and 262 transfers on the 2026-12-22
production dump).

Downgrade
---------

Drops the columns and gives both indexes their old key.  **Refused, by name and
with nothing written, while a definition holds a second series**, which the first
change of how often an item repeats opens: the old key cannot hold two prices of
one day, and older code would read an old bill at the new schedule's price.  From
then on the way back is the backup taken before this revision.

Review: Josh, 2026-12-23 -- APPROVED (ruling#6328): it drops two unique indexes
and re-creates each with one more column, and its undo stops working at the first
change of how often an item repeats.
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "9d4e6a2b7c31"
down_revision = "6b51949c2c1b"
branch_labels = None
depends_on = None

_PRICES = "template_amount_versions"
_COLUMN = "series_number"

#: Each partial unique index on the prices, by the owner column it covers.
_INDEXES = {
    "transaction_template_id": "uq_template_amount_versions_transaction_effective",
    "transfer_template_id": "uq_template_amount_versions_transfer_effective",
}

#: The one table whose rows need not name a definition.
_NUMBERED_WHERE_OWNED = "transfers"
_NAMES_ITS_SERIES = "ck_transfers_template_row_names_its_series"

_TABLES = (_PRICES, "transactions", _NUMBERED_WHERE_OWNED)

_NUMBER_EACH_DEFINITIONS_TRANSFER = sa.text(
    "UPDATE budget.transfers SET series_number = 1 "
    "WHERE transfer_template_id IS NOT NULL"
)

#: The downgrade's refusal predicate, one row a definition.
HOLDS_A_SECOND_SERIES = (
    "SELECT transaction_template_id, transfer_template_id, "
    "max(series_number) AS series "
    "FROM budget.template_amount_versions WHERE series_number > 1 "
    "GROUP BY transaction_template_id, transfer_template_id ORDER BY 1, 2"
)


def _recreate_the_indexes(*middle: str) -> None:
    """Rebuild both partial unique indexes over ``(owner, *middle, effective_date)``.

    Args:
        *middle: The columns between the definition and the date.
    """
    for owner, name in _INDEXES.items():
        op.drop_index(name, table_name=_PRICES, schema="budget")
        op.create_index(
            name, _PRICES, [owner, *middle, "effective_date"], unique=True,
            schema="budget",
            postgresql_where=sa.text(f"{owner} IS NOT NULL"),
            postgresql_nulls_not_distinct=True,
        )


def upgrade():
    """Number every price and every definition's row 1, and key the prices by it."""
    for table in _TABLES:
        if table == _NUMBERED_WHERE_OWNED:
            op.add_column(
                table, sa.Column(_COLUMN, sa.Integer(), nullable=True),
                schema="budget",
            )
            op.get_bind().execute(_NUMBER_EACH_DEFINITIONS_TRANSFER)
            op.create_check_constraint(
                _NAMES_ITS_SERIES, table,
                "transfer_template_id IS NULL OR series_number IS NOT NULL",
                schema="budget",
            )
        else:
            op.add_column(
                table,
                sa.Column(
                    _COLUMN, sa.Integer(), nullable=False,
                    server_default=sa.text("1"),
                ),
                schema="budget",
            )
            op.alter_column(
                table, _COLUMN, existing_type=sa.Integer(),
                existing_nullable=False, server_default=None, schema="budget",
            )
        op.create_check_constraint(
            f"ck_{table}_positive_{_COLUMN}", table, f"{_COLUMN} >= 1",
            schema="budget",
        )
    _recreate_the_indexes(_COLUMN)


def downgrade():
    """Give the prices their old key and drop the numbers.

    Raises:
        RuntimeError: A definition holds a second series, which the old key and the
            code below this revision cannot represent (the module docstring).
    """
    held = op.get_bind().execute(sa.text(HOLDS_A_SECOND_SERIES)).all()
    if held:
        raise RuntimeError(
            f"{len(held)} definition(s) hold more than one price series, which the "
            f"schema below 9d4e6a2b7c31 cannot: it keeps one price a day for each "
            f"definition, and code reading it would price a bill left due by an old "
            f"schedule at the new schedule's price.  Restore the backup taken before "
            f"9d4e6a2b7c31 instead.  (transaction_template_id, transfer_template_id, "
            f"newest series): {[tuple(row) for row in held]}.  "
            f"Inspect: {HOLDS_A_SECOND_SERIES};"
        )
    _recreate_the_indexes()
    op.drop_constraint(
        _NAMES_ITS_SERIES, _NUMBERED_WHERE_OWNED, schema="budget", type_="check",
    )
    for table in _TABLES:
        op.drop_constraint(
            f"ck_{table}_positive_{_COLUMN}", table, schema="budget", type_="check",
        )
        op.drop_column(table, _COLUMN, schema="budget")
