"""a share says whether it was bought, and is not a payment

Revision ID: dc7a2556c5de
Revises: a3f6c8e1d527
Create Date: 2026-12-30

step#6239, task#7734, by its first Decision::

    budget.financial_event_shares    + is_purchase

**Why.**  Whether money was a payment or a purchase was worked out from its plan being paid.  So
money recorded for a bill that is still open could only be a purchase, and a bill could not be
paid in parts.  Each share says it now, once, when it is recorded.

  1. **It refuses, writing nothing**, while a plan that is paid and names no closing day holds
     several shares: the old rule calls each of them its payment, and no act ever recorded a
     second.
  2. ``is_purchase`` takes the old rule's answer: a share of a paid plan that names no closing
     day is its payment, any other plan's share is a purchase, and a transfer's never is.
  3. It is then required, with no default, so an act that forgets to say is refused, and a
     transfer's share that says it was bought is refused by a CHECK.

**No figure moves**: every reader is given the answer it worked out before.

**The downgrade** drops the column.  It refuses while the old rule would read any share
otherwise: a payment of a plan still open, a second payment, or a payment beside a purchase.

**An image from before this revision records money without the column**, which the column
refuses.  So undoing the release that carries it is a restore of the dump its deploy took, never
the older image on this database.
"""
import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "dc7a2556c5de"
# ``dev``'s newest when this was last pointed, 2026-12-31 (one head).  Another lane landing a
# revision first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses:
# re-point this at the measured head as the last edit before the pull request.
down_revision = "a3f6c8e1d527"
branch_labels = None
depends_on = None


_TRANSFER_CHECK = "ck_financial_event_shares_transfer_is_no_purchase"

#: PostgreSQL alters no table with a deferred rule still waiting on it.  One waits where an older
#: revision wrote these rows in the same transaction, and this one's fill then queues another for
#: each: so none waits while it runs.
_NONE_WAITS = "SET CONSTRAINTS ALL IMMEDIATE"
_THEY_WAIT_AGAIN = "SET CONSTRAINTS ALL DEFERRED"

#: Each plan's share, with what the old rule says of it.
_BY_THE_OLD_RULE = """
SELECT share.id, plan.id AS plan_id, plan.name AS plan,
       NOT (status.is_settled AND plan.closed_on IS NULL) AS was_bought,
       COUNT(*) OVER (PARTITION BY plan.id) AS held
  FROM budget.financial_event_shares AS share
  JOIN budget.transactions AS plan ON plan.id = share.transaction_id
  JOIN ref.statuses AS status ON status.id = plan.status_id
"""

_SEVERAL_PAYMENTS = f"""
SELECT DISTINCT plan_id, plan, held FROM ({_BY_THE_OLD_RULE}) AS told
 WHERE NOT was_bought AND held > 1 ORDER BY plan_id
"""

_FILL = """
UPDATE budget.financial_event_shares AS share
   SET is_purchase = share.transaction_id IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM budget.transactions AS plan
         JOIN ref.statuses AS status ON status.id = plan.status_id
        WHERE plan.id = share.transaction_id AND status.is_settled AND plan.closed_on IS NULL
   )
"""

_READS_OTHERWISE = f"""
SELECT DISTINCT told.plan_id, told.plan, told.held
  FROM ({_BY_THE_OLD_RULE}) AS told
  JOIN budget.financial_event_shares AS share ON share.id = told.id
 WHERE share.is_purchase <> told.was_bought OR (NOT told.was_bought AND told.held > 1)
 ORDER BY told.plan_id
"""


def _refuse(sql: str, why: str) -> None:
    """Refuse, naming each plan *sql* finds and how many records it holds.

    Args:
        sql: The query that finds them.
        why: What is wrong with them, and what puts it right.

    Raises:
        RuntimeError: When it finds any.
    """
    found = op.get_bind().execute(sa.text(sql)).all()
    if found:
        named = "; ".join(f"{row.plan} ({row.plan_id}) holds {row.held}" for row in found)
        raise RuntimeError(
            f"step#6239 refuses: {named}.  {why}  Nothing was written.  "
            f"List them with: {sql.strip()}"
        )


def upgrade():
    """Refuse a plan that holds two payments, then have each share say what it is."""
    _refuse(
        _SEVERAL_PAYMENTS,
        "A plan that is paid holds one payment, and no page ever recorded a second: take off "
        "the one that did not happen.",
    )
    op.execute(_NONE_WAITS)
    op.add_column(
        "financial_event_shares", sa.Column("is_purchase", sa.Boolean(), nullable=True),
        schema="budget",
    )
    op.execute(_FILL)
    op.alter_column("financial_event_shares", "is_purchase", nullable=False, schema="budget")
    op.create_check_constraint(
        _TRANSFER_CHECK, "financial_event_shares",
        "transaction_id IS NOT NULL OR NOT is_purchase", schema="budget",
    )
    op.execute(_THEY_WAIT_AGAIN)


def downgrade():
    """Refuse a share the old rule would read otherwise, then drop what each says."""
    _refuse(
        _READS_OTHERWISE,
        "Before this revision a plan's payment and its purchases were told apart by its being "
        "paid, and these would be told apart wrongly.  Restore the dump taken before the "
        "upgrade.",
    )
    op.execute(_NONE_WAITS)
    op.drop_constraint(_TRANSFER_CHECK, "financial_event_shares", schema="budget")
    op.drop_column("financial_event_shares", "is_purchase", schema="budget")
    op.execute(_THEY_WAIT_AGAIN)
