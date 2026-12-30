"""Say what a run of ``ci.yml`` owes: every job, or all but those graded elsewhere (step#7592).

Each set of files is graded in full once, by the merge queue's run on the exact merge that lands.
``dev`` and ``main`` take a commit only from their queues, once CI passed on it (ruling#2066), and
two answers rest on that:

- :data:`QUEUED`: a pull request into either leaves the slow jobs to the queue it must still pass.
- :data:`LANDED`: a queue group holds exactly the files of a commit already on one of the two
  branches' own lines, as a release and its resync do.  What the files alone decide passed there
  and is not run again.

Any other run owes :data:`EVERYTHING`.  :data:`SKIPS` holds which jobs each answer leaves out, and
:mod:`tools.ci.ci_verdict` turns the required check red unless exactly those were skipped.

**The landed commit is looked for through HEAD's parents that hold HEAD's own files**, never
among all the commits that ever held them: a revert puts an older commit's files back, but
``tests-lint`` reads ``dev``'s newest commit beside them and could refuse it.  A group built on
one still in the queue finds none, since no branch holds those files yet, and owes everything.

**Its own tests run in ``polyglot-lint``**, which no answer leaves out, so an answer that is
wrong cannot leave out what would catch it.

**It trusts the two queues.**  If one is ever turned off, take its branch out of :data:`QUEUES`:
pull requests into it then run everything, and its line proves nothing.

    python -m tools.ci.owed <event> <the pull request's base branch, or nothing>

prints ``suite=<answer>`` for the job's outputs, and why on stderr.  Exit status: 0, or 1 when
git could not be read, with nothing printed for the outputs.
"""
from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

from tools.ci.gitcmd import DEV, MAIN, GitError, git, tracking
from tools.ci.repo_root import REPO

#: The branches that take a change only through a merge queue.
QUEUES = (DEV, MAIN)

#: What a run owes, as the slow jobs' conditions in ``ci.yml`` read it.
EVERYTHING, QUEUED, LANDED = "everything", "queued", "landed"

#: The jobs whose verdict the files alone decide.
_BY_FILES = frozenset({"tools", "lint", "tests-lint", "test", "rehearsal"})
#: The jobs each answer leaves out.  The image is also upgraded from ``main``'s release, which
#: moves while the files do not, so files that have landed do not settle it.
SKIPS: Mapping[str, frozenset[str]] = {
    EVERYTHING: frozenset(),
    QUEUED: _BY_FILES | {"image"},
    LANDED: _BY_FILES,
}
#: The one event each answer that leaves a job out may be given on.
ONLY_ON: Mapping[str, str] = {QUEUED: "pull_request", LANDED: "merge_group"}


def landed(root: Path) -> str | None:
    """The commit on either queue's branch whose files ``HEAD`` holds, reached from ``HEAD``
    through parents that hold them too; None when there is none.

    Raises:
        GitError: when git cannot read a branch or a commit.
    """
    lines = set(git(root, "rev-list", "--first-parent", *map(tracking, QUEUES)).split())
    files, *parents = _commit(root, "HEAD")
    while parents:
        parent = parents.pop()
        held, *older = _commit(root, parent)
        if held != files:
            continue
        if parent in lines:
            return parent
        parents += older
    return None


def _commit(root: Path, commit: str) -> list[str]:
    """``commit``'s tree, then each of its parents."""
    return git(root, "show", "--no-patch", "--format=%T %P", commit).split()


def owed(root: Path, event: str, base: str) -> tuple[str, str]:
    """What the run of ``event`` on ``root``'s ``HEAD`` owes, and why; ``base`` is the branch a
    pull request merges into.

    Raises:
        GitError: when git cannot be read (:func:`landed`).
    """
    if event == ONLY_ON[QUEUED] and f"origin/{base}" in QUEUES:
        return QUEUED, f"{base}'s merge queue runs the rest on the merge that lands"
    if event == ONLY_ON[LANDED] and (commit := landed(root)):
        return LANDED, f"{commit} holds exactly these files, and a merge queue passed it"
    return EVERYTHING, ("it is neither a pull request into dev or main nor a queue group of "
                        "landed files")


def main(argv: list[str] | None = None, root: Path = REPO) -> int:
    """Print what the run named by ``argv`` owes; the exit status."""
    event, base = sys.argv[1:] if argv is None else argv
    try:
        answer, why = owed(root, event, base)
    except GitError as error:
        print(f"what this run owes could not be read from git: {error}", file=sys.stderr)
        return 1
    print(f"suite={answer}")
    print(f"{answer}: {why}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
