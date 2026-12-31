"""what Shekel showed for the paychecks ahead is written down

Revision ID: 490b55ccd3b5
Revises: 8b2d5f7a1c64
Create Date: 2026-12-31

step#7101, task#7882 (the card's decisions)::

    ref.itemless_money_kinds        NEW, seeded (four rows)
    budget.kept_forecasts           NEW, EMPTY, audited, append-only
    budget.kept_forecast_items      NEW, EMPTY, audited, append-only
    budget.kept_forecast_moves      NEW, EMPTY, audited, append-only

**Why.**  A balance shown for a later paycheck is worked out on each read from a plan that
changes with every bill, so three months on nothing remembers what was shown.  One forecast is
an account's plan as it stood on a day: each thing its balances are made of, what that had moved
by then, and each amount still to come on its day.  The balance shown for a day is those added
up, and is stored nowhere (:mod:`app.models.kept_forecast`).

**No figure moves.**  The tables are created EMPTY, nothing fills them from the past, and
nothing reads one into a balance.

**Append-only through the shared refusal**, ``budget.refuse_append_only_change`` attached to all
three (:mod:`app.append_only_infrastructure`, each table named literally).  The function is
re-created: its delete arm now asks a row of the two lower tables, which hold no account, whether
the row it is part of still stands.

**The audit triggers** are attached here; ``AUDITED_TABLES`` carries the matching rows.

**The downgrade drops all four, and REFUSES, naming the accounts, while any forecast is
stored**: the schema it restores has no place for one and it cannot be worked out again.  So it
drops only what the upgrade made empty, and no ``Review:`` line is owed.  The shared function
stays, since the other tables' arms run it; its branches for these two are never reached then.
"""

import sqlalchemy as sa
from alembic import op

from app.append_only_infrastructure import apply_append_only_infrastructure


# revision identifiers, used by Alembic.
revision = "490b55ccd3b5"
# ``dev``'s newest when this was written, 2026-12-31 (one head).  Another lane landing a
# revision first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses:
# re-point this at the measured head as the last edit before the pull request.
down_revision = "8b2d5f7a1c64"
branch_labels = None
depends_on = None


#: The catalogue's rows, identical to ``app/ref_seeds.py``'s and to
#: :class:`app.enums.ItemlessMoneyEnum`'s values.  Seeded here so ``ref_cache`` resolves the
#: enum after a bare ``flask db upgrade``.
_SEED_KINDS = """
INSERT INTO ref.itemless_money_kinds (name) VALUES
    ('opening'),
    ('typed_balance'),
    ('card_interest'),
    ('cash_back')
"""

_FORECASTS = "kept_forecasts"
_ITEMS = "kept_forecast_items"
_MOVES = "kept_forecast_moves"

#: The three, each after the one it is part of.
_TABLES = (_FORECASTS, _ITEMS, _MOVES)


def upgrade():
    """Create the catalogue and the three tables, then their audit triggers and refusals."""
    op.create_table(
        "itemless_money_kinds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        schema="ref",
    )
    op.execute(_SEED_KINDS)
    op.create_table(
        _FORECASTS,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kept_on", sa.Date(), nullable=False),
        sa.Column("reaches_to", sa.Date(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True),
            server_default=sa.text("now()"), nullable=False,
        ),
        sa.CheckConstraint(
            "reaches_to >= kept_on", name="ck_kept_forecasts_reaches_its_own_day",
        ),
        sa.ForeignKeyConstraint(["account_id"], ["budget.accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "account_id", "kept_on", name="uq_kept_forecasts_account_id_kept_on",
        ),
        schema="budget",
    )
    op.create_table(
        _ITEMS,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("forecast_id", sa.Integer(), nullable=False),
        sa.Column("transaction_template_id", sa.Integer(), nullable=True),
        sa.Column("transfer_template_id", sa.Integer(), nullable=True),
        sa.Column("transfer_id", sa.Integer(), nullable=True),
        sa.Column("money_kind_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=True),
        sa.Column("moved", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint(
            "num_nonnulls(transaction_template_id, transfer_template_id, transfer_id, "
            "money_kind_id) = 1",
            name="ck_kept_forecast_items_is_one_thing",
        ),
        sa.CheckConstraint(
            "(name IS NULL) = (money_kind_id IS NOT NULL)",
            name="ck_kept_forecast_items_an_item_has_its_name",
        ),
        sa.ForeignKeyConstraint(
            ["forecast_id"], ["budget.kept_forecasts.id"],
            name="fk_kept_forecast_items_forecast_id", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["money_kind_id"], ["ref.itemless_money_kinds.id"],
            name="fk_kept_forecast_items_money_kind_id", ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "forecast_id", "transaction_template_id", "transfer_template_id", "transfer_id",
            "money_kind_id",
            name="uq_kept_forecast_items_once_a_forecast",
            postgresql_nulls_not_distinct=True,
        ),
        schema="budget",
    )
    op.create_table(
        _MOVES,
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("place_in_line", sa.Integer(), nullable=True),
        sa.Column("record_id", sa.Integer(), nullable=True),
        sa.Column("lands_on", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint(
            "num_nonnulls(place_in_line, record_id) <= 1",
            name="ck_kept_forecast_moves_one_occurrence",
        ),
        sa.CheckConstraint(
            "place_in_line >= 1", name="ck_kept_forecast_moves_positive_place_in_line",
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["budget.kept_forecast_items.id"],
            name="fk_kept_forecast_moves_item_id", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "item_id", "place_in_line", "record_id", "lands_on",
            name="uq_kept_forecast_moves_once_a_day",
            postgresql_nulls_not_distinct=True,
        ),
        schema="budget",
    )
    # Trigger name ``audit_<table>`` matches the convention the deploy's trigger count
    # enumerates (``tgname LIKE 'audit_%'``).
    for table in _TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS audit_{table} ON budget.{table}")
        op.execute(
            f"CREATE TRIGGER audit_{table} "
            f"AFTER INSERT OR UPDATE OR DELETE ON budget.{table} "
            f"FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
        )
    apply_append_only_infrastructure(
        op.execute, tables=tuple(f"budget.{table}" for table in _TABLES),
    )


def downgrade():
    """Refuse while any forecast is stored; else drop the three tables and the catalogue.

    Raises:
        RuntimeError: When a forecast is stored, naming each account and how many it holds, and
            the statement that lists them.
    """
    held = op.get_bind().execute(sa.text(
        "SELECT account_id, count(*) FROM budget.kept_forecasts "
        "GROUP BY account_id ORDER BY account_id"
    )).all()
    if held:
        named = ", ".join(f"account {account} ({count})" for account, count in held)
        raise RuntimeError(
            f"Cannot downgrade past 490b55ccd3b5: forecasts Shekel wrote down are stored "
            f"({named}), and the schema it restores has no place for them.  They cannot be "
            f"worked out again.  List them with: SELECT * FROM budget.kept_forecasts;  The way "
            f"back past a stored forecast is restoring a dump taken at or before 8b2d5f7a1c64."
        )
    for table in reversed(_TABLES):
        op.drop_table(table, schema="budget")
    op.drop_table("itemless_money_kinds", schema="ref")
