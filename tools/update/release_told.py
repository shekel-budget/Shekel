"""A release due, told to the plan tracker from this computer (plan#4379; ruling plan#2829): what
:mod:`tools.update.due` says in an issue on GitHub, whose mention reaches Josh, where Gitea's mail
is off and a mention reaches no one.  The switch-over (plan#4383) deletes that module.

**One question, the same one**: :func:`tools.quill.door.versions_waiting`, over the two tips as
they are now (:func:`tools.quill.door.fetch`).

**One ``told`` alert while versions wait**, its place :data:`PLACE`, its marks each move that
waits.  The plan files one card for them, puts a later move on it while it is open, and never files
a move twice (the tracker's ``server/alerts.py``), so the list follows ``dev`` and says nothing a
second time.  With nothing waiting it tells nothing.  No alert closes a card: the session that
makes the release drops this one, as the card says.

Usage, at the root of a clone whose ``origin`` is the repository, git able to read it, with the
installed ``quill`` on the path::

    python -m tools.update.release_told

It prints the plan's answer and how many versions wait.  Exit status: 0 the plan took it, or
nothing waits; 1 a read failed, or the plan took nothing, saying why.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from pathlib import Path

from tools.ci.arcs import REPO
from tools.ci.gitcmd import GitError
from tools.quill.door import Moved, NotVersions, described, fetch, versions_waiting
from tools.update import host_teller
from tools.update.app import mark
from tools.update.teller import UPDATE, Untaken

#: Where the moves that wait are told, as no other teller names a place.
PLACE = "the next release"
#: The title of the card they file.
TITLE = "A release is due: dev and main pin different versions"
#: What the card, or the comment on it, says before the moves.
BODY = ("A release of `dev` would move the versions below, from `main`'s to `dev`'s. Tell Josh: "
        "only his word starts a release (`/release`, ruling plan#2829). The session that makes "
        "it drops this card.")


def inputs(versions: Sequence[Moved]) -> dict[str, object]:
    """The alert telling each of ``versions``, each on a line of its own."""
    moves = [str(moved) for moved in versions]
    return {"kind": "told", "place": PLACE, "marks": [mark(move) for move in moves],
            "lines": moves, "title": TITLE, "body": BODY}


def main(argv: Sequence[str] | None = None, root: Path = REPO,
         tell: Callable[[Mapping[str, object]], str] = partial(host_teller.told, UPDATE)) -> int:
    """Read what waits from the clone at ``root`` and tell the plan by ``tell``; exit as the module
    says."""
    argparse.ArgumentParser(prog="python -m tools.update.release_told",
                            description="A release due, told to the plan tracker (ruling "
                                        "plan#2829).").parse_args(argv)
    try:
        fetch(root)
        versions = versions_waiting(root)
        if versions:
            print(f"release due: told the plan: {tell(inputs(versions))}")
    except (GitError, NotVersions) as error:
        print(f"release due: nothing was read: {described(error)}", file=sys.stderr)
        return 1
    except Untaken as error:
        print(f"release due: nothing was told: {error}", file=sys.stderr)
        return 1
    print(f"release due: versions waiting for a release: {len(versions)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
