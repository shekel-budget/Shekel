"""How homelab-apply fetches the commit it is asked to install, into root's mirror of its source.

Each apply fetches, into each source's mirror (``mirror.py``):

1. the source's branch, which the fetch refuses to move backwards or onto another line;
2. the commit, by its full id, unless the mirror holds it already.

Exactly one source must then hold the commit, and the commit must keep that source's rule
(``sources.py``).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from mirror import INSTALLED, Mirror
from refusal import Refusal
from sources import REACHABLE, Source

# A full commit id, so that the commit installed is the one Josh named, never one a prefix or a
# branch's name stands for when the fetch is made.
_FULL_ID = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class Fetched:
    """A commit, and the mirror of its source, which holds it."""

    mirror: Mirror
    commit: str


def fetch(sources: Sequence[Source], commit: str, mirrors: Path) -> Fetched:
    """Fetch ``commit`` into the mirror, under ``mirrors``, of the one source holding it.

    Raises Refusal when ``commit`` is not a full commit id, when a source's branch cannot be
    fetched, when no source or more than one holds the commit, and when it breaks its source's
    rule.
    """
    if not _FULL_ID.fullmatch(commit):
        raise Refusal(f"{commit!r} is not a full commit id: 40 lower-case hexadecimal digits")
    held = []
    missed = []
    for source in sources:
        mirror = Mirror.of(source, mirrors)
        miss = _fetch_into(mirror, commit)
        if miss is None:
            held.append(Fetched(mirror, commit))
        else:
            missed.append(f"{source.name}: {miss}")
    if not held:
        raise Refusal(f"no source holds the commit {commit}:\n" + "\n".join(missed))
    if len(held) > 1:
        raise Refusal(f"the commit {commit} is held by more than one source: "
                      f"{', '.join(fetched.mirror.source.name for fetched in held)}")
    _keep_rule(held[0])
    return held[0]


def _fetch_into(mirror: Mirror, commit: str) -> str | None:
    """Fetch the source's branch into ``mirror``, then ``commit`` unless the mirror holds it.

    Returns None when ``mirror`` then holds ``commit``, and otherwise why not.  Raises Refusal
    when the mirror cannot be made or the branch cannot be fetched.
    """
    source = mirror.source
    mirror.path.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Safe on a mirror made before: it keeps what is there.
    mirror.output("init", "--quiet", "--bare", "--template=")
    branch = f"refs/heads/{source.branch}"
    # No ``+``: a branch that moved backwards, or onto another line, is refused rather than taken.
    fetched = mirror.run("fetch", "--quiet", "--no-tags", "--", source.url, f"{branch}:{branch}")
    if fetched.returncode != 0:
        raise Refusal(f"{source.name}'s branch {source.branch} cannot be fetched from "
                      f"{source.url}: {fetched.stderr.strip()}")
    if _holds(mirror, commit):
        return None
    fetched = mirror.run("fetch", "--quiet", "--no-tags", "--", source.url, commit)
    if fetched.returncode != 0:
        return fetched.stderr.strip()
    return None if _holds(mirror, commit) else f"{commit} is not a commit"


def _holds(mirror: Mirror, commit: str) -> bool:
    """Whether ``mirror`` holds ``commit``, as a commit."""
    return mirror.run("cat-file", "-e", f"{commit}^{{commit}}").returncode == 0


def _keep_rule(fetched: Fetched) -> None:
    """Raise Refusal unless ``fetched`` keeps its source's rule."""
    source = fetched.mirror.source
    if source.rule == REACHABLE:
        if not _descends(fetched.mirror, fetched.commit, f"refs/heads/{source.branch}"):
            raise Refusal(f"the commit {fetched.commit} is {source.name}'s, but its branch "
                          f"{source.branch} does not hold it")
        return
    installed = fetched.mirror.output("for-each-ref", "--format=%(objectname)", INSTALLED).strip()
    # Nothing is installed from the source yet, so there is no approved change to undo.
    if not installed:
        return
    if not _descends(fetched.mirror, installed, fetched.commit):
        raise Refusal(f"the commit {fetched.commit} is {source.name}'s, but it does not descend "
                      f"from {installed}, the one installed: installing it would undo what that "
                      f"one installed")


def _descends(mirror: Mirror, older: str, newer: str) -> bool:
    """Whether ``newer``'s history, in ``mirror``, holds ``older``.

    Raises Refusal when git cannot say.
    """
    asked = mirror.run("merge-base", "--is-ancestor", older, newer)
    if asked.returncode not in (0, 1):
        raise Refusal(f"{mirror.source.name}'s mirror cannot say whether {newer} descends "
                      f"from {older}: {asked.stderr.strip()}")
    return asked.returncode == 0
