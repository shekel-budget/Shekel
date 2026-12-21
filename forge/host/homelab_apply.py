#!/usr/bin/python3 -EsB
"""homelab-apply COMMIT: the one way a change reaches what root runs on this host (ruling#5335).

Josh runs it as root, with the full id of a commit a session pushed.  It fetches the commit into
root's own mirror of the source holding it, refusing one that breaks the source's rule
(``fetch.py``, ``sources.py``).  It builds every package the commit holds as a throwaway account,
and re-packs each itself (``build.py``).

Its sources are root's file ``/etc/homelab-apply/sources``, and its mirrors and builds are under
``/var/lib/homelab-apply``, a folder only root reads.
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

from build import build, systemd_run
from fetch import fetch
from mirror import MIRRORS
from refusal import Refusal
from sources import read_sources
from terminal import visible_lines

SOURCES = Path("/etc/homelab-apply/sources")
BUILDS = Path("/var/lib/homelab-apply/builds")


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
        fetched = fetch(read_sources(SOURCES), commit, MIRRORS)
        print(f"{commit} is {fetched.mirror.source.name}'s, fetched into {fetched.mirror.path}")
        BUILDS.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=BUILDS) as folder:
            built = build(fetched, Path(folder), systemd_run)
            print(f"built from it: {', '.join(package.name for package in built) or 'nothing'}")
    except Refusal as refusal:
        # What it quotes, a build's log or git's message, is the commit's or the source's.
        print(f"homelab-apply: refused: {visible_lines(str(refusal))}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
