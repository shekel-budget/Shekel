"""How many test runs of each size may be open at once on this computer, whoever started them.

A run's workers load what it names and keep it until the run ends, so what a run holds is
memory, and the slots (:mod:`tests._machine_slots`) share out only the processors.  On
2026-12-30 six large runs were open: twelve of their 72 workers could work at a time, all 72 held
their 400 to 820 MB, and the kernel killed the databases of all six.

So a run takes a place before it starts its first worker, and its first process holds it until
it ends (``tests/conftest.py``, ``pytest_xdist_setupnodes``).  With no place free it waits, in
the order asked, and says for whom.  A place is a lock of the same kind as a slot, so a run that
dies, however it dies, has given it back.

**Each size has a line of its own**, so a run never waits for a larger one to end.  Together the
sizes below hold about 26 GB at their most, and sessions that wait or run ten tests about 0.5 each.
The computer has about 70 GB with its compressed swap.  The desktop, the containers and the
sessions take 16 of it, CI up to 18.5 and a release rehearsal up to 8.  All of these at their most
in the same minute are about 1 GB too many, and a run that then loses its database says so
(:mod:`tests._lost_database`).

**A run that waits has read none of the tests or the app yet**: its workers read them once its turn
comes, so it tests the files as they are then, and it says to leave them alone.

**What takes no place**: a run in one process, as one of ten tests or fewer is, and one that only
collects.  A place is taken before any slot, so no process waits for one while it holds the other.
"""

import math
import os
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from tests._machine_slots import places_in, take_slot
from tests._repo_root import REPO_ROOT
from tests._worker_count import tests_named


@dataclass(frozen=True)
class Size:
    """The runs that share one line.

    Attributes:
        name: What the line is called, in a message and as the end of its folder's name.
        most_tests: The most test functions such a run names; a parametrized test is one of
            them, so the tests that run are about a third more.
        at_once: How many such runs may be open at once.
        gigabytes: What one held at its end, its database included, rounded up.
    """

    name: str
    most_tests: float
    at_once: int
    gigabytes: float


#: Measured 2026-12-31: 888 page tests held 4.3 GB, 4,433 held 5.5, and the whole suite 10.8
#: and 10.9.
SIZES = (
    Size("small", 750, at_once=2, gigabytes=4.3),
    Size("middle", 4_500, at_once=1, gigabytes=6),
    Size("large", math.inf, at_once=1, gigabytes=11),
)


def size_of(named: Iterable[str], directory: Path) -> Size:
    """Return the size of a run of the tests *named*, relative to *directory*.

    The names are counted as the workers are (:func:`tests._worker_count.tests_named`), so
    ``-k`` changes nothing: every worker loads all that is named, whatever it then runs.
    """
    tests = tests_named(named, directory, SIZES[-2].most_tests + 1)
    return next(size for size in SIZES if tests <= size.most_tests)


def take_room(size: Size, folder: Path) -> IO[bytes]:
    """Hold a place for a run of *size*, waiting for one to be free and saying so on stderr.

    stderr, and at once: a session reads the log of a run it started in the background, and
    what pytest has printed may still be waiting to be written there.

    Args:
        size: The run's (:func:`size_of`).
        folder: Where the computer's slots are (:func:`tests._machine_slots.slots_folder`); the
            size's own places are beside it.

    Returns:
        The place's open file, which holds it until it is closed or the process ends.
    """
    line = folder.with_name(f"{folder.name}-{size.name}")
    asked = time.monotonic()
    waited = []

    def say_so() -> None:
        waited.append(True)
        _say(
            "This run waits its turn, and starts by itself. Leave this worktree's files alone "
            "until it ends: it tests them as they are when its turn comes. It is a "
            f"{size.name} run (each holds up to {size.gigabytes:g} GB of memory), and "
            f"{size.at_once} may be open at once. Open now: {_holders(line, size)}. Runs of its "
            "size that asked before it go first; those of another size have a line of their own."
        )

    place = take_slot(line, size.at_once, say_so)
    place.truncate(0)
    place.write(f"{REPO_ROOT.name} (pid {os.getpid()})".encode())
    place.flush()
    if waited:
        _say(f"Its turn came after {(time.monotonic() - asked) / 60:.1f} minutes.")
    return place


def _holders(line: Path, size: Size) -> str:
    """Name the runs that hold the places of *line*: what each wrote in the one it took.

    Read by a run that has found none free, or another run looking first.  So the last to write
    in a place holds it, or has just ended, and one may not have written yet.
    """
    written = [
        file.read_text(encoding="utf-8") if file.exists() else ""
        for file in places_in(line, size.at_once)
    ]
    return " and ".join(name or "a run that has just begun" for name in written)


def _say(what: str) -> None:
    """Print one line about this run on stderr now."""
    print(f"[tests] {what}", file=sys.stderr, flush=True)
