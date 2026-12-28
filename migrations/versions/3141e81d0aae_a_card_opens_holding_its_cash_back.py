"""a card's books open holding its cash back

Revision ID: 3141e81d0aae
Revises: 7c2e9f4b1d60
Create Date: 2026-12-21

step#1038, task#5574; **ruling#5567**::

    budget.account_openings    + opening_rewards NUMERIC(12,2) NULL
                               + ck_account_openings_opening_rewards
                                   (NULL or >= 0)

**What the column holds.**  The cash back a credit card held, earned and not
yet redeemed, at the close of the row's ``opened_on``: the second quantity of
the one fact the row states, beside the capital the books opened with (the
owner asked for it, step#1038's comment 1798).  The rewards a card earns after
that day are worked out from its purchases, so this figure is the level that
walk starts from, as ``opening_equity`` is the money fold's.

**On the opening record and dated by its day, with no day of its own**
(ruling#5567): the figure and its day are one fact, so restating the books'
day restates both, and a second date column would be a second home for the
books' opening day.

**NULL is "not stated"**, and the column is nullable because only a revolving
account has cash back while the kind lives on ``ref.account_types``, which a
check on this table cannot read.  Which account may state one is the door's
rule (``opening_service.stage_account_opening``), refused there before the
database; the check below is the figure's own bound, a backstop the schemas
of both forms reach first.

**No backfill**: every existing row is "not stated", which is what it was
before this revision.

**The append-only and books-boundary triggers need nothing**: the append-only
``BEFORE UPDATE`` arm refuses every UPDATE whatever columns it names
(``app.append_only_infrastructure``), and the books-boundary trigger on this
table fires on every INSERT, UPDATE and DELETE with no column list
(``app.opening_infrastructure._openings``), so a new column opens no path
either of them does not already guard.

**The downgrade drops the check and the column, and REFUSES, naming the
rows, while any row states cash back.**  The schema it restores has no place
for the figure, and the table is append-only, so the figure cannot be cleared
in place first: the way back past a stated figure is restoring a dump taken
at or before the older revision.  With the refusal, the downgrade drops only
what the upgrade restores, so it loses no stated fact: no ``Review:`` line is
owed.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
import sqlalchemy as sa
from alembic import op

# Revision identifiers, used by Alembic.
revision = "3141e81d0aae"
down_revision = "7c2e9f4b1d60"
branch_labels = None
depends_on = None

_TABLE = "account_openings"
_SCHEMA = "budget"
_COLUMN = "opening_rewards"

# The check as ``app.models.account_opening`` states it at this revision.
# Literal here, as every migration states its own DDL: a migration is history
# and must not move when the model does.
_CHECK = "ck_account_openings_opening_rewards"
_PREDICATE = f"{_COLUMN} IS NULL OR {_COLUMN} >= 0"


def refuse_stated_cash_back_the_upgrade_would_not_restore(bind: sa.Connection) -> None:
    """Raise when any opening record states cash back a later upgrade brings back unstated.

    Args:
        bind: The migration's connection.

    Raises:
        RuntimeError: Naming every such row with its account and figure, which
            the downgrade would otherwise lose, and the way through: restore a
            dump taken at or before the older revision (what a genuine
            downgrade means, ``deploy/shekel-deploy.sh``).  No in-place
            clearing is offered: the table is append-only, so an UPDATE is
            refused by its own trigger.
    """
    rows = bind.execute(sa.text(
        f"SELECT id, account_id, {_COLUMN} AS figure FROM {_SCHEMA}.{_TABLE} "
        f"WHERE {_COLUMN} IS NOT NULL ORDER BY id"
    )).all()
    if rows:
        named = ", ".join(
            f"id={row.id} account_id={row.account_id} {_COLUMN}={row.figure}"
            for row in rows
        )
        raise RuntimeError(
            f"Cannot downgrade: {len(rows)} books opening record(s) state the "
            f"cash back a card held when its books opened ({named}), and the "
            "schema this downgrade restores has no place for it "
            f"(ruling#5567).  Restore a dump taken at or before revision "
            f"{down_revision} instead: {_SCHEMA}.{_TABLE} is append-only, so "
            "the figures cannot be cleared in place."
        )


def upgrade():
    """Add the cash back held at the books' opening, every existing row unstated, and bound it."""
    op.add_column(
        _TABLE, sa.Column(_COLUMN, sa.Numeric(12, 2), nullable=True),
        schema=_SCHEMA,
    )
    op.create_check_constraint(_CHECK, _TABLE, _PREDICATE, schema=_SCHEMA)


def downgrade():
    """Drop the check and the column, refusing while any row states cash back."""
    refuse_stated_cash_back_the_upgrade_would_not_restore(op.get_bind())
    op.drop_constraint(_CHECK, _TABLE, type_="check", schema=_SCHEMA)
    op.drop_column(_TABLE, _COLUMN, schema=_SCHEMA)
