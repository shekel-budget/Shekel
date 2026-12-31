"""At most :data:`SLOTS` test processes at work at once on this computer, whoever started them.

Several sessions test at once here, each in a worktree of its own, and each run used to start
twelve workers as if it were alone.  Now a process that runs tests holds one of twelve slots
while it works, and gives it back between tests: ``tests/conftest.py`` takes one for the start
and the collection, and one again for each test.  So three full runs share what one had, and a
small run beside them waits a moment for each test and never for another run's end.

A slot is a file and holding it is the kernel's lock on it (``flock``), so a process that dies,
however it dies, has given its slot back.  Nothing is left to clean up or to go stale.

**One process at a time looks for a free slot; the rest wait behind it.**  With every waiting
process looking for itself, one of them can be passed over for seconds.  In a trial of 36
processes on 12 slots, each holding one for 0.15 s at a time, the longest wait was 8 to 11 s
without this queue and 0.9 s with it (2026-12-29).  pytest-xdist hands out no test until its last
worker has collected, so one passed over holds up a whole run.

A process that hands tests to workers takes no slot: it would hold one while its own workers
waited.  Nor may a test start a run of this suite, which would wait for a slot while the test
holds one; none does.

**The slots share out the processors, not the memory**, which a worker keeps between its tests.
How many runs may be open is :mod:`tests._machine_room`'s, by the same locks.
"""

import fcntl
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO

#: How many test processes may be at work at once.  Half this computer's 24 hardware threads:
#: a test keeps about one busy, its own or its PostgreSQL's.
SLOTS = 12

#: How long the one process that looks waits before it looks again, in seconds.  A test takes
#: a tenth of a second or more, so a free slot is found soon after, at no cost worth measuring.
_LOOK_AGAIN_SECONDS = 0.005


def slots_folder() -> Path:
    """Return the folder of this user's slots, outside every worktree, so all of them share it."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime) / "shekel-test-slots"
    return Path(tempfile.gettempdir()) / f"shekel-test-slots-{os.getuid()}"


def places_in(folder: Path, places: int = SLOTS) -> list[Path]:
    """Return the file of each of the *places* in *folder*, whether it is there yet or not."""
    return [folder / f"slot-{number}" for number in range(places)]


def take_slot(
    folder: Path, places: int = SLOTS, before_waiting: Callable[[], None] = lambda: None,
) -> IO[bytes]:
    """Hold one of the *places* in *folder*, waiting for one to be free.

    Args:
        folder: Where the places are (:func:`slots_folder`).  Made if it is not there.
        places: How many there are.
        before_waiting: Called once if none is free yet, or another process is looking first.

    Returns:
        The place's open file.  Closing it, by hand or as a ``with`` block's end, gives the
        place back, and so does the end of the process.
    """
    folder.mkdir(mode=0o700, exist_ok=True)
    with (folder / "queue").open("ab") as queue:
        waits = not _locked(queue)
        if waits:
            before_waiting()
            fcntl.flock(queue, fcntl.LOCK_EX)
        while True:
            for file in places_in(folder, places):
                place = file.open("ab")
                if _locked(place):
                    return place
                place.close()
            if not waits:
                waits = True
                before_waiting()
            time.sleep(_LOOK_AGAIN_SECONDS)


def _locked(file: IO[bytes]) -> bool:
    """Lock *file* for this process if no other holds it, and return whether it did."""
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True
