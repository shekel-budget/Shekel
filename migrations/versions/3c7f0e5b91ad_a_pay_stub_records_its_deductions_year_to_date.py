"""a pay stub records its pre-tax deductions' year to date

Revision ID: 3c7f0e5b91ad
Revises: d3b8f1a6c274
Create Date: 2026-12-30

Step#7663's task#7708, ruling#7701 ("Each pre-tax deduction's year to date
sits beside it on the Pay Stub page, required on each save")::

    salary.pay_stub_line_amounts   + ytd_amount  Numeric(12, 2) NULL
                                     ck_pay_stub_line_amounts_ytd_covers_amount
    salary.pay_stub_one_offs       + ytd_amount  Numeric(12, 2) NULL
                                     ck_pay_stub_one_offs_ytd_covers_amount

**What changes.**  A pay stub prints a year to date beside each deduction, as
it does beside its gross and its taxes, whose figures revision
``59ed0a8d3ea0`` gave a place.  The year's taxable wages are its gross less
its pre-tax deductions, so a year measured from a stub needs both; with no
place for the second, the Taxes tab added up the deductions of the paychecks
the app had saved and left out every paycheck before its records.  Each
figure goes beside the amount it belongs to: a paycheck line's on the stub's
line row, a one-off's on the one-off's.

**Nullable, for two reasons.**  A row saved before this revision was
transcribed without the figure, and nothing the app holds can stand in for
it, so each keeps ``NULL``, "not entered", with no backfill.  And only the
two pre-tax kinds are asked for one: no other kind's year to date is read by
anything, and a row under one keeps ``NULL``.  Which kinds those are is the
kind table's answer (``app.services.paycheck_line_kinds``), so the rule that
a pre-tax row carries the figure is the entry door's, not a CHECK naming ids.

**The CHECKs** are the door's refusal's backstop, as the tax rows' is: the
year to date includes this paycheck, so it is never below the row's own
figure, and so never negative through ``ck_pay_stub_line_amounts_nonneg_amount``
and ``ck_pay_stub_one_offs_nonneg_amount``.  A ``NULL`` passes.

**The downgrade REFUSES while any row records one** (the principle of ruling
**R-SAL47**, "Refuse while stubs exist", for user-entered data): dropping the
columns would destroy figures the owner typed, which nothing can re-derive.
It raises a ``RuntimeError`` naming the count before writing anything.

No ``app`` import: the SQL is this revision's own.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = "3c7f0e5b91ad"
down_revision = "d3b8f1a6c274"
branch_labels = None
depends_on = None


_SCHEMA = "salary"

#: The new column, the same on each table.
_COLUMN = "ytd_amount"

#: Each table's new CHECK, ``{name: SQL}``, as the models state it.
_CHECKS = {
    "pay_stub_line_amounts": {
        "ck_pay_stub_line_amounts_ytd_covers_amount": "ytd_amount >= amount",
    },
    "pay_stub_one_offs": {
        "ck_pay_stub_one_offs_ytd_covers_amount": "ytd_amount >= amount",
    },
}

#: How many stubs record one: what a downgrade would lose.
_RECORDED_COUNT_SQL = (
    "SELECT COUNT(*) FROM salary.pay_stubs AS stub "
    "WHERE EXISTS (SELECT 1 FROM salary.pay_stub_line_amounts AS line "
    "WHERE line.pay_stub_id = stub.id AND line.ytd_amount IS NOT NULL) "
    "OR EXISTS (SELECT 1 FROM salary.pay_stub_one_offs AS one_off "
    "WHERE one_off.pay_stub_id = stub.id AND one_off.ytd_amount IS NOT NULL)"
)


def _refuse_while_a_figure_is_recorded(bind: sa.Connection) -> None:
    """Stop the downgrade before it writes anything if any stub records such a figure.

    Args:
        bind: A SQLAlchemy connection to count the rows on.

    Raises:
        RuntimeError: When any stub records one, naming how many.
    """
    count = bind.execute(sa.text(_RECORDED_COUNT_SQL)).scalar()
    if count:
        raise RuntimeError(
            f"{count} pay stub(s) record a deduction's year to date; downgrading "
            "past 3c7f0e5b91ad would drop it, and nothing can re-derive what the "
            "owner typed.  Diagnose with: " + _RECORDED_COUNT_SQL
        )


def upgrade():
    """Add each table's year-to-date column, nullable, then its CHECK."""
    for table, checks in _CHECKS.items():
        op.add_column(
            table,
            sa.Column(_COLUMN, sa.Numeric(12, 2), nullable=True),
            schema=_SCHEMA,
        )
        for name, sql in checks.items():
            op.create_check_constraint(name, table, sql, schema=_SCHEMA)


def downgrade():
    """Drop each CHECK and column, refusing first while any figure is recorded.

    Raises:
        RuntimeError: When any stub records a deduction's year to date.
    """
    _refuse_while_a_figure_is_recorded(op.get_bind())
    for table, checks in _CHECKS.items():
        for name in checks:
            op.drop_constraint(name, table, schema=_SCHEMA, type_="check")
        op.drop_column(table, _COLUMN, schema=_SCHEMA)
