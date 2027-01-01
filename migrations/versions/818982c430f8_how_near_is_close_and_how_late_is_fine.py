"""how near is close, and how many days early or late is fine

Revision ID: 818982c430f8
Revises: 490b55ccd3b5
Create Date: 2026-12-31

step#7101, task#7900 (ruling#7897)::

    auth.user_settings.close_within_amount    NEW, NOT NULL, 250.00
    auth.user_settings.early_late_days        NEW, NOT NULL, 7

**Why.**  A finished paycheck is compared with what Shekel had shown for it three months before.
How far off still counts as close, and how many days early or late do not count against it, are
the owner's to say, and these are where he says it.

**No figure moves.**  Every row takes the two he picked to start from, and only the comparison
reads them.  A static default fits every row, so each column is added in one step.

**The downgrade drops both**, and with them what an owner had changed them to.
"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "818982c430f8"
down_revision = "490b55ccd3b5"
branch_labels = None
depends_on = None

#: Each column, with the CHECK that refuses one below zero.
_CHECKS = {
    "close_within_amount": "ck_user_settings_nonneg_close_within_amount",
    "early_late_days": "ck_user_settings_nonneg_early_late_days",
}


def upgrade():
    """Add the two settings, at the figures he picked."""
    op.add_column(
        "user_settings",
        sa.Column(
            "close_within_amount", sa.Numeric(12, 2),
            server_default=sa.text("250.00"), nullable=False,
        ),
        schema="auth",
    )
    op.add_column(
        "user_settings",
        sa.Column("early_late_days", sa.Integer(), server_default="7", nullable=False),
        schema="auth",
    )
    for column, name in _CHECKS.items():
        op.create_check_constraint(name, "user_settings", f"{column} >= 0", schema="auth")


def downgrade():
    """Drop the two settings, their CHECKs first."""
    for column, name in _CHECKS.items():
        op.drop_constraint(name, "user_settings", schema="auth", type_="check")
        op.drop_column("user_settings", column, schema="auth")
