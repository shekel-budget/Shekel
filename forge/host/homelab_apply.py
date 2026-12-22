#!/usr/bin/python3 -EsB
"""homelab-apply COMMIT: the one way a change reaches what root runs on this host (ruling#5335).

Josh runs it as root, with the full id of a commit a session pushed.  It fetches the commit into
root's own mirror of the source holding it, refusing one that breaks the source's rule
(``fetch.py``, ``sources.py``).  It builds every package the commit holds as a throwaway account,
and re-packs each itself (``build.py``).  It shows him every change the install makes to the
machine (``diff.py``), and goes on only when he types the commit's first characters back
(``approval.py``).

Its sources are root's file ``/etc/homelab-apply/sources``, and its mirrors and builds are under
``/var/lib/homelab-apply``, a folder only root reads.
"""

import argparse
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from approval import TERMINAL, confirm, open_terminal
from build import Sandbox, build, systemd_run
from diff import diff
from fetch import fetch
from machine import THIS, Machine
from mirror import MIRRORS
from refusal import Refusal
from sources import read_sources
from terminal import visible_lines

SOURCES = Path("/etc/homelab-apply/sources")
BUILDS = Path("/var/lib/homelab-apply/builds")


@dataclass(frozen=True)
class Host:
    """Where an apply runs: root's sources file, the folders of its mirrors and builds, the sandbox
    a build runs in, the machine it installs onto, and the terminal Josh approves it at."""

    sources: Path
    mirrors: Path
    builds: Path
    sandbox: Sandbox
    machine: Machine
    terminal: Path


HOST = Host(SOURCES, MIRRORS, BUILDS, systemd_run, THIS, TERMINAL)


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
    return 0


def apply(commit: str, host: Host) -> None:
    """Show Josh what installing ``commit`` changes on ``host``'s machine, and take his approval.

    Raises Refusal when it will not go on, as when he does not approve.
    """
    # The terminal is opened first, so an apply that cannot be approved fetches and builds nothing.
    with open_terminal(host.terminal) as terminal:
        fetched = fetch(read_sources(host.sources), commit, host.mirrors)
        print(f"{commit} is {fetched.mirror.source.name}'s, fetched into {fetched.mirror.path}")
        host.builds.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=host.builds) as folder:
            built = build(fetched, Path(folder), host.sandbox)
            print(diff(built, host.machine).shown(), flush=True)
            confirm(commit, terminal)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
