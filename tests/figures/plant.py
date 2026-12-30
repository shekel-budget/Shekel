"""Plant one change on a copy, and write the whole reading it must then give.

Usage, on a fresh private copy, which this writes to::

    DATABASE_URL=postgresql://... python -m tests.figures.plant CONTROL.py READING.json OUT.json

``CONTROL.py`` is a module of :mod:`tests.figures.controls`, whose docstring says what it holds;
``READING.json`` is what ``read.py`` wrote of a copy like this one, every family of it.
``OUT.json`` is written in the same form and holds the families the module speaks for, or
``null`` where this copy holds no record its change can be made to.

Everything that happened is then given a new number (:func:`renumber`).

Exit status: 0 written; 1 nothing written, whatever was raised, its traceback printed.
"""

import json
import os
import runpy
import sys
from pathlib import Path

import psycopg
from psycopg import sql

from tests.figures.names import reading_text

#: The tables of what happened: each event, the accounts it moved through and the plans it was for.
_WHAT_HAPPENED = (
    "budget.financial_events", "budget.financial_event_sides", "budget.financial_event_shares",
)
#: Every column that holds the id of a row of one of them, and its table: the id itself, what the
#: database's own keys say names it, and what names one of those.
_HOLD_ONE = """
WITH RECURSIVE holds (relation, number) AS (
    SELECT attrelid, attnum FROM pg_attribute
    WHERE attrelid = %s::regclass AND attname = 'id'
    UNION
    SELECT c.conrelid, k.naming
    FROM holds
    JOIN pg_constraint c ON c.contype = 'f' AND c.confrelid = holds.relation
    CROSS JOIN LATERAL unnest(c.conkey, c.confkey) AS k (naming, named)
    WHERE k.named = holds.number
)
SELECT n.nspname, r.relname, a.attname
FROM holds
JOIN pg_class r ON r.oid = holds.relation JOIN pg_namespace n ON n.oid = r.relnamespace
JOIN pg_attribute a ON a.attrelid = holds.relation AND a.attnum = holds.number
"""


def main(control: Path, reading: Path, written: Path) -> None:
    """Make *control*'s change to what *reading* was read from, and write what it becomes."""
    planted = runpy.run_path(str(control))["planted"]
    figures = json.loads(reading.read_text(encoding="utf-8"))
    with psycopg.connect(os.environ["DATABASE_URL"]) as records:
        figures = planted(figures, records)
        renumber(records)
    written.write_text(
        "null" if figures is None else reading_text(figures), encoding="utf-8",
    )


def renumber(records: psycopg.Connection) -> None:
    """Give every event, side and share an id above every one there was, their order kept.

    A step that moves them to another table numbers them again, so nothing read may rest on the
    number.  Their order is the one they were recorded in, which two purchases of one day are
    listed by.  The keys and triggers are off for it, since the rows and what names them change
    in turn; every id still names what it named.
    """
    records.execute("SET LOCAL session_replication_role = replica")
    for held in _WHAT_HAPPENED:
        (last,), = records.execute(f"SELECT COALESCE(max(id), 0) FROM {held}")
        for schema, table, column in records.execute(_HOLD_ONE, (held,)).fetchall():
            records.execute(sql.SQL("UPDATE {table} SET {column} = {column} + %s").format(
                table=sql.Identifier(schema, table), column=sql.Identifier(column),
            ), (last,))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
