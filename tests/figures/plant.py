"""Plant one change on a copy, and write the whole reading it must then give.

Usage, on a fresh private copy, which this writes to::

    DATABASE_URL=postgresql://... python tests/figures/plant.py CONTROL.py READING.json OUT.json

``CONTROL.py`` is a module of :mod:`tests.figures.controls`, whose docstring says what it holds;
``READING.json`` is what ``read.py`` wrote of a copy like this one, every family of it.
``OUT.json`` is written in the same form and holds the families the module speaks for, or
``null`` where this copy holds no record its change can be made to.

Every payment and purchase is then given a new number (:func:`renumber`).

Exit status: 0 written; 2 nothing written, whatever was raised, its traceback printed.
"""

import json
import os
import runpy
import sys
from pathlib import Path

# As ``read.py`` has it: this tree's root first, and the exit status armed before what can fail.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# Pylint: ``wrong-import-position``, ``wrong-import-order`` -- the imports below resolve only
# after the line above, and the exit status is armed before the rest, a third party's too.
# pylint: disable=wrong-import-position,wrong-import-order
from tools.ci.exit_status import arm  # noqa: E402

arm(__name__)

import psycopg  # noqa: E402
from psycopg import sql  # noqa: E402
from tests.figures.names import reading_text  # noqa: E402
# pylint: enable=wrong-import-position,wrong-import-order

_MOVEMENTS = "budget.transaction_entries"
#: Every column that names a movement by its id, and its table, as the database's own keys say.
_NAME_ONE = """
SELECT DISTINCT n.nspname, r.relname, a.attname
FROM pg_constraint c
CROSS JOIN LATERAL unnest(c.conkey, c.confkey) AS k(naming, named)
JOIN pg_class r ON r.oid = c.conrelid JOIN pg_namespace n ON n.oid = r.relnamespace
JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.naming
JOIN pg_attribute b ON b.attrelid = c.confrelid AND b.attnum = k.named AND b.attname = 'id'
WHERE c.contype = 'f' AND c.confrelid = %s::regclass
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
    """Give every movement an id above every one there was, their order kept.

    A step that moves them to another table numbers them again, so nothing read may rest on the
    number.  Their order is the one they were recorded in, which two purchases of one day are
    listed by.  The keys and triggers are off for it, since the rows and what names them change
    in turn; every id still names what it named.
    """
    records.execute("SET LOCAL session_replication_role = replica")
    (last,), = records.execute(f"SELECT max(id) FROM {_MOVEMENTS}")
    named = records.execute(_NAME_ONE, (_MOVEMENTS,)).fetchall()
    for schema, table, column in (*named, (*_MOVEMENTS.split("."), "id")):
        records.execute(sql.SQL("UPDATE {table} SET {column} = {column} + %s").format(
            table=sql.Identifier(schema, table), column=sql.Identifier(column),
        ), (last,))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
