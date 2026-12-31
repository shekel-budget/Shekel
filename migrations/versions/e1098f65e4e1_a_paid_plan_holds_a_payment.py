"""a plan that is paid holds a payment, or says the day it was closed

Revision ID: e1098f65e4e1
Revises: dc7a2556c5de
Create Date: 2026-12-30

step#6239, task#7735, by its second Decision::

    budget.transactions              + ck_transactions_paid_holds_a_payment (at commit)
    budget.financial_event_shares    + ck_transactions_paid_holds_a_payment (at commit)

**Why.**  A bill, a deposit or an envelope that is paid leaves the forecast.  With no payment and
no closing day nothing is recorded in its place, on a day no page can show, and only code kept
that from happening.  A bill can hold several payments from this step on, and taking one back is
an act of its own, so the database asks it too (:mod:`app.event_infrastructure`).

A transfer is not held to it: one closed at $0.00 says no day.

  1. **It refuses, writing nothing**, while a plan is in that state.
  2. It installs the rule, asked as a save ends.

**The downgrade** takes the rule off, and no row changes.
"""
import sqlalchemy as sa
from alembic import op

from app.event_infrastructure import apply_paid_plan_rule, remove_paid_plan_rule


# revision identifiers, used by Alembic.
revision = "e1098f65e4e1"
down_revision = "dc7a2556c5de"
branch_labels = None
depends_on = None


_SAYS_NEITHER = """
SELECT plan.id, plan.name FROM budget.transactions AS plan
  JOIN ref.statuses AS status ON status.id = plan.status_id
 WHERE status.is_settled AND plan.closed_on IS NULL AND NOT EXISTS (
       SELECT 1 FROM budget.financial_event_shares AS share
        WHERE share.transaction_id = plan.id AND NOT share.is_purchase
 ) ORDER BY plan.id
"""


def upgrade():
    """Refuse a paid plan that says nothing of how it was paid, then install the rule."""
    found = op.get_bind().execute(sa.text(_SAYS_NEITHER)).all()
    if found:
        named = "; ".join(f"{row.name} ({row.id})" for row in found)
        raise RuntimeError(
            f"step#6239 refuses: {named} is paid, holds no payment and says no day it was "
            "closed.  Nothing was written.  Mark it unpaid, or say the day it was closed.  "
            f"List them with: {_SAYS_NEITHER.strip()}"
        )
    apply_paid_plan_rule(op.execute)


def downgrade():
    """Take the rule off."""
    remove_paid_plan_rule(op.execute)
