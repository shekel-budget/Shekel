"""Architecture test: every run on this computer shares twelve slots (step#7589).

:mod:`tests._machine_slots` holds the slots and ``tests/conftest.py`` takes them.  The cases of
the slots themselves use a folder of their own, never the computer's, so they wait on no other
run.  The processes that hold them are real ones: a lock is the process's, and what a killed one
leaves is the question.
"""

import subprocess
import sys
import threading
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import conftest
from tests._machine_slots import SLOTS, slots_folder, take_slot
from tests._repo_root import REPO_ROOT

#: A process that takes a slot of the folder it is given, says so, and holds it until killed.
_HOLDER = (
    "import sys, time; from pathlib import Path; from tests._machine_slots import take_slot; "
    "held = take_slot(Path(sys.argv[1])); print('held', flush=True); time.sleep(60)"
)


def _waiting(folder: Path) -> tuple[threading.Thread, threading.Event]:
    """Start a thread that takes a slot of *folder* and gives it back; its event says it did."""
    taken = threading.Event()

    def take() -> None:
        with take_slot(folder):
            taken.set()

    thread = threading.Thread(target=take, daemon=True)
    thread.start()
    return thread, taken


class TestTheSlots:
    """Twelve at once, the next waits, and a slot given back is the waiting one's."""

    def test_the_thirteenth_waits_for_a_slot_given_back(self, tmp_path: Path) -> None:
        """With all twelve held it does not get one; with one given back it does."""
        with ExitStack() as held:
            slots = [held.enter_context(take_slot(tmp_path)) for _ in range(SLOTS)]
            thread, taken = _waiting(tmp_path)

            assert not taken.wait(0.2)

            slots[5].close()
            assert taken.wait(10)
            thread.join(10)

    def test_a_killed_process_has_given_its_slot_back(self, tmp_path: Path) -> None:
        """Eleven held here and one by a process: killed outright, it leaves its slot free."""
        with ExitStack() as held:
            for _ in range(SLOTS - 1):
                held.enter_context(take_slot(tmp_path))
            with subprocess.Popen(
                [sys.executable, "-c", _HOLDER, str(tmp_path)],
                cwd=REPO_ROOT, stdout=subprocess.PIPE, text=True,
            ) as holder:
                assert holder.stdout.readline() == "held\n"
                thread, taken = _waiting(tmp_path)
                assert not taken.wait(0.2)

                holder.kill()

            assert taken.wait(10)
            thread.join(10)

    def test_every_worktree_has_the_same_folder(self, monkeypatch, tmp_path: Path) -> None:
        """It is the user's runtime folder's, or without one the temporary folder's by user."""
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
        assert slots_folder() == tmp_path / "shekel-test-slots"

        monkeypatch.delenv("XDG_RUNTIME_DIR")
        assert slots_folder().is_absolute()
        assert not slots_folder().is_relative_to(REPO_ROOT)


class TestTheSuiteTakesThem:
    """A process that runs tests holds a slot as it starts and for each test, and only then."""

    def test_this_test_holds_one(self) -> None:
        """Of the computer's twelve slots, this process has exactly one open now."""
        opened = [
            link.resolve() for link in Path("/proc/self/fd").iterdir()
            if link.resolve().parent == slots_folder().resolve()
        ]

        assert len(opened) == 1, opened
        assert opened[0].name.startswith("slot-")

    def test_the_wait_is_no_part_of_a_tests_time_limit(self, pytestconfig: pytest.Config) -> None:
        """The slot is taken before pytest-timeout's clock starts: pytest calls the last first."""
        called = [
            found.plugin for found in pytestconfig.hook.pytest_runtest_protocol.get_hookimpls()
        ]

        timeout = pytestconfig.pluginmanager.get_plugin("timeout")
        assert called.index(conftest) > called.index(timeout)

    @pytest.mark.parametrize(("dist", "worker", "takes"), [
        ("no", None, True), ("load", None, False), ("no", "gw3", True),
    ], ids=["one-process", "the-one-that-hands-tests-out", "a-worker"])
    def test_the_process_that_hands_tests_out_takes_none(
        self, monkeypatch, dist: str, worker: str | None, takes: bool,
    ) -> None:
        """It would hold a slot while the workers it waits for wait for one."""
        if worker is None:
            monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
        else:
            monkeypatch.setenv("PYTEST_XDIST_WORKER", worker)
        config = SimpleNamespace(getoption=lambda name, default=None: dist)

        assert conftest.runs_tests(config) is takes
