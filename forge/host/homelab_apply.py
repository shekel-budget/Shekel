#!/usr/bin/python3 -EsB
"""homelab-apply COMMIT: the one way a change reaches what root runs on this host (ruling#5335).

Josh runs it as root, with the full id of a commit a session pushed.  It refuses while an upgrade
would not leave the homelab's packages alone (``convention.unprotected``).  It fetches the commit
into root's own mirror of the source holding it, refusing one that breaks the source's rule
(``fetch.py``, ``sources.py``).  Of the packages the commit holds, it builds those a branch taking
the commit names (``convention.py``), as a throwaway account, and re-packs each itself
(``build.py``).  It shows him each package it leaves out and why, then every change the install
makes to the machine (``diff.py``), and goes on only when he types the commit's first characters
back (``approval.py``).  Then it installs them in one transaction, records the commit, restarts
what changed, starts what a changed package enables and moves the branch root keeps
(``install.py``).

Its sources are the file ``sources.toml`` beside the program, which its own package installs
(``packages/homelab-apply``), so the homelab-apply installed, never the commit it applies, says
what each branch may install.  Its first install runs this program from a root-only export of the
commit, which reads the export's own file (``README.md``).  Its mirrors, builds and lock are under
``/var/lib/homelab-apply``, a folder only root reads.  One apply runs at a time: the lock is held
from before the fetch to the end, so no other apply installs between the diff Josh reads and the
install he approves.
"""

import argparse
import fcntl
import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from approval import TERMINAL, confirm, open_terminal
from build import Sandbox, build, systemd_run
from convention import select, unprotected
from diff import diff
from fetch import fetch
from install import install
from machine import THIS, Machine
from mirror import MIRRORS
from refusal import Refusal, Unfinished
from sources import read_sources
from terminal import visible_lines

# Beside the program's own file, a link's target: /usr/lib/homelab-apply once installed.
SOURCES = Path(__file__).resolve().with_name("sources.toml")
BUILDS = Path("/var/lib/homelab-apply/builds")
LOCK = Path("/var/lib/homelab-apply/lock")


@dataclass(frozen=True)
class Host:
    """Where an apply runs: root's sources file, the folders of its mirrors and builds, the lock
    one apply holds, the sandbox a build runs in, the machine it installs onto, and the terminal
    Josh approves it at."""

    sources: Path
    mirrors: Path
    builds: Path
    lock: Path
    sandbox: Sandbox
    machine: Machine
    terminal: Path


HOST = Host(SOURCES, MIRRORS, BUILDS, LOCK, systemd_run, THIS, TERMINAL)


def main(arguments: list[str]) -> int:
    """Run homelab-apply with the command line ``arguments``; its exit status."""
    parser = argparse.ArgumentParser(prog="homelab-apply", description=__doc__.splitlines()[0])
    parser.add_argument("commit", help="the full id of the commit to install")
    commit = parser.parse_args(arguments).commit
    try:
        if os.geteuid() != 0:
            raise Refusal("it runs only as root: sudo homelab-apply COMMIT")
        # Nothing it makes is anyone else's to read, and no relative path means the caller's
        # folder.
        os.umask(0o077)
        os.chdir("/")
        apply(commit, HOST)
    except Refusal as refusal:
        # What it quotes, a build's log, git's or pacman's message or what was typed, is the
        # commit's, the source's, the machine's or the terminal's.
        print(f"homelab-apply: refused: {visible_lines(str(refusal))}", file=sys.stderr)
        return 1
    except Unfinished as unfinished:
        print(f"homelab-apply: {visible_lines(str(unfinished))}", file=sys.stderr)
        return 1
    return 0


def apply(commit: str, host: Host) -> None:
    """Show Josh what installing ``commit`` changes on ``host``'s machine, and install it once he
    approves.

    Raises Refusal when it will not go on, as when he does not approve, another apply is running
    or an upgrade would replace what it installs, and Unfinished when the install is done but a
    step after it fails.
    """
    if wrong := unprotected(host.machine):
        raise Refusal(f"{wrong}. Add the line, then apply again")
    # The terminal is opened first, so an apply that cannot be approved fetches and builds nothing.
    with _alone(host.lock), open_terminal(host.terminal) as terminal:
        fetched = fetch(read_sources(host.sources), commit, host.mirrors)
        print(f"{commit} is {fetched.mirror.source.name}'s, fetched into {fetched.mirror.path}")
        # One selection, which the build and what Josh is shown both read.
        selection = select(fetched)
        host.builds.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=host.builds) as folder:
            built = build(fetched, selection.chosen, Path(folder), host.sandbox)
            changes = diff(built, host.machine)
            print("\n".join([*selection.shown(), changes.shown()]), flush=True)
            confirm(commit, terminal)
            install(fetched, built, changes, host.machine)


@contextmanager
def _alone(lock: Path) -> Iterator[None]:
    """Hold the lock at ``lock`` while the apply runs.

    Raises Refusal when another apply holds it.
    """
    lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise Refusal(f"another apply is running, holding {lock}: one apply runs at a "
                          f"time") from error
        yield
    finally:
        # Closing it lets the lock go.
        os.close(descriptor)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
