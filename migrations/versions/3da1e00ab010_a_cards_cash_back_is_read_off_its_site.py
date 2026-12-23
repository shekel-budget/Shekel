"""a card's cash back is read off its site

Revision ID: 3da1e00ab010
Revises: d98d419b349b
Create Date: 2026-12-22

step#1038, task#5578; **ruling#5570** ("a rewards balance read off the
issuer's site is stored as a check beside the walk's figure, never a
reset")::

    budget.card_cash_back_readings      NEW, EMPTY, audited, append-only

**One row per reading**: the card, the day, the figure the card company's
site showed, its owner and the instant it was recorded.  The owner key
``fk_card_cash_back_readings_owner`` is ``pay_calendar:C13-c``'s shape, onto
``uq_accounts_id_user``; every key cascades, so a reading goes with its card.
The figure carries no sign check: the walk it is a check of goes below zero
(:mod:`app.models.card_cash_back_reading` says why).

**Append-only through the shared refusal**, ``budget.refuse_append_only_change``
attached to the new table (:mod:`app.append_only_infrastructure`, the
``cddb15ffba5f`` construction: the table is named literally, and the function
is re-created with its body unchanged, since the new table needs no owner arm
of its own: its rows go only with their card, the arm's account test).

**The audit trigger** ``audit_card_cash_back_readings`` is attached here, the
``b5c8e2d7f914`` shape; ``AUDITED_TABLES`` carries the matching row.

**No figure moves.**  The table is created EMPTY, nothing backfills it, and
nothing reads it into any balance: the card page sets a reading beside the
walk's figure, never in place of it.

**The downgrade drops the table, and REFUSES, naming the cards, while any
reading is stored.**  The schema it restores has no place for a reading, and
the table is append-only: dropping a stored one would lose what the owner
read off the site.  With the refusal, the downgrade drops only what the
upgrade made empty, so it loses no stated fact: no ``Review:`` line is owed.
Its triggers go with it; the shared function stays, since five other tables'
arms run it.
"""
from alembic import op
import sqlalchemy as sa

from app.append_only_infrastructure import apply_append_only_infrastructure


# Revision identifiers, used by Alembic.
revision = '3da1e00ab010'
# The head of ``card/1038`` at authoring, 2026-12-22 (one head).  Another
# lane landing a revision first makes two heads, which git merges cleanly and
# ``flask db upgrade`` refuses: re-point this at the measured head as the last
# edit before the pull request.
down_revision = 'd98d419b349b'
branch_labels = None
depends_on = None


#: The table this revision creates, audits and holds append-only.
_TABLE = "card_cash_back_readings"


def upgrade():
    """Create the table, then attach its audit trigger and its append-only arms."""
    op.create_table(
        _TABLE,
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('read_on', sa.Date(), nullable=False),
        sa.Column('cash_back', sa.Numeric(12, 2), nullable=False),
        # The mixin-carried columns render after the model's own; order is
        # load-bearing nowhere (``app/models/mixins.py``).
        sa.Column('account_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True),
            server_default=sa.text('now()'), nullable=False,
        ),
        # The two single-column keys the mixins declare, convention-named by
        # PostgreSQL as ``credit_card_params``' are...
        sa.ForeignKeyConstraint(
            ['account_id'], ['budget.accounts.id'], ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['auth.users.id'], ondelete='CASCADE',
        ),
        # ...and the composite one that makes the owner the card's.
        sa.ForeignKeyConstraint(
            ['account_id', 'user_id'],
            ['budget.accounts.id', 'budget.accounts.user_id'],
            name='fk_card_cash_back_readings_owner', ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id'),
        schema='budget',
    )
    op.create_index(
        'idx_card_cash_back_readings_account', _TABLE,
        ['account_id', 'read_on'], schema='budget',
    )
    # Trigger name ``audit_<table>`` matches the convention the entrypoint
    # trigger-count health check enumerates (``tgname LIKE 'audit_%'``).  The
    # shared ``system.audit_trigger_func`` already exists.
    op.execute(f"DROP TRIGGER IF EXISTS audit_{_TABLE} ON budget.{_TABLE}")
    op.execute(
        f"CREATE TRIGGER audit_{_TABLE} "
        f"AFTER INSERT OR UPDATE OR DELETE ON budget.{_TABLE} "
        f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
    )
    apply_append_only_infrastructure(op.execute, tables=(f"budget.{_TABLE}",))


def downgrade():
    """Refuse while any reading is stored; else drop the table.

    Its index, its audit trigger and its append-only arms go with it; the
    shared function the arms run stays, serving the other tables.

    Raises:
        RuntimeError: When any reading is stored, naming each card and how
            many it holds, and the statement that lists them.
    """
    held = op.get_bind().execute(sa.text(
        f"SELECT account_id, count(*) FROM budget.{_TABLE} "
        f"GROUP BY account_id ORDER BY account_id"
    )).all()
    if held:
        named = ", ".join(
            f"card {card} ({count} reading(s))" for card, count in held
        )
        raise RuntimeError(
            f"Cannot downgrade past 3da1e00ab010: {len(held)} card(s) hold "
            f"cash back readings ({named}), and the schema it restores has no "
            f"place for what the owner read off the card company's site.  "
            f"List them with: SELECT * FROM budget.{_TABLE};  The way back "
            f"past a stored reading is restoring a dump taken at or before "
            f"d98d419b349b."
        )
    op.drop_table(_TABLE, schema='budget')
