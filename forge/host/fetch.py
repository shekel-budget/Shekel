"""How homelab-apply fetches the commit it is asked to install, into root's mirror of its source.

Each apply fetches, into each source's mirror (``mirror.py``):

1. each of the source's branches, which the fetch refuses to move backwards or onto another line;
2. the commit, by its full id, unless the mirror holds it already.

Exactly one source must then hold the commit, and at least one of its branches must take it: the
commit keeps that branch's rule (``sources.py``).  What the apply installs is what the branches
that take it name (``convention.select``).

A program asked for no commit, but for a branch's newest, fetches that branch the same way
(``newest``), as the build of production's image does (step#4380).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from mirror import Mirror, installed
from refusal import Refusal
from sources import REACHABLE, Branch, Source

# A full commit id, so that the commit installed is the one Josh named, never one a prefix or a
# branch's name stands for when the fetch is made.
_FULL_ID = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Fetched:
    """A commit, the mirror of its source, which holds it, and the source's branches.

    ``taking`` holds, in the order the sources file names them, the branches that take the
    commit, and ``declining`` says, for each other branch by its name, why it does not.
    """

    mirror: Mirror
    commit: str
    taking: tuple[Branch, ...]
    declining: dict[str, str]


def fetch(sources: Sequence[Source], commit: str, mirrors: Path) -> Fetched:
    """Fetch ``commit`` into the mirror, under ``mirrors``, of the one source holding it.

    Raises Refusal when ``commit`` is not a full commit id, when a source's branch cannot be
    fetched, when no source or more than one holds the commit, and when no branch of its source
    takes it.
    """
    if not _FULL_ID.fullmatch(commit):
        raise Refusal(f"{commit!r} is not a full commit id: 40 lower-case hexadecimal digits")
    held = []
    missed = []
    for source in sources:
        fetched_into = Mirror.of(source, mirrors)
        miss = _fetch_into(fetched_into, commit)
        if miss is None:
            held.append(fetched_into)
        else:
            missed.append(f"{source.name}: {miss}")
    if not held:
        raise Refusal(f"no source holds the commit {commit}:\n" + "\n".join(missed))
    if len(held) > 1:
        raise Refusal(f"the commit {commit} is held by more than one source: "
                      f"{', '.join(holder.source.name for holder in held)}")
    mirror = held[0]
    declining = declines(mirror, mirror.source.branches, commit)
    if len(declining) == len(mirror.source.branches):
        raise Refusal(f"the commit {commit} is {mirror.source.name}'s, but none of its branches "
                      f"takes it:\n" + "\n".join(declining.values()))
    return Fetched(mirror, commit, tuple(branch for branch in mirror.source.branches
                                         if branch.name not in declining), declining)


def newest(source: Source, branch: str, mirrors: Path) -> tuple[Mirror, str]:
    """Fetch ``branch`` of ``source``, and nothing else, into its mirror under ``mirrors``: the
    mirror, and the branch's newest commit.

    Raises Refusal when the mirror cannot be made or the branch cannot be fetched, as when it
    moved backwards.
    """
    mirror = Mirror.of(source, mirrors)
    _make(mirror)
    _fetch_branch(mirror, branch)
    return mirror, mirror.newest(branch)


def _fetch_into(mirror: Mirror, commit: str) -> str | None:
    """Fetch each of the source's branches into ``mirror``, then ``commit`` unless the mirror
    holds it.

    Returns None when ``mirror`` then holds ``commit``, and otherwise why not.  Raises Refusal
    when the mirror cannot be made or a branch cannot be fetched.
    """
    _make(mirror)
    for branch in mirror.source.branches:
        _fetch_branch(mirror, branch.name)
    if _holds(mirror, commit):
        return None
    fetched = mirror.fetch(commit)
    if fetched.returncode != 0:
        return fetched.stderr.strip()
    return None if _holds(mirror, commit) else f"{commit} is not a commit"


def _make(mirror: Mirror) -> None:
    """Make ``mirror``'s repository, or keep the one made before.

    Raises Refusal when git cannot.
    """
    mirror.path.mkdir(mode=0o700, parents=True, exist_ok=True)
    mirror.output("init", "--quiet", "--bare", "--template=")


def _fetch_branch(mirror: Mirror, branch: str) -> None:
    """Fetch the source's branch ``branch`` into ``mirror``.

    Raises Refusal when it cannot be fetched.  A branch that moved backwards, or onto another
    line of history, is refused rather than taken: its refspec has no ``+``.  The commit is asked
    for by its id, so no other ref can answer for the branch's (``Mirror.tip``).
    """
    ref = f"refs/heads/{branch}"
    try:
        fetched = mirror.fetch(f"{mirror.tip(ref)}:{ref}")
        if fetched.returncode != 0:
            raise Refusal(fetched.stderr.strip())
    except Refusal as why:
        raise Refusal(f"{mirror.source.name}'s branch {branch} cannot be fetched from "
                      f"{mirror.source.url}: {why}") from why


def _holds(mirror: Mirror, commit: str) -> bool:
    """Whether ``mirror`` holds ``commit``, as a commit."""
    return mirror.run("cat-file", "-e", f"{commit}^{{commit}}").returncode == 0


def declines(mirror: Mirror, branches: Sequence[Branch], commit: str) -> dict[str, str]:
    """Why each of ``branches``, of the source whose mirror is ``mirror``, that does not take
    ``commit`` does not, by its name.

    It reads the mirror as it is now, fetching nothing: a later apply may have moved a branch in
    it, or recorded another commit as installed.
    """
    return {branch.name: why for branch in branches
            if (why := _declines(mirror, branch, commit)) is not None}


def _declines(mirror: Mirror, branch: Branch, commit: str) -> str | None:
    """Why ``branch``, of the source whose mirror is ``mirror``, does not take ``commit``: None
    when the commit keeps its rule."""
    if branch.rule == REACHABLE:
        if _descends(mirror, commit, f"refs/heads/{branch.name}"):
            return None
        return f"{branch.name} does not hold it"
    last = mirror.output("for-each-ref", "--format=%(objectname)",
                         installed(branch.name)).strip()
    # With nothing installed from the branch yet, there is no approved change to undo.
    if last and not _descends(mirror, last, commit):
        return (f"it does not descend from {last}, the one installed from {branch.name}: "
                f"installing it would undo what that one installed")
    # Once the commit is installed, root moves the branch to it, never by force (``install.py``).
    head = mirror.newest(branch.name)
    if not _descends(mirror, head, commit):
        return (f"it does not descend from {head}, {branch.name}'s newest commit: once it is "
                f"installed, root moves {branch.name} to it, which would drop that commit")
    return None


def _descends(mirror: Mirror, older: str, newer: str) -> bool:
    """Whether ``newer``'s history, in ``mirror``, holds ``older``.

    Raises Refusal when git cannot say.
    """
    asked = mirror.run("merge-base", "--is-ancestor", older, newer)
    if asked.returncode not in (0, 1):
        raise Refusal(f"{mirror.source.name}'s mirror cannot say whether {newer} descends "
                      f"from {older}: {asked.stderr.strip()}")
    return asked.returncode == 0
