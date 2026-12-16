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

import time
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
    tracker tool's own calls are held the same way in ``tools/quill/test__git.py``."""
    sentinel, before = scratch.bound_sentinel(tmp_path, binding, monkeypatch.setenv)
    work, leaf = scratch.leaf_on_dev(tmp_path)
    assert git(work, "rev-parse", "dev").strip() == leaf
    assert is_ancestor(work, leaf, leaf)

    assert scratch.sentinel_state(sentinel) == before


# -- a capped call: what it starts is stopped with it, SIGTERM first ------------------------------

#: How long a capped call's tests give the processes it stopped to be gone, and how often
#: they look.
_GONE_WITHIN = 5.0
_LOOK_EVERY = 0.05


def _script(tmp_path: Path, script: str) -> tuple[Path, Path]:
    """A shell script that runs ``script`` after writing its process id into a file: the
    script's path, and that file's."""
    pid = tmp_path / "pid"
    path = tmp_path / "hang.sh"
    path.write_text(f'echo $$ > "{pid}"\n{script}\n', encoding="utf-8")
    return path, pid


def _hang(tmp_path: Path, script: str) -> tuple[str, Path]:
    """The ``-c`` setting of a git alias ``hang`` that runs the shell ``script`` (:func:`_script`),
    and the file its process id is written into.  Git runs an alias from ``!`` as a child it
    waits on (``sh -c``), and passes a ``SIGTERM`` it is sent on to that child itself, so the
    alias stands for a process git waits on; :func:`_fake_ssh` stands for one it does not."""
    path, pid = _script(tmp_path, script)
    return f"alias.hang=!sh {path}", pid


def _fake_ssh(repo: Path, tmp_path: Path, monkeypatch, script: str) -> Path:
    """``repo``'s ``origin`` at an ``ssh`` address whose ``ssh`` is the shell ``script``
    (:func:`_script`), and the file its process id is written into.  Git passes no ``SIGTERM``
    it is sent on to a fetch's ``ssh``, so only a signal sent to the process group reaches it."""
    for variable in ("GIT_SSH_COMMAND", "GIT_SSH"):
        monkeypatch.delenv(variable, raising=False)
    path, pid = _script(tmp_path, script)
    _run(repo, "config", "core.sshCommand", f"sh {path}")
    _run(repo, "remote", "add", "origin", "ssh://example.invalid/code.git")
    return pid


def _gone(pid: int) -> bool:
    """Whether the process ``pid`` has ended: it is no process, or one ended and not yet
    reaped (a zombie, ``Z`` in ``/proc/<pid>/stat``), waiting ``_GONE_WITHIN`` seconds for
    either.  A process reaped between the file's opening and its read fails the read with
    ``ESRCH`` (``ProcessLookupError``), not ``FileNotFoundError``: gone all the same."""
    stat = Path(f"/proc/{pid}/stat")
    ends = time.monotonic() + _GONE_WITHIN
    while time.monotonic() < ends:
        try:
            if stat.read_text(encoding="utf-8").rpartition(")")[2].split()[0] == "Z":
                return True
        except (FileNotFoundError, ProcessLookupError):
            return True
        time.sleep(_LOOK_EVERY)
    return False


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
    its lock files), not killed outright: its trap runs.  The error names the call and the
    cap, and comes once the cap has passed, not once the 30 s the child would sleep."""
    monkeypatch.setattr(gitcmd, "_STOPPING", 2.0)
    termed = tmp_path / "termed"
    setting, pid = _hang(tmp_path, f"trap 'echo > \"{termed}\"; exit 0' TERM\nsleep 30 &\nwait")
    started = time.monotonic()
    with pytest.raises(GitError, match=r"git -c alias\.hang=.* hang: no answer within 0\.5 s, "
                                       "so it was stopped"):
        run(repo, "-c", setting, "hang", timeout=0.5)
    assert time.monotonic() - started < 0.5 + 2.0
    assert termed.exists(), "the child saw SIGTERM"
    assert _gone(int(pid.read_text(encoding="utf-8")))


def test_what_a_fetch_starts_is_sent_sigterm_though_git_passes_none_on(repo, tmp_path,
                                                                       monkeypatch):
    """A fetch's ``ssh`` that never answers is sent ``SIGTERM`` (its trap runs) and is gone
    once the call raises: the signal reached the group, not git alone, which would pass none
    of it on."""
    monkeypatch.setattr(gitcmd, "_STOPPING", 2.0)
    termed = tmp_path / "termed"
    pid = _fake_ssh(repo, tmp_path, monkeypatch,
                    f"trap 'echo > \"{termed}\"; exit 0' TERM\nsleep 30 &\nwait")
    with pytest.raises(GitError, match="no answer within 0.5 s"):
        run(repo, "fetch", "origin", timeout=0.5)
    assert termed.exists(), "the ssh saw SIGTERM"
    assert _gone(int(pid.read_text(encoding="utf-8")))


def test_what_outlives_git_ignoring_sigterm_is_killed_once_git_has_ended(repo, tmp_path,
                                                                         monkeypatch):
    """A fetch's ``ssh`` that ignores ``SIGTERM``, which git ends on at once, is killed then,
    not left running once git has gone, and not only once :data:`gitcmd._STOPPING` seconds
    more have passed."""
    monkeypatch.setattr(gitcmd, "_STOPPING", 30.0)
    pid = _fake_ssh(repo, tmp_path, monkeypatch, "trap '' TERM\nsleep 30")
    started = time.monotonic()
    with pytest.raises(GitError, match="no answer within 0.5 s"):
        run(repo, "fetch", "origin", timeout=0.5)
    assert time.monotonic() - started < 0.5 + 5, "killed once git ended, not 30 s later"
    assert _gone(int(pid.read_text(encoding="utf-8")))


def test_a_group_that_ignores_sigterm_is_killed(repo, tmp_path, monkeypatch):
    """A child git waits on that ignores ``SIGTERM`` (and so its ``sleep``, which inherits
    that), so that git outlives it too, is killed once :data:`gitcmd._STOPPING` seconds more
    have passed, and the call still raises."""
    monkeypatch.setattr(gitcmd, "_STOPPING", 0.3)
    setting, pid = _hang(tmp_path, "trap '' TERM\nsleep 30")
    started = time.monotonic()
    with pytest.raises(GitError, match="no answer within 0.5 s"):
        run(repo, "-c", setting, "hang", timeout=0.5)
    assert time.monotonic() - started < 0.5 + 0.3 + _GONE_WITHIN
    assert _gone(int(pid.read_text(encoding="utf-8")))
