"""What no key can hold of money that moved, each asked by a trigger as a save ends.

The keys of :mod:`app.models.financial_event` hold everything one row can be held to by another:
whose money it is, which accounts it touched, that a deleted plan holds none.  Six rules read
several rows at once, so they are here:

* money that moved is for some plan;
* it has some day: one its owner said, or one a bank line or a typed balance gives;
* a transfer that holds money is marked Paid.  One that is not is still planned, and its money
  would count twice.  Nothing holds a plan row to this: an open one can hold money, and what
  remains of it is counted less by that much;
* money of one account was not spent after a day its owner says that account paid it by.  A
  transfer is not held to it, since its owner may know one account's day better than the
  other's, and neither is a bank line's day: a line can post before the day he typed, and the
  app then reads the earlier of the two (Decision on step#7254);
* a transfer that is all of a line at both its accounts is one amount there, since it is one
  figure and either line gives it (:mod:`app.models._line_word`);
* a bill, a deposit or an envelope that is paid holds a payment, or says the day it was closed.
  One that does neither has left the forecast with nothing recorded in its place, on a day no
  page can show (a Decision on step#6239).  A transfer is not held to it: one closed at $0.00
  says no day.

**The services refuse each in words first**, and this is why a statement nobody enumerated cannot
store the state anyway.

**Asked at COMMIT, of the event as it then stands** and never of the row that fired, since an
event is written before its sides and its shares, and one save may change several of them.  A
queued event reserves its table against DDL, so what writes money and then alters one of these
tables runs ``SET CONSTRAINTS ALL IMMEDIATE`` between the two.

Three things build it: a revision, ``scripts/init_database.py`` and
``scripts/build_test_template.py``.  The first five rules are the revision's that made the tables
(``e4a91c6d7f38``), which installs :mod:`app.opening_infrastructure` too, whose
``budget.side_stated_day`` says what a side's owner has said of its day.  The last is a later
one's (``e1098f65e4e1``) and is installed apart from them, since it reads a column the first
five are installed without.
"""

from __future__ import annotations

from typing import Callable

from app.opening_infrastructure import SIDE_STATED_DAY_FUNCTION

_EVENTS_TABLE = "budget.financial_events"

_SIDES_TABLE = "budget.financial_event_sides"

_SHARES_TABLE = "budget.financial_event_shares"

_MATCHES_TABLE = "budget.statement_matches"

_LINES_TABLE = "budget.bank_statement_lines"

_TRANSFERS_TABLE = "budget.transfers"

_PLANS_TABLE = "budget.transactions"

_HOLDS_FUNCTION = "budget.assert_event_holds"

_LINES_AGREE_FUNCTION = "budget.assert_transfer_lines_agree"

_HOLDS_TRIGGER = "ck_financial_event_holds"

_LINES_AGREE_TRIGGER = "ck_financial_event_transfer_lines_agree"

_PAID_PLAN_FUNCTION = "budget.assert_paid_plan_holds_a_payment"

_PAID_PLAN_TRIGGER = "ck_transactions_paid_holds_a_payment"

_CREATE_HOLDS_FUNC_SQL = f"""
CREATE OR REPLACE FUNCTION {_HOLDS_FUNCTION}()
RETURNS TRIGGER AS $$
DECLARE
    v_event_id INTEGER;
    v_occurred_on DATE;
    v_transfer_id INTEGER;
    v_stated_on DATE;
BEGIN
    IF TG_TABLE_NAME = 'financial_events' THEN
        v_event_id := NEW.id;
    ELSIF TG_TABLE_NAME = 'transfers' THEN
        SELECT id INTO v_event_id FROM {_EVENTS_TABLE} WHERE transfer_id = NEW.id;
    ELSIF TG_TABLE_NAME = 'financial_event_shares' THEN
        -- The event it left: one that gains a share breaks nothing asked here.
        v_event_id := OLD.event_id;
    ELSE
        v_event_id := NEW.event_id;
    END IF;

    -- Gone, and its sides and shares with it.
    SELECT occurred_on, transfer_id INTO v_occurred_on, v_transfer_id
      FROM {_EVENTS_TABLE} WHERE id = v_event_id;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM {_SHARES_TABLE} WHERE event_id = v_event_id) THEN
        RAISE EXCEPTION 'money that moved (event %) is for no plan', v_event_id
            USING CONSTRAINT = 'ck_financial_events_has_a_share';
    END IF;

    IF v_occurred_on IS NULL AND NOT EXISTS (
        SELECT 1 FROM {_SIDES_TABLE}
         WHERE event_id = v_event_id
           AND num_nonnulls(match_id, stated_bank_day, in_balance_id) > 0
    ) THEN
        RAISE EXCEPTION
            'money that moved (event %) has no day: nobody said one, and no bank line or '
            'typed balance gives one', v_event_id
            USING CONSTRAINT = 'ck_financial_events_knows_a_day';
    END IF;

    IF v_transfer_id IS NOT NULL THEN
        IF NOT EXISTS (
            SELECT 1 FROM {_TRANSFERS_TABLE} AS transfer
              JOIN ref.statuses AS status ON status.id = transfer.status_id
             WHERE transfer.id = v_transfer_id AND status.is_settled
        ) THEN
            RAISE EXCEPTION
                'transfer % is not marked Paid but holds money that moved (event %)',
                v_transfer_id, v_event_id
                USING CONSTRAINT = 'ck_financial_events_transfer_is_paid';
        END IF;
        RETURN NULL;
    END IF;
    SELECT MIN({SIDE_STATED_DAY_FUNCTION}(id)) INTO v_stated_on
      FROM {_SIDES_TABLE} WHERE event_id = v_event_id;
    IF v_stated_on < v_occurred_on THEN
        RAISE EXCEPTION
            'money that moved (event %) was spent on % and is said to have left its account '
            'by %, before that', v_event_id, v_occurred_on, v_stated_on
            USING CONSTRAINT = 'ck_financial_events_spent_by_its_stated_day';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

#: Asked of each match a write touched, the one a side LEFT among them: money that stops sharing
#: a transfer's line leaves the transfer to be all of it.
_CREATE_LINES_AGREE_FUNC_SQL = f"""
CREATE OR REPLACE FUNCTION {_LINES_AGREE_FUNCTION}()
RETURNS TRIGGER AS $$
DECLARE
    v_match_ids INTEGER[];
    v_event_id INTEGER;
BEGIN
    IF TG_TABLE_NAME = 'statement_matches' THEN
        v_match_ids := ARRAY[NEW.id];
    ELSIF TG_TABLE_NAME = 'bank_statement_lines' THEN
        v_match_ids := ARRAY(SELECT id FROM {_MATCHES_TABLE} WHERE bank_line_id = NEW.id);
    ELSIF TG_OP = 'DELETE' THEN
        v_match_ids := ARRAY[OLD.match_id];
    ELSE
        v_match_ids := ARRAY[OLD.match_id, NEW.match_id];
    END IF;

    SELECT side.event_id INTO v_event_id
      FROM {_SIDES_TABLE} AS side
      JOIN {_MATCHES_TABLE} AS matches
        ON matches.id = side.match_id AND matches.rest_event_id = side.event_id
      JOIN {_LINES_TABLE} AS lines ON lines.id = matches.bank_line_id
     WHERE side.is_transfer
       AND side.event_id IN (
           SELECT event_id FROM {_SIDES_TABLE} WHERE match_id = ANY (v_match_ids)
       )
       AND NOT EXISTS (
           SELECT 1 FROM {_SIDES_TABLE} AS beside
            WHERE beside.match_id = matches.id AND beside.event_id <> side.event_id
       )
     GROUP BY side.event_id
    HAVING COUNT(DISTINCT ABS(lines.amount)) > 1
     LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION
            'the bank lines matched to the two accounts of one transfer (event %) are of two '
            'amounts', v_event_id
            USING CONSTRAINT = 'ck_financial_events_transfer_lines_agree';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

#: Asked of the plan a write touched: a payment that goes, or stops being one, leaves its plan to
#: hold another or to say when it was closed.
_CREATE_PAID_PLAN_FUNC_SQL = f"""
CREATE OR REPLACE FUNCTION {_PAID_PLAN_FUNCTION}()
RETURNS TRIGGER AS $$
DECLARE
    v_plan_id INTEGER;
    v_name TEXT;
BEGIN
    IF TG_TABLE_NAME = 'transactions' THEN
        v_plan_id := NEW.id;
    ELSE
        v_plan_id := OLD.transaction_id;
    END IF;

    SELECT plan.name INTO v_name
      FROM {_PLANS_TABLE} AS plan
      JOIN ref.statuses AS status ON status.id = plan.status_id
     WHERE plan.id = v_plan_id AND status.is_settled AND plan.closed_on IS NULL
       AND NOT EXISTS (
           SELECT 1 FROM {_SHARES_TABLE}
            WHERE transaction_id = plan.id AND NOT is_purchase
       );
    IF FOUND THEN
        RAISE EXCEPTION
            '% (plan %) is paid, holds no payment and says no day it was closed',
            v_name, v_plan_id
            USING CONSTRAINT = '{_PAID_PLAN_TRIGGER}';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

#: Each trigger: its name, its table, and the writes that can break what it asks.  A write of
#: anything else queues nothing.
_TRIGGERS = (
    (
        _HOLDS_TRIGGER, _EVENTS_TABLE,
        "INSERT OR UPDATE OF occurred_on, transfer_id", _HOLDS_FUNCTION,
    ),
    (
        _HOLDS_TRIGGER, _SIDES_TABLE,
        "INSERT OR UPDATE OF event_id, match_id, stated_bank_day, in_balance_id",
        _HOLDS_FUNCTION,
    ),
    (_HOLDS_TRIGGER, _SHARES_TABLE, "DELETE OR UPDATE OF event_id", _HOLDS_FUNCTION),
    (_HOLDS_TRIGGER, _TRANSFERS_TABLE, "UPDATE OF status_id", _HOLDS_FUNCTION),
    (
        _LINES_AGREE_TRIGGER, _MATCHES_TABLE,
        "INSERT OR UPDATE OF bank_line_id, rest_event_id", _LINES_AGREE_FUNCTION,
    ),
    (
        _LINES_AGREE_TRIGGER, _SIDES_TABLE,
        "INSERT OR DELETE OR UPDATE OF match_id", _LINES_AGREE_FUNCTION,
    ),
    (_LINES_AGREE_TRIGGER, _LINES_TABLE, "UPDATE OF amount", _LINES_AGREE_FUNCTION),
)


#: The last rule's, as :data:`_TRIGGERS` are the others'.
_PAID_PLAN_TRIGGERS = (
    (
        _PAID_PLAN_TRIGGER, _PLANS_TABLE,
        "INSERT OR UPDATE OF status_id, closed_on", _PAID_PLAN_FUNCTION,
    ),
    (
        _PAID_PLAN_TRIGGER, _SHARES_TABLE,
        "DELETE OR UPDATE OF transaction_id, is_purchase", _PAID_PLAN_FUNCTION,
    ),
)

#: Each trigger's name and table, for what counts them (``scripts/_template_checks.py``).
EVENT_TRIGGERS = tuple(
    (trigger, table) for trigger, table, _, _ in (*_TRIGGERS, *_PAID_PLAN_TRIGGERS)
)


def _fire(executor: Callable[[str], object], triggers: tuple[tuple[str, ...], ...]) -> None:
    """Attach each of *triggers*, in place of one of its name.

    Args:
        executor: As :func:`apply_event_infrastructure` takes it.
        triggers: :data:`_TRIGGERS` or :data:`_PAID_PLAN_TRIGGERS`.
    """
    for trigger, table, events, function in triggers:
        executor(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
        executor(
            f"CREATE CONSTRAINT TRIGGER {trigger} AFTER {events} ON {table} "
            f"DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION {function}()"
        )


def apply_event_infrastructure(executor: Callable[[str], object]) -> None:
    """Install the first five rules and what fires them.  Idempotent.

    :func:`app.opening_infrastructure.apply_opening_infrastructure` runs first: the rule on days
    asks its ``budget.side_stated_day``.

    Args:
        executor: Runs one SQL string: ``op.execute`` in a migration, or
            ``lambda s: session.execute(text(s))`` in a script.
    """
    executor(_CREATE_HOLDS_FUNC_SQL)
    executor(_CREATE_LINES_AGREE_FUNC_SQL)
    _fire(executor, _TRIGGERS)


def apply_paid_plan_rule(executor: Callable[[str], object]) -> None:
    """Install the last rule, that a paid plan holds a payment or says when it closed.

    Idempotent.  It reads ``financial_event_shares.is_purchase``, so revision
    ``dc7a2556c5de`` has run.

    Args:
        executor: Same contract as :func:`apply_event_infrastructure`.
    """
    executor(_CREATE_PAID_PLAN_FUNC_SQL)
    _fire(executor, _PAID_PLAN_TRIGGERS)


def remove_paid_plan_rule(executor: Callable[[str], object]) -> None:
    """Take the last rule off, for the way back.  Idempotent.

    Args:
        executor: Same contract as :func:`apply_event_infrastructure`.
    """
    for trigger, table, _, _ in _PAID_PLAN_TRIGGERS:
        executor(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    executor(f"DROP FUNCTION IF EXISTS {_PAID_PLAN_FUNCTION}()")


def remove_event_infrastructure(executor: Callable[[str], object]) -> None:
    """Take the first five rules off, for the way back.  Idempotent.

    Args:
        executor: Same contract as :func:`apply_event_infrastructure`.
    """
    for trigger, table, _, _ in _TRIGGERS:
        executor(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    executor(f"DROP FUNCTION IF EXISTS {_HOLDS_FUNCTION}()")
    executor(f"DROP FUNCTION IF EXISTS {_LINES_AGREE_FUNCTION}()")
