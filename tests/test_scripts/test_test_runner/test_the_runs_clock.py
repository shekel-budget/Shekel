"""A run that names a day (``SHEKEL_FAKE_TODAY``) is on it whole, or does not run.

The clock itself is ``scripts/moved_clock.c``, which these cases build with this machine's own
``cc``.  That Python, a program a test starts and PostgreSQL all read it is
``tests/test_arch/test_a_run_has_one_clock.py``'s, on the real cluster.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from tests._empty import EMPTY_LIST

from ._helpers import _run_wrapper, _stub_tree

# A day no run of this suite is on: the leap day after the calendar sweep's.
_DAY = "2032-02-29"


def _scratch(tmp_path: Path) -> Path:
    """The ``TMPDIR`` a case's wrapper makes its clock's directory in, holding nothing yet."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    return scratch


def _started(tmp_path: Path) -> list[str]:
    """The ``docker run`` commands the stub was given."""
    calls = (tmp_path / "docker-calls").read_text(encoding="utf-8").splitlines()
    return [line for line in calls if line.startswith("run ")]


def _handed_to_pytest(tmp_path: Path) -> dict[str, str]:
    """The environment the stub pytest was given."""
    return json.loads((tmp_path / "pytest-env.json").read_text(encoding="utf-8"))


def test_a_named_day_reaches_the_cluster_and_pytest_and_its_clock_goes_with_the_run(
        tmp_path: Path) -> None:
    """One library is mounted into the cluster's container and loaded by pytest, which reads
    the day named, and nothing of it is left once the run is over."""
    scratch = _scratch(tmp_path)
    ran = _run_wrapper(_stub_tree(tmp_path), {"SHEKEL_FAKE_TODAY": _DAY, "TMPDIR": str(scratch)})

    assert ran.returncode == 0, ran.stderr
    clock = _handed_to_pytest(tmp_path)["LD_PRELOAD"]
    assert Path(clock).is_relative_to(scratch)
    [started] = _started(tmp_path)
    assert (f" --mount type=bind,source={clock},target=/preload.so,readonly"
            " -e LD_PRELOAD=/preload.so ") in started
    assert (tmp_path / "pytest-day").read_text(encoding="utf-8") == _DAY
    assert list(scratch.iterdir()) == EMPTY_LIST


def test_a_run_that_names_no_day_builds_no_clock_and_loads_none(tmp_path: Path) -> None:
    """An ordinary run asks for no compiler, and neither the cluster nor pytest loads
    anything: a ``cc`` that would fail the run is never called."""
    binaries = _stub_tree(tmp_path)
    (binaries / "cc").write_text("#!/bin/sh\nexit 97\n", encoding="utf-8")
    (binaries / "cc").chmod(0o755)
    ran = _run_wrapper(binaries, {})

    assert ran.returncode == 0, ran.stderr
    assert _handed_to_pytest(tmp_path)["LD_PRELOAD"] == ""
    [started] = _started(tmp_path)
    assert "preload" not in started.lower()


@pytest.mark.parametrize(("day", "compiler", "said"), [
    ("2031-02-29", None, "invalid date"),
    ("tomorrow", None, "A program under that clock says 2"),
    (_DAY, "echo 'cc: it broke' >&2; exit 1", "cc: it broke"),
    (_DAY, "while [ \"$1\" != -o ]; do shift; done; echo junk >\"$2\"",
     "A program under that clock says 2"),
], ids=["no such day", "words for a day", "a compiler that fails", "a library that does not load"])
def test_a_clock_that_cannot_be_moved_stops_the_run_before_anything_starts(
        tmp_path: Path, day: str, compiler: str | None, said: str) -> None:
    """Exit 2, naming the variable and what failed, with no cluster started, no test run and
    nothing left behind.

    The last case is the one that would be silent: the loader warns of a library it cannot
    load and runs the program on the real clock, so the sweep would pass having swept nothing.
    """
    binaries = _stub_tree(tmp_path)
    if compiler is not None:
        (binaries / "cc").write_text(f"#!/bin/sh\n{compiler}\n", encoding="utf-8")
        (binaries / "cc").chmod(0o755)
    scratch = _scratch(tmp_path)
    ran = _run_wrapper(binaries, {"SHEKEL_FAKE_TODAY": day, "TMPDIR": str(scratch)})

    assert ran.returncode == 2, ran.stderr
    assert f"could not be moved to SHEKEL_FAKE_TODAY, '{day}'" in ran.stderr
    assert said in ran.stderr
    assert _started(tmp_path) == EMPTY_LIST
    assert not (tmp_path / "pytest-env.json").exists()
    assert list(scratch.iterdir()) == EMPTY_LIST


def test_a_folder_that_cannot_be_made_stops_the_run_too(tmp_path: Path) -> None:
    """Exit 2, and not the 1 pytest gives for a test that failed: ``TMPDIR`` is not there."""
    missing = tmp_path / "not-there"
    ran = _run_wrapper(_stub_tree(tmp_path), {"SHEKEL_FAKE_TODAY": _DAY, "TMPDIR": str(missing)})

    assert ran.returncode == 2, ran.stderr
    assert f"could not be moved to SHEKEL_FAKE_TODAY, '{_DAY}'" in ran.stderr
    assert str(missing) in ran.stderr
    assert _started(tmp_path) == EMPTY_LIST


def test_a_clock_built_under_a_private_umask_is_read_by_postgresql(tmp_path: Path) -> None:
    """The container's user is another one, so the library is made readable by everyone."""
    binaries = _stub_tree(tmp_path)
    (binaries / "cc").write_text(f'#!/bin/sh\numask 077\nexec {shutil.which("cc")} "$@"\n',
                                 encoding="utf-8")
    (binaries / "cc").chmod(0o755)
    ran = _run_wrapper(binaries, {"SHEKEL_FAKE_TODAY": _DAY, "TMPDIR": str(_scratch(tmp_path))})

    assert ran.returncode == 0, ran.stderr
    assert (tmp_path / "pytest-day").read_text(encoding="utf-8") == _DAY


def test_postgresql_on_the_real_day_stops_the_run(tmp_path: Path) -> None:
    """Exit 2 with no test run, the cluster stopped and nothing left: the container's C library
    says nothing of a library it could not load, so only PostgreSQL's own day tells."""
    binaries = _stub_tree(tmp_path)
    (tmp_path / "no-clock-in-the-container").touch()
    scratch = _scratch(tmp_path)
    ran = _run_wrapper(binaries, {"SHEKEL_FAKE_TODAY": _DAY, "TMPDIR": str(scratch)})

    assert ran.returncode == 2, ran.stderr
    assert f"PostgreSQL is not on SHEKEL_FAKE_TODAY, '{_DAY}': asked the day, it said '2" \
        in ran.stderr
    assert not (tmp_path / "pytest-env.json").exists()
    assert not (tmp_path / "stub-container").exists()
    assert list(scratch.iterdir()) == EMPTY_LIST
