"""The session-start hook's word on a release (ruling plan#4305): ``RELEASE DUE`` while ``dev``
and ``main`` pin different versions, read after a fetch of the two capped at :data:`CAP`
seconds.  The line's words are :func:`_versions.due_line`'s (ruling plan#2829, option D), the
one home they have; this module only fetches, and tells it what the fetch did.  ``quill
next`` printed the line until the plan moved to the plan tracker, whose ``next`` prints none
(the tracker's ruling Q21 A), so the hook is its home.

**The fetch is capped** because a session waits on its start, and a status hook must never wait
on the network for long (``scripts/hooks/session-start.sh``): one fetch of the two branches
into their two tracking refs and no other (:func:`_git.fetch`), stopped past the cap as
:func:`tools.ci.gitcmd.run` stops a capped git, which takes up to ``gitcmd._STOPPING``
seconds more.  It took 0.5 s here on 2026-12-13.  Should it fail or be stopped, the line
is still read, from the copies of ``dev`` and ``main`` last fetched, and says so
(:func:`_versions.due_line`): a line read from stale copies can say a release is due after
one has gone out, or miss one, so it never passes for a fresh one.

Usage, as the hook runs it, from the root of the hook's own checkout, naming the checkout the
session works in (one repository whichever worktree of it is named)::

    python -m tools.quill.release_due <checkout>

It prints the hook's lines, ``- `` before each, or none while no release is due.  Exit status:
0 whatever git did once it ran, which the lines say; 1, with Python's traceback, should git not
start at all (no ``git`` on ``PATH``), which the hook says in the lines' place; 2 the command
line names not one checkout (argparse's usage error).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tools.ci.gitcmd import GitError
from tools.quill import _git
from tools.quill._exits import described
from tools.quill._versions import due_line

#: How many seconds the fetch of ``dev`` and ``main`` may take before it is stopped (ruling
#: plan#4305: "a few seconds").
CAP = 5.0


def lines(root: Path) -> list[str]:
    """What the hook says of a release for the checkout ``root``, a line each: after a fetch
    of ``dev`` and ``main`` capped at :data:`CAP` seconds, :func:`_versions.due_line`'s line,
    told why the fetch failed or was stopped should it be, or none while no release is due
    and the fetch did not fail."""
    try:
        _git.fetch(root, timeout=CAP)
    except GitError as error:
        unfetched = described(error)
    else:
        unfetched = None
    said = due_line(root, unfetched)
    return [] if said is None else [said]


def main(argv: list[str] | None = None) -> int:
    """Print the hook's lines for the checkout the command line names (:func:`lines`); 0."""
    line = argparse.ArgumentParser(prog="python -m tools.quill.release_due", description=(
        "Say whether a release is due, after a capped fetch of dev and main."))
    line.add_argument("checkout", type=Path, help="the checkout the session works in")
    args = line.parse_args(argv)
    for said in lines(args.checkout):
        print(f"- {said}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
