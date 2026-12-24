"""The planted changes (task#6261): every family of figures is shown able to move on the dump a
run compares, or the run measured nothing.

"No figure differs" is worth what the reading could have shown.  So base's tree holds a module a
change (``tests/figures/controls/``, whose docstring says what one is), and on every run each is
made on a clone of base's deployed copy, read there by base's own reader, and that reading held
to what the module says it must be.  A figure moving beside the stated ones fails it, and so does
a stated one that does not move, by the comparison two versions are held to
(:mod:`.differences`).  Every one of these clones also has its movements renumbered
(``tests/figures/plant.py``).

EVERY FAMILY MUST BE MOVED by at least one change this dump can take: one it cannot is said and
counts for nothing.  So a family a later step adds with no change that moves it ends its first
run, with no list of families to keep.

Base's modules on base's copy: head's are run by the suite on made-up data, and are base's at the
next step.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from tools.rehearsal import bench, differences, readings, sides

_CONTROLS = readings.FIGURES / "controls"
_PLANT = readings.FIGURES / "plant.py"
#: Whose the figures are, which is in every reading and is no family (``read.py``).
_OWNER = "owner"


def prove(made: bench.Bench, base: readings.Reading, out: Path) -> None:
    """Show that each family ``base`` holds, its reading of the pinned day, can move: plant
    each change of its tree on a clone of its deployed copy, all at once, and hold what is read
    there to what the change says.  What each moved is printed, and written to ``out``.

    Raises:
        bench.BenchError: when a change could not be planted or read, was not read as it says,
            or changes nothing; or when no change planted here moves a family.
        psycopg.Error: when a clone cannot be made.
    """
    state = base.copy.state
    copies = {
        path.stem: replace(base.copy, url=made.clone(state.database,
                                                     f"rehearsal_planted_{path.stem}"))
        for path in sorted((state.worktree / _CONTROLS).glob("*.py")) if path.stem != "__init__"}
    unmoved = {readings.family_of(name) for name in base.figures} - {_OWNER}
    with ThreadPoolExecutor(max(len(copies), 1)) as pool:
        running = {control: pool.submit(_plant, control, copy, base, out)
                   for control, copy in copies.items()}
    wrong = []
    for control, future in running.items():
        moves, found = future.result()
        if found:
            wrong.append(control)
            print(f"planted {control}: {len(found)} figures NOT read as it says")
            differences.write(found, out / f"planted_{control}.txt")
        elif moves:
            unmoved -= moves.keys()
            print(f"planted {control}: read as it says, moving " + ", ".join(
                f"{count} of {family}" for family, count in moves.items()))
        else:
            print(f"planted {control}: not planted, since the dump holds no record for it")
    if wrong:
        raise bench.BenchError("a planted change was not read as it says, so what is read here "
                               f"is not known to show a change: {', '.join(wrong)}")
    if unmoved:
        raise bench.BenchError("no planted change moved " + ", ".join(sorted(unmoved)) + ", so "
                               "nothing shows that a change there would be seen")


def _plant(control: str, copy: sides.Copy, base: readings.Reading, out: Path
           ) -> tuple[Mapping[str, int], list[differences.Parted]]:
    """Plant ``control``'s change on ``copy`` and read it back: how many figures of each family
    it says it moves, none where the copy holds no record for it, and every figure not read as
    it says.

    Raises:
        bench.BenchError: when it could not be planted or read, imported any of ``app``, or
            changes no figure.
    """
    says, written = _CONTROLS / f"{control}.py", out / f"planted_{control}_must.json"
    ran = sides.script(copy, [str(_PLANT), str(says), str(base.written), str(written)],
                       written.with_suffix(".log"))
    readings.refuse_the_app(says, ran)
    must = json.loads(written.read_text(encoding="utf-8"))
    if must is None:
        return {}, []
    families = {readings.family_of(name) for name in must}
    moves = differences.parted({name: value for name, value in base.figures.items()
                                if readings.family_of(name) in families}, must)
    if not moves:
        raise bench.BenchError(f"{says} changes no figure of base's, so it shows nothing")
    read = readings.read(copy, sorted(families - {_OWNER}), out / f"planted_{control}")
    return differences.by_family(moves), differences.parted(must, read.figures)
