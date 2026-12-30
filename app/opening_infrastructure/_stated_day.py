"""The STATED-DAY arm: money may not be said to have moved on or before its account opened.

Installed by revision ``e4a91c6d7f38`` (step#7254) in the place of the recorded-money arm
(:mod:`._movement`), whose table it drops.  The package docstring
(:mod:`app.opening_infrastructure`) carries the argument.

**A side holds the day only where its owner said it**, so the day this grades is worked out from
what they did say: the bank day they gave, else the day of the typed balance they ticked it in.
:data:`_CREATE_SIDE_STATED_DAY_SQL` says so once, for this rule from both its sides, for the
service that refuses in words (``cash_ledger.earliest_stated_movement_day``) and for
:mod:`app.event_infrastructure`.  The day of a side nobody said anything of is worked out in
Python (:mod:`app.services.money_moved`), which keeps it after the opening.
"""

from __future__ import annotations

from ._base import (
    GOVERNING_ORDER_SQL,
    _BOOKS_HOLD_FUNCTION,
    _OPENED_ON_FUNCTION,
    _OPENINGS_TABLE,
)

SIDE_STATED_DAY_FUNCTION = "budget.side_stated_day"

_SIDE_FUNCTION = "budget.assert_side_after_books_open"

_SIDE_TRIGGER = "ck_side_after_books_open"

_SIDES_TABLE = "budget.financial_event_sides"

_EVENTS_TABLE = "budget.financial_events"

_CREATE_SIDE_STATED_DAY_SQL = f"""
CREATE OR REPLACE FUNCTION {SIDE_STATED_DAY_FUNCTION}(p_side_id INTEGER)
RETURNS DATE AS $$
    -- The day a side's owner has said its money moved by, or NULL: the bank day they gave,
    -- else what their tick in a typed balance says.  ``money_moved`` is the Python half.
    --
    -- What a tick says alone:
    --   a purchase on a card: the day it was made, never by the day the card's books opened,
    --     since the card company posts it some days after (task#2958);
    --   other money with one side: the day the balance was typed for;
    --   a transfer nothing else dates, neither a day it was sent on nor a line or a day of
    --     either account: the earlier of the days its ticked balances were typed for, but
    --     never by the day this account's books opened;
    --   any other transfer: which balance had it, and no day.  Nor does the balance an account
    --     opened with say one: it had the money before then.
    SELECT COALESCE(side.stated_bank_day, CASE
        WHEN side.is_transfer THEN (
            SELECT CASE
                WHEN event.occurred_on IS NULL
                     AND bool_and(num_nonnulls(end_of.match_id, end_of.stated_bank_day) = 0)
                     AND bool_or(end_of.id = side.id AND said.observed_on IS NOT NULL)
                THEN GREATEST(
                    MIN(said.observed_on), {_OPENED_ON_FUNCTION}(side.account_id) + 1
                )
            END
              FROM {_SIDES_TABLE} AS end_of
              LEFT JOIN budget.account_anchor_history AS said
                ON said.id = end_of.in_balance_id
               AND said.id IS DISTINCT FROM (
                SELECT balance_id
                  FROM {_OPENINGS_TABLE}
                 WHERE account_id = end_of.account_id
                 ORDER BY {GOVERNING_ORDER_SQL}
                 LIMIT 1)
             WHERE end_of.event_id = side.event_id)
        WHEN types.has_revolving_credit
             AND event.occurred_on IS NOT NULL
             AND side.in_balance_id IS NOT NULL
        THEN GREATEST(
            event.occurred_on, {_OPENED_ON_FUNCTION}(side.account_id) + 1
        )
        ELSE balance.observed_on
    END)
      FROM {_SIDES_TABLE} AS side
      JOIN {_EVENTS_TABLE} AS event ON event.id = side.event_id
      JOIN budget.accounts AS accounts ON accounts.id = side.account_id
      JOIN ref.account_types AS types ON types.id = accounts.account_type_id
      LEFT JOIN budget.account_anchor_history AS balance ON balance.id = side.in_balance_id
     WHERE side.id = p_side_id;
$$ LANGUAGE sql STABLE
"""

#: Every day somebody said money moved on, by account, as ONE SQL expression: what the
#: openings side's predicate reads and ``cash_ledger.earliest_stated_movement_day`` asks, so
#: the sentence and the constraint refuse the same day.  It asks nothing of the plan the money
#: was for: the balance counts money recorded under a Cancelled one (step#6230).
STATED_DAYS_SQL = f"""
        SELECT account_id, {SIDE_STATED_DAY_FUNCTION}(id) AS stated_on
          FROM {_SIDES_TABLE}
         WHERE stated_bank_day IS NOT NULL OR in_balance_id IS NOT NULL
"""

_CREATE_SIDE_FUNC_SQL = f"""
CREATE OR REPLACE FUNCTION {_SIDE_FUNCTION}()
RETURNS TRIGGER AS $$
DECLARE
    v_side RECORD;
BEGIN
    -- Run for a side, and for an event whose day changed, since a tick can be read by it.
    -- Asked of the sides as they now stand and never of the row that fired: this runs at
    -- COMMIT.  An account with no opening bounds nothing here; every reader refuses one.
    FOR v_side IN
        SELECT id, account_id,
               {SIDE_STATED_DAY_FUNCTION}(id) AS stated_on,
               {_OPENED_ON_FUNCTION}(account_id) AS opened_on
          FROM {_SIDES_TABLE}
         WHERE CASE WHEN TG_TABLE_NAME = 'financial_events'
                    THEN event_id = NEW.id ELSE id = NEW.id END
    LOOP
        IF NOT {_BOOKS_HOLD_FUNCTION}(v_side.opened_on, v_side.stated_on) THEN
            RAISE EXCEPTION
                'money is said to have moved on % on account % (side %), on or before the '
                'day that account''s books open (%); the opening equity is the closing '
                'balance for its own day, so this money is already inside it',
                v_side.stated_on, v_side.account_id, v_side.id, v_side.opened_on
                USING ERRCODE = 'check_violation', CONSTRAINT = '{_SIDE_TRIGGER}';
        END IF;
    END LOOP;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

#: The rule's two attachments: what a side's owner said of it, and the day the whole event
#: happened, by which a tick alone is read.
#:
#: Each queues nothing where nothing it reads was said or changed: a queued event reserves its
#: table against DDL until COMMIT.  No DELETE arm, since less money said of an account can only
#: move its first day later.
_CREATE_SIDE_TRIGGERS_SQL = (
    f"CREATE CONSTRAINT TRIGGER {_SIDE_TRIGGER} "
    "AFTER INSERT OR UPDATE OF stated_bank_day, in_balance_id, account_id "
    f"ON {_SIDES_TABLE} "
    "DEFERRABLE INITIALLY DEFERRED "
    "FOR EACH ROW WHEN "
    "(NEW.stated_bank_day IS NOT NULL OR NEW.in_balance_id IS NOT NULL) "
    f"EXECUTE FUNCTION {_SIDE_FUNCTION}()",
    f"CREATE CONSTRAINT TRIGGER {_SIDE_TRIGGER} "
    f"AFTER UPDATE OF occurred_on ON {_EVENTS_TABLE} "
    "DEFERRABLE INITIALLY DEFERRED "
    "FOR EACH ROW WHEN (NEW.occurred_on IS DISTINCT FROM OLD.occurred_on) "
    f"EXECUTE FUNCTION {_SIDE_FUNCTION}()",
)
