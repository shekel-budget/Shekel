"""Write the whole reading a later version must give, as a step says what it means to move.

Usage, on the private copy the reading was taken from::

    DATABASE_URL=postgresql://... python tests/figures/expect.py MOVES.py READING.json OUT.json

``MOVES.py`` is a module of :mod:`tests.figures.moves`, whose docstring says what it holds;
``READING.json`` is what ``read.py`` wrote of the earlier version, and ``OUT.json`` is written in
the same form.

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
from tests.figures.names import reading_text  # noqa: E402
# pylint: enable=wrong-import-position,wrong-import-order


def main(moves: Path, reading: Path, written: Path) -> None:
    """Ask *moves* what *reading* becomes, and write it to *written*."""
    expected = runpy.run_path(str(moves))["expected"]
    figures = json.loads(reading.read_text(encoding="utf-8"))
    with psycopg.connect(os.environ["DATABASE_URL"]) as records:
        records.read_only = True
        figures = expected(figures, records)
    written.write_text(reading_text(figures), encoding="utf-8")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
