"""Architecture test: a passed test's temporary folder goes as the test ends (step#6327).

pytest's own default keeps every test's ``tmp_path``.  One full run of this suite left about
82,000 files in ``/tmp`` that way (measured 2026-12-24), the last three runs' folders stay,
and every worktree shares the one ``/tmp``, which may hold 1,048,576: suites run at once
filled it, and then nothing on the machine could make a file there.  The repository-root
``conftest.py`` makes ``failed`` the default instead, for this suite and for the tools' own
suites, which run with ``-c /dev/null`` and so read no ``pytest.ini``.

Each case is a real pytest run, in a process of its own, of one test that passes and one that
fails, under copies of this tree's root ``conftest.py`` and ``pytest.ini``.  It looks at the
FOLDERS the run leaves and never at the option's value, so a pytest that stops honouring the
option, or renames it, fails here too.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]

#: One test that passes and one that fails, each leaving a file in its folder.
_PROBE = '''\
"""One test that passes and one that fails, each with a file in its folder."""


def test_passes(tmp_path):
    """Passes, having made a file."""
    (tmp_path / "made").touch()


def test_fails(tmp_path):
    """Fails, having made a file."""
    (tmp_path / "made").touch()
    assert False
'''


@pytest.mark.parametrize(
    "arguments",
    [["-n", "2"], ["-c", "/dev/null"]],
    ids=["as-this-suite-runs", "as-the-tools-suites-run"],
)
def test_a_run_leaves_the_failed_tests_folder_alone(tmp_path: Path, arguments: list[str]) -> None:
    """Of a passed test and a failed one, only the failed one's folder is left to look at.

    The nested run sees no ``PYTEST_*`` variable of this one's: a caller's
    ``PYTEST_ADDOPTS`` could set the policy itself, and ``pytest-xdist``'s name this worker.
    """
    project = tmp_path / "project"
    (project / "suite").mkdir(parents=True)
    for name in ("conftest.py", "pytest.ini"):
        shutil.copy(_REPO_ROOT / name, project)
    (project / "suite" / "test_probe.py").write_text(_PROBE, encoding="utf-8")
    folders = tmp_path / "folders"
    folders.mkdir()
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("PYTEST_")
    }

    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "suite", *arguments],
        cwd=project,
        env=environment | {"PYTEST_DEBUG_TEMPROOT": str(folders)},
        capture_output=True,
        text=True,
        check=False,
    )

    assert "1 failed, 1 passed" in ran.stdout, ran.stdout + ran.stderr
    assert [made.parent.name for made in folders.rglob("made")] == ["test_fails0"]
