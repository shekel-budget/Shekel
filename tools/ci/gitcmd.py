"""Run git in ONE repository: how the modules of ``tools/ci`` and ``tools/quill`` start git.

Every call runs ``git -C <root>`` through :func:`run`, with the variables that
bind git to some OTHER repository removed, so ``root`` alone decides which
repository is read or written.  The tracker tool's own git calls
(``tools/quill/_git.py``) and the tests' throwaway repositories
(:mod:`tools.ci.scratch`) all start git here, but for one
call: ``scratch._prove_bound``'s control, which must reach the binding this module
removes, to prove a test's sentinel is bound.  Moved here from what is now
``tools/quill/_git.py`` by step X-cx's L4.

The two integration branches are named here too (:data:`DEV`, :data:`MAIN`, each
by its full name through :func:`tracking`), with the one question of ancestry
(:func:`is_ancestor`): moved from ``tools/ci/trailers.py`` by step X-cx's S3b,
which deleted that module (ruling ``balance:R-BAL389``).

**A call may be capped** (``timeout``), for a caller that must never wait on the network
(the session-start hook's fetch, ruling plan#4305).  A capped git runs as the leader of a
process group of its own, so what it starts (``ssh``, a remote helper) is stopped with it,
and with no controlling terminal, so neither git nor ``ssh`` can stop to ask one for a
password.  Past the cap the group is sent ``SIGTERM`` first, on which git removes the lock
files it holds (a ref's ``.lock``, left behind, refuses every later update of that ref),
and ``SIGKILL`` only once :data:`_STOPPING` seconds more have passed.
"""
from __future__ import annotations

import contextlib
import functools
import os
import re
import signal
import subprocess
from collections.abc import Mapping
from pathlib import Path

#: What no user setting may add to git's output (``log.showSignature`` puts gpg
#: lines into a formatted log, which would split a record).
_PLAIN = ("-c", "log.showSignature=false")

#: A full commit id, SHA-1 or SHA-256.
FULL_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
#: The branch every shipped card's commit is on, as a message names it; :func:`tracking`
#: is its full name.
DEV = "origin/dev"
#: The branch a release merges into, as a message names it; :func:`tracking` is its full
#: name.
MAIN = "origin/main"
#: How many seconds a capped git (:func:`run`'s ``timeout``) has to stop on ``SIGTERM``,
#: removing its lock files, before its process group is killed.
_STOPPING = 2.0


class GitError(RuntimeError):
    """A git command failed; carries its stderr."""


@functools.cache
def _binding_variables() -> frozenset[str]:
    """The environment variables that bind a git process to ONE repository, as git lists them.

    **A hook exports them, and they override ``-C``.**  Git runs a hook from a
    linked worktree with ``GIT_DIR`` and ``GIT_INDEX_FILE`` set to that
    worktree's (measured 2026-10-04), and with ``GIT_DIR`` set, ``git -C
    <root>`` no longer decides which repository a command reads or writes.
    That day the tracker tool's tests, run by the pre-commit hook from a linked
    worktree, moved the shared repository's ``dev`` and wrote
    ``core.bare=true`` into its config.  Git names the set itself (``rev-parse
    --local-env-vars``, the list it clears before entering a submodule), so no
    copy of it is kept here; printing the list reads no repository.
    """
    done = subprocess.run(["git", "rev-parse", "--local-env-vars"],
                          capture_output=True, text=True, check=False)
    if done.returncode or not done.stdout.strip():
        raise GitError(f"git rev-parse --local-env-vars: {done.stderr.strip()}")
    return frozenset(done.stdout.split())


def run(root: Path, *args: str, stdin: str | None = None,
        environment: Mapping[str, str] | None = None,
        timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    """Run one git command in ``root`` and in no other repository; the finished process.

    The environment it inherits loses :func:`_binding_variables`, so whatever
    the caller is bound to, ``root`` is the repository touched.  ``stdin`` is
    the text the command reads (``git mktree``, ``git hash-object --stdin``);
    None leaves it the caller's own, as every call was before ``stdin`` existed.
    ``environment`` holds variables set beside what it inherits
    (``GIT_TERMINAL_PROMPT``, for a read of a remote that must never wait on a
    terminal).  ``timeout``, in seconds, caps the call as the module says
    (:func:`_capped`); None waits for git however long it takes.

    Raises:
        GitError: when git has not finished within ``timeout``; it is stopped first.
    """
    binding = _binding_variables()
    command = ["git", *_PLAIN, "-C", str(root), *args]
    env = {**{name: value for name, value in os.environ.items() if name not in binding},
           **(environment or {})}
    if timeout is None:
        return subprocess.run(command, capture_output=True, text=True, check=False,
                              input=stdin, env=env)
    try:
        return _capped(command, env, stdin, timeout)
    except subprocess.TimeoutExpired:
        raise GitError(f"git {' '.join(args)}: no answer within {timeout:g} s, so it was "
                       "stopped") from None


def _capped(command: list[str], env: Mapping[str, str], stdin: str | None,
            timeout: float) -> subprocess.CompletedProcess[str]:
    """Run ``command`` with ``env``, reading ``stdin`` (None: the caller's own), as the leader
    of a process group of its own with no controlling terminal; the finished process, should
    it finish within ``timeout`` seconds.

    Raises:
        subprocess.TimeoutExpired: when it has not, once its group is stopped (:func:`_stop`).
    """
    with subprocess.Popen(command, stdin=None if stdin is None else subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                          start_new_session=True) as process:
        try:
            out, err = process.communicate(stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop(process)
            raise
    return subprocess.CompletedProcess(command, process.returncode, out, err)


def _stop(process: subprocess.Popen[str]) -> None:
    """Stop ``process``, a group's leader, and every process of its group: ``SIGTERM``, then
    ``SIGKILL`` should the leader not end within :data:`_STOPPING` seconds.  ``process`` has
    not been waited for, so its id, which is its group's, names no other process; a group
    whose every process has ended already is left as it is.
    """
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=_STOPPING)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def git(root: Path, *args: str, stdin: str | None = None,
        environment: Mapping[str, str] | None = None, timeout: float | None = None) -> str:
    """Run one git command in ``root``, reading ``stdin``, with ``environment`` beside what it
    inherits, capped at ``timeout`` seconds when one is given (:func:`run`); its standard
    output.

    Raises:
        GitError: when git exits non-zero, with its stderr, or has not finished within
            ``timeout``.
    """
    done = run(root, *args, stdin=stdin, environment=environment, timeout=timeout)
    if done.returncode:
        raise GitError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def tracking(branch: str) -> str:
    """``branch`` (:data:`DEV` or :data:`MAIN`) by the full name of its remote-tracking
    reference, which no other reference can stand in for while the branch exists: git
    resolves the short name to the first reference it could name, so a tag or a local branch
    of that name comes before the remote-tracking branch (``git help revisions``), and CI's
    checkout fetches every tag.  A full name that does not exist git still resolves to a tag
    named like it, so whether the branch exists is asked of the exact reference."""
    return f"refs/remotes/{branch}"


def is_ancestor(root: Path, older: str, newer: str) -> bool:
    """Whether ``older`` is in ``newer``'s history (a commit is in its own)."""
    done = run(root, "merge-base", "--is-ancestor", older, newer)
    if done.returncode not in (0, 1):
        raise GitError(f"git merge-base --is-ancestor {older} {newer}: {done.stderr.strip()}")
    return done.returncode == 0
