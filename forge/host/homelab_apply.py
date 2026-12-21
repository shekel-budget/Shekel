#!/usr/bin/python3 -EsB
"""homelab-apply COMMIT: the one way a change reaches what root runs on this host (ruling#5335).

Josh runs it as root, with the full id of a commit a session pushed.  It fetches the commit into
root's own mirror of the source holding it, refusing one that breaks the source's rule
(``fetch.py``, ``sources.py``).

Its sources are root's file ``/etc/homelab-apply/sources``, and its mirrors are under
``/var/lib/homelab-apply``, a folder only root reads.
"""

import argparse
import os
import sys
from pathlib import Path

from fetch import fetch
from mirror import MIRRORS
from refusal import Refusal
from sources import read_sources

SOURCES = Path("/etc/homelab-apply/sources")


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
    except Refusal as refusal:
        print(f"homelab-apply: refused: {refusal}", file=sys.stderr)
        return 1
    print(f"{commit} is {fetched.mirror.source.name}'s, fetched into {fetched.mirror.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
