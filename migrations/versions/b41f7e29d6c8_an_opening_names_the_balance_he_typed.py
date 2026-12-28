"""an opening names the balance he typed

Revision ID: b41f7e29d6c8
Revises: c5e08d3f6a41
Create Date: 2026-12-28
Review: Josh, 2026-12-28 -- APPROVED (ruling#7412): ``opened_on`` and ``opening_equity`` stop
being NOT NULL, a constraint removal

Step#7251, task#7384 (its first Decision, and the one on which openings are linked)::

    budget.account_openings   + balance_id, onto the account's own typed balance
                                (fk_account_openings_balance)
                              opened_on and opening_equity may be NULL, exactly where
                                balance_id is not (ck_account_openings_named_or_stated)
    the books boundary        + NAMED_BALANCE_ARM: the day the books open is the named
                                balance's

**Why.**  An account's opening is a balance its owner typed, and it was stored twice: here and in
``budget.account_anchor_history``, with nothing linking the two.  Whether money moved near that day
was already in it is said against a balance, so of an opening it could not be said at all.

**What is written, and that no figure moves.**  One row for each account whose governing opening
its owner stated and who typed a balance of that same day and figure: it names that balance, and
keeps the cash back, the source and the moment the owner said it.  Nothing else is written.  An
opening a migration worked out, and one stated on a day with no typed balance, stays as it is and
states its own day and figure.  Measured 2026-12-28 on a copy of the 2026-12-27 production dump:
one account of the eleven.

**The downgrade writes each named balance's day and figure into the row that names it**, which is
what the older code reads, so no figure moves on the way down either.  It lifts the refusal of an
UPDATE for that one statement.  What it forgets is which balance each row named; the upgrade finds
it again for the governing row of each account.
"""

import sqlalchemy as sa
from alembic import op

from app.opening_infrastructure import (
    LOAN_ORIGINATION_ARM,
    MATCHED_LINE_ARM,
    NAMED_BALANCE_ARM,
    RECORDED_MONEY_ARM,
    apply_opening_infrastructure,
)


# revision identifiers, used by Alembic.
revision = "b41f7e29d6c8"
down_revision = "c5e08d3f6a41"
branch_labels = None
depends_on = None

_TABLE = "account_openings"
_BALANCE_KEY = "fk_account_openings_balance"
_NAMED_OR_STATED = "ck_account_openings_named_or_stated"

#: The books boundary on each side of this revision.
_ARMS_BEFORE = (RECORDED_MONEY_ARM, MATCHED_LINE_ARM, LOAN_ORIGINATION_ARM)
_ARMS_AFTER = (
    RECORDED_MONEY_ARM, MATCHED_LINE_ARM, LOAN_ORIGINATION_ARM, NAMED_BALANCE_ARM,
)

#: The first of a day's equal balances: the one typed with the opening, so none typed after it
#: that day is left before the account's first.
_NAME_THE_STATED_SQL = """
INSERT INTO budget.account_openings
       (account_id, balance_id, source_id, opening_rewards, created_at)
SELECT o.account_id, typed.id, o.source_id, o.opening_rewards, o.created_at
FROM budget.account_openings o
JOIN ref.account_opening_sources s ON s.id = o.source_id AND s.name = 'user_declared'
CROSS JOIN LATERAL (
    SELECT h.id FROM budget.account_anchor_history h
    WHERE h.account_id = o.account_id
      AND h.observed_on = o.opened_on
      AND h.anchor_balance = o.opening_equity
      AND h.statement_import_id IS NULL
    ORDER BY h.created_at, h.id
    LIMIT 1
) AS typed
WHERE o.id IN (SELECT max(id) FROM budget.account_openings GROUP BY account_id)
ORDER BY o.account_id
"""

_STATE_THE_NAMED_SQL = """
UPDATE budget.account_openings o
SET opened_on = h.observed_on, opening_equity = h.anchor_balance
FROM budget.account_anchor_history h
WHERE h.id = o.balance_id
"""


def _fire_deferred() -> None:
    """Run the deferred rules now: PostgreSQL alters no table with one still waiting."""
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    op.execute("SET CONSTRAINTS ALL DEFERRED")


def upgrade():
    """Let an opening name a typed balance, and name each one its owner typed."""
    _fire_deferred()
    op.add_column(
        _TABLE, sa.Column("balance_id", sa.Integer(), nullable=True), schema="budget",
    )
    for column in ("opened_on", "opening_equity"):
        op.alter_column(_TABLE, column, nullable=True, schema="budget")
    op.create_foreign_key(
        _BALANCE_KEY, _TABLE, "account_anchor_history",
        ["account_id", "balance_id"], ["account_id", "id"],
        source_schema="budget", referent_schema="budget", ondelete="NO ACTION",
    )
    op.create_check_constraint(
        _NAMED_OR_STATED, _TABLE,
        "num_nonnulls(opened_on, opening_equity)"
        " = CASE WHEN balance_id IS NULL THEN 2 ELSE 0 END",
        schema="budget",
    )
    apply_opening_infrastructure(op.execute, arms=_ARMS_AFTER)
    op.execute(_NAME_THE_STATED_SQL)
    _fire_deferred()


def downgrade():
    """Write each named balance's day and figure into its row, and drop the name."""
    _fire_deferred()
    op.drop_constraint(_NAMED_OR_STATED, _TABLE, schema="budget", type_="check")
    op.execute("ALTER TABLE budget.account_openings DISABLE TRIGGER ck_append_only")
    op.execute(_STATE_THE_NAMED_SQL)
    _fire_deferred()
    op.execute("ALTER TABLE budget.account_openings ENABLE TRIGGER ck_append_only")
    apply_opening_infrastructure(op.execute, arms=_ARMS_BEFORE)
    for column in ("opened_on", "opening_equity"):
        op.alter_column(_TABLE, column, nullable=False, schema="budget")
    op.drop_constraint(_BALANCE_KEY, _TABLE, schema="budget", type_="foreignkey")
    op.drop_column(_TABLE, "balance_id", schema="budget")
