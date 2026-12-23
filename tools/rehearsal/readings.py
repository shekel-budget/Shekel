"""One reading of one version's figures (task#6260): its own reader run on a copy, by
:func:`tools.rehearsal.sides.script`.  :mod:`.figures` compares two versions' readings, and
:mod:`.planted` a planted copy's with what the change must move.
"""
from __future__ import annotations

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from tools.rehearsal import bench, sides

#: Where a version's reader and what goes with it are, from its worktree.
FIGURES = Path("tests") / "figures"
#: The reader.
READER = FIGURES / "read.py"


@dataclass(frozen=True)
class Reading:
    """One version's figures on one day: the figures by name, the file holding them, the copy
    they were read from, and every file of its tree that read them."""

    figures: dict[str, str]
    written: Path
    copy: sides.Copy
    ran: frozenset[Path]


def read(copy: sides.Copy, families: Iterable[str], named: Path) -> Reading:
    """Run the side's own reader on ``copy`` for ``families``, in the words it takes; its
    reading, in ``named`` with ``.json``, its log beside it.

    Raises:
        bench.BenchError: when it failed, or the ``app`` it read is not the side's.
    """
    written, began = named.with_suffix(".json"), time.monotonic()
    ran = sides.script(copy, [str(READER), str(written), *families], named.with_suffix(".log"))
    if Path("app") / "__init__.py" not in ran:
        raise bench.BenchError(f"{copy.state.name}'s reader imported no app, so it read none")
    figures = json.loads(written.read_text(encoding="utf-8"))
    print(f"read {named.name}: {time.monotonic() - began:.0f} s, {len(figures)} figures")
    return Reading(figures, written, copy, ran)


def refuse_the_app(says: Path, ran: Iterable[Path]) -> None:
    """Refuse ``says``, a module saying what figures must be, where the process that asked it
    ``ran`` any of ``app``.

    Raises:
        bench.BenchError: naming each file of ``app`` it ran.
    """
    of_the_app = sorted(str(file) for file in ran if file.parts[0] == "app")
    if of_the_app:
        raise bench.BenchError(f"{says} imported {', '.join(of_the_app)}, so it would agree "
                               "with whatever the changed function answers")


def family_of(name: str) -> str:
    """The family a figure's name begins with (``tests/figures/names.py``)."""
    return name.partition("/")[0]
