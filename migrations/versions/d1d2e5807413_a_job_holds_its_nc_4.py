"""a job holds its NC-4's two entries

Revision ID: d1d2e5807413
Revises: e7b4a91d05c2
Create Date: 2026-12-21

step#2682, task#5245 and task#5325; rulings **ruling#5239**,
**ruling#5240** and **ruling#5241**::

    salary.salary_profiles    + state_withholding_allowances
                                (integer, NULL, CHECK >= 0)
                              + state_extra_withholding
                                (numeric(12,2), NOT NULL, default 0,
                                 CHECK a whole number of dollars >= 0)
                              + CHECK the additional amount is 0 where
                                the allowances are NULL

**What the columns hold.**  The two entries of the employee's state
withholding certificate, North Carolina's Form NC-4: line 1, "Total number of
allowances you are claiming", and line 2, "Additional amount, if any, you want
withheld from each payroll period (Enter whole dollars)".  An employer
withholds on them under NCDOR's NC-30 (ruling#5239: $2,500 a year off for each
allowance; ruling#5240: line 2 on top of each paycheck's figure).  Nothing
prices on them at this revision: the paycheck's state line moves onto NC-30 in
task#5246.

**``state_withholding_allowances`` is NULL where the owner has not answered**, because
NULL is an answer of its own (ruling#5241): no NC-4 on file, which NC-30
Section 13 withholds "as if the employee is single with no withholding
allowances", and which a head of household's 0 allowances is not ($103 against
$93 on a made-up $3,000.00 biweekly in 2026).  A stored 0 could not say it.

**``state_extra_withholding`` is a whole number of dollars**, because
line 2 asks for whole dollars, and NOT NULL at 0, because a blank line 2 asks
for no additional amount.  A static default fits every existing row, so the
column is NOT NULL from the start rather than added nullable and tightened.

**An additional amount needs the allowances answered** (task#5325), because
line 2 is the certificate's: a NULL line 1 says the employer holds no NC-4, so
the pair NULL and $20 states two facts that cannot both hold.  The salary
form's doors refuse it in words; the check is their backstop.  Every existing
row is NULL and 0 when the check is added, so it holds from the start.

**No backfill, and none is owed** (the card's design): an existing profile is
blank until its owner answers, which is what it was before this revision, an
employer holding no NC-4 the app knows of.

**The downgrade drops both columns and their checks, and REFUSES, naming the
jobs, while any job has answered.**  The schema it restores has no place for
an answer, and a later upgrade brings each job back blank, so an answered job
would come back priced as one with no NC-4 on file until its owner answers
again; the sibling ``0fe9c332b9b0`` refuses its downgrade the same way where a
stated fact would be lost.  A job has answered exactly when its allowances are
not NULL: the third check makes an amount without them unstorable.  With the
refusal, the downgrade drops only what the upgrade restores, so it loses no
stated fact: no ``Review:`` line is owed.
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "d1d2e5807413"
down_revision = "e7b4a91d05c2"
branch_labels = None
depends_on = None

_TABLE = "salary_profiles"
_SCHEMA = "salary"
_ALLOWANCES = "state_withholding_allowances"
_ADDITIONAL = "state_extra_withholding"

# The two checks as ``app.models.salary_profile`` states them at this
# revision.  Literal here, as every migration states its own DDL: a migration
# is history and must not move when the model does.
_ALLOWANCES_CHECK = "ck_salary_profiles_nonneg_state_withholding_allowances"
_ALLOWANCES_PREDICATE = f"{_ALLOWANCES} >= 0"
_ADDITIONAL_CHECK = "ck_salary_profiles_state_extra_withholding_whole_dollars"
_ADDITIONAL_PREDICATE = (
    f"{_ADDITIONAL} >= 0 AND {_ADDITIONAL} = trunc({_ADDITIONAL})"
)
_PAIR_CHECK = "ck_salary_profiles_state_extra_withholding_needs_allowances"
_PAIR_PREDICATE = f"{_ALLOWANCES} IS NOT NULL OR {_ADDITIONAL} = 0"


def refuse_answers_the_upgrade_would_not_restore(bind: sa.Connection) -> None:
    """Raise when any job has answered an NC-4 entry a later upgrade brings back blank.

    Args:
        bind: The migration's connection.

    Raises:
        RuntimeError: Naming every such job with its two entries, which the
            downgrade would otherwise lose, and the two ways through: restore
            a dump taken at or before the older revision (what a genuine
            downgrade means, ``deploy/shekel-deploy.sh``), or clear each job's
            entries in place, by the UPDATE the message gives, and enter them
            again after upgrading.
    """
    # The allowances alone decide: an amount beside NULL ones is what
    # ``_PAIR_CHECK`` refuses, and the check stands until the downgrade
    # drops it after this.
    rows = bind.execute(sa.text(
        f"SELECT id, user_id, {_ALLOWANCES} AS allowances, "
        f"{_ADDITIONAL} AS additional FROM {_SCHEMA}.{_TABLE} "
        f"WHERE {_ALLOWANCES} IS NOT NULL ORDER BY id"
    )).all()
    if rows:
        named = ", ".join(
            f"id={row.id} user_id={row.user_id} {_ALLOWANCES}={row.allowances} "
            f"{_ADDITIONAL}={row.additional}"
            for row in rows
        )
        ids = ", ".join(str(row.id) for row in rows)
        raise RuntimeError(
            f"Cannot downgrade: {len(rows)} salary profile(s) hold an answered "
            f"NC-4 ({named}), and the schema this downgrade restores has no "
            "place for it (ruling#5241).  Restore a dump taken at or before "
            f"revision {down_revision} instead.  Or, to downgrade in place, "
            f"first run UPDATE {_SCHEMA}.{_TABLE} SET {_ALLOWANCES} = NULL, "
            f"{_ADDITIONAL} = 0 WHERE id IN ({ids}); and enter each NC-4 named "
            "here again after upgrading."
        )


def upgrade():
    """Add the NC-4's two entries, every existing job blank, and bound them."""
    op.add_column(
        _TABLE, sa.Column(_ALLOWANCES, sa.Integer(), nullable=True),
        schema=_SCHEMA,
    )
    op.add_column(
        _TABLE,
        sa.Column(
            _ADDITIONAL, sa.Numeric(12, 2), nullable=False,
            server_default=sa.text("0"),
        ),
        schema=_SCHEMA,
    )
    op.create_check_constraint(
        _ALLOWANCES_CHECK, _TABLE, _ALLOWANCES_PREDICATE, schema=_SCHEMA,
    )
    op.create_check_constraint(
        _ADDITIONAL_CHECK, _TABLE, _ADDITIONAL_PREDICATE, schema=_SCHEMA,
    )
    op.create_check_constraint(
        _PAIR_CHECK, _TABLE, _PAIR_PREDICATE, schema=_SCHEMA,
    )


def downgrade():
    """Drop the two entries and their checks, refusing while a job has answered either."""
    refuse_answers_the_upgrade_would_not_restore(op.get_bind())
    op.drop_constraint(_PAIR_CHECK, _TABLE, type_="check", schema=_SCHEMA)
    op.drop_constraint(_ADDITIONAL_CHECK, _TABLE, type_="check", schema=_SCHEMA)
    op.drop_constraint(_ALLOWANCES_CHECK, _TABLE, type_="check", schema=_SCHEMA)
    op.drop_column(_TABLE, _ADDITIONAL, schema=_SCHEMA)
    op.drop_column(_TABLE, _ALLOWANCES, schema=_SCHEMA)
