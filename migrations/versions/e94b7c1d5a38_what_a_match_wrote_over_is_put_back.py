"""what a match wrote over goes back on each payment and purchase

Revision ID: e94b7c1d5a38
Revises: c8d15a7e3b90
Create Date: 2026-12-28

Step#7252, task#7498 (its Decision that everything matching had replaced is put back)::

    budget.transaction_entries   settled_on and how it is known, purchased_on, amount and who
                                 said it, reconciled_by_id, after_balance_id: of matched records
    budget.transfers             settled_figure and who said it: of matched transfers

**Why.**  Until this step a match wrote the bank's day and amount over what the owner had given.
The pages read both from the bank line since step#7250, so nothing reads the copy while the match
stands, and undoing it left him the bank's word for his own.  Only the audit log still has what he
gave, and it keeps 365 days.

**What each record gets: what it held as the bank's day replaced it**, by the log and by no list
of ids.

* Its own log's last row that turned its day into the bank's, and for its amount the last that
  turned that (:data:`_REPLACED`): the older app's undo left both the bank's, and he may have
  typed one of them again before a second match.
* A record made after its match, when each paid row was given a record of its own, has none: what
  was replaced is on the log of the row its first log row names, at the moment of its match.
* One the match itself made held nothing before it, and is left.

A day nobody gave stays none: a purchase the bank had not been seen to take, and a side whose day
the app had only guessed, which is worked out as it is read since ``c5e08d3f6a41``.

**What is left as it is** (:func:`what_goes_back`), counted and printed, and the log keeps it:

* what somebody has changed since the match, which is the later word;
* a value one of the database's rules would refuse, so this never stops a deploy;
* a tick that would move a figure.  Tick or none, the money is in the first balance typed for its
  bank day or later, so a tick is put back where that is the ticked one, or one of an earlier day.
  On an account whose records are its balance (checking, above all) a typed balance only checks
  them, and what he had spent by its day and the bank had not posted is taken off them, as the
  tick has it: that tick is put back too.  Money that came in is not, and there what was entered
  after a balance was typed that same day counts in it only by its tick, so those two stay;
* a tick whose day is left, since the two were said together;
* on a line several records share, another amount for one that does not take the rest: that one
  is read at the amount it stores.

**No figure moves**: every page reads a matched record's day and amount from its line.

**The downgrade writes each line's word over his again**, as the older app's match did.  A tick
stays, which that app holds on a matched record too, and so does who said an amount the line
agrees with.
"""

from collections import Counter

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "e94b7c1d5a38"
down_revision = "c8d15a7e3b90"
branch_labels = None
depends_on = None

_BANKS_DAY = "(SELECT id FROM ref.settled_day_bases WHERE name = 'observed')"
_BANKS_AMOUNT = "(SELECT id FROM ref.movement_figure_sources WHERE name = 'observed')"

#: Whether a row of the log turned a day into the bank's.
_TURNED_INTO_THE_BANKS = f"""
    log.operation = 'UPDATE'
    AND (log.new_data->>'settled_day_basis_id')::int = {_BANKS_DAY}
    AND (log.old_data->>'settled_day_basis_id')::int IS DISTINCT FROM {_BANKS_DAY}
"""

#: Whether the money went out by the day of the balance it is ticked in, as the page beside that
#: balance reads it (``balance_at._checked``): a purchase by the day it was bought, which no tick
#: is before, and a payment by the day it was put down.  A refund's amount is negative.
_SPENT_BY_ITS_DAY = """
    held.income_transfer_id IS NULL AND kind.name IS DISTINCT FROM 'Income'
    AND coalesce(held.amount, 0) >= 0
    AND (NOT held.covers_settlement
         OR (held.created_at AT TIME ZONE 'America/New_York')::date <= ticked.observed_on)
"""

#: Whether it was put down after the balance it is ticked in, on the one day both are for.
_ENTERED_AFTER_IT_THAT_DAY = """
    held.created_at > ticked.created_at
    AND (ticked.created_at AT TIME ZONE 'America/New_York')::date = ticked.observed_on
"""

#: Every matched record whose day is stored as the bank's, beside what that replaced:
#: ``his_...`` is what it held before and ``left_...`` what the same write left.  ``replaced`` is
#: whether it held anything.  A purchase or a side can have had no day; a paid row or a bill's
#: payment with none was not paid yet, and the match paid it.
_REPLACED = f"""
    WITH held AS (
        SELECT entry.*,
               match.rest_entry_id = entry.id AS takes_the_rest,
               (SELECT max(line.posted_on)
                  FROM budget.statement_match_members AS shown
                  JOIN budget.bank_statement_lines AS line
                    ON line.id = shown.bank_statement_line_id
                 WHERE shown.match_id = match.id) AS posted_on,
               own.old_data IS NOT NULL AS on_its_own_log,
               coalesce(own.old_data, before_it.old_data) AS was,
               priced.old_data AS his,
               coalesce(own.new_data, to_jsonb(entry)) AS left_there
          FROM budget.statement_match_members AS member
          JOIN budget.statement_matches AS match ON match.id = member.match_id
          JOIN budget.transaction_entries AS entry ON entry.id = member.transaction_entry_id
          LEFT JOIN LATERAL (
              SELECT log.old_data, log.new_data
                FROM system.audit_log AS log
               WHERE log.table_schema = 'budget' AND log.table_name = 'transaction_entries'
                 AND log.row_id = entry.id AND {_TURNED_INTO_THE_BANKS}
               ORDER BY log.id DESC LIMIT 1
          ) AS own ON true
          LEFT JOIN LATERAL (
              SELECT log.old_data
                FROM system.audit_log AS log
               WHERE log.table_schema = 'budget' AND log.table_name = 'transaction_entries'
                 AND log.row_id = entry.id AND log.operation = 'UPDATE'
                 AND (log.new_data->>'figure_source_id')::int = {_BANKS_AMOUNT}
                 AND (log.old_data->>'figure_source_id')::int IS DISTINCT FROM {_BANKS_AMOUNT}
               ORDER BY log.id DESC LIMIT 1
          ) AS priced ON true
          LEFT JOIN LATERAL (
              -- The paid row's day was the only one it had, so it was paid on that day too.
              SELECT jsonb_build_object(
                         'settled_on', log.old_data->'settled_on',
                         'settled_day_basis_id', log.old_data->'settled_day_basis_id',
                         'purchased_on', log.old_data->'settled_on',
                         'reconciled_by_id', log.old_data->'reconciled_by_id'
                     ) AS old_data
                FROM system.audit_log AS made
                JOIN system.audit_log AS log
                  ON log.table_schema = 'budget' AND log.table_name = 'transactions'
                 AND log.row_id = (made.new_data->>'transaction_id')::int
                 AND log.executed_at = match.created_at
               WHERE made.table_schema = 'budget' AND made.table_name = 'transaction_entries'
                 AND made.row_id = entry.id AND made.operation = 'INSERT'
                 AND {_TURNED_INTO_THE_BANKS}
               ORDER BY log.id LIMIT 1
          ) AS before_it ON own.old_data IS NULL
         WHERE entry.settled_day_basis_id = {_BANKS_DAY}
    )
    SELECT held.id, held.posted_on, held.takes_the_rest,
           held.transaction_id IS NULL AS is_a_side,
           given.id IS NOT NULL OR (
               held.on_its_own_log
               AND NOT (held.covers_settlement AND held.transaction_id IS NOT NULL)
           ) AS replaced,
           budget.account_books_opened_on(held.account_id) AS opened_on,
           held.settled_on, held.settled_day_basis_id, held.purchased_on,
           held.amount, held.figure_source_id, held.reconciled_by_id, held.after_balance_id,
           CASE WHEN given.id IS NOT NULL
                THEN (held.was->>'settled_on')::date END AS his_day,
           given.id AS his_basis_id,
           (held.was->>'purchased_on')::date AS his_purchased_on,
           (held.left_there->>'purchased_on')::date AS left_purchased_on,
           CASE WHEN held.figure_source_id = {_BANKS_AMOUNT}
                THEN (held.his->>'amount')::numeric(12, 2) END AS his_amount,
           (held.his->>'figure_source_id')::int AS his_source_id,
           (held.was->>'reconciled_by_id')::int AS his_tick_id,
           (held.left_there->>'reconciled_by_id')::int AS left_tick_id,
           ticked.observed_on AS ticked_on,
           CASE WHEN type.has_revolving_credit OR type.has_amortization OR type.has_interest
                     OR type.has_appreciation OR type.has_parameters
                THEN coalesce(by_day.has_it, false)
                ELSE (coalesce(by_day.has_it, false) OR ({_SPENT_BY_ITS_DAY}))
                     AND NOT ({_ENTERED_AFTER_IT_THAT_DAY})
                END AS the_tick_moves_nothing,
           (held.was->>'after_balance_id')::int AS his_after_id,
           (held.left_there->>'after_balance_id')::int AS left_after_id,
           not_out.observed_on AS not_out_on
      FROM held
      JOIN budget.accounts AS account ON account.id = held.account_id
      JOIN ref.account_types AS type ON type.id = account.account_type_id
      LEFT JOIN ref.settled_day_bases AS given
        ON given.id = (held.was->>'settled_day_basis_id')::int
       AND given.name IN ('asserted', 'entered')
      LEFT JOIN budget.account_anchor_history AS ticked
        ON ticked.id = (held.was->>'reconciled_by_id')::int
       AND ticked.account_id = held.account_id
      LEFT JOIN LATERAL (
          SELECT first.id = ticked.id OR first.observed_on < ticked.observed_on AS has_it
            FROM budget.account_anchor_history AS first
           WHERE first.account_id = held.account_id AND first.statement_import_id IS NULL
             AND first.observed_on >= held.posted_on
           ORDER BY first.observed_on, first.created_at, first.id LIMIT 1
      ) AS by_day ON true
      LEFT JOIN budget.transactions AS plan ON plan.id = held.transaction_id
      LEFT JOIN ref.transaction_types AS kind ON kind.id = plan.transaction_type_id
      LEFT JOIN budget.account_anchor_history AS not_out
        ON not_out.id = (held.was->>'after_balance_id')::int
       AND not_out.account_id = held.account_id
     ORDER BY held.id
"""

#: What of a record is put back, by the word for it in the count that is printed.
_COLUMNS = {
    "bank day": ("settled_on", "settled_day_basis_id"),
    "bought or paid day": ("purchased_on",),
    "amount": ("amount", "figure_source_id"),
    "tick": ("reconciled_by_id",),
    "not yet out": ("after_balance_id",),
}

_WRITE = sa.text("""
    UPDATE budget.transaction_entries
       SET settled_on = :settled_on, settled_day_basis_id = :settled_day_basis_id,
           purchased_on = :purchased_on, amount = :amount,
           figure_source_id = :figure_source_id, reconciled_by_id = :reconciled_by_id,
           after_balance_id = :after_balance_id
     WHERE id = :id
""")

#: Each transfer whose amount a match replaced, on the last row of its log that turned it into
#: the bank's.  A side takes the rest of its line, or the amount stored is the one that is read.
_PUT_TRANSFERS_AMOUNTS_BACK = f"""
    UPDATE budget.transfers AS moved
       SET settled_figure = replaced.figure, settled_figure_source_id = replaced.source_id
      FROM (
          SELECT DISTINCT ON (log.row_id) log.row_id,
                 (log.old_data->>'settled_figure')::numeric(12, 2) AS figure,
                 (log.old_data->>'settled_figure_source_id')::int AS source_id
            FROM system.audit_log AS log
           WHERE log.table_schema = 'budget' AND log.table_name = 'transfers'
             AND log.operation = 'UPDATE'
             AND (log.new_data->>'settled_figure_source_id')::int = {_BANKS_AMOUNT}
             AND (log.old_data->>'settled_figure_source_id')::int
                 IS DISTINCT FROM {_BANKS_AMOUNT}
           ORDER BY log.row_id, log.id DESC
      ) AS replaced
     WHERE replaced.row_id = moved.id AND replaced.figure > 0
       AND moved.settled_figure_source_id = {_BANKS_AMOUNT}
       AND EXISTS (
           SELECT 1 FROM budget.statement_matches AS match
             JOIN budget.transaction_entries AS side ON side.id = match.rest_entry_id
            WHERE moved.id IN (side.expense_transfer_id, side.income_transfer_id)
       )
"""

#: What each match's lines say: their days, and the amount they come to, signed as the bank has it.
_LINES_SAY = """
    SELECT match.id AS match_id, match.rest_entry_id,
           min(line.posted_on) AS posted_first, max(line.posted_on) AS posted_on,
           least(min(coalesce(stated.spent_on, line.posted_on)), max(line.posted_on)) AS spent_on,
           sum(line.amount) AS comes_to
      FROM budget.statement_matches AS match
      JOIN budget.statement_match_members AS shown ON shown.match_id = match.id
      JOIN budget.bank_statement_lines AS line ON line.id = shown.bank_statement_line_id
      LEFT JOIN LATERAL (
          SELECT min(sighting.transaction_on) AS spent_on
            FROM budget.statement_line_sightings AS sighting
           WHERE sighting.line_id = line.id
      ) AS stated ON true
     GROUP BY match.id
"""

#: How much each match leaves for the record that takes the rest of its lines, signed the same.
_LEFT_FOR_THE_REST = f"""
    SELECT says.rest_entry_id AS entry_id,
           says.comes_to - coalesce(sum(
               CASE WHEN type.name = 'Income' OR other.income_transfer_id IS NOT NULL
                    THEN 1 ELSE -1 END
               * CASE WHEN other.transaction_id IS NULL THEN moved.settled_figure
                      ELSE other.amount END
           ), 0) AS amount
      FROM ({_LINES_SAY}) AS says
      LEFT JOIN budget.statement_match_members AS beside
        ON beside.match_id = says.match_id
       AND beside.transaction_entry_id <> says.rest_entry_id
      LEFT JOIN budget.transaction_entries AS other ON other.id = beside.transaction_entry_id
      LEFT JOIN budget.transactions AS plan ON plan.id = other.transaction_id
      LEFT JOIN ref.transaction_types AS type ON type.id = plan.transaction_type_id
      LEFT JOIN budget.transfers AS moved
        ON moved.id = coalesce(other.expense_transfer_id, other.income_transfer_id)
     GROUP BY says.match_id, says.rest_entry_id, says.comes_to
"""

#: Before the records' amounts, which leave out what a transfer beside them moved.
_WRITE_THE_LINES_ON_TRANSFERS = f"""
    UPDATE budget.transfers AS moved
       SET settled_figure = abs(rest.amount), settled_figure_source_id = {_BANKS_AMOUNT}
      FROM ({_LEFT_FOR_THE_REST}) AS rest
      JOIN budget.transaction_entries AS side ON side.id = rest.entry_id
     WHERE moved.id = coalesce(side.expense_transfer_id, side.income_transfer_id)
       AND moved.settled_figure <> abs(rest.amount)
"""

#: What the lines leave for a bill, a paycheck or a purchase, in its own direction.
_LEFT_FOR_A_RECORD = f"""
    SELECT rest.entry_id,
           CASE WHEN type.name = 'Income' THEN 1 ELSE -1 END * rest.amount AS amount
      FROM ({_LEFT_FOR_THE_REST}) AS rest
      JOIN budget.transaction_entries AS taking ON taking.id = rest.entry_id
      JOIN budget.transactions AS plan ON plan.id = taking.transaction_id
      JOIN ref.transaction_types AS type ON type.id = plan.transaction_type_id
"""

#: A purchase was bought on his own day unless its line posted before it.  A bill has no day but
#: the bank's.  A transfer keeps the day Paid was pressed where the bank took the money later.
#: The older app dropped "not yet out of that balance" where a line dates the money before it.
#:
#: Days and amount in one write, as the older app's match made them.
_WRITE_THE_LINES_ON_RECORDS = f"""
    UPDATE budget.transaction_entries AS entry
       SET settled_on = says.posted_on, settled_day_basis_id = {_BANKS_DAY},
           purchased_on = CASE
               WHEN entry.transaction_id IS NULL THEN least(entry.purchased_on, says.posted_on)
               WHEN entry.covers_settlement THEN says.posted_on
               WHEN entry.purchased_on > says.posted_first THEN says.spent_on
               ELSE entry.purchased_on END,
           amount = coalesce(said.amount, entry.amount),
           figure_source_id = CASE WHEN said.amount <> entry.amount THEN {_BANKS_AMOUNT}
                                   ELSE entry.figure_source_id END,
           after_balance_id = (
               SELECT not_out.id FROM budget.account_anchor_history AS not_out
                WHERE not_out.id = entry.after_balance_id
                  AND not_out.observed_on <= says.posted_on)
      FROM ({_LINES_SAY}) AS says
      JOIN budget.statement_match_members AS member ON member.match_id = says.match_id
      LEFT JOIN ({_LEFT_FOR_A_RECORD}) AS said ON said.entry_id = member.transaction_entry_id
     WHERE entry.id = member.transaction_entry_id
"""


def _day_is_refused(row: sa.Row, purchased_on) -> bool:
    """Return whether a rule of the database refuses the day *row* held before its match.

    A ticked purchase or bill's payment states a day; a day is after the one the account's books
    open on, and not before the money was spent.

    Args:
        row: A row of :data:`_REPLACED`.
        purchased_on: The day the record says it was bought or paid.
    """
    if row.his_day is None:
        return row.reconciled_by_id is not None and not row.is_a_side
    return row.his_day < purchased_on or (
        row.opened_on is not None and row.his_day <= row.opened_on
    )


def _days(row: sa.Row, stays: list[str]) -> dict:
    """Return the two days *row*'s record is to hold.

    Args:
        row: A row of :data:`_REPLACED`.
        stays: Takes the word for each that is left in the log.
    """
    purchased_on = row.purchased_on
    if purchased_on == row.left_purchased_on:
        purchased_on = row.his_purchased_on
    if not _day_is_refused(row, purchased_on):
        return {
            "settled_on": row.his_day, "settled_day_basis_id": row.his_basis_id,
            "purchased_on": purchased_on,
        }
    stays.append("bank day")
    if purchased_on > row.settled_on:
        stays.append("bought or paid day")
        return {}
    return {"purchased_on": purchased_on}


def _amount(row: sa.Row, stays: list[str]) -> dict:
    """Return the amount *row*'s record is to hold, and who said it.

    A record whose line is shared, and which does not take the rest of it, is read at the amount
    it stores, so another amount there would move a figure.

    Args:
        row: A row of :data:`_REPLACED`.
        stays: Takes the word for what is left in the log.
    """
    if row.is_a_side or row.his_amount is None or row.his_source_id is None:
        return {}
    if not row.takes_the_rest and row.his_amount != row.amount:
        stays.append("amount")
        return {}
    return {"amount": row.his_amount, "figure_source_id": row.his_source_id}


def _tick(row: sa.Row, day_goes_back: bool, stays: list[str]) -> dict:
    """Return the typed balance *row*'s record is to be ticked in, where its match ended that.

    Args:
        row: A row of :data:`_REPLACED`.
        day_goes_back: Whether the day said with the tick is put back.
        stays: Takes the word for what is left in the log.
    """
    if (
        row.his_tick_id is None or row.left_tick_id is not None
        or row.reconciled_by_id is not None
    ):
        return {}
    dated = row.is_a_side if row.his_day is None else (
        row.ticked_on is not None and row.his_day <= row.ticked_on
    )
    if (
        row.ticked_on is None or not dated or not day_goes_back
        or not row.the_tick_moves_nothing or row.his_tick_id == row.after_balance_id
    ):
        stays.append("tick")
        return {}
    return {"reconciled_by_id": row.his_tick_id}


def _not_yet_out(row: sa.Row, tick_id: int | None, stays: list[str]) -> dict:
    """Return the typed balance a payment was said not to be out of, where its match ended that.

    The line dates the money before that balance, which is what ended it, and answers for it
    while the match stands.

    Args:
        row: A row of :data:`_REPLACED`.
        tick_id: The balance the record is to be ticked in, or ``None``.
        stays: Takes the word for what is left in the log.
    """
    if (
        row.his_after_id is None or row.left_after_id is not None
        or row.after_balance_id is not None
    ):
        return {}
    if row.not_out_on is None or row.not_out_on <= row.posted_on or row.his_after_id == tick_id:
        stays.append("not yet out")
        return {}
    return {"after_balance_id": row.his_after_id}


def what_goes_back(row: sa.Row) -> tuple[dict, list[str]]:
    """Return what *row*'s record is to hold, and what of its past is left in the log.

    Args:
        row: A row of :data:`_REPLACED` that held something before its match.

    Returns:
        ``(columns, stays)``: every column of :data:`_COLUMNS` with its value, changed or not,
        and the word for each value one of the module docstring's reasons leaves in the log.
    """
    stays: list[str] = []
    held = {column: getattr(row, column) for columns in _COLUMNS.values() for column in columns}
    held |= _days(row, stays)
    held |= _amount(row, stays)
    held |= _tick(row, "bank day" not in stays, stays)
    held |= _not_yet_out(row, held["reconciled_by_id"], stays)
    return held, stays


def _fire_deferred(bind: sa.Connection) -> None:
    """Run the deferred rules now: PostgreSQL alters no table with one still waiting."""
    bind.execute(sa.text("SET CONSTRAINTS ALL IMMEDIATE"))
    bind.execute(sa.text("SET CONSTRAINTS ALL DEFERRED"))


def _counted(counts: Counter) -> str:
    """Return *counts* as words for the line that is printed."""
    return ", ".join(f"{word} {counts[word]}" for word in _COLUMNS if counts[word]) or "nothing"


def upgrade():
    """Put back what each match wrote over, and print how much went back and what did not."""
    bind = op.get_bind()
    rows = bind.execute(sa.text(_REPLACED)).all()
    writes, back, left = [], Counter(), Counter()
    for row in rows:
        if not row.replaced:
            continue
        held, stays = what_goes_back(row)
        changed = [
            word for word, columns in _COLUMNS.items()
            if any(held[column] != getattr(row, column) for column in columns)
        ]
        back.update(changed)
        left.update(stays)
        if changed:
            writes.append({"id": row.id, **held})
    if writes:
        bind.execute(_WRITE, writes)
    transfers = bind.execute(sa.text(_PUT_TRANSFERS_AMOUNTS_BACK)).rowcount
    _fire_deferred(bind)
    print(
        f"step#7252: of {len(rows)} matched record(s) on the bank's day, "
        f"{sum(not row.replaced for row in rows)} held nothing before their match. "
        f"Put back on {len(writes)}: {_counted(back)}; on transfers, amount {transfers}. "
        f"Left in the audit log: {_counted(left)}."
    )


def downgrade():
    """Write each line's day and amount over its records again, as the older app's match did."""
    bind = op.get_bind()
    bind.execute(sa.text(_WRITE_THE_LINES_ON_TRANSFERS))
    written = bind.execute(sa.text(_WRITE_THE_LINES_ON_RECORDS)).rowcount
    _fire_deferred(bind)
    print(f"step#7252: wrote the bank's day and amount on {written} matched record(s).")
