"""Git run in ONE repository, the two integration branches by their full names, and the one
question of ancestry, read from throwaway repositories under pytest's tmp_path; no network.

:data:`gitcmd.DEV`, :data:`gitcmd.MAIN`, :func:`gitcmd.tracking` and :func:`gitcmd.is_ancestor`
moved here from ``tools/ci/trailers.py`` by step X-cx's S3b (ruling ``balance:R-BAL389``), with
their tests from ``test_trailers.py``.  The cases of the deleted card-trailer check
(``commit_trailers``) that held a tag or a local branch named like ``origin/dev`` from standing
in for it (the L9d delta review 2's LOW-2, and its fix's review, nit 2) are ported here onto
the name :func:`gitcmd.tracking` gives, which every reader of the two branches now asks.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from tools.ci import gitcmd, scratch
from tools.ci.gitcmd import DEV, MAIN, GitError, git, is_ancestor, run, tracking
from tools.ci.scratch import commit, point_dev, point_main
from tools.ci.scratch import run as _run


@pytest.fixture(name="repo")
def _repo(tmp_path):
    """An empty repository under tmp_path (never a real checkout)."""
    return scratch.repository(tmp_path)


def test_a_parent_and_the_commit_itself_are_ancestors_and_a_child_is_not(repo):
    """``older`` in ``newer``'s history: a parent is in its child's, a commit is in its own,
    and a child is not in its parent's."""
    base = commit(repo, "base")
    leaf = commit(repo, "leaf", parents=[base])
    assert is_ancestor(repo, base, leaf)
    assert is_ancestor(repo, leaf, leaf)
    assert not is_ancestor(repo, leaf, base)


def test_is_ancestor_raises_on_a_commit_git_does_not_have(repo):
    """Exit 128 is an error, never "not an ancestor"."""
    base = commit(repo, "base")
    with pytest.raises(GitError):
        is_ancestor(repo, "0" * 40, base)


@pytest.mark.parametrize("branch", [DEV, MAIN])
@pytest.mark.parametrize("kind", ["tag", "branch"])
def test_a_reference_named_like_dev_or_main_does_not_stand_in_for_it(repo, branch, kind):
    """Git resolves a short name to a tag or a local branch of that name before the
    remote-tracking branch, and CI's checkout fetches every tag, so one named ``origin/dev``
    (or ``origin/main``) at another commit would be read as the branch.  The full name
    :func:`tracking` gives reads the branch itself.  The control: the short name IS
    shadowed."""
    landed = commit(repo, "landed")
    elsewhere = commit(repo, "elsewhere", parents=[landed])
    point_dev(repo, landed)
    point_main(repo, landed)
    _run(repo, kind, branch, elsewhere)
    assert _run(repo, "rev-parse", branch) == elsewhere, "control: the short name is shadowed"
    assert _run(repo, "rev-parse", tracking(branch)) == landed


@pytest.mark.parametrize("full", [False, True], ids=["short name", "full name"])
@pytest.mark.parametrize("branch", [DEV, MAIN])
def test_a_tag_named_like_a_missing_branch_does_not_say_it_exists(repo, branch, full):
    """With the branch missing, git still resolves its full name to a tag named like it
    (``refs/tags/refs/remotes/origin/dev``), so whether the branch exists is asked of the
    exact reference (``show-ref --verify``, :func:`tracking`'s caution), which a tag of
    either name does not answer.  The control: that full name resolves, to the tag."""
    base = commit(repo, "base")
    _run(repo, "tag", tracking(branch) if full else branch, base)
    assert run(repo, "show-ref", "--verify", "--quiet", tracking(branch)).returncode == 1
    resolved = run(repo, "rev-parse", "--verify", "--quiet", tracking(branch))
    assert resolved.stdout.strip() == (base if full else ""), "control: a tag stands in"


# -- an environment bound to another repository reaches nothing but the directory named ----------

@pytest.mark.parametrize("binding", scratch.BINDINGS)
def test_a_bound_environment_reaches_no_repository_but_the_one_named(binding, tmp_path,
                                                                     monkeypatch):
    """The 2026-10-04 incident's mechanism replayed onto a sentinel: every write the tests'
    builder makes and every git call this module makes lands in the directory named, every
    answer is that directory's, and the sentinel -- its refs, config, HEADs and indexes --
    is byte-identical afterwards.  The sentinel is proven bound, and its indexes not empty
    (review cp3 M-1's control), before it is handed over (``scratch._prove_bound``).  The
    landing check's own calls are held the same way in ``tools/quill/test__git.py``."""
    sentinel, before = scratch.bound_sentinel(tmp_path, binding, monkeypatch.setenv)
    work, leaf = scratch.leaf_on_dev(tmp_path)
    assert git(work, "rev-parse", "dev").strip() == leaf
    assert is_ancestor(work, leaf, leaf)

    assert scratch.sentinel_state(sentinel) == before


# -- a capped call: what it starts is stopped with it, SIGTERM first ------------------------------

#: How long, in seconds, a script these tests start runs if nothing stops it, and
#: :data:`gitcmd._STOPPING` where it must not be what ends the call.
_LONG = 60.0
#: How long these tests wait for what should happen at once, and how often they look.
_SOON = 30.0
_LOOK_EVERY = 0.05
#: How much longer than it should take a capped call may take: far past what a loaded host adds.
_SPARE = 10.0
#: What a script does on ``SIGTERM`` that takes a while, writing a file only once it is done: one
#: killed before that never writes it.
_CLEANUP = 'sleep 0.3; echo > "{termed}"'


def _soon(holds: Callable[[], bool]) -> bool:
    """Whether ``holds`` comes to hold within :data:`_SOON` seconds."""
    ends = time.monotonic() + _SOON
    while not holds():
        if time.monotonic() > ends:
            return False
        time.sleep(_LOOK_EVERY)
    return True


class _Started:
    """What a capped call starts, which writes its process id into the file ``pid`` once it is
    set to answer ``SIGTERM``.  The call's clock starts only then, so one slow to start on a
    loaded host is never stopped before it can answer; and :meth:`took` counts from then, so
    its start is no part of how long the call took."""

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        """The capped calls of this test start one process, which writes ``tmp_path``'s ``pid``."""
        self.pid = tmp_path / "pid"
        self._clock = 0.0
        communicate = subprocess.Popen.communicate

        def once_set(process, *args, timeout=None):
            """``Popen.communicate``, its ``timeout`` counted from when the process is set."""
            if timeout is not None:
                assert _soon(self._is_set), "control: what the call starts has started"
                self._clock = time.monotonic()
            return communicate(process, *args, timeout=timeout)

        monkeypatch.setattr(subprocess.Popen, "communicate", once_set)

    def _is_set(self) -> bool:
        """Whether the process has written its id."""
        return self.pid.exists() and bool(self.pid.read_text(encoding="utf-8").strip())

    def took(self) -> float:
        """How many seconds have passed since the capped call's clock started."""
        return time.monotonic() - self._clock

    def number(self) -> int:
        """The process's id."""
        return int(self.pid.read_text(encoding="utf-8"))

    def gone(self) -> bool:
        """Whether the process has ended, or does soon."""
        return _soon(lambda: _ended(self.number()))


def _script(tmp_path: Path, monkeypatch, on_sigterm: str) -> tuple[Path, _Started]:
    """A shell script that runs for :data:`_LONG` seconds and does ``on_sigterm`` on ``SIGTERM``
    (nothing: it ignores the signal, as its ``sleep``, started after, then does).  One that
    answers it starts its ``sleep`` first: a signal that reaches a shell's new child before it
    has become ``sleep`` would else find the trap set, and be lost."""
    started = _Started(tmp_path, monkeypatch)
    trap, sleep = f"trap '{on_sigterm}' TERM", f"sleep {_LONG:g} &"
    lines = [sleep, trap] if on_sigterm else [trap, sleep]
    path = tmp_path / "hang.sh"
    path.write_text("\n".join([*lines, f'echo $$ > "{started.pid}"', "wait", ""]),
                    encoding="utf-8")
    return path, started


def _hang(tmp_path: Path, monkeypatch, on_sigterm: str) -> tuple[str, _Started]:
    """The ``-c`` setting of a git alias ``hang`` that runs a script (:func:`_script`).  Git runs
    an alias from ``!`` as a child it waits on (``sh -c``), and passes a ``SIGTERM`` it is sent
    on to that child itself, so the alias stands for a process git waits on; :func:`_fake_ssh`
    stands for one it does not.  ``exec`` makes that child the script itself: without it dash,
    unlike bash, keeps a shell of its own for git to wait on, which ends on the signal."""
    path, started = _script(tmp_path, monkeypatch, on_sigterm)
    return f"alias.hang=!exec sh {path}", started


def _fake_ssh(repo: Path, tmp_path: Path, monkeypatch, on_sigterm: str) -> _Started:
    """``repo``'s ``origin`` at an ``ssh`` address whose ``ssh`` is a script (:func:`_script`).
    Git passes no ``SIGTERM`` it is sent on to a fetch's ``ssh``, and does not wait for it.  Its
    variant is named, so git connects with it at once rather than first asking it (``ssh -G``)
    which it is."""
    for variable in ("GIT_SSH_COMMAND", "GIT_SSH", "GIT_SSH_VARIANT"):
        monkeypatch.delenv(variable, raising=False)
    path, started = _script(tmp_path, monkeypatch, on_sigterm)
    _run(repo, "config", "core.sshCommand", f"sh {path}")
    _run(repo, "config", "ssh.variant", "ssh")
    _run(repo, "remote", "add", "origin", "ssh://example.invalid/code.git")
    return started


def _ended(pid: int) -> bool:
    """Whether the process ``pid`` has ended: it is no process, or one ended and not yet
    reaped (a zombie, ``Z`` in ``/proc/<pid>/stat``).  A process reaped between the file's
    opening and its read fails the read with ``ESRCH`` (``ProcessLookupError``), not
    ``FileNotFoundError``: ended all the same."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except (FileNotFoundError, ProcessLookupError):
        return True
    return stat.rpartition(")")[2].split()[0] == "Z"


def test_a_capped_call_that_finishes_in_time_is_any_call(repo):
    """Within the cap a call answers as an uncapped one: its output, and a failure as its
    exit status, which :func:`git` raises."""
    commit(repo, "base")
    assert run(repo, "rev-parse", "--is-inside-work-tree", timeout=30).stdout == "true\n"
    failed = run(repo, "rev-parse", "--verify", "--quiet", "nothing", timeout=30)
    assert failed.returncode == 1
    with pytest.raises(GitError, match="rev-parse --verify nothing"):
        git(repo, "rev-parse", "--verify", "nothing", timeout=30)


def test_past_the_cap_its_group_is_sent_sigterm_and_the_call_raises(repo, tmp_path,
                                                                    monkeypatch):
    """What git started, the alias's shell, is sent ``SIGTERM`` (on which git itself removes
    its lock files), not killed outright: it finishes what it does on it.  The error names the
    call and the cap, and comes once the group has ended, not once the child would have ended
    by itself or :data:`gitcmd._STOPPING` has passed."""
    monkeypatch.setattr(gitcmd, "_STOPPING", _LONG)
    termed = tmp_path / "termed"
    setting, child = _hang(tmp_path, monkeypatch, f"{_CLEANUP.format(termed=termed)}; exit 0")
    with pytest.raises(GitError, match=r"git -c alias\.hang=.* hang: no answer within 0\.5 s, "
                                       "so it was stopped"):
        run(repo, "-c", setting, "hang", timeout=0.5)
    assert child.took() < 0.5 + 0.3 + _SPARE
    assert termed.exists(), "the child finished what it does on SIGTERM"
    assert child.gone()


def test_git_alone_in_its_group_finishes_what_it_does_on_sigterm(repo, tmp_path, monkeypatch):
    """Git that has started nothing is given the time to finish what it does on ``SIGTERM`` as
    what it starts is.  A stand-in for git, first on ``PATH``, takes a while over it in its own
    process, as git does removing its lock files, where a shell would start another."""
    monkeypatch.setattr(gitcmd, "_STOPPING", _LONG)
    termed = tmp_path / "termed"
    alone = _Started(tmp_path, monkeypatch)
    stand_in = tmp_path / "bin" / "git"
    stand_in.parent.mkdir()
    stand_in.write_text(f"""#!{sys.executable}
import os, pathlib, signal, sys, time
def finish(*_):
    time.sleep(0.3)
    pathlib.Path({str(termed)!r}).touch()
    sys.exit()
signal.signal(signal.SIGTERM, finish)
pathlib.Path({str(alone.pid)!r}).write_text(str(os.getpid()))
time.sleep({_LONG})
""", encoding="utf-8")
    stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", str(stand_in.parent), prepend=os.pathsep)
    with pytest.raises(GitError, match="no answer within 0.5 s"):
        run(repo, "status", timeout=0.5)
    assert alone.took() < 0.5 + 0.3 + _SPARE
    assert termed.exists(), "git finished what it does on SIGTERM"
    assert alone.gone()


def test_what_a_fetch_starts_finishes_on_sigterm_though_git_ends_first(repo, tmp_path,
                                                                       monkeypatch):
    """A fetch's ``ssh`` that never answers is sent ``SIGTERM``, which git passes none of on, so
    the signal reached the group; and it finishes what it does on it, though git, which does
    not wait for it, ends at once.  The call then returns, not once
    :data:`gitcmd._STOPPING` has passed: git, ended and not yet reaped, is not waited for."""
    monkeypatch.setattr(gitcmd, "_STOPPING", _LONG)
    termed = tmp_path / "termed"
    ssh = _fake_ssh(repo, tmp_path, monkeypatch, f"{_CLEANUP.format(termed=termed)}; exit 0")
    with pytest.raises(GitError, match="no answer within 0.5 s"):
        run(repo, "fetch", "origin", timeout=0.5)
    assert ssh.took() < 0.5 + 0.3 + _SPARE
    assert termed.exists(), "the ssh finished what it does on SIGTERM"
    assert ssh.gone()


def test_a_process_that_hands_its_cleanup_to_another_does_not_hide_it(repo, tmp_path,
                                                                      monkeypatch):
    """A fetch's ``ssh`` that starts another process to finish what it does on ``SIGTERM``, and
    ends, just after a look has listed the processes: that look sees neither, and the next
    sees the other, so it finishes too."""
    monkeypatch.setattr(gitcmd, "_STOPPING", _LONG)
    termed, listed = tmp_path / "termed", tmp_path / "listed"
    ssh = _fake_ssh(repo, tmp_path, monkeypatch,
                    f'until [ -e "{listed}" ]; do sleep 0.02; done; '
                    f"({_CLEANUP.format(termed=termed)}) & exit 0")
    listdir = os.listdir

    def handed_over_after(path="."):
        """``os.listdir``, the hand-over made between the first listing of ``/proc`` and its
        answer."""
        names = listdir(path)
        if path == "/proc" and not listed.exists():
            git_itself = os.getpgid(ssh.number())
            listed.touch()
            assert ssh.gone() and _soon(lambda: _ended(git_itself))
        return names

    monkeypatch.setattr(os, "listdir", handed_over_after)
    with pytest.raises(GitError, match="no answer within 0.5 s"):
        run(repo, "fetch", "origin", timeout=0.5)
    assert listed.exists(), "control: the hand-over was made inside a look"
    assert termed.exists(), "the process handed the cleanup finished it"


def test_what_outlives_git_ignoring_sigterm_is_killed_once_its_time_is_up(repo, tmp_path,
                                                                          monkeypatch):
    """A fetch's ``ssh`` that ignores ``SIGTERM``, which git ends on at once, is given
    :data:`gitcmd._STOPPING` seconds as anything git started is, and then killed, not left
    running once git has gone."""
    monkeypatch.setattr(gitcmd, "_STOPPING", 1.0)
    ssh = _fake_ssh(repo, tmp_path, monkeypatch, "")
    with pytest.raises(GitError, match="no answer within 0.5 s"):
        run(repo, "fetch", "origin", timeout=0.5)
    assert 0.5 + 1.0 <= ssh.took() < 0.5 + 1.0 + _SPARE
    assert ssh.gone()


def test_a_group_that_ignores_sigterm_is_killed(repo, tmp_path, monkeypatch):
    """A child git waits on that ignores ``SIGTERM`` (and so its ``sleep``, which inherits
    that), so that git outlives it too, is killed once :data:`gitcmd._STOPPING` seconds more
    have passed, and the call still raises."""
    monkeypatch.setattr(gitcmd, "_STOPPING", 1.0)
    setting, child = _hang(tmp_path, monkeypatch, "")
    with pytest.raises(GitError, match="no answer within 0.5 s"):
        run(repo, "-c", setting, "hang", timeout=0.5)
    assert 0.5 + 1.0 <= child.took() < 0.5 + 1.0 + _SPARE
    assert child.gone()
