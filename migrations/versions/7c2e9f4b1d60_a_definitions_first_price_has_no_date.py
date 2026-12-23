"""a definition's first price has no date

**task#6109** under card **step#5313**, whose Decision this carries out (item 6).
The first version of a price series answers every day before its own date, so
its date changes no answer until somebody states a price from an earlier day:
the old date then acts as a price change nobody stated, and wins on every row
due from it.  So the first price holds no date at all, and every dated version
is a change somebody stated.

**What this does, for both kinds of definition, a series nothing prices from
today included.**

1. Deletes each version whose amount equals the version's before it.  It states
   no change, so every day it answered reads the same without it.
2. Sets each series' earliest ``effective_date`` to NULL, the first price.  It
   already answered every day before the next version, and still does.
3. Recreates the two partial unique indexes ``NULLS NOT DISTINCT``, so a
   definition holds at most one first price; two NULLs are distinct to a plain
   unique index.  ``ck_template_amount_versions_effective_date_range`` admits a
   NULL as it stands.

**It runs after ``078c307c3932``**, which writes a first price WITH a date for
each card payment it records: this revision clears those too, and run before it
would leave each payment's definition with a change and no first price, which
prices no day before it.

No price on any day moves.  Measured on the 2026-12-22 production copy, the card
added and its file imported so that every revision below runs, both directions
run and every definition priced on every day of 2023 to 2030: 163 first prices,
17 of them ``078c307c3932``'s, one version deleted, 0 of 476,286 day-prices
moved either way, and no other row of ``auth``, ``budget``, ``ref`` or
``salary`` changed (``system.audit_log`` takes a row for each write).

**The downgrade dates each first price** on the day it was recorded, its
``created_at`` in New York, or on the day before the next change where that is
earlier: before every other version either way, so it goes on answering the days
it did.  The dates the upgrade cleared are not kept, and the versions it deleted
stay deleted; neither changes a price.  One state is refused, by name and with
nothing written: a first price whose next change is dated 2000-01-01, the
earliest day the range CHECK admits, has no day left before it.

**Locking.**  ``DROP NOT NULL`` and the index builds each hold the table
exclusively and briefly: it holds hundreds of rows.

Review: Josh, 2026-12-22 (ruling#6105: it removes a NOT NULL and recreates two
unique indexes).

Revision ID: 7c2e9f4b1d60
Revises: 41dcb2a1f33f
Create Date: 2026-12-22 17:30:00.000000
"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = '7c2e9f4b1d60'
down_revision = '41dcb2a1f33f'
branch_labels = None
depends_on = None

_TABLE = 'template_amount_versions'

#: Each partial unique index, by the owner column it covers.
_INDEXES = {
    'transaction_template_id': 'uq_template_amount_versions_transaction_effective',
    'transfer_template_id': 'uq_template_amount_versions_transfer_effective',
}

#: Run while every version still holds a date.  Two NULLs are one group to
#: PARTITION BY and to DISTINCT ON, so the pair of owner columns names one
#: definition of either kind.
_DELETE_WHAT_STATES_NO_CHANGE = sa.text(
    "DELETE FROM budget.template_amount_versions WHERE id IN ("
    "  SELECT id FROM ("
    "    SELECT id, amount, LAG(amount) OVER ("
    "      PARTITION BY transaction_template_id, transfer_template_id"
    "      ORDER BY effective_date, id) AS amount_before"
    "    FROM budget.template_amount_versions) AS version"
    "  WHERE amount = amount_before)"
)
_CLEAR_EACH_FIRST_DATE = sa.text(
    "UPDATE budget.template_amount_versions SET effective_date = NULL "
    "WHERE id IN ("
    "  SELECT DISTINCT ON (transaction_template_id, transfer_template_id) id"
    "  FROM budget.template_amount_versions"
    "  ORDER BY transaction_template_id, transfer_template_id,"
    "           effective_date, id)"
)

#: LEAST passes over the NULL a series with no later change gives it.
_DATE_EACH_FIRST_PRICE = sa.text(
    "UPDATE budget.template_amount_versions AS version "
    "SET effective_date = dated.day "
    "FROM ("
    "  SELECT opening.id, LEAST("
    "    (opening.created_at AT TIME ZONE 'America/New_York')::date,"
    "    MIN(later.effective_date) - 1) AS day"
    "  FROM budget.template_amount_versions AS opening"
    "  LEFT JOIN budget.template_amount_versions AS later"
    "    ON later.effective_date IS NOT NULL"
    "   AND later.transaction_template_id"
    "       IS NOT DISTINCT FROM opening.transaction_template_id"
    "   AND later.transfer_template_id"
    "       IS NOT DISTINCT FROM opening.transfer_template_id"
    "  WHERE opening.effective_date IS NULL"
    "  GROUP BY opening.id) AS dated "
    "WHERE version.id = dated.id AND dated.day >= DATE '2000-01-01'"
)
_STILL_UNDATED = (
    "SELECT id, transaction_template_id, transfer_template_id, amount "
    "FROM budget.template_amount_versions WHERE effective_date IS NULL "
    "ORDER BY id"
)


def _recreate_the_indexes(*, one_undated: bool) -> None:
    """Rebuild both partial unique indexes over ``(owner, effective_date)``.

    Args:
        one_undated: Whether two NULL dates of one definition collide, so it
            holds at most one version with no date.
    """
    for owner, name in _INDEXES.items():
        op.drop_index(name, table_name=_TABLE, schema='budget')
        op.create_index(
            name, _TABLE, [owner, 'effective_date'], unique=True,
            schema='budget',
            postgresql_where=sa.text(f'{owner} IS NOT NULL'),
            postgresql_nulls_not_distinct=one_undated,
        )


def upgrade():
    """Drop what states no change, then take each first price's date away."""
    bind = op.get_bind()
    bind.execute(_DELETE_WHAT_STATES_NO_CHANGE)
    op.alter_column(
        _TABLE, 'effective_date', existing_type=sa.Date(), nullable=True,
        schema='budget',
    )
    bind.execute(_CLEAR_EACH_FIRST_DATE)
    _recreate_the_indexes(one_undated=True)


def downgrade():
    """Date each first price before every later change, then require the date.

    Raises:
        RuntimeError: a first price has no day left before its next change
            (the module docstring's one refused state).
    """
    bind = op.get_bind()
    bind.execute(_DATE_EACH_FIRST_PRICE)
    undated = bind.execute(sa.text(_STILL_UNDATED)).all()
    if undated:
        raise RuntimeError(
            f"{len(undated)} first price(s) cannot be dated: the next change "
            f"is on 2000-01-01, the earliest day "
            f"ck_template_amount_versions_effective_date_range admits, so no "
            f"day is left before it.  Move that change later, then downgrade "
            f"again.  (id, transaction_template_id, transfer_template_id, "
            f"amount): {[tuple(row) for row in undated]}.  "
            f"Inspect: {_STILL_UNDATED};"
        )
    op.alter_column(
        _TABLE, 'effective_date', existing_type=sa.Date(), nullable=False,
        schema='budget',
    )
    _recreate_the_indexes(one_undated=False)
