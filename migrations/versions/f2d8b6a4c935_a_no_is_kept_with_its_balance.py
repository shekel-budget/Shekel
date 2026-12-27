"""a No is kept with the balance it is about

Revision ID: f2d8b6a4c935
Revises: f0efafc440bd
Create Date: 2026-12-26

Step#7183::

    budget.unexplained_drop_answers     NEW, audited; one row for each balance typed for a
                                        card that an automatic payment was answered No about

**Why.**  A balance typed for a card lower than its records come to is asked about, and a No
says two things: this payment is not in that balance, and, with no other left to ask about,
no planned payment explains the drop.  Both were read off the payment
(``budget.transfers.after_balance_id``), so an amount typed over that payment later brought
the question back.  The second is a fact about the balance and is kept beside it from here on
(:mod:`app.models.unexplained_drop_answer`).

**The rows written are the ones the code before this revision reads as that answer**: the
balance named by each payment into a card whose amount the card works out
(:data:`_ANSWERED`).  Production held none when this was written (2026-12-26); one given
before the release is what it is for.

**No figure moves**, and nothing on any payment changes.

**The downgrade drops the table, and REFUSES, naming the cards, where that would lose an
answer.**  The code it goes back to reads the answers off the payments, where the upgrade
left them, so most lose nothing.  One whose payment has since been typed over, or whose
payment is gone, stands here alone.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "f2d8b6a4c935"
down_revision = "f0efafc440bd"
branch_labels = None
depends_on = None

_TABLE = "unexplained_drop_answers"

#: Each balance an automatic payment names as one it is not in: ``(account_id, anchor_id)``.
#: A payment with no amount source has an amount of its own, typed over the card's.
_ANSWERED = """
    SELECT DISTINCT payment.to_account_id AS account_id,
                    payment.after_balance_id AS anchor_id
      FROM budget.transfers AS payment
      JOIN budget.card_payment_settings AS automatic
        ON automatic.transfer_template_id = payment.transfer_template_id
     WHERE payment.after_balance_id IS NOT NULL
       AND payment.amount_source_id IS NOT NULL
"""


def upgrade():
    """Create the table, audit it, and write the answers already given."""
    op.create_table(
        _TABLE,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("anchor_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["account_id", "anchor_id"],
            ["budget.account_anchor_history.account_id",
             "budget.account_anchor_history.id"],
            name="fk_unexplained_drop_answers_anchor", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("anchor_id", name="uq_unexplained_drop_answers_anchor"),
        schema="budget",
    )
    op.create_index(
        "idx_unexplained_drop_answers_account", _TABLE, ["account_id"],
        schema="budget",
    )
    # ``audit_<table>`` is the name the deploy's trigger count looks for.
    op.execute(
        f"CREATE TRIGGER audit_{_TABLE} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{_TABLE} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )
    op.execute(
        f"INSERT INTO budget.{_TABLE} (account_id, anchor_id) {_ANSWERED}"
    )


def downgrade():
    """Drop the table, unless an answer stands in it alone.

    Raises:
        RuntimeError: One does, naming each card and how to list them.
    """
    alone = (
        f"SELECT account_id, anchor_id FROM budget.{_TABLE} "
        f"EXCEPT {_ANSWERED}"
    )
    lost = op.get_bind().execute(
        sa.text(f"{alone} ORDER BY account_id, anchor_id")
    ).all()
    if lost:
        named = ", ".join(
            f"card {account_id} (balance {anchor_id})"
            for account_id, anchor_id in lost
        )
        raise RuntimeError(
            f"Cannot downgrade past {revision}: {len(lost)} balance(s) are answered "
            f"for here and on no payment ({named}), and the code before it would ask "
            f"about them again.  List them with: {' '.join(alone.split())};  To go "
            f"back all the same, delete those rows first: he is then asked again."
        )
    op.drop_table(_TABLE, schema="budget")
