"""The side probe that runs a script of the side's own tree under a pinned instant, and says
every module it imported (task#6260): the figure reader (``tests/figures/read.py``), the script
that applies what a step means to move (``tests/figures/expect.py``) and the one that plants a
change (``tests/figures/plant.py``).

This file is run BY PATH under the side's venv, with the side's worktree as its directory, in the
environment :func:`tools.rehearsal.sides.side_environment` builds::

    <side venv>/bin/python <kit>/tools/rehearsal/side/script.py <ISO 8601 instant> \\
        <file to write> <script, from the worktree> [<argument> ...]

THE CLOCK is frozen as ``side/deploy.py`` freezes it (that module says what the pin reaches).
THE SCRIPT RUNS AS ``python -m <its module> ...`` HAS IT: as ``__main__``, its arguments after
its own path, ``sys.path[0]`` the side's worktree and never this file's directory, which is the
KIT's.  So what it imports of ``app`` and ``tests`` is the side's: the worktree comes before the
packages of its venv, one of which can hold a ``tests`` too.  A version from before step#7324
holds scripts made to be started by their paths, which put the worktree on ``sys.path``
themselves; they run so too.  Its exit status is this process's.

THE FILE holds one JSON object, each imported module's name and its file, written however the
script ends: from it :func:`tools.rehearsal.sides.script` shows whose ``app`` was read.
"""
import datetime
import json
import runpy
import sys
from pathlib import Path

import time_machine


def main() -> None:
    """Freeze the clock at ``sys.argv[1]``, run the script ``sys.argv[3]`` in it, then write
    ``sys.argv[2]``."""
    _, instant, imported, script, *given = sys.argv
    dotted = ".".join(Path(script).with_suffix("").parts)
    sys.argv[1:] = given
    sys.path[0] = str(Path.cwd())
    try:
        with time_machine.travel(datetime.datetime.fromisoformat(instant), tick=False):
            runpy.run_module(dotted, run_name="__main__", alter_sys=True)
    finally:
        files = {name: getattr(module, "__file__", None)
                 for name, module in list(sys.modules.items())}
        Path(imported).write_text(
            json.dumps({name: file for name, file in files.items() if file}), encoding="utf-8")


if __name__ == "__main__":
    main()
