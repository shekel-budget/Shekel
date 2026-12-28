"""a bill's day is its payment's, and a plan closed with no payment says when

Revision ID: f0efafc440bd
Revises: e4a9c1f7b360
Create Date: 2026-12-26

step#6236, by its Decisions; it fixes finding#3058.

**Why.**  A row of ``budget.transactions`` stored the day its money moved, how that day is
known and the typed balance it was found in, and so did its payment in
``budget.transaction_entries``: one fact in two places, written together at every save.  The
payment's is the one every balance reads.  This revision deletes the row's three, and gives a
row that is settled and holds no payment (an envelope closed on its purchases, a bill closed
at $0.00) the one day nothing else says, ``closed_on``:

  1. **It refuses, writing nothing** (:func:`refuse_what_would_be_lost`), while a row and its
     payment name different days, a settled row names none, or a row names one and is not
     settled.
  2. ``closed_on`` takes the day of each settled row that holds no payment.
  3. ``settled_on``, ``settled_day_basis_id`` and ``reconciled_by_id`` go, with their three
     CHECKs, two keys and index.  **What goes with them for good**: how a closed day was known,
     and the balance a row holding no payment was ticked in.  No balance reads either; the
     older code handed them to a payment made on the row later, which now starts clean.  A row
     may differ from its payment in those two alone, since the older code gave a payment a
     day's basis only where it was better evidence: the payment's are kept.  The upgrade
     prints how many there were of each.
  4. ``fk_transactions_closed_is_settled``: a row that says when it was closed, or that rolled
     its unspent budget into another, is settled.  ``needs_settled`` is TRUE for such a row and
     NULL for any other, which the key then skips.  It takes over from
     ``ck_transactions_carry_needs_settle_day``, which asked the day.
  5. The books boundary (:mod:`app.opening_infrastructure`) grades recorded money alone: its
     trigger on ``budget.transactions`` goes.  It held a bill paid from a card to the day its
     CHECKING account opened (finding#3058).

**The downgrade writes the three back**: a payment's day, how it is known, and its balance
where the payment is on the row's own account; for a row closed with none, ``closed_on``, as a
day the owner entered.  It refuses while either day is on or before the one the row's OWN
account's books open on, which the older code refuses whichever account paid: this revision
allows it of a closed day, and of a payment on another account (finding#3058).

**An image from before this revision reads the three columns**, so undoing the release that
carries it is a restore of the dump its deploy took, never the older image on this database.

Review: Josh, 2026-12-26 -- APPROVED: ruling#7218, his approval of deleting the three columns.
"""
from collections.abc import Callable

from alembic import op
import sqlalchemy as sa

from app.opening_infrastructure import (
    LOAN_ORIGINATION_ARM,
    MATCHED_LINE_ARM,
    MOVEMENT_ARM,
    RECORDED_MONEY_ARM,
    apply_opening_infrastructure,
)


# Revision identifiers, used by Alembic.
revision = "f0efafc440bd"
# Measured again as the last edit before the pull request: another lane landing a revision
# first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses.
down_revision = "e4a9c1f7b360"
branch_labels = None
depends_on = None


#: The books boundary on each side of this revision.
_ARMS_AFTER = (RECORDED_MONEY_ARM, MATCHED_LINE_ARM, LOAN_ORIGINATION_ARM)
_ARMS_BEFORE = (MOVEMENT_ARM, MATCHED_LINE_ARM, LOAN_ORIGINATION_ARM)

#: A row's payment, at most one (``uq_transaction_entries_one_settlement_record``).
_PAYMENT = (
    "LEFT JOIN budget.transaction_entries e "
    "ON e.transaction_id = t.id AND e.covers_settlement"
)

#: Each row the copy cannot be deleted from without losing a day, and why.
_LOST_SQL = f"""
SELECT t.id, t.name, t.settled_on, e.settled_on AS paid_on, CASE
    WHEN e.id IS NOT NULL THEN 'it and its payment name different days'
    WHEN s.is_settled THEN 'it is settled, holds no payment and names no day'
    ELSE 'it names a day and is not settled'
END AS why
FROM budget.transactions t
JOIN ref.statuses s ON s.id = t.status_id
{_PAYMENT}
WHERE CASE WHEN e.id IS NOT NULL THEN t.settled_on IS DISTINCT FROM e.settled_on
           ELSE s.is_settled <> (t.settled_on IS NOT NULL) END
ORDER BY t.id
"""

#: What the drop forgets for good, counted for the operator: see the docstring's step 3.
_FORGOTTEN_SQL = f"""
SELECT count(*) FILTER (WHERE e.id IS NULL) AS closed,
       count(*) FILTER (WHERE e.id IS NULL AND b.name <> 'entered') AS known_better,
       count(t.reconciled_by_id) FILTER (WHERE e.id IS NULL) AS ticked,
       count(*) FILTER (WHERE e.id IS NOT NULL AND (
           t.settled_day_basis_id IS DISTINCT FROM e.settled_day_basis_id
           OR t.reconciled_by_id IS DISTINCT FROM e.reconciled_by_id
       )) AS said_otherwise
FROM budget.transactions t
JOIN ref.settled_day_bases b ON b.id = t.settled_day_basis_id
{_PAYMENT}
"""

_WRITE_CLOSED_SQL = """
UPDATE budget.transactions t SET closed_on = t.settled_on
WHERE t.settled_on IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM budget.transaction_entries e
                  WHERE e.transaction_id = t.id AND e.covers_settlement)
"""

#: Whether a row says something only a settled one may.  NULL rather than FALSE, which is what
#: lets ``MATCH SIMPLE`` skip every other row.
_NEEDS_SETTLED_SQL = (
    "CASE WHEN closed_on IS NOT NULL OR rolled_into_id IS NOT NULL THEN TRUE END"
)

#: Each row whose day the older code would refuse, asking it of the row's own account.
_BEFORE_THE_ROWS_BOOKS_SQL = f"""
SELECT t.id, t.name, COALESCE(e.settled_on, t.closed_on) AS day,
       budget.account_books_opened_on(t.account_id) AS opened_on
FROM budget.transactions t
{_PAYMENT}
WHERE COALESCE(e.settled_on, t.closed_on) <= budget.account_books_opened_on(t.account_id)
ORDER BY t.id
"""

_RESTORE_FROM_PAYMENTS_SQL = """
UPDATE budget.transactions t
SET settled_on = e.settled_on,
    settled_day_basis_id = e.settled_day_basis_id,
    reconciled_by_id = CASE WHEN e.account_id = t.account_id THEN e.reconciled_by_id END
FROM budget.transaction_entries e
WHERE e.transaction_id = t.id AND e.covers_settlement
"""

_RESTORE_FROM_CLOSED_SQL = """
UPDATE budget.transactions
SET settled_on = closed_on,
    settled_day_basis_id = (SELECT id FROM ref.settled_day_bases WHERE name = 'entered')
WHERE closed_on IS NOT NULL
"""


def _refuse(bind: sa.Connection, sql: str, say: Callable[[sa.Row], str], remedy: str) -> None:
    """Refuse, naming each row *sql* finds.

    Args:
        bind: A SQLAlchemy connection.
        sql: The query that finds them.
        say: What to say of one row, given it.
        remedy: What puts them right.

    Raises:
        RuntimeError: When it finds any.
    """
    found = bind.execute(sa.text(sql)).all()
    if found:
        raise RuntimeError(
            f"step#6236 refuses: {len(found)} row(s) of budget.transactions: "
            f"{'; '.join(say(row) for row in found)}.  {remedy}  Nothing was written.  "
            f"List them with: {sql.strip()}"
        )


def refuse_what_would_be_lost(bind: sa.Connection) -> None:
    """Refuse the upgrade while a row says a day nothing else will.

    A carry on a row that is not settled is among them: the CHECK this revision drops gives
    every carry a day.  Module-level so a test can drive it, as ``45f10b870c8b``'s is.

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: Naming each row, both its days and why.
    """
    _refuse(
        bind, _LOST_SQL,
        lambda row: (
            f"{row.name} ({row.id}: {row.settled_on}, its payment {row.paid_on}): {row.why}"
        ),
        "The app writes both days in one save, so each was written around it: set the item "
        "back to Projected in the app and mark it Paid on the right day.",
    )


def _fire_deferred(bind) -> None:
    """Run the deferred rules now: PostgreSQL alters no table with one still waiting."""
    bind.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
    bind.execute(sa.text("SET CONSTRAINTS ALL DEFERRED"))


def upgrade():
    """Refuse a lost day, say when a row with no payment closed, and drop the copies."""
    bind = op.get_bind()
    refuse_what_would_be_lost(bind)
    forgotten = bind.execute(sa.text(_FORGOTTEN_SQL)).one()
    _fire_deferred(bind)
    apply_opening_infrastructure(op.execute, arms=_ARMS_AFTER)
    op.add_column(
        "transactions", sa.Column("closed_on", sa.Date(), nullable=True), schema="budget",
    )
    op.execute(_WRITE_CLOSED_SQL)
    _fire_deferred(bind)
    for name in (
        "ck_transactions_carry_needs_settle_day",
        "ck_transactions_cleared_needs_settle_day",
        "ck_transactions_settle_day_basis_pairing",
    ):
        op.drop_constraint(name, "transactions", schema="budget", type_="check")
    op.drop_index("idx_transactions_reconciled_by", "transactions", schema="budget")
    for name in ("fk_transactions_reconciled_by", "fk_transactions_settled_day_basis_id"):
        op.drop_constraint(name, "transactions", schema="budget", type_="foreignkey")
    for column in ("reconciled_by_id", "settled_day_basis_id", "settled_on"):
        op.drop_column("transactions", column, schema="budget")
    op.create_unique_constraint(
        "uq_statuses_id_is_settled", "statuses", ["id", "is_settled"], schema="ref",
    )
    op.add_column(
        "transactions",
        sa.Column(
            "needs_settled", sa.Boolean(), sa.Computed(_NEEDS_SETTLED_SQL, persisted=True),
            nullable=True,
        ),
        schema="budget",
    )
    op.create_foreign_key(
        "fk_transactions_closed_is_settled", "transactions", "statuses",
        ["status_id", "needs_settled"], ["id", "is_settled"],
        source_schema="budget", referent_schema="ref", ondelete="RESTRICT",
    )
    print(
        f"step#6236: {forgotten.closed} row(s) closed with no payment keep the day; forgotten "
        f"with the copies: {forgotten.known_better} such day(s) known better than entered, "
        f"{forgotten.ticked} tick(s) in a balance; {forgotten.said_otherwise} row(s) whose "
        "payment says otherwise how its day is known or which balance held it, and is kept."
    )


def downgrade():
    """Write the three columns back from the payments and the closed days."""
    bind = op.get_bind()
    _refuse(
        bind, _BEFORE_THE_ROWS_BOOKS_SQL,
        lambda row: (
            f"{row.name} ({row.id}) says {row.day} and its own account's books open on "
            f"{row.opened_on}"
        ),
        "The older code refuses such a day, whichever account paid: in the app, give the "
        "row a later day or its account an earlier opening.",
    )
    _fire_deferred(bind)
    op.drop_constraint(
        "fk_transactions_closed_is_settled", "transactions", schema="budget",
        type_="foreignkey",
    )
    op.drop_column("transactions", "needs_settled", schema="budget")
    op.drop_constraint(
        "uq_statuses_id_is_settled", "statuses", schema="ref", type_="unique",
    )
    op.add_column("transactions", sa.Column("settled_on", sa.Date()), schema="budget")
    for column in ("settled_day_basis_id", "reconciled_by_id"):
        op.add_column("transactions", sa.Column(column, sa.Integer()), schema="budget")
    op.execute(_RESTORE_FROM_PAYMENTS_SQL)
    op.execute(_RESTORE_FROM_CLOSED_SQL)
    _fire_deferred(bind)
    op.drop_column("transactions", "closed_on", schema="budget")
    op.create_foreign_key(
        "fk_transactions_settled_day_basis_id", "transactions", "settled_day_bases",
        ["settled_day_basis_id"], ["id"],
        source_schema="budget", referent_schema="ref", ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_transactions_reconciled_by", "transactions", "account_anchor_history",
        ["account_id", "reconciled_by_id"], ["account_id", "id"],
        source_schema="budget", referent_schema="budget", ondelete="RESTRICT",
    )
    op.create_index(
        "idx_transactions_reconciled_by", "transactions", ["reconciled_by_id"],
        schema="budget",
    )
    for name, says in (
        ("ck_transactions_settle_day_basis_pairing",
         "(settled_on IS NULL) = (settled_day_basis_id IS NULL)"),
        ("ck_transactions_cleared_needs_settle_day",
         "reconciled_by_id IS NULL OR settled_on IS NOT NULL"),
        ("ck_transactions_carry_needs_settle_day",
         "rolled_into_id IS NULL OR settled_on IS NOT NULL"),
    ):
        op.create_check_constraint(name, "transactions", says, schema="budget")
    apply_opening_infrastructure(op.execute, arms=_ARMS_BEFORE)
