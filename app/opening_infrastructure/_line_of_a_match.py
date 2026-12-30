"""The LINE-OF-A-MATCH arm: a matched bank line may not predate its account's books.

Installed by revision ``e4a91c6d7f38`` (step#7254) in the place of the matched-line arm
(:mod:`._matched_line`), whose table of members it drops: a match names its own line now.  The
rule is that arm's, and so are its names in the database but for the match's own trigger.

**Two attachments, because the fact and the day live on different tables**: a match can take a
line, and a matched line's day can be changed (``UPDATE budget.bank_statement_lines SET
posted_on = '2020-01-01'``).  The second is :mod:`._matched_line`'s own, which asks the
predicate this module writes.
"""

from __future__ import annotations

from ._base import _BOOKS_HOLD_FUNCTION, _OPENED_ON_FUNCTION
from ._matched_line import LINE_REFUSED_SQL, _MATCHED_LINE_PREDICATE

_MATCH_FUNCTION = "budget.assert_match_after_books_open"

_MATCH_TRIGGER = "ck_match_after_books_open"

_MATCHES_TABLE = "budget.statement_matches"

#: Every matched bank line's posting day, by account, as ONE SQL expression, PUBLIC for the
#: reason :data:`._stated_day.STATED_DAYS_SQL` is
#: (``cash_ledger.earliest_matched_line_day``).
LINE_OF_A_MATCH_DAYS_SQL = f"""
        SELECT matches.account_id, lines.posted_on
          FROM {_MATCHES_TABLE} AS matches
          JOIN budget.bank_statement_lines AS lines
            ON lines.id = matches.bank_line_id
"""

_CREATE_LINE_PREDICATE_SQL = f"""
CREATE OR REPLACE FUNCTION {_MATCHED_LINE_PREDICATE}(p_line_id INTEGER)
RETURNS VOID AS $$
DECLARE
    v_matched RECORD;
BEGIN
    -- Asked of one LINE by both attachments.  An imported line nobody has matched is evidence
    -- and not a record, so its day is free.  An account with no opening bounds nothing here.
    SELECT posted_on, account_id, {_OPENED_ON_FUNCTION}(account_id) AS opened_on
      INTO v_matched
      FROM budget.bank_statement_lines AS lines
     WHERE lines.id = p_line_id
       AND EXISTS (
           SELECT 1 FROM {_MATCHES_TABLE} AS matches WHERE matches.bank_line_id = lines.id
       );
    IF FOUND AND NOT {_BOOKS_HOLD_FUNCTION}(v_matched.opened_on, v_matched.posted_on) THEN
        RAISE EXCEPTION
{LINE_REFUSED_SQL}            p_line_id, v_matched.posted_on,
            v_matched.account_id, v_matched.opened_on
            USING ERRCODE = 'check_violation', CONSTRAINT = '{_MATCH_TRIGGER}';
    END IF;
END;
$$ LANGUAGE plpgsql
"""

_CREATE_MATCH_FUNC_SQL = f"""
CREATE OR REPLACE FUNCTION {_MATCH_FUNCTION}()
RETURNS TRIGGER AS $$
BEGIN
    PERFORM {_MATCHED_LINE_PREDICATE}(NEW.bank_line_id);
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""

#: No DELETE arm: undoing a match can only move the first matched day later.
_CREATE_MATCH_TRIGGER_SQL = (
    f"CREATE CONSTRAINT TRIGGER {_MATCH_TRIGGER} "
    "AFTER INSERT OR UPDATE OF bank_line_id, account_id "
    f"ON {_MATCHES_TABLE} "
    "DEFERRABLE INITIALLY DEFERRED "
    f"FOR EACH ROW EXECUTE FUNCTION {_MATCH_FUNCTION}()"
)
