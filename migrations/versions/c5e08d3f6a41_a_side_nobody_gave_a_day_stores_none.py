"""a transfer's side nobody gave a day stores none

Revision ID: c5e08d3f6a41
Revises: a7c41e9b5d20
Create Date: 2026-12-27
Review: Josh, 2026-12-27 -- APPROVED (ruling#7315), destructive: two CHECKs dropped and remade
wider, one of them renamed, and the guessed day cleared on each record it names

Step#7250, task#7261 (its Decision on the day of a transfer's far side)::

    budget.transaction_entries   settled_on and its basis CLEARED where the basis is 'borrowed'
                                 ck_transaction_entries_payment_record_is_dated becomes
                                   ck_transaction_entries_row_payment_is_dated: a bill's payment
                                   states a day, a transfer's side may have none
                                 ck_transaction_entries_cleared_needs_settle_day: a transfer's
                                   side may be in a balance with no day
    the band rule                 PAIR_ARM for BAND_ARM: a settled transfer holds a record on
                                   each side or neither, dated or not
    ref.settled_day_bases         - 'borrowed'

**Why.**  A transfer moves on two accounts, and where one of them has said nothing its record held
a day worked out from the other's as it was saved.  Facts said later did not reach it: a balance
typed for a card after its payment was marked Paid, already holding that payment, had it taken off
a second time (finding#6793).  The app now works that day out each time the money is read
(``money_moved``), so there is nothing to store.

**What is cleared, and that no figure moves.**  Every record whose day is known as ``borrowed``.
The day it held is worked out again from what stays: the other side's day, or, where neither side
was given one, the day the transfer was paid, which the paying record's ``purchased_on`` holds as
the save wrote it: the account that pays is never a card (``transfer_service._validation``), so no
payment's own date stood in its place.  Measured 2026-12-27 on a copy of that day's production
dump: 20 records, each on the day its other side was given, none on a card and no transfer with
both sides guessed.

**The downgrade works each day out in SQL and stores it**, by the rule the app reads it by, so no
figure moves on the way down either: the other side's day or the day it was paid, and on a card
the payment's own date (``money_moved._worked_out.CardDate``).
"""

import sqlalchemy as sa
from alembic import op

from migrations._side_band_infrastructure import (
    BAND_ARM,
    FIGURE_ARM,
    PAIR_ARM,
    ROW_ARM,
    apply_side_band_infrastructure,
)


# revision identifiers, used by Alembic.
revision = "c5e08d3f6a41"
down_revision = "a7c41e9b5d20"
branch_labels = None
depends_on = None

_ENTRIES = "transaction_entries"
_DATED = "ck_transaction_entries_payment_record_is_dated"
_ROW_DATED = "ck_transaction_entries_row_payment_is_dated"
_CLEARED = "ck_transaction_entries_cleared_needs_settle_day"

_BORROWED = "(SELECT id FROM ref.settled_day_bases WHERE name = 'borrowed')"

_CLEAR_THE_GUESSES = f"""
    UPDATE budget.transaction_entries
       SET settled_on = NULL, settled_day_basis_id = NULL
     WHERE settled_day_basis_id = {_BORROWED}
"""

#: Literal SQL, single-quoted, as every seed of a ref row in a migration is
#: (``tests/test_models/test_posting_ref_seed_parity.py`` reads them).
_SEED_BORROWED = (
    "INSERT INTO ref.settled_day_bases (name) VALUES ('borrowed') "
    "ON CONFLICT (name) DO NOTHING"
)

#: Each side with no day, and what the older rule read to give it one.  ``left_on`` is the day the
#: money had left the other account by.  ``own`` is the date a card keeps the payment on: the day
#: it shows, where the card's records reach it.  ``after`` and ``held_on`` are the days of the
#: last balance typed for the card that it is not in, and of the first typed since that has it by
#: that date, which it does where the payment was made by then (``paid_on``) however late the other
#: account's bank took it.
_SIDES_WITH_NO_DAY = """
    SELECT silent.id,
           coalesce(other.settled_on, paying.purchased_on) AS left_on,
           paying.purchased_on AS paid_on,
           type.has_revolving_credit
             AND coalesce(known.name <> 'entered', true) AS keeps_its_date,
           shown.due AS own,
           after.observed_on AS after,
           (SELECT min(typed.observed_on)
              FROM budget.account_anchor_history AS typed
             WHERE typed.account_id = silent.account_id
               AND typed.observed_on >= shown.due
               AND (typed.observed_on, typed.created_at, typed.id)
                   > (after.observed_on, after.created_at, after.id)) AS held_on
      FROM budget.transaction_entries AS silent
      JOIN budget.transfers AS moved
        ON moved.id = coalesce(silent.expense_transfer_id, silent.income_transfer_id)
      JOIN budget.transaction_entries AS other
        ON coalesce(other.expense_transfer_id, other.income_transfer_id) = moved.id
       AND other.id <> silent.id
      JOIN budget.transaction_entries AS paying ON paying.expense_transfer_id = moved.id
      JOIN budget.accounts AS account ON account.id = silent.account_id
      JOIN ref.account_types AS type ON type.id = account.account_type_id
      JOIN budget.pay_periods AS paycheck ON paycheck.id = moved.pay_period_id
      LEFT JOIN ref.settled_day_bases AS known ON known.id = other.settled_day_basis_id
      LEFT JOIN budget.account_anchor_history AS after
        ON after.id = moved.after_balance_id AND silent.income_transfer_id IS NOT NULL
      LEFT JOIN LATERAL (
          SELECT day.due
            FROM (SELECT coalesce(
                      moved.due_date,
                      CASE WHEN moved.transfer_template_id IS NOT NULL
                           THEN greatest(paycheck.start_date, moved.on_card_from) END
                  ) AS due) AS day
           WHERE type.has_revolving_credit
             AND day.due > budget.account_books_opened_on(silent.account_id)
      ) AS shown ON true
     WHERE silent.settled_on IS NULL AND silent.transaction_id IS NULL
"""

_STORE_EACH_DAY = f"""
    UPDATE budget.transaction_entries AS entry
       SET settled_on = worked_out.day,
           purchased_on = worked_out.day,
           settled_day_basis_id = {_BORROWED}
      FROM (
          SELECT side.id,
                 CASE WHEN side.keeps_its_date THEN greatest(
                          CASE WHEN side.after IS NULL OR side.own > side.after
                                    OR (side.paid_on <= side.held_on
                                        AND side.held_on < side.left_on)
                               THEN least(side.own, side.left_on)
                               ELSE side.left_on END,
                          side.after)
                      ELSE side.left_on END AS day
            FROM ({_SIDES_WITH_NO_DAY}) AS side
      ) AS worked_out
     WHERE entry.id = worked_out.id
"""


def _fire_deferred(bind) -> None:
    """Run the deferred rules now: PostgreSQL alters no table with one still waiting."""
    bind.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
    bind.execute(sa.text("SET CONSTRAINTS ALL DEFERRED"))


def _drop_the_checks(dated: str) -> None:
    """Drop the two rules over a record's day.

    Args:
        dated: The name the first has at the revision being left.
    """
    for name in (dated, _CLEARED):
        op.drop_constraint(name, _ENTRIES, schema="budget", type_="check")


def upgrade():
    """Let a transfer's side have no day, clear the guessed ones, and drop the word for them."""
    bind = op.get_bind()
    _fire_deferred(bind)
    _drop_the_checks(_DATED)
    apply_side_band_infrastructure(op.execute, arms=(PAIR_ARM, FIGURE_ARM, ROW_ARM))
    cleared = bind.execute(sa.text(_CLEAR_THE_GUESSES)).rowcount
    _fire_deferred(bind)
    op.create_check_constraint(
        _ROW_DATED, _ENTRIES,
        "NOT covers_settlement OR settled_on IS NOT NULL OR transaction_id IS NULL",
        schema="budget",
    )
    op.create_check_constraint(
        _CLEARED, _ENTRIES,
        "reconciled_by_id IS NULL OR settled_on IS NOT NULL OR transaction_id IS NULL",
        schema="budget",
    )
    op.execute("DELETE FROM ref.settled_day_bases WHERE name = 'borrowed'")
    print(f"step#7250: cleared the guessed day of {cleared} transfer side(s).")


def downgrade():
    """Store a worked-out day on each side that has none, and put the older rules back."""
    bind = op.get_bind()
    op.execute(_SEED_BORROWED)
    stored = bind.execute(sa.text(_STORE_EACH_DAY)).rowcount
    _fire_deferred(bind)
    _drop_the_checks(_ROW_DATED)
    op.create_check_constraint(
        _DATED, _ENTRIES, "NOT covers_settlement OR settled_on IS NOT NULL", schema="budget",
    )
    op.create_check_constraint(
        _CLEARED, _ENTRIES, "reconciled_by_id IS NULL OR settled_on IS NOT NULL",
        schema="budget",
    )
    apply_side_band_infrastructure(op.execute, arms=(BAND_ARM, FIGURE_ARM, ROW_ARM))
    print(f"step#7250: stored a guessed day on {stored} transfer side(s).")
