"""Two cores are left to the computer's owner by all a session runs (step#7589).

:mod:`scripts.desktop_cores` says which and moves a process off them.  Two things call it: the
hook that starts a session, for the session, and a run of the tests, for itself and its database
server.  A CI runner leaves none, so there the live cases can only say that nothing was moved.
"""

import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from scripts import desktop_cores
from scripts.desktop_cores import (
    cores_of_this_computer,
    leave_cores_free,
    processors_for_sessions,
)
from tests._repo_root import REPO_ROOT
from tests._worker_database import ADMIN_CONNECTION

HOOK = REPO_ROOT / "scripts/hooks/session-start.sh"

#: What this process could use as this file was collected, before a test here moved it.
_AT_COLLECTION = os.sched_getaffinity(0)

#: A process that may use every processor starts the hook, as a session does, then says which
#: processors it may still use.
_SESSION = (
    "import os, subprocess, sys; os.sched_setaffinity(0, range(os.cpu_count())); "
    "subprocess.run(['bash', sys.argv[1]], check=True, stdout=subprocess.DEVNULL); "
    "print(*sorted(os.sched_getaffinity(0)))"
)


def _for_sessions() -> set[int]:
    """The processors of this computer that a session's work may use."""
    return processors_for_sessions(cores_of_this_computer())


@pytest.mark.parametrize(("core_of", "for_sessions"), [
    # Twelve cores of two threads, numbered as Josh's computer's: processor 12 is the second
    # thread of core 0.  Cores 0 and 1 are processors 0, 1, 12 and 13.
    ({n: n % 12 for n in range(24)}, {*range(2, 12), *range(14, 24)}),
    ({n: n for n in range(8)}, set(range(2, 8))),
    ({n: n for n in range(7)}, set(range(7))),
    ({n: n // 2 for n in range(4)}, set(range(4))),
], ids=["twelve-cores", "eight", "seven", "a-ci-runner"])
def test_the_first_two_cores_are_left_alone(
    core_of: dict[int, int], for_sessions: set[int],
) -> None:
    """Both threads of each, wherever the computer numbers them, where it has eight or more."""
    assert processors_for_sessions(core_of) == for_sessions


class TestMovingAProcess:
    """Every thread of a process is moved, and one that is not there is passed over."""

    def test_every_thread_of_it_is_moved(self) -> None:
        """A session's process has many, and any of them may start the next command."""
        ready, done = threading.Event(), threading.Event()
        seen: list[set[int]] = []

        def wait() -> None:
            os.sched_setaffinity(0, range(os.cpu_count()))
            ready.set()
            done.wait(10)
            seen.append(os.sched_getaffinity(0))

        thread = threading.Thread(target=wait)
        thread.start()
        assert ready.wait(10)
        leave_cores_free([os.getpid()])
        done.set()
        thread.join(10)

        assert seen == [_for_sessions()]

    def test_one_that_has_ended_is_passed_over(self) -> None:
        """The process after it is moved all the same."""
        with subprocess.Popen(["true"]) as ended:
            ended.wait()
        os.sched_setaffinity(0, range(os.cpu_count()))

        leave_cores_free([ended.pid, os.getpid()])

        assert os.sched_getaffinity(0) == _for_sessions()

    def test_a_small_computer_asks_for_no_process(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A CI job may not be shown its server's processes, so looking for them could raise."""
        monkeypatch.setattr(desktop_cores, "cores_of_this_computer", lambda: {0: 0, 1: 1})
        processes = iter([os.getpid()])

        leave_cores_free(processes)

        assert next(processes) == os.getpid()


class TestWhoIsMoved:
    """A session, by the hook that starts it; a run of the tests and its database server."""

    def test_a_session_is_moved_as_it_starts(self, tmp_path: Path) -> None:
        """The hook moves the program that started it, whose commands then stay there."""
        said = subprocess.run(
            [sys.executable, "-c", _SESSION, str(HOOK)],
            cwd=tmp_path, check=True, capture_output=True, text=True,
        ).stdout

        assert {int(processor) for processor in said.split()} == _for_sessions()

    def test_a_hook_that_cannot_move_it_says_so(self, tmp_path: Path) -> None:
        """With the module out of Python's reach the session is told, and starts all the same."""
        said = subprocess.run(
            ["bash", str(HOOK)], cwd=tmp_path, check=True, capture_output=True, text=True,
            env={**os.environ, "PYTHONSAFEPATH": "1"},
        ).stdout

        [line] = [line for line in said.splitlines() if "two cores" in line]
        assert line.startswith("- this session's work may use the two cores kept for the desktop:")
        assert "No module named 'scripts'" in line

    def test_this_run_and_its_database_are_moved(self) -> None:
        """Neither this process nor the server's for its connection may use the two cores."""
        status = ADMIN_CONNECTION.execute(
            "SELECT pg_read_file('/proc/self/status')",
        ).fetchone()[0]
        [mask] = [line.split()[1] for line in status.splitlines() if "Cpus_allowed:" in line]
        bits = int(mask.replace(",", ""), 16)

        assert _AT_COLLECTION <= _for_sessions()
        assert {n for n in range(bits.bit_length()) if bits >> n & 1} <= _for_sessions()
