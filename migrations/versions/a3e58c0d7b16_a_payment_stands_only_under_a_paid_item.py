"""a payment record stands only under a paid item, and always has a day

Revision ID: a3e58c0d7b16
Revises: 4c7e19d2a5f8
Create Date: 2026-12-23
Review: Josh, 2026-12-23 (ruling#6497, "3A": the payment records left under
cancelled items are deleted from production.  Destructive: rows deleted, and a
transfer's settled figure cleared.  The answer covers the items that ruling
names; the release compares the day's leftovers with them before it runs this,
and one not named there is asked first)

step#6229, task#6499, the card's first Decision (ruling#2030).

**Why.**  Setting a paid item back to Projected used to KEEP its payment record
with the day blanked, as memory for the next Paid (ruling **R-BAL61**).  An undo
removes the record now, so nothing writes one without a day any more, and this
revision deletes the ones a database still holds and makes the state
unstorable:

  1. **It refuses, writing nothing, while a stored record is not the state it
     may delete or the state it installs** (:func:`refuse_unruled_records`),
     naming each: a record with no day under an item that is not Cancelled
     (deleting it would lose what a waiting item was paid, which nobody has
     been asked about); one a bank line is still matched to, or that a match
     made; and a dated record under a row that is not settled.  The new trigger
     grades what a transaction leaves, never a row already stored, so this
     census is the only grade a stored row gets.
  2. It deletes every payment record with no day, all of them now under a
     Cancelled item, printing each by its item's name, and clears the settled
     figure of each transfer it took records from.  No balance reads one: an
     un-dated record counts nothing, and a Cancelled item is outside every
     balance.
  3. ``ck_transaction_entries_payment_record_is_dated``: a payment record
     states the day its money moved.  A purchase may still have none, which is
     how an envelope holds money the bank has not taken yet.
  4. The band rule's row arm (:mod:`migrations._side_band_infrastructure`, literal arms
     ``(BAND_ARM, FIGURE_ARM, ROW_ARM)``): at commit, a row that is not settled
     holds no payment record.  A transfer needs no arm of its own: with 3 its
     two arms refuse every record and every figure under one that is not
     settled.

**The downgrade does not bring the deleted records back**, and says so when it
runs.  It drops the CHECK and the row arm, and nothing else: the older code
reads a Cancelled item holding no record as one that was never paid.  Each
deleted record stays in ``system.audit_log`` as it was.
"""
from alembic import op
import sqlalchemy as sa

from migrations._side_band_infrastructure import (
    BAND_ARM,
    FIGURE_ARM,
    ROW_ARM,
    apply_side_band_infrastructure,
)


# Revision identifiers, used by Alembic.
revision = "a3e58c0d7b16"
# ``dev``'s newest when this was written, 2026-12-23 (one head).  Another lane
# landing a revision first makes two heads, which git merges cleanly and
# ``flask db upgrade`` refuses: re-point this at the measured head as the last
# edit before the pull request.
down_revision = "4c7e19d2a5f8"
branch_labels = None
depends_on = None


#: Every payment record with its item: what the census and the delete read.
#: Exactly one of the three links is set
#: (``ck_transaction_entries_one_parent``), so each record meets one item.
_RECORDS = """
SELECT e.id AS entry_id, e.settled_on, x.id AS transfer_id,
       CASE WHEN t.id IS NULL THEN 'transfer ' || x.id
            ELSE 'transaction ' || t.id END AS item,
       coalesce(t.name, x.name) AS name,
       coalesce(t.due_date, x.due_date) AS due_date,
       coalesce(e.amount, x.settled_figure) AS amount,
       s.name AS status, s.is_settled,
       EXISTS (SELECT 1 FROM budget.statement_match_members m
               WHERE m.transaction_entry_id = e.id)
       OR EXISTS (SELECT 1 FROM budget.statement_match_creations c
                  WHERE c.transaction_entry_id = e.id) AS matched
FROM budget.transaction_entries e
LEFT JOIN budget.transactions t ON t.id = e.transaction_id
LEFT JOIN budget.transfers x
    ON x.id = coalesce(e.expense_transfer_id, e.income_transfer_id)
JOIN ref.statuses s ON s.id = coalesce(t.status_id, x.status_id)
WHERE e.covers_settlement
"""

#: Each stored record this revision has no ruling for, with why.
_UNRULED_SQL = f"""
SELECT r.*, CASE
    WHEN r.settled_on IS NOT NULL
        THEN 'its item is not paid and the payment has a day'
    WHEN r.status <> 'Cancelled'
        THEN 'the payment has no day and its item is not cancelled'
    ELSE 'the payment has no day and a bank line is matched to it'
END AS why
FROM ({_RECORDS}) r
WHERE (r.settled_on IS NOT NULL AND NOT r.is_settled)
   OR (r.settled_on IS NULL AND (r.status <> 'Cancelled' OR r.matched))
ORDER BY r.entry_id
"""

#: The records to delete: every one left with no day, once the census passed.
_LEFTOVERS_SQL = f"SELECT * FROM ({_RECORDS}) r WHERE r.settled_on IS NULL ORDER BY r.entry_id"

#: The figure of a transfer its records were just taken from.  The ORM's
#: counter moves with it, so a page drawn before the deploy is told it is old.
_CLEAR_FIGURES_SQL = """
UPDATE budget.transfers
SET settled_figure = NULL, settled_figure_source_id = NULL,
    version_id = version_id + 1, updated_at = now()
WHERE id = ANY(:ids)
"""

#: The deferred rules the deletes and the cleared figures queue.  Fired before
#: the CHECK: PostgreSQL refuses an ``ALTER TABLE`` on a table with pending
#: trigger events, and the whole chain runs in one transaction on a deploy.
_DEFERRED_RULES = (
    "budget.ck_side_record_band_on_delete, "
    "budget.ck_side_record_figure_on_change"
)

#: The CHECK, the model's by name and text.
_CHECK_NAME = "ck_transaction_entries_payment_record_is_dated"
_CHECK_SQL = "NOT covers_settlement OR settled_on IS NOT NULL"


def _named(record) -> str:
    """Return one record as its item's name, id, due date and figure."""
    return (
        f"{record.name} ({record.item}, due {record.due_date}, "
        f"payment {record.entry_id}: {record.amount})"
    )


def refuse_unruled_records(bind: sa.Connection) -> None:
    """Refuse the upgrade while a stored payment record is one nobody ruled on.

    Asked before any write, so a refusal keeps nothing.  Module-level so a test
    can DRIVE it, as ``b7d2e4f19a63``'s census function is.

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: Naming each record, why it is refused, what puts it right
            and the query that finds them.
    """
    found = bind.execute(sa.text(_UNRULED_SQL)).all()
    if found:
        listed = "; ".join(f"{_named(record)}: {record.why}" for record in found)
        raise RuntimeError(
            f"step#6229 refuses: {len(found)} payment record(s) it may not "
            f"delete and cannot keep: {listed}.  Only a payment with no day, "
            "under a cancelled item and matched to no bank line, may be deleted "
            "(ruling#6497).  A waiting item is put right in the app before this "
            "runs, by marking it Paid or by cancelling it; any other is Josh's "
            f"to rule on.  Nothing was written.  List them with: "
            f"{_UNRULED_SQL.strip()}"
        )


def delete_leftovers(bind: sa.Connection) -> list:
    """Delete every payment record with no day, and clear its transfer's figure.

    Args:
        bind: A SQLAlchemy connection :func:`refuse_unruled_records` passed on.

    Returns:
        The deleted records, as :data:`_LEFTOVERS_SQL` read them.
    """
    leftovers = bind.execute(sa.text(_LEFTOVERS_SQL)).all()
    if not leftovers:
        return []
    bind.execute(
        sa.text("DELETE FROM budget.transaction_entries WHERE id = ANY(:ids)"),
        {"ids": [record.entry_id for record in leftovers]},
    )
    transfers = sorted({
        record.transfer_id for record in leftovers
        if record.transfer_id is not None
    })
    if transfers:
        bind.execute(sa.text(_CLEAR_FIGURES_SQL), {"ids": transfers})
    return leftovers


def upgrade():
    """Refuse the unruled, delete the leftovers by name, then refuse any new one."""
    bind = op.get_bind()
    refuse_unruled_records(bind)
    leftovers = delete_leftovers(bind)
    bind.execute(sa.text(f"SET CONSTRAINTS {_DEFERRED_RULES} IMMEDIATE"))
    bind.execute(sa.text(f"SET CONSTRAINTS {_DEFERRED_RULES} DEFERRED"))
    op.create_check_constraint(
        _CHECK_NAME, "transaction_entries", _CHECK_SQL, schema="budget",
    )
    apply_side_band_infrastructure(
        op.execute, arms=(BAND_ARM, FIGURE_ARM, ROW_ARM),
    )
    print(
        f"step#6229: deleted {len(leftovers)} payment record(s) with no day, "
        f"under {len({record.item for record in leftovers})} cancelled item(s)."
    )
    for record in leftovers:
        print(f"  {_named(record)}")


def downgrade():
    """Drop the CHECK and the row arm; the deleted records are not restored."""
    apply_side_band_infrastructure(op.execute, arms=(BAND_ARM, FIGURE_ARM))
    op.drop_constraint(
        _CHECK_NAME, "transaction_entries", schema="budget", type_="check",
    )
    print(
        "step#6229's downgrade: the payment records the upgrade deleted under "
        "cancelled items are NOT restored.  Each is in system.audit_log as it "
        "was (table_name 'transaction_entries', operation 'DELETE', old_data)."
    )
