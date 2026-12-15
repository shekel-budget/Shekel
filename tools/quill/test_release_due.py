"""The session-start hook's word on a release (:mod:`tools.quill.release_due`, ruling plan#4305):
the due line after a fetch of its own, and, when the fetch fails or is stopped at the cap, the
line read from the copies last fetched and saying so.  Over a throwaway repository with a real
bare ``origin`` (the ``code`` fixture, ``conftest.py``), each branch moved from another clone,
so the checkout sees a move only through its own fetch.  The hook itself is run against such a
repository in ``tests/test_hooks/test_session_start_release_due.py``.
"""
from __future__ import annotations

import time

import pytest

from tools.ci.gitcmd import DEV, MAIN, tracking
from tools.ci.scratch import land, lock
from tools.ci.scratch import run as _scratch
from tools.quill import release_due
from tools.quill._versions import LOCK, due_line

#: What :func:`_versions.due_line` says while one version waits.
_DUE = ("RELEASE DUE: dev and main pin different versions (1) -- tell the developer; only his "
        "word starts a release (/release)")


def _unreachable(code):
    """``code``'s ``origin`` pointed at a path that holds no repository, so a fetch fails at
    once."""
    _scratch(code, "remote", "set-url", "origin", str(code.parent / "no-origin.git"))


def test_a_version_moved_since_the_last_fetch_is_seen_through_its_own_fetch(code):
    """``dev`` moves a package in another clone, after the checkout last fetched: the line
    says a release is due, which the checkout's copies alone could not say."""
    land(code, "dev", {LOCK: lock(("flask", "3.1.1"))})
    assert _scratch(code, "rev-parse", tracking(DEV)) == _scratch(code, "rev-parse",
                                                                  tracking(MAIN)), "control"
    assert release_due.lines(code) == [_DUE]


def test_no_version_moved_says_nothing(code):
    """``dev`` holds other work and no version moves: no line."""
    land(code, "dev", {"app.py": "1"})
    assert not release_due.lines(code)


def test_a_fetch_that_fails_reads_the_copies_last_fetched_and_says_so(code):
    """The copies last fetched differ, then ``origin`` cannot be reached: the due line, saying
    it was read from those copies, and why they could not be fetched."""
    land(code, "dev", {LOCK: lock(("flask", "3.1.1"))})
    _scratch(code, "fetch", "--quiet", "origin", f"+refs/heads/dev:{tracking(DEV)}")
    _unreachable(code)
    [line] = release_due.lines(code)
    assert line.startswith(f"{_DUE}; read from dev and main as last fetched, since they could "
                           "not be fetched now: git fetch --quiet origin ")
    assert "no-origin.git" in line


def test_a_fetch_that_fails_over_matching_copies_is_unknown_not_silent(code):
    """The copies last fetched pin the same versions, and ``origin`` cannot be reached: one
    line saying it is unknown, never the silence that means none is due, since one can have
    come due since."""
    land(code, "dev", {LOCK: lock(("flask", "3.1.1"))})
    _unreachable(code)
    [line] = release_due.lines(code)
    assert line.startswith("RELEASE DUE UNKNOWN: dev and main, as last fetched, pin the same "
                           "versions, but they could not be fetched now: git fetch ")


def test_a_branch_git_cannot_read_is_unknown_in_its_own_words(code):
    """``main``'s copy is gone and the fetch succeeded: unknown, saying a branch cannot be
    read, not that a pin cannot, and saying nothing of a fetch."""
    _scratch(code, "update-ref", "-d", tracking(MAIN))
    line = due_line(code)
    assert line.startswith("RELEASE DUE UNKNOWN: dev or main cannot be read: git ")
    assert ";" not in line


def test_a_branch_that_cannot_be_read_or_fetched_never_says_it_was_read(code):
    """``origin`` cannot be reached and ``main``'s copy is gone: the line says both, and never
    that the copies last fetched were read."""
    _scratch(code, "update-ref", "-d", tracking(MAIN))
    _unreachable(code)
    [line] = release_due.lines(code)
    assert line.startswith("RELEASE DUE UNKNOWN: dev or main cannot be read: git ")
    assert "; and they could not be fetched now: git fetch --quiet origin " in line
    assert "as last fetched" not in line


def test_a_pin_that_cannot_be_read_is_unknown(code):
    """``dev``'s lock is no TOML: unknown, naming the file."""
    land(code, "dev", {LOCK: "[[package\n"})
    [line] = release_due.lines(code)
    assert line.startswith("RELEASE DUE UNKNOWN: a pin on dev or main cannot be read: uv.lock ")
    assert ";" not in line


def test_a_fetch_past_the_cap_is_stopped_and_said(code, tmp_path, monkeypatch):
    """An ``origin`` that never answers (an ``ssh`` that sleeps) is stopped at :data:`CAP`, and
    the line says so: the cap is the one the fetch runs with."""
    monkeypatch.setattr(release_due, "CAP", 0.5)
    for variable in ("GIT_SSH_COMMAND", "GIT_SSH"):
        monkeypatch.delenv(variable, raising=False)
    ssh = tmp_path / "ssh.sh"
    ssh.write_text("sleep 30\n", encoding="utf-8")
    _scratch(code, "config", "core.sshCommand", f"sh {ssh}")
    _scratch(code, "remote", "set-url", "origin", "ssh://example.invalid/code.git")
    started = time.monotonic()
    [line] = release_due.lines(code)
    assert time.monotonic() - started < 10, "stopped at the cap, not after the ssh's 30 s"
    assert line.startswith("RELEASE DUE UNKNOWN: ")
    assert line.endswith("no answer within 0.5 s, so it was stopped")


def test_main_prints_each_line_as_the_hook_lists_it_and_exits_0(code, capsys):
    """The command line names the checkout; each line printed with ``- `` before it."""
    land(code, "dev", {LOCK: lock(("flask", "3.1.1"))})
    assert release_due.main([str(code)]) == 0
    assert capsys.readouterr().out == f"- {_DUE}\n"


def test_main_refuses_a_command_line_naming_no_checkout(capsys):
    """argparse's usage error, exit 2."""
    with pytest.raises(SystemExit) as refused:
        release_due.main([])
    assert refused.value.code == 2
    assert "usage: python -m tools.quill.release_due" in capsys.readouterr().err
