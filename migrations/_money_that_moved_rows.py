"""The rows of revision ``e4a91c6d7f38`` (step#7254): there, and back.

**There.**  A record of ``budget.transaction_entries`` is one thing that happened, the account it
moved through and the plan it was for, all at once; a transfer has two.  Each becomes one event,
its sides and its share:

* a side keeps its record's id, and an event and its share take the id of its first side, a
  transfer's paying one, so nothing that names a record loses it;
* the day it happened is carried only where somebody said it: a purchase a match made and nobody
  has changed since has its line's own, and a payment or a transfer only a match or a ticked
  balance recorded has that one's (the third Decision on the card);
* an amount is carried only where somebody but the bank's line said the money moved; else the
  share names the match whose line says how much (the second);
* a tick alone is carried without the day it had stored beside it, and is refused where the new
  tables would read another (:data:`DAYS_LOST`, the fourth).

**What the drop forgets for good**: who stated an amount, how a day is known, and of a transfer
what its two records said apart: their descriptions, the arriving one's day where it was another,
which nothing read, and their own version numbers and last changes, whose later one is kept.

**Back.**  Each record is worked out from the three tables as the app reads them.  Who stated an
amount is read out of ``system.audit_log``, whose rows are never dropped, where the record's last
one still says this amount; for any other, the bank's line where it is the line's and a person's
otherwise.
"""

from __future__ import annotations

#: Each match that is not of one bank line.  No page ever offered another.
MATCHES_NOT_OF_ONE_LINE = """
SELECT matches.id, COUNT(members.bank_statement_line_id) AS lines
  FROM budget.statement_matches AS matches
  LEFT JOIN budget.statement_match_members AS members ON members.match_id = matches.id
 GROUP BY matches.id
HAVING COUNT(members.bank_statement_line_id) <> 1
 ORDER BY matches.id
"""

#: Each record its plan's own state would tell otherwise than its stored mark does: a payment is
#: told from a purchase by the plan being paid with no closing day of its own.
PAYMENTS_TOLD_OTHERWISE = """
SELECT entries.id, plans.id AS plan_id, plans.name, entries.covers_settlement
  FROM budget.transaction_entries AS entries
  JOIN budget.transactions AS plans ON plans.id = entries.transaction_id
  JOIN ref.statuses AS statuses ON statuses.id = plans.status_id
 WHERE entries.covers_settlement <> (statuses.is_settled AND plans.closed_on IS NULL)
 ORDER BY entries.id
"""

#: Each record whose stored bank day the new tables would not read back: one a line gave that is
#: no longer matched to it, or one a tick would now date otherwise.  Asked once the rows are
#: carried and ``budget.side_stated_day`` is there.
DAYS_LOST = """
SELECT entries.id, entries.description, accounts.name AS account, entries.settled_on,
       bases.name AS known_by, budget.side_stated_day(sides.id) AS would_read
  FROM budget.transaction_entries AS entries
  JOIN budget.accounts AS accounts ON accounts.id = entries.account_id
  JOIN ref.settled_day_bases AS bases ON bases.id = entries.settled_day_basis_id
  JOIN budget.financial_event_sides AS sides ON sides.id = entries.id
 WHERE CASE WHEN bases.name = 'observed' THEN sides.match_id IS NULL
            ELSE budget.side_stated_day(sides.id) IS DISTINCT FROM entries.settled_on END
 ORDER BY entries.id
"""

_EVENTS = """
INSERT INTO budget.financial_events (
    id, owner_id, recorded_by_id, transfer_id, occurred_on, description, form_key,
    version_id, created_at, updated_at
)
SELECT paying.id, paying.owner_id, paying.user_id, paying.expense_transfer_id,
       CASE WHEN said.by_somebody THEN paying.purchased_on END,
       CASE WHEN paying.expense_transfer_id IS NULL THEN paying.description END,
       paying.form_key, GREATEST(paying.version_id, arriving.version_id),
       paying.created_at, GREATEST(paying.updated_at, arriving.updated_at)
  FROM budget.transaction_entries AS paying
  LEFT JOIN budget.transaction_entries AS arriving
    ON arriving.income_transfer_id = paying.expense_transfer_id
  LEFT JOIN ref.settled_day_bases AS basis ON basis.id = paying.settled_day_basis_id
  LEFT JOIN ref.settled_day_bases AS other_basis
    ON other_basis.id = arriving.settled_day_basis_id
  LEFT JOIN budget.statement_match_creations AS made
    ON made.transaction_entry_id = paying.id
 CROSS JOIN LATERAL (
    SELECT CASE
        -- A purchase's day is somebody's, but where a match made it and nobody changed it.
        WHEN NOT paying.covers_settlement
        THEN made.id IS NULL OR made.changed_by_hand_at IS NOT NULL
        -- A payment's is somebody's where they gave either account a day, and where nothing
        -- gives any account one: they pressed Paid.
        ELSE 'entered' IN (COALESCE(basis.name, ''), COALESCE(other_basis.name, ''))
             OR num_nonnulls(basis.name, other_basis.name) = 0
    END AS by_somebody
 ) AS said
 WHERE paying.income_transfer_id IS NULL
 ORDER BY paying.id
"""

_SIDES = """
INSERT INTO budget.financial_event_sides (
    id, event_id, owner_id, account_id, from_transfer_id, to_transfer_id, match_id,
    stated_bank_day, in_balance_id, after_balance_id
)
SELECT entries.id, COALESCE(paying.id, entries.id), entries.owner_id, entries.account_id,
       entries.expense_transfer_id, entries.income_transfer_id, members.match_id,
       CASE WHEN basis.name = 'entered' THEN entries.settled_on END,
       entries.reconciled_by_id,
       COALESCE(entries.after_balance_id, transfers.after_balance_id)
  FROM budget.transaction_entries AS entries
  LEFT JOIN budget.transaction_entries AS paying
    ON paying.expense_transfer_id = entries.income_transfer_id
  LEFT JOIN ref.settled_day_bases AS basis ON basis.id = entries.settled_day_basis_id
  LEFT JOIN budget.transfers AS transfers ON transfers.id = entries.income_transfer_id
  LEFT JOIN budget.statement_match_members AS members
    ON members.transaction_entry_id = entries.id
 ORDER BY entries.id
"""

_SHARES = """
INSERT INTO budget.financial_event_shares (
    id, event_id, owner_id, transaction_id, amount, amount_from_match_id
)
SELECT events.id, events.id, events.owner_id, entries.transaction_id,
       CASE WHEN line.match_id IS NULL
            THEN COALESCE(entries.amount, transfers.settled_figure) END,
       line.match_id
  FROM budget.financial_events AS events
  JOIN budget.transaction_entries AS entries ON entries.id = events.id
  LEFT JOIN budget.transfers AS transfers ON transfers.id = events.transfer_id
  -- The match that gives the amount, where nobody but a line said the money moved.
  LEFT JOIN LATERAL (
    SELECT matches.id AS match_id
      FROM budget.statement_matches AS matches
      JOIN budget.financial_event_sides AS side ON side.id = matches.rest_entry_id
     WHERE side.event_id = events.id AND events.occurred_on IS NULL
       AND NOT EXISTS (
           SELECT 1 FROM budget.financial_event_sides AS said
            WHERE said.event_id = events.id
              AND num_nonnulls(said.stated_bank_day, said.in_balance_id) > 0
       )
     ORDER BY matches.id LIMIT 1
  ) AS line ON TRUE
 ORDER BY events.id
"""


def _count_from_the_highest(*tables: str) -> str:
    """Return the statement that has each table's next id follow the highest it holds.

    Args:
        tables: The schema-qualified tables whose ids were written by hand.
    """
    return "SELECT " + ", ".join(
        f"setval('{table}_id_seq', (SELECT COALESCE(MAX(id), 1) FROM {table}), "
        f"EXISTS (SELECT 1 FROM {table}))"
        for table in tables
    )


#: Every record into the three tables, and what the matches say of them.
CARRY: tuple[str, ...] = (
    _EVENTS,
    _SIDES,
    _SHARES,
    """
UPDATE budget.statement_matches AS matches
   SET bank_line_id = line.bank_statement_line_id,
       rest_share_id = rest.event_id, rest_event_id = rest.event_id
  FROM budget.statement_match_members AS line, budget.financial_event_sides AS rest
 WHERE line.match_id = matches.id AND line.bank_statement_line_id IS NOT NULL
   AND rest.id = matches.rest_entry_id
""",
    """
UPDATE budget.statement_match_creations AS made SET event_id = side.event_id
  FROM budget.financial_event_sides AS side WHERE side.id = made.transaction_entry_id
""",
    # A payment made holds this on its side; its transfer holds it only until then.
    """
UPDATE budget.transfers AS transfers SET after_balance_id = NULL
 WHERE after_balance_id IS NOT NULL AND EXISTS (
     SELECT 1 FROM budget.financial_events AS events WHERE events.transfer_id = transfers.id
 )
""",
    _count_from_the_highest(
        "budget.financial_events", "budget.financial_event_sides",
        "budget.financial_event_shares",
    ),
)

#: Each event of a shape the old table cannot hold: money for several plans, one of several
#: payments of one plan, and a transfer that is not paid and holds money.
EVENTS_WITH_NO_OLD_SHAPE = """
SELECT events.id, CASE
    WHEN shares.how_many > 1 THEN 'it is for several plans'
    WHEN payments.how_many > 1 THEN 'its plan holds several payments'
    ELSE 'its transfer is not paid' END AS why
  FROM budget.financial_events AS events
 CROSS JOIN LATERAL (
    SELECT COUNT(*) AS how_many FROM budget.financial_event_shares
     WHERE event_id = events.id
 ) AS shares
 CROSS JOIN LATERAL (
    SELECT COUNT(*) AS how_many
      FROM budget.financial_event_shares AS mine
      JOIN budget.transactions AS plans ON plans.id = mine.transaction_id
      JOIN ref.statuses AS statuses ON statuses.id = plans.status_id
      JOIN budget.financial_event_shares AS every ON every.transaction_id = plans.id
     WHERE mine.event_id = events.id AND statuses.is_settled AND plans.closed_on IS NULL
 ) AS payments
  LEFT JOIN budget.transfers AS transfers ON transfers.id = events.transfer_id
  LEFT JOIN ref.statuses AS paid ON paid.id = transfers.status_id
 WHERE shares.how_many > 1 OR payments.how_many > 1 OR NOT paid.is_settled
 ORDER BY events.id
"""

#: How much each share moved, in its plan's direction: what was put down, else what its line
#: leaves it (``app/models/_line_word.py``, whose words this repeats as they stood).
_MOVED = """
WITH signed AS (
    SELECT sides.match_id, sides.event_id, shares.id AS share_id,
           CASE WHEN sides.side_end = 'to' OR kinds.name = 'Income'
                THEN 1 ELSE -1 END AS direction,
           COALESCE((
               SELECT ABS(lines.amount)
                 FROM budget.statement_matches AS other
                 JOIN budget.bank_statement_lines AS lines ON lines.id = other.bank_line_id
                WHERE other.rest_share_id = shares.id AND other.id <> sides.match_id
                  AND NOT EXISTS (
                      SELECT 1 FROM budget.financial_event_sides AS beside
                       WHERE beside.match_id = other.id AND beside.event_id <> shares.event_id
                  )
           ), shares.amount) AS amount
      FROM budget.financial_event_sides AS sides
      JOIN budget.financial_event_shares AS shares ON shares.event_id = sides.event_id
      LEFT JOIN budget.transactions AS plans ON plans.id = shares.transaction_id
      LEFT JOIN ref.transaction_types AS kinds ON kinds.id = plans.transaction_type_id
     WHERE sides.match_id IS NOT NULL
)
SELECT shares.id AS share_id, shares.event_id, shares.transaction_id,
       shares.amount IS NULL AS by_its_line,
       COALESCE(shares.amount, mine.direction * (lines.amount - COALESCE((
           SELECT SUM(others.direction * others.amount) FROM signed AS others
            WHERE others.match_id = matches.id AND others.share_id <> shares.id
       ), 0))) AS amount
  FROM budget.financial_event_shares AS shares
  LEFT JOIN budget.statement_matches AS matches ON matches.id = shares.amount_from_match_id
  LEFT JOIN budget.bank_statement_lines AS lines ON lines.id = matches.bank_line_id
  LEFT JOIN signed AS mine ON mine.match_id = matches.id AND mine.share_id = shares.id
"""


def _who_stated(table: str, row_id: str, amount: str, source: str) -> str:
    """Return the SQL of who stated a figure, as the audit log last said it.

    Args:
        table: The table whose log is read.
        row_id: The SQL of the row's id there.
        amount: The column that held the figure.
        source: The column that held who stated it.
    """
    return f"""COALESCE((
        SELECT CASE WHEN (log.new_data ->> '{amount}')::numeric = moved.amount
                    THEN (log.new_data ->> '{source}')::integer END
          FROM system.audit_log AS log
         WHERE log.table_schema = 'budget' AND log.table_name = '{table}'
           AND log.row_id = {row_id} AND log.new_data ->> '{source}' IS NOT NULL
         ORDER BY log.id DESC LIMIT 1
    ), (
        SELECT sources.id FROM ref.movement_figure_sources AS sources
         WHERE sources.name = CASE WHEN moved.by_its_line THEN 'observed' ELSE 'typed' END
    ))"""


#: The days of each side: what its owner said of it, what its line says, and the day the record
#: held as the day it happened.
_OLD_RECORDS = f"""
INSERT INTO budget.transaction_entries (
    id, transaction_id, user_id, amount, description, purchased_on, created_at, updated_at,
    version_id, settled_on, account_id, reconciled_by_id, settled_day_basis_id,
    figure_source_id, covers_settlement, owner_id, expense_transfer_id, income_transfer_id,
    form_key, after_balance_id
)
WITH moved AS ({_MOVED}),
line_days AS (
    SELECT matches.id AS match_id, lines.posted_on, LEAST(COALESCE((
               SELECT MIN(seen.transaction_on) FROM budget.statement_line_sightings AS seen
                WHERE seen.line_id = lines.id
           ), lines.posted_on), lines.posted_on) AS spent_on
      FROM budget.statement_matches AS matches
      JOIN budget.bank_statement_lines AS lines ON lines.id = matches.bank_line_id
),
side_days AS (
    SELECT sides.id, sides.event_id, budget.side_stated_day(sides.id) AS said,
           line_days.posted_on, line_days.spent_on
      FROM budget.financial_event_sides AS sides
      LEFT JOIN line_days ON line_days.match_id = sides.match_id
),
records AS (
    SELECT sides.*, events.recorded_by_id, events.created_at, events.updated_at,
           events.version_id, events.occurred_on, events.form_key,
           moved.transaction_id, moved.amount, moved.by_its_line,
           COALESCE(events.description,
                    CASE sides.side_end WHEN 'from' THEN 'Transfer to '
                                        ELSE 'Transfer from ' END || far_account.name
           ) AS description,
           sides.is_transfer
               OR (statuses.is_settled AND plans.closed_on IS NULL) AS is_payment,
           days.said, days.posted_on, days.spent_on,
           far.said AS far_said, far.posted_on AS far_posted_on
      FROM budget.financial_event_sides AS sides
      JOIN budget.financial_events AS events ON events.id = sides.event_id
      JOIN moved ON moved.event_id = events.id
      JOIN side_days AS days ON days.id = sides.id
      LEFT JOIN side_days AS far ON far.event_id = sides.event_id AND far.id <> sides.id
      LEFT JOIN budget.transactions AS plans ON plans.id = moved.transaction_id
      LEFT JOIN ref.statuses AS statuses ON statuses.id = plans.status_id
      LEFT JOIN budget.transfers AS transfers ON transfers.id = events.transfer_id
      LEFT JOIN budget.accounts AS far_account ON far_account.id = CASE sides.side_end
          WHEN 'from' THEN transfers.to_account_id ELSE transfers.from_account_id END
),
dated AS (
    SELECT records.*,
           -- A bill's payment always said when the bank took it.
           COALESCE(said, CASE WHEN occurred_on IS NULL THEN posted_on END,
                    CASE WHEN is_payment AND NOT is_transfer THEN occurred_on END) AS settled_on,
           COALESCE(occurred_on,
                    CASE WHEN is_payment THEN COALESCE(posted_on, said, far_posted_on, far_said)
                         ELSE spent_on END) AS purchased_on,
           CASE WHEN stated_bank_day IS NOT NULL THEN 'entered'
                WHEN said IS NOT NULL THEN 'asserted'
                WHEN occurred_on IS NULL AND posted_on IS NOT NULL THEN 'observed'
                WHEN is_payment AND NOT is_transfer THEN 'entered' END AS known_by
      FROM records
)
SELECT moved.id, moved.transaction_id, moved.recorded_by_id,
       CASE WHEN NOT moved.is_transfer THEN moved.amount END, moved.description,
       -- The owner may have said one account of a transfer paid before the day it was sent.
       LEAST(moved.purchased_on, moved.settled_on), moved.created_at, moved.updated_at,
       moved.version_id, moved.settled_on, moved.account_id, moved.in_balance_id, basis.id,
       CASE WHEN NOT moved.is_transfer
            THEN {_who_stated("transaction_entries", "moved.id", "amount", "figure_source_id")}
       END,
       moved.is_payment, moved.owner_id, moved.from_transfer_id, moved.to_transfer_id,
       moved.form_key, CASE WHEN moved.side_end = 'from' THEN moved.after_balance_id END
  FROM dated AS moved
  LEFT JOIN ref.settled_day_bases AS basis ON basis.name = moved.known_by
 ORDER BY moved.id
"""

#: Every record back into the old table, and what the matches and the transfers say of them.
CARRY_BACK: tuple[str, ...] = (
    _OLD_RECORDS,
    """
INSERT INTO budget.statement_match_members (
    match_id, account_id, bank_statement_line_id, transaction_entry_id
)
SELECT match_id, account_id, line_id, side_id FROM (
    SELECT id AS match_id, account_id, bank_line_id AS line_id, NULL::integer AS side_id
      FROM budget.statement_matches
    UNION ALL
    SELECT match_id, account_id, NULL, id FROM budget.financial_event_sides
     WHERE match_id IS NOT NULL
) AS members
 ORDER BY match_id, side_id NULLS FIRST
""",
    """
UPDATE budget.statement_matches AS matches SET rest_entry_id = rest.id
  FROM budget.financial_event_sides AS rest
 WHERE rest.match_id = matches.id AND rest.event_id = matches.rest_event_id
""",
    """
UPDATE budget.statement_match_creations AS made SET transaction_entry_id = side.id
  FROM budget.financial_event_sides AS side WHERE side.event_id = made.event_id
""",
    # A transfer paid at nothing holds no event, and stated $0.00.
    f"""
UPDATE budget.transfers AS transfers
   SET settled_figure = moved.amount,
       settled_figure_source_id = {_who_stated(
           "transfers", "moved.id", "settled_figure", "settled_figure_source_id")},
       after_balance_id = COALESCE(transfers.after_balance_id, arriving.after_balance_id)
  FROM (
      SELECT paid.id, COALESCE(figure.amount, 0.00) AS amount,
             COALESCE(figure.by_its_line, FALSE) AS by_its_line, events.id AS event_id
        FROM budget.transfers AS paid
        JOIN ref.statuses AS statuses ON statuses.id = paid.status_id
        LEFT JOIN budget.financial_events AS events ON events.transfer_id = paid.id
        LEFT JOIN ({_MOVED}) AS figure ON figure.event_id = events.id
       WHERE statuses.is_settled
  ) AS moved
  LEFT JOIN budget.financial_event_sides AS arriving
    ON arriving.event_id = moved.event_id AND arriving.side_end = 'to'
 WHERE transfers.id = moved.id
""",
    _count_from_the_highest("budget.transaction_entries"),
)
