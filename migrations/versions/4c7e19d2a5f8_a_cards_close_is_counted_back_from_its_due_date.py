"""a card's close is counted back from its due date

Revision ID: 4c7e19d2a5f8
Revises: 1ea44adfeec8
Create Date: 2026-12-23

step#6149, task#6323 and task#6345, Decisions 1, 3, 4 and 13 on the card.

Review: Josh, 2026-12-23 (ruling#6322: ``statement_close_day`` is dropped, and
a saved row whose payment is due on the 7th takes 25 days; ruling#6358: the
NOT NULL on ``effective_date`` goes and the unique key is remade).

**What changes**::

    budget.credit_card_params
        + days_from_close_to_due SMALLINT NOT NULL     backfilled, then NOT NULL
        + ck_credit_card_params_days_from_close_to_due 1 to 28
        - statement_close_day                          and its CHECK
        ~ effective_date takes NULL                    a card's starting terms
        ~ uq_credit_card_params_account_effective_date NULLS NOT DISTINCT

A card's statement closes a fixed number of days before its due date, and the
due date is the same day every month, so the closing day of the month moves
with the length of the month: 25 days before the 7th is Feb 10, then Mar 13.
One closing day of the month cannot say that.  The two columns that now decide
it are ``payment_due_day``, unchanged, and ``days_from_close_to_due``.

**The backfill, and where 25 comes from.**  A row whose payment is due on the
7th takes 25, the number all three of the owner's statements print (nine
closing dates, each 25 days before the 7th; the card's root-cause check).  No
other due day has a statement behind it, and the days cannot be worked out from
the closing day a row holds: "closes the 13th, due the 7th" is 25 days from a
31-day month and 22 from most Februaries.  So any other row STOPS the migration,
naming it, and nothing changes.  Production held 0 rows when this was written
(read 2026-12-23, 11:42 AM EST), and a row can be saved there at any time until
this is released.

**What moves.**  A converted card's statements are cut on the issuer's dates
from then on, its past ones included, since every statement is derived from
these terms and none is stored (ruling **R-CC2**).  Everything else a row holds,
its cash back rate and redemption threshold among them, is kept.

**The starting terms.**  The first save's form asks for no date, and a card's
first terms store none, so the column takes NULL and the key admits one such row
per card.  No stored row's date changes: each was typed by the owner.

The NOT NULL is the three-step form: add nullable, backfill, then verify no row
was missed before the constraint is set.  The CHECKs' text is stated here by
name, and ``tests/test_models/test_credit_card_params.py`` holds it equal to the
model's, since autogenerate does not diff a CHECK.

**The downgrade REFUSES while any row exists.**  No one closing day of the month
equals "25 days before the 7th" (it is the 10th, 11th, 12th or 13th), so the old
shape cannot hold what a row now says.  With no row it drops only what the
upgrade added, and puts the old column, its CHECK, the date's NOT NULL and the
plain key back.

Self-contained dependency policy: this migration imports nothing from ``app``.
"""
from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = '4c7e19d2a5f8'
# ``dev``'s newest when it was merged in, 2026-12-23 (one head).  Another lane
# landing a revision first makes two heads, which git merges cleanly and
# ``flask db upgrade`` refuses: re-point this at the measured head as the last
# edit before the pull request.
down_revision = '1ea44adfeec8'
branch_labels = None
depends_on = None


#: The table, stated once for every operation below.
_TABLE = 'credit_card_params'

#: The CHECK this revision adds, the model's by name and text.
_DAYS_CHECK = 'ck_credit_card_params_days_from_close_to_due'
_DAYS_CHECK_SQL = "days_from_close_to_due >= 1 AND days_from_close_to_due <= 28"

#: The CHECK it retires with its column (``97f92340fffc``).
_CLOSE_DAY_CHECK = 'ck_credit_card_params_statement_close_day'
_CLOSE_DAY_CHECK_SQL = "statement_close_day >= 1 AND statement_close_day <= 31"

#: The one-version-per-day key, remade so it holds two rows with no day equal.
_DAY_KEY = 'uq_credit_card_params_account_effective_date'

#: The one due day a statement has shown the days for, and those days.
_KNOWN_DUE_DAY = 7
_KNOWN_DAYS = 25

#: The rows the backfill has no statement for.
_UNKNOWN_ROWS = (
    "SELECT id, account_id, effective_date, payment_due_day "
    "FROM budget.credit_card_params "
    f"WHERE payment_due_day <> {_KNOWN_DUE_DAY} ORDER BY id"
)

#: Every stored row, which the old shape cannot hold.
_STORED_ROWS = (
    "SELECT id, account_id, effective_date, payment_due_day, "
    "days_from_close_to_due FROM budget.credit_card_params ORDER BY id"
)


def _remake_the_day_key(one_undated: bool) -> None:
    """Drop and add the one-version-per-day key; *one_undated*: at most one row with no day."""
    op.drop_constraint(_DAY_KEY, _TABLE, schema='budget', type_='unique')
    op.create_unique_constraint(
        _DAY_KEY, _TABLE, ['account_id', 'effective_date'], schema='budget',
        postgresql_nulls_not_distinct=one_undated,
    )


def upgrade():
    """Store the days before the due date in place of the closing day.

    Raises:
        RuntimeError: When a row's payment is due on any day but the 7th,
            naming each one and the statement that lists them.
    """
    bind = op.get_bind()
    unknown = bind.execute(sa.text(_UNKNOWN_ROWS)).all()
    if unknown:
        named = ", ".join(
            f"row {row.id} (account {row.account_id}, from "
            f"{row.effective_date.isoformat()}, due on day {row.payment_due_day})"
            for row in unknown
        )
        raise RuntimeError(
            f"Cannot tell how many days before its due date a statement closes "
            f"for {named}. Only a payment due on day {_KNOWN_DUE_DAY} is known, "
            f"to close {_KNOWN_DAYS} days before (ruling#6322). Nothing was "
            f"changed. List them with: {_UNKNOWN_ROWS}; then read the days off "
            f"that card's statement, its payment due date less the last day of "
            f"its billing cycle, and add them to this migration's backfill."
        )
    op.add_column(
        _TABLE, sa.Column('days_from_close_to_due', sa.SmallInteger(), nullable=True),
        schema='budget',
    )
    op.execute(
        f"UPDATE budget.credit_card_params "
        f"SET days_from_close_to_due = {_KNOWN_DAYS} "
        f"WHERE payment_due_day = {_KNOWN_DUE_DAY}"
    )
    missed = bind.execute(sa.text(
        "SELECT COUNT(*) FROM budget.credit_card_params "
        "WHERE days_from_close_to_due IS NULL"
    )).scalar()
    if missed:
        raise RuntimeError(
            f"{missed} budget.credit_card_params row(s) still have no "
            f"days_from_close_to_due after the backfill, though each one's "
            f"payment is due on day {_KNOWN_DUE_DAY}. List them with: SELECT "
            f"id, account_id, payment_due_day FROM budget.credit_card_params "
            f"WHERE days_from_close_to_due IS NULL"
        )
    op.alter_column(
        _TABLE, 'days_from_close_to_due', nullable=False, schema='budget',
    )
    op.create_check_constraint(_DAYS_CHECK, _TABLE, _DAYS_CHECK_SQL, schema='budget')
    op.drop_constraint(_CLOSE_DAY_CHECK, _TABLE, schema='budget', type_='check')
    op.drop_column(_TABLE, 'statement_close_day', schema='budget')
    op.alter_column(
        _TABLE, 'effective_date', existing_type=sa.Date(), nullable=True,
        schema='budget',
    )
    _remake_the_day_key(one_undated=True)


def downgrade():
    """Put the closing day of the month back, refusing while any row is stored.

    Raises:
        RuntimeError: When any row is stored, naming each one and the statement
            that lists them.
    """
    stored = op.get_bind().execute(sa.text(_STORED_ROWS)).all()
    if stored:
        named = ", ".join(
            f"row {row.id} (account {row.account_id}, from "
            f"{row.effective_date or 'the start'}, closing "
            f"{row.days_from_close_to_due} days before day {row.payment_due_day})"
            for row in stored
        )
        raise RuntimeError(
            f"Cannot downgrade past {revision}: {named}. The schema it restores "
            f"holds one closing day of the month, and a statement that closes a "
            f"number of days before its due date closes on different days of "
            f"the month. List them with: {_STORED_ROWS}; the way back past a "
            f"stored row is restoring a dump taken at or before {down_revision}."
        )
    op.add_column(
        _TABLE, sa.Column('statement_close_day', sa.SmallInteger(), nullable=False),
        schema='budget',
    )
    op.create_check_constraint(
        _CLOSE_DAY_CHECK, _TABLE, _CLOSE_DAY_CHECK_SQL, schema='budget',
    )
    op.drop_constraint(_DAYS_CHECK, _TABLE, schema='budget', type_='check')
    op.drop_column(_TABLE, 'days_from_close_to_due', schema='budget')
    _remake_the_day_key(one_undated=False)
    op.alter_column(
        _TABLE, 'effective_date', existing_type=sa.Date(), nullable=False,
        schema='budget',
    )
