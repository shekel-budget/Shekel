"""How a path on the machine is reached: each entry the kernel passes, link by link.

Who can change what a path names is whoever can change any entry on the way to it: each folder
above it, each link followed and the folder each link sits in, and what it names at the end.  So
a path is walked as the kernel walks it, a part at a time, following each link where it is met,
and each entry passed is kept, to be checked (``root_inputs_check.py``).

A path is the machine's: it is walked inside the machine's root folder, and a link's absolute
target too, so the walk never leaves the machine.  On this host the root is ``/``.

A walk stops where it enters ``/proc`` or ``/sys``, the kernel's view of its processes and
devices: no account writes a file there that root reads as one, and ``/proc/self``, which
``/dev/stdin`` leads to, is whichever process reads it, never the walk's.
"""

import os
import stat
from dataclasses import dataclass
from pathlib import Path

# The most links a walk follows, as Linux allows (MAXSYMLINKS): a walk past it is a loop.
_HOPS = 40

# The kernel's own folders at the root, where a walk stops (file-hierarchy(7)).
_KERNEL = frozenset({"proc", "sys"})


@dataclass(frozen=True)
class Node:
    """An entry a walk passed: its path, as the machine names it, and what ``lstat`` found."""

    path: str
    found: os.stat_result


@dataclass(frozen=True)
class Walk:
    """A path walked on the machine.

    ``nodes`` holds each entry it passed, once each, the root folder first.  ``end`` is what the
    path names, its links followed: None when nothing is there, or the walk could not go on.
    ``problem`` says why it could not go on, when it could not.
    """

    nodes: list[Node]
    end: Node | None
    problem: str | None


def on(root: Path, path: str) -> Path:
    """Where ``path``, as the machine whose root folder is ``root`` names it, is on this host."""
    return root / path.lstrip("/")


def walk(root: Path, path: str) -> Walk:
    """``path``, an absolute path on the machine whose root folder is ``root``, walked."""
    nodes = {"/": Node("/", os.lstat(root))}
    pending = _parts(path)
    current: list[str] = []
    hops = 0
    while pending:
        part = pending.pop(0)
        if part == "..":
            # As the kernel does, ".." never leaves the root.
            if current:
                current.pop()
            continue
        if not current and part in _KERNEL:
            return Walk(list(nodes.values()), None, None)
        named = "/" + "/".join([*current, part])
        try:
            found = os.lstat(on(root, named))
        except (FileNotFoundError, NotADirectoryError):
            return Walk(list(nodes.values()), None, None)
        except OSError as error:
            return Walk(list(nodes.values()), None, f"{named} cannot be read: {error.strerror}")
        nodes.setdefault(named, Node(named, found))
        if not stat.S_ISLNK(found.st_mode):
            current.append(part)
            continue
        hops += 1
        if hops > _HOPS:
            return Walk(list(nodes.values()), None, f"{named}: more than {_HOPS} links")
        try:
            target = os.readlink(on(root, named))
        except OSError as error:
            return Walk(list(nodes.values()), None, f"{named} cannot be read: {error.strerror}")
        if target.startswith("/"):
            current = []
        pending = _parts(target) + pending
    return Walk(list(nodes.values()), nodes["/" + "/".join(current)], None)


def _parts(path: str) -> list[str]:
    """``path``'s parts, without the empty ones and ``.``."""
    return [part for part in path.split("/") if part not in ("", ".")]
