"""The two cores that a session's work leaves to the owner's own programs (step#7589).

Sessions work on the computer its owner sits at.  Their tests keep a thread of nearly every
core busy, and a program that shares its core with a test runs a quarter slower.  So the first
two cores are left to the owner's programs, and a session's work runs on the others.

A process may choose the processors it runs on, and every process it starts keeps its choice.
So moving a session's own process moves all it runs from then on: the start hook does
(``scripts/hooks/session-start.sh``), by::

    python -m scripts.desktop_cores <process id>

A container is docker's to start and no session's, so it stays where it is.  A run of the tests
moves its own database server, and itself, for a run started outside a session
(``tests/conftest.py``).

Standard library only: the hook runs it in every session.
"""

import contextlib
import os
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

#: How many cores are left to the owner.  Whole ones: the two threads of a core share its speed.
_LEFT_ALONE = 2

#: The fewest cores of a computer that has two to spare.  A CI runner has two or four in all.
_ENOUGH_CORES = 8


def cores_of_this_computer() -> dict[int, int]:
    """Return the core that each of the computer's processors, its hardware threads, is of."""
    return {
        int(core.parts[-3].removeprefix("cpu")): int(core.read_text(encoding="ascii"))
        for core in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/topology/core_id")
    }


def processors_for_sessions(core_of: Mapping[int, int]) -> set[int]:
    """Return the processors a session's work may run on.

    Args:
        core_of: The core of each of the computer's processors (:func:`cores_of_this_computer`).

    Returns:
        All but those of the first :data:`_LEFT_ALONE` cores; every one, on a computer of
        fewer than :data:`_ENOUGH_CORES`.
    """
    cores = sorted(set(core_of.values()))
    left_alone = cores[:_LEFT_ALONE] if len(cores) >= _ENOUGH_CORES else []
    return {processor for processor, core in core_of.items() if core not in left_alone}


def leave_cores_free(processes: Iterable[int]) -> None:
    """Move *processes*, and so all they start from now on, to :func:`processors_for_sessions`.

    On a computer that leaves no core alone this does nothing, and never asks *processes* for
    one: a CI job may not be shown the processes of its own database server.

    Args:
        processes: The process ids.  One that has ended is passed over, and so is one of
            another user's, such as a server on a docker daemon that is not rootless
            (``SHEKEL_ALLOW_HOST_DOCKER``).
    """
    core_of = cores_of_this_computer()
    ours = processors_for_sessions(core_of)
    if len(ours) == len(core_of):
        return
    for process in processes:
        with contextlib.suppress(FileNotFoundError, ProcessLookupError, PermissionError):
            for thread in Path(f"/proc/{process}/task").iterdir():
                os.sched_setaffinity(int(thread.name), ours)


if __name__ == "__main__":
    leave_cores_free(int(process) for process in sys.argv[1:])
