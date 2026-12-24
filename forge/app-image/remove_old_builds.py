#!/usr/bin/python3 -EsB
"""Take old builds of production's image out of root's record, and their images out of Docker
(``builds.py`` says which).

A command of its own, so that ``shekel-build.service`` can run it holding the lock that
production's deploy and every install hold (``homelab-apply-hold``, ``forge/host/alone.py``): a
deploy or a rollback never has its image removed as it starts it.  While one runs, this is not run
at all, and the next build's removal takes what it left.
"""

import sys

from builds import BUILDS, Record
from engine import Docker
from refusal import Refusal
from terminal import visible_lines


def main(record: Record) -> int:
    """Remove ``record``'s old builds, saying what was done with each; the exit status."""
    try:
        for done in record.remove_old():
            print(visible_lines(done))
    except Refusal as refusal:
        print(f"shekel-build: old builds were not removed: {visible_lines(str(refusal))}",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(Record(BUILDS, Docker())))
