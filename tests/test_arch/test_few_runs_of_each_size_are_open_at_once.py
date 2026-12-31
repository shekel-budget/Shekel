"""Architecture test: few test runs of each size are open at once on this computer (step#7843).

:mod:`tests._machine_room` holds the sizes and gives out the places, and ``tests/conftest.py``
takes one before a run's first worker starts.  Each case uses a folder of its own, never the
computer's, so none waits on another session's run.
"""

import os
import re
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import conftest
from tests._machine_room import SIZES, Size, size_of, take_room
from tests._repo_root import REPO_ROOT

_SMALL, _MIDDLE, _LARGE = SIZES


def _file_of(file: Path, tests: int) -> None:
    """Write a *file* of as many test functions as *tests*."""
    file.write_text("def test_it():\n    pass\n" * tests, encoding="utf-8")


def _asking(size: Size, folder: Path) -> tuple[threading.Thread, threading.Event]:
    """Start a thread that takes a place of *size* and gives it back; its event says it did."""
    taken = threading.Event()

    def take() -> None:
        with take_room(size, folder):
            taken.set()

    thread = threading.Thread(target=take, daemon=True)
    thread.start()
    return thread, taken


def _said(capsys: pytest.CaptureFixture[str], lines: int) -> list[str]:
    """Return what the runs said on stderr, once it is as many as *lines* or after ten seconds."""
    end = time.monotonic() + 10
    said = capsys.readouterr().err
    while said.count("\n") < lines and time.monotonic() < end:
        time.sleep(0.01)
        said += capsys.readouterr().err
    return said.splitlines()


class TestTheSizeOfARun:
    """What its command line names decides it, by the number of test functions."""

    @pytest.mark.parametrize(("tests", "size"), [
        (11, _SMALL), (750, _SMALL), (751, _MIDDLE), (4_500, _MIDDLE), (4_501, _LARGE),
    ])
    def test_the_tests_named_decide(self, tmp_path: Path, tests: int, size: Size) -> None:
        """The last of each size and the first of the next: a second file holds the last test."""
        _file_of(tmp_path / "test_a.py", tests - 1)
        _file_of(tmp_path / "test_b.py", 1)
        _file_of(tmp_path / "helper.py", 1)

        assert size_of(["."], tmp_path) == size

    def test_the_whole_suite_is_large(self) -> None:
        """What ``pytest.ini`` gives a run that names nothing."""
        assert size_of(["tests"], REPO_ROOT) == _LARGE


class TestThePlaces:
    """A run with no place free waits behind those of its own size alone, and names them."""

    @pytest.mark.parametrize("size", SIZES, ids=lambda size: size.name)
    def test_one_too_many_waits_for_a_place_given_back(self, tmp_path: Path, size: Size) -> None:
        """With every place of its size held it does not start; with one given back it does."""
        with ExitStack() as held:
            places = [
                held.enter_context(take_room(size, tmp_path / "slots"))
                for _ in range(size.at_once)
            ]
            thread, taken = _asking(size, tmp_path / "slots")
            assert not taken.wait(0.2)

            places[-1].close()

            assert taken.wait(10)
            thread.join(10)

    def test_a_smaller_run_does_not_wait_for_larger_ones(self, tmp_path: Path) -> None:
        """A large run and a middle one are open, and one more of each waits: two small start."""
        with ExitStack() as held:
            for size in (_LARGE, _MIDDLE):
                held.enter_context(take_room(size, tmp_path / "slots"))
            waiting = [_asking(size, tmp_path / "slots") for size in (_LARGE, _MIDDLE)]

            for _ in range(2):
                held.enter_context(take_room(_SMALL, tmp_path / "slots"))

            assert not any(taken.is_set() for _, taken in waiting)
        for thread, taken in waiting:
            assert taken.wait(10)
            thread.join(10)

    def test_each_that_waits_says_for_whom_and_the_one_that_does_not_nothing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The next in line names the run that holds the place, and so does the one behind it.

        It is named alone, though another held the place before it.  Each that waits says once
        more when its turn came.
        """
        holder = f"{REPO_ROOT.name} (pid {os.getpid()})"
        take_room(_LARGE, tmp_path / "slots").close()
        with take_room(_LARGE, tmp_path / "slots") as place:
            assert capsys.readouterr().err == ""
            asking = [_asking(_LARGE, tmp_path / "slots") for _ in range(2)]
            waiting = _said(capsys, 2)
            assert Path(place.name).read_text(encoding="utf-8") == holder
        for thread, taken in asking:
            assert taken.wait(10)
            thread.join(10)

        assert waiting == 2 * [
            "[tests] This run waits its turn, and starts by itself. Leave this worktree's files "
            "alone until it ends: it tests them as they are when its turn comes. It is a large "
            "run (each holds up to 11 GB of memory), and 1 may be open at once. Open now: "
            f"{holder}. Runs of its size that asked before it go first; those of another size "
            "have a line of their own."
        ]
        came = _said(capsys, 2)
        assert len(came) == 2
        assert all(
            re.fullmatch(r"\[tests\] Its turn came after \d+\.\d minutes\.", line) for line in came
        )


class TestTheSuiteTakesOne:
    """A run's first process takes a place of the run's size as xdist is about to start workers."""

    @pytest.mark.parametrize(
        ("tests", "size"), [(11, _SMALL), (751, _MIDDLE), (4_501, _LARGE)],
        ids=lambda value: value.name if isinstance(value, Size) else str(value),
    )
    def test_the_hook_takes_a_place_of_the_runs_size_and_keeps_it(
        self, monkeypatch, tmp_path: Path, tests: int, size: Size,
    ) -> None:
        """With every other place of that size held too, one more run of it waits."""
        _file_of(tmp_path / "test_it.py", tests)
        monkeypatch.setattr(conftest, "_SLOTS", tmp_path / "slots")
        config = SimpleNamespace(
            args=["test_it.py"], invocation_params=SimpleNamespace(dir=tmp_path),
            stash=pytest.Stash(),
        )

        conftest.pytest_xdist_setupnodes(config)

        with ExitStack() as held:
            for _ in range(size.at_once - 1):
                held.enter_context(take_room(size, tmp_path / "slots"))
            thread, taken = _asking(size, tmp_path / "slots")
            assert not taken.wait(0.2)
            del config  # the place goes with it
        assert taken.wait(10)
        thread.join(10)

    def test_pytest_calls_the_hook_before_xdists_own(self, pytestconfig: pytest.Config) -> None:
        """This run's own pytest holds it by xdist's name, and first: xdist's own prints a line."""
        hook = pytestconfig.hook.pytest_xdist_setupnodes

        assert [
            found.tryfirst for found in hook.get_hookimpls()
            if found.function is conftest.pytest_xdist_setupnodes
        ] == [True]
