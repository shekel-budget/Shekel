"""money that moved is what happened, the accounts it touched and the plans it was for

Revision ID: e4a91c6d7f38
Revises: b8e3f1a6c274
Create Date: 2026-12-30

step#7254, by its Decisions and step#6237's::

    budget.financial_events          NEW: one real thing that happened
    budget.financial_event_sides     NEW: one account its money moved through
    budget.financial_event_shares    NEW: how much of it was for one plan
    budget.statement_matches         + bank_line_id, rest_share_id, rest_event_id
                                     - rest_entry_id
    budget.statement_match_creations + event_id, - transaction_entry_id
    budget.transfers                 - settled_figure, settled_figure_source_id
    budget.transaction_entries       GONE
    budget.statement_match_members   GONE
    ref.settled_day_bases            GONE
    ref.movement_figure_sources      GONE

**Why.**  One row of ``budget.transaction_entries`` was three things at once: what happened, the
account the money moved through, and the plan it was for.  So a bill paid in two parts, one
deposit that pays three paychecks and a payment the bank has not taken yet could not be recorded,
and a transfer, which touches two accounts, was two rows with its amount lifted onto a third and
six triggers to keep the three saying one thing.

  1. **It refuses, writing nothing** (:func:`refuse_what_has_no_place`), while a match is not of
     one bank line, or a plan's own state would tell a payment from a purchase otherwise than the
     record's stored mark does.
  2. The three tables, the books boundary over them (:mod:`app.opening_infrastructure`) and what
     no key can hold (:mod:`app.event_infrastructure`), so every row carried is graded by both.
  3. Every record is carried (:mod:`migrations._money_that_moved_rows`, which says what each
     becomes and what the drop forgets), a side under its record's own id.
  4. **It refuses again** where a bank day the old table stored would not be read back.
  5. The two older rules, of a deleted plan's money and of a payment under a paid one, go with
     their triggers, the new keys and rules holding both; then the old columns and the four
     tables.

**No figure of production's moves**: each is read from the bank's line where one is matched, as
it was, else from what somebody put down.  Only a transfer said to be in a typed balance can
read otherwise than it did, by Decisions on the card, whose last lists every case: the tick was a
day of its own, and beside a line or a typed day of the other account it is now the latest the
money can have moved.  Production has no transfer ticked.

**The downgrade works every record back** under its own id.  It refuses while an event is of a
shape the old table cannot hold.

**An image from before this revision reads the tables it drops**, so undoing the release that
carries it is a restore of the dump its deploy took, never the older image on this database.

**Measured** on production's own copy of 2026-12-30, 2:08 AM EST, by the deploy step of each
version (``dev`` at ``766c06323`` against this branch at ``c34071935``):

* 670 records went forward to 625 events, 670 sides and 625 shares, in under a second.  A reader
  written apart from this revision and from the app read each back whole: its account, amount,
  bank day, day it happened, plan, match and typed balance.  615 matches each name their one
  line, and every other row of the 98 tables is as it was.
* 0 of 150,664 figures differ on the copy's day, and 0 of 112,285 forty-five days on: every
  balance on every day, every page, statement and card (``tools.rehearsal.figures``).
* Back again, every record is there under its id, and the older revision's 2,272 rules with it,
  but for the names PostgreSQL gave one renamed column's NOT NULL.  30 values come back
  otherwise, all on transfers: the 28 :mod:`migrations._money_that_moved_rows` names, and one
  side's day, which held none and comes back as its bank line's, as every balance read it.
* Forward a second time, all 8,304 rows and 2,284 rules equal the first time's.

Review: Josh, 2026-12-30 -- APPROVED (ruling#7688): it drops four tables and two columns, on the
measurement above.
"""
from collections.abc import Callable

from alembic import op
import sqlalchemy as sa

from app.event_infrastructure import apply_event_infrastructure, remove_event_infrastructure
from app.opening_infrastructure import (
    LINE_OF_A_MATCH_ARM,
    LOAN_ORIGINATION_ARM,
    MATCHED_LINE_ARM,
    NAMED_BALANCE_ARM,
    RECORDED_MONEY_ARM,
    STATED_DAY_ARM,
    apply_opening_infrastructure,
)
from migrations import deleted_row_infrastructure as deleted_rows
from migrations import _side_band_infrastructure as side_band
from migrations._money_that_moved_rows import (
    CARRY,
    CARRY_BACK,
    DAYS_LOST,
    EVENTS_WITH_NO_OLD_SHAPE,
    MATCHES_NOT_OF_ONE_LINE,
    PAYMENTS_TOLD_OTHERWISE,
)
from migrations._money_that_moved_tables import (
    DROPS,
    KEYS_AFTER_THE_CARRY,
    NEW_TABLES,
    OLD_KEYS_AND_DROPS,
    OLD_TABLES,
)


# Revision identifiers, used by Alembic.
revision = "e4a91c6d7f38"
# ``dev``'s newest when this was written, 2026-12-30 (one head).  Another lane landing a revision
# first makes two heads, which git merges cleanly and ``flask db upgrade`` refuses: measured
# again as the last edit before the pull request.
down_revision = "b8e3f1a6c274"
branch_labels = None
depends_on = None


#: The books boundary on each side of this revision.
_ARMS_AFTER = (STATED_DAY_ARM, LINE_OF_A_MATCH_ARM, LOAN_ORIGINATION_ARM, NAMED_BALANCE_ARM)
_ARMS_BEFORE = (RECORDED_MONEY_ARM, MATCHED_LINE_ARM, LOAN_ORIGINATION_ARM, NAMED_BALANCE_ARM)

#: The tables whose changes ``system.audit_log`` records, on each side.
_AUDITED_AFTER = ("financial_event_shares", "financial_event_sides", "financial_events")
_AUDITED_BEFORE = ("statement_match_members", "transaction_entries")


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
            f"step#7254 refuses: {len(found)} row(s): {'; '.join(say(row) for row in found)}.  "
            f"{remedy}  Nothing was written.  List them with: {sql.strip()}"
        )


def refuse_what_has_no_place(bind: sa.Connection) -> None:
    """Refuse the upgrade while a stored row has no place in the new tables.

    Module-level so a test can drive it, as ``f0efafc440bd``'s is.

    Args:
        bind: A SQLAlchemy connection.

    Raises:
        RuntimeError: Naming each row and why.
    """
    _refuse(
        bind, MATCHES_NOT_OF_ONE_LINE,
        lambda row: f"match {row.id} is of {row.lines} bank lines",
        "A match explains one line: undo each in the app and match its lines one at a time.",
    )
    _refuse(
        bind, PAYMENTS_TOLD_OTHERWISE,
        lambda row: (
            f"record {row.id} of {row.name} ({row.plan_id}) is stored as "
            f"{'its payment' if row.covers_settlement else 'a purchase'}, and the item's own "
            "state says otherwise"
        ),
        "The app writes both in one save, so each was written around it: set the item back to "
        "Projected in the app and mark it Paid again.",
    )


def _run(statements: "tuple[str, ...]") -> None:
    """Run each statement of *statements*, in order."""
    for statement in statements:
        op.execute(statement)


def _fire_deferred() -> None:
    """Run the deferred rules now: PostgreSQL alters no table with one still waiting."""
    op.execute("SET CONSTRAINTS ALL IMMEDIATE")
    op.execute("SET CONSTRAINTS ALL DEFERRED")


def _audit(tables: "tuple[str, ...]") -> None:
    """Have each of *tables*' later changes recorded, and not the carry's own rows."""
    for table in tables:
        op.execute(
            f"CREATE TRIGGER audit_{table} AFTER INSERT OR UPDATE OR DELETE ON budget.{table} "
            "FOR EACH ROW EXECUTE FUNCTION system.audit_trigger_func()"
        )


def upgrade():
    """Carry every record into the three tables, and drop the old ones."""
    bind = op.get_bind()
    refuse_what_has_no_place(bind)
    _fire_deferred()
    _run(NEW_TABLES)
    apply_opening_infrastructure(op.execute, arms=_ARMS_AFTER)
    apply_event_infrastructure(op.execute)
    _run(CARRY)
    _refuse(
        bind, DAYS_LOST,
        lambda row: (
            f"record {row.id} ({row.description}) is dated {row.settled_on} on {row.account} "
            f"({row.known_by}) and would read {row.would_read or 'no day of its own'}"
        ),
        "A transfer ticked in a typed balance is one, once its other account has a bank line or a "
        "typed day.  In the app, open the item and type its bank day for the account named.  The "
        "day the page shows already changes nothing, so save an earlier day first, then that one.",
    )
    _fire_deferred()
    side_band.remove_side_band_infrastructure(op.execute)
    deleted_rows.remove_deleted_row_infrastructure(op.execute)
    _run(KEYS_AFTER_THE_CARRY)
    _run(DROPS)
    _audit(_AUDITED_AFTER)


def downgrade():
    """Work every record back into the old table, under its own id."""
    _refuse(
        op.get_bind(), EVENTS_WITH_NO_OLD_SHAPE,
        lambda row: f"event {row.id}: {row.why}",
        "The older tables hold one plan a record and one payment a plan: undo each in the app.",
    )
    _fire_deferred()
    _run(OLD_TABLES)
    _run(CARRY_BACK)
    _fire_deferred()
    remove_event_infrastructure(op.execute)
    apply_opening_infrastructure(op.execute, arms=_ARMS_BEFORE)
    _run(OLD_KEYS_AND_DROPS)
    deleted_rows.apply_deleted_row_infrastructure(
        op.execute, arms=(deleted_rows.ROW_ARM, deleted_rows.TRANSFER_ARM),
    )
    side_band.apply_side_band_infrastructure(
        op.execute, arms=(side_band.PAIR_ARM, side_band.FIGURE_ARM, side_band.ROW_ARM),
    )
    _audit(_AUDITED_BEFORE)
