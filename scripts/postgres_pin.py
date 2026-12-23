"""The PostgreSQL build a tree pins, read from its ``docker-compose.yml``: the one reader.

Production's database runs the image the base compose file names on its postgres line, pinned
by digest, so that line is where a tree says which PostgreSQL build it runs, and its tag's
leading number is the major.  Two readers, so the line is never read two ways:

* ``scripts/build_test_db_image.py`` (``base_image``): the suite's image is baked on the build
  production runs, and that build is in the image's tag.
* ``tools/rehearsal/bench.py``, which imports nothing from ``scripts`` and so runs this file
  by path, handing it the compose file of each state's revision on standard input: a dump of
  an older major than the bench's cluster is restored only when the states span the move.

STANDARD LIBRARY ONLY: ``build_test_db_image.py --print-tag``, which every other worktree's
image prune runs, imports it (ruling#5637), and nothing beyond the standard library may be able
to stop that answering.

Usage, the compose file's text on standard input, its major printed::

    git show <revision>:docker-compose.yml | python scripts/postgres_pin.py

Exit status: 0 the major is printed; 1 the text pins no one postgres build by digest, or that
build's tag names no major, said on stderr; 2 a usage error.
"""
from __future__ import annotations

import argparse
import re
import sys

#: The base compose file, relative to a tree's root: the file production's database runs from.
COMPOSE = "docker-compose.yml"
#: A compose line running postgres pinned by digest; a comment or another image never matches.
_PIN = re.compile(r"^ *image: *(postgres:\S+@sha256:[0-9a-f]{64}) *$", re.M)
#: The major at the head of a postgres tag: ``18-alpine``, ``19.0-alpine``, ``19`` and
#: ``18.6`` are 18, 19, 19 and 18; ``alpine`` and ``latest`` name none.
_MAJOR = re.compile(r"(\d+)(?:[.-]\S*)?")


class PinError(ValueError):
    """A compose file's text pins no one postgres build by digest, or that build's tag names no
    major; the message says which."""


def pinned_image(compose: str) -> str:
    """The postgres image the compose file's text ``compose`` runs, as pinned: repository, tag
    and digest (``postgres:18-alpine@sha256:<64 hex>``).

    Raises:
        PinError: When the text pins no postgres image by digest, or more than one, so which
            build the tree runs is not known.
    """
    pinned = _PIN.findall(compose)
    if len(pinned) != 1:
        raise PinError(f"{COMPOSE} pins {len(pinned)} postgres images by digest, not one, so "
                       "which PostgreSQL build it runs is not known")
    return pinned[0]


def major(image: str) -> int:
    """The PostgreSQL major of the pinned ``image``: the number its tag begins with.

    Raises:
        PinError: When the tag begins with no number (``postgres:alpine``), so it names no major.
    """
    found = _MAJOR.fullmatch(image.partition("@")[0].partition(":")[2])
    if found is None:
        raise PinError(f"{image}'s tag names no PostgreSQL major")
    return int(found.group(1))


def main(argv: list[str] | None = None) -> int:
    """Print the major the compose file on standard input pins (the module says how it exits)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    try:
        print(major(pinned_image(sys.stdin.read())))
    except PinError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
