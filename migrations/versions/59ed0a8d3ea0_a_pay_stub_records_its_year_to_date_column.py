"""a pay stub records its year-to-date column

Revision ID: 59ed0a8d3ea0
Revises: a7c4e9b2d6f1
Create Date: 2026-12-21

Step#2637's task#5252, rulings ruling#5247 ("A stub's year-to-date figures
live on the pay stub alone") and ruling#5249 ("The five year-to-date boxes are
required on each stub saved")::

    salary.pay_stubs               + ytd_gross   Numeric(12, 2) NULL
                                     ck_pay_stubs_ytd_gross_covers_base_pay
    salary.pay_stub_withholdings   + ytd_amount  Numeric(12, 2) NULL
                                     ck_pay_stub_withholdings_ytd_covers_amount

**What changes.**  A pay stub prints a year-to-date column beside the current
one: the gross and each tax counted from the year's first paycheck through
this one.  The employer counts the year's Social Security limit and Medicare
surtax threshold by that column, so it is the stub's own fact, recorded where
the stub's other figures are: the year-to-date gross on the stub's row, and
each tax's beside its amount on the tax's row.

**Nullable for the stubs saved before it, and for them alone.**  A stub saved
before this revision was transcribed without its year-to-date column, and no
figure the app holds can stand in for one (the app's own count of the year is
exactly what the column corrects).  So each existing row keeps ``NULL``,
meaning "not entered", with no backfill.  The entry door requires all five on
every stub it saves, new or edited (ruling#5249), so ``NULL`` is only ever a
stub not saved since this revision.

**The CHECKs** are the door's refusals' backstops, one in each row: the year
to date includes this paycheck, so it is never below the row's own figure --
the tax's amount, and on the stub's row its base pay, which the gross holds
(base pay plus earnings that are never negative).  That makes each column
never negative as well, through the row's own figure's CHECK
(``ck_pay_stub_withholdings_nonneg_amount``, ``ck_pay_stubs_positive_base_pay``).
A separate ``>= 0`` CHECK is not added: no row could break it without
breaking the one above first, so no write could ever show it working.
A ``NULL`` passes the CHECK (a CHECK refuses only a false result).  The door's
cross-row rule, a tax's year to date never above the stub's year-to-date
gross, has no CHECK: a CHECK sees one row.

**The downgrade REFUSES while any stub records a year-to-date figure** (the
principle of ruling **R-SAL47**, "Refuse while stubs exist", for user-entered
data): dropping the columns would destroy figures the owner typed, which
nothing can re-derive.  It raises a ``RuntimeError`` naming the count before
writing anything.  With none recorded the columns hold nothing, and dropping
them loses nothing.

No ``app`` import: the SQL is this revision's own.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = "59ed0a8d3ea0"
down_revision = "a7c4e9b2d6f1"
branch_labels = None
depends_on = None


_SCHEMA = "salary"

#: Each table's new column.
_COLUMNS = {
    "pay_stubs": "ytd_gross",
    "pay_stub_withholdings": "ytd_amount",
}

#: Each table's new CHECK, ``{name: SQL}``, as the models state it.
_CHECKS = {
    "pay_stubs": {
        "ck_pay_stubs_ytd_gross_covers_base_pay": "ytd_gross >= base_pay",
    },
    "pay_stub_withholdings": {
        "ck_pay_stub_withholdings_ytd_covers_amount": "ytd_amount >= amount",
    },
}

#: How many stubs record any year-to-date figure: what a downgrade would lose.
_RECORDED_COUNT_SQL = (
    "SELECT COUNT(*) FROM salary.pay_stubs AS stub "
    "WHERE stub.ytd_gross IS NOT NULL OR EXISTS ("
    "SELECT 1 FROM salary.pay_stub_withholdings AS tax "
    "WHERE tax.pay_stub_id = stub.id AND tax.ytd_amount IS NOT NULL)"
)


def _refuse_while_a_figure_is_recorded(bind: sa.Connection) -> None:
    """Stop the downgrade before it writes anything if any stub records a year-to-date figure.

    Args:
        bind: A SQLAlchemy connection to count the rows on.

    Raises:
        RuntimeError: When any stub records one, naming how many.
    """
    count = bind.execute(sa.text(_RECORDED_COUNT_SQL)).scalar()
    if count:
        raise RuntimeError(
            f"{count} pay stub(s) record year-to-date figures; downgrading past "
            "59ed0a8d3ea0 would drop them, and nothing can re-derive what the "
            "owner typed.  Diagnose with: " + _RECORDED_COUNT_SQL
        )


def upgrade():
    """Add each table's year-to-date column, nullable, then its CHECKs."""
    for table, column in _COLUMNS.items():
        op.add_column(
            table,
            sa.Column(column, sa.Numeric(12, 2), nullable=True),
            schema=_SCHEMA,
        )
        for name, sql in _CHECKS[table].items():
            op.create_check_constraint(name, table, sql, schema=_SCHEMA)


def downgrade():
    """Drop each CHECK and column, refusing first while any figure is recorded.

    Raises:
        RuntimeError: When any stub records a year-to-date figure.
    """
    _refuse_while_a_figure_is_recorded(op.get_bind())
    for table, column in _COLUMNS.items():
        for name in _CHECKS[table]:
            op.drop_constraint(name, table, schema=_SCHEMA, type_="check")
        op.drop_column(table, column, schema=_SCHEMA)
