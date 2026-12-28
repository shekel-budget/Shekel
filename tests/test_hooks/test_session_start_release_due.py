"""The SessionStart hook says whether a release is due (ruling#4305).

``RELEASE DUE`` while ``dev`` and ``main`` pin different versions, the line the old ``quill
next`` printed, which the plan tracker's ``next`` does not (the tracker's ruling Q21 A).  The
hook reads it after a fetch of the two capped at a few seconds, and on a fetch that fails it
reads the copies last fetched and says so.  Each test runs the hook itself in a session's
checkout: a clone of a bare ``origin`` whose ``dev`` another clone moves, so the session's
checkout sees the move only through the hook's own fetch.  The line's words and the cap are
graded in ``tools/quill/test_release_due.py``; these grade the hook's wiring, and that it
exits 0 whatever happens.
"""
from __future__ import annotations

import os
import pathlib
import subprocess

import pytest

from tests._repo_root import REPO_ROOT

HOOK = REPO_ROOT / "scripts/hooks/session-start.sh"
#: Settings no developer's own git configuration may change under these tests.
_ISOLATED = ("-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
             "-c", "user.name=t", "-c", "user.email=t@example.com")
_DUE = ("- RELEASE DUE: dev and main pin different versions (1) -- tell the developer; only his "
        "word starts a release (/release)")


def _environment() -> dict[str, str]:
    """This process's environment less every ``GIT_`` variable, so no binding a test run
    inherits (a hook's ``GIT_DIR``) points a git call at another repository."""
    return {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


def _git(cwd: pathlib.Path, *args: str) -> str:
    """Run git in ``cwd`` with the isolated settings; its stdout, stripped."""
    return subprocess.run(("git", *_ISOLATED, "-C", str(cwd), *args), check=True,
                          capture_output=True, text=True, env=_environment()).stdout.strip()


def _lock(version: str) -> str:
    """A lock pinning flask, from PyPI, at ``version``."""
    return ('version = 1\nrevision = 5\n\n[[package]]\nname = "flask"\n'
            f'version = "{version}"\nsource = {{ registry = "https://pypi.org/simple" }}\n')


def _commit_lock(clone: pathlib.Path, branch: str, version: str) -> None:
    """Commit a lock pinning flask at ``version`` on ``clone``'s ``branch`` and push it."""
    _git(clone, "checkout", "-q", "-B", branch, f"origin/{branch}")
    (clone / "uv.lock").write_text(_lock(version), encoding="utf-8")
    _git(clone, "add", "uv.lock")
    _git(clone, "commit", "-qm", f"flask {version}")
    _git(clone, "push", "-q", "origin", f"{branch}:{branch}")


@pytest.fixture(name="session")
def _session(tmp_path):
    """Return (session, other): a session's checkout and another clone of one bare
    ``origin`` whose ``dev`` and ``main`` both pin flask 3.1.0.  The session's checkout is on
    a branch of its own and has fetched both."""
    origin = tmp_path / "origin.git"
    _git(tmp_path, "init", "-q", "--bare", str(origin))
    seed = tmp_path / "seed"
    _git(tmp_path, "init", "-q", "-b", "main", str(seed))
    (seed / "uv.lock").write_text(_lock("3.1.0"), encoding="utf-8")
    _git(seed, "add", "uv.lock")
    _git(seed, "commit", "-qm", "seed")
    _git(seed, "remote", "add", "origin", str(origin))
    _git(seed, "push", "-q", "origin", "main:main", "main:dev")
    session = tmp_path / "session"
    _git(tmp_path, "clone", "-q", str(origin), str(session))
    _git(session, "checkout", "-q", "-b", "card/1")
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(origin), str(other))
    return session, other


def _run(cwd: pathlib.Path, **extra: str) -> list[str]:
    """The hook's lines, run in ``cwd`` with ``extra`` beside its environment; it exits 0."""
    done = subprocess.run(("bash", str(HOOK)), cwd=str(cwd), capture_output=True, text=True,
                          check=False, env={**_environment(), **extra})
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


def test_a_version_dev_moved_since_the_last_fetch_is_said(session):
    """Another clone moves flask on ``dev``: the hook's fetch sees it, and says a release is
    due, before the pointer at the next step."""
    checkout, other = session
    _commit_lock(other, "dev", "3.1.1")
    lines = _run(checkout)
    assert _DUE in lines
    assert lines.index(_DUE) < lines.index("- next step: the tracker's, by quill next "
                                           "(not read here)")


def test_matching_pins_say_nothing(session):
    """``dev`` and ``main`` pin the same versions: no line of a release, which a session would
    otherwise read on every start and stop reading."""
    checkout, _ = session
    assert not [line for line in _run(checkout) if "RELEASE" in line]


def test_a_fetch_that_fails_is_said_and_the_copies_last_fetched_are_read(session):
    """``dev`` moved and was fetched, then ``origin`` cannot be reached: the due line all the
    same, read from the copies last fetched and saying it could not fetch them now."""
    checkout, other = session
    _commit_lock(other, "dev", "3.1.1")
    _git(checkout, "fetch", "-q", "origin")
    _git(checkout, "remote", "set-url", "origin", str(checkout.parent / "gone.git"))
    [line] = [line for line in _run(checkout) if "RELEASE" in line]
    assert line.startswith(f"{_DUE}; read from dev and main as last fetched, since they could "
                           "not be fetched now: git fetch ")


def test_a_module_that_cannot_run_is_said_and_the_hook_still_exits_0(session):
    """With the module out of Python's reach (``PYTHONSAFEPATH`` keeps the hook's checkout off
    its path, and nothing installs it), the hook says in its own words, in the line's place,
    that whether a release is due is unknown, naming the error, and exits 0."""
    checkout, _ = session
    said = _run(checkout, PYTHONSAFEPATH="1")
    [line] = [line for line in said if "release" in line.lower()]
    assert line.startswith("- whether a release is due is unknown: python -m "
                           "tools.quill.release_due failed: ")
    assert "No module named 'tools'" in line
