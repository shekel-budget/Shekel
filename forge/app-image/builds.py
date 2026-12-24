"""Root's record of the images it built: a folder for each, which is the build itself.

``/var/lib/shekel/builds/STAMP/``, STAMP the build's time in UTC, holds:

- ``image.tar``, the image's archive as Docker loaded it, which the off-site backup takes with the
  rest of ``/var/lib/shekel``;
- ``commit``, the commit of ``main`` it was built from;
- ``reference``, the full reference a deploy runs it by, ``ADDRESS@DIGEST``.

There is no list beside the folders, so none can name a build that is not kept, or miss one that is
(step#4380, the Decision on task#6099, choice 5).  A folder is put in place whole, by one rename,
and taken away by one.  Until the first and after the second its name begins ``.partial-``, which
is no build's: ``clear`` deletes what a build or a removal that was cut short left.

Each image is ``shekel.invalid/app:STAMP`` to Docker.  No address ends in ``.invalid`` (RFC 6761),
so no registry can serve one, and each build has a tag of its own, since a tag moved to a new image
leaves the old one no name to start it by.  Nothing else on this host removes one, so an image goes
from Docker with its folder.
"""

import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from engine import Docker
from refusal import Refusal

BUILDS = Path("/var/lib/shekel/builds")

# How many builds are kept, the newest, whatever uses them.
KEPT = 5

ARCHIVE = "image.tar"
_ADDRESS = "shekel.invalid/app"
_STAMP = re.compile(r"[0-9]{8}T[0-9]{6}Z")
_PARTIAL = ".partial-"


def new_stamp() -> str:
    """The stamp of a build begun now."""
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def image_name(stamp: str) -> str:
    """What Docker calls the image of the build ``stamp``."""
    return f"{_ADDRESS}:{stamp}"


def reference(digest: str) -> str:
    """The full reference of a build's image, whose digest is ``digest``."""
    return f"{_ADDRESS}@{digest}"


@dataclass(frozen=True)
class Record:
    """The builds kept in ``folder``, whose images are ``docker``'s."""

    folder: Path
    docker: Docker

    def begin(self, stamp: str) -> Path:
        """A new folder for the build ``stamp``, not yet in the record."""
        partial = self.folder / f"{_PARTIAL}{stamp}"
        partial.mkdir()
        return partial

    def add(self, stamp: str, commit: str, digest: str) -> Path:
        """Put the build ``stamp``, whose folder holds its archive, in the record, as ``commit``'s
        image of ``digest``: its folder there."""
        partial, built = self.folder / f"{_PARTIAL}{stamp}", self.folder / stamp
        for name, text in (("commit", commit), ("reference", reference(digest))):
            with (partial / name).open("x", encoding="utf-8") as file:
                file.write(f"{text}\n")
                file.flush()
                os.fsync(file.fileno())
        partial.rename(built)
        return built

    def kept(self) -> list[str]:
        """The stamp of each build in the record, the oldest first."""
        return sorted(entry.name for entry in self.folder.iterdir()
                      if _STAMP.fullmatch(entry.name))

    def remove_old(self) -> list[str]:
        """Take each build but the newest ``KEPT`` out of the record, its image out of Docker, and
        leave one whose image a container still uses: what was done with each.

        Raises Refusal when Docker does not answer.
        """
        done = []
        for stamp in self.kept()[:-KEPT]:
            if why := self._freed(stamp):
                done.append(f"build {stamp} is kept: {why}")
                continue
            partial = self.folder / f"{_PARTIAL}{stamp}"
            (self.folder / stamp).rename(partial)
            shutil.rmtree(partial)
            done.append(f"build {stamp} is removed")
        return done

    def clear(self) -> None:
        """Delete each folder that is not in the record, its image out of Docker with it: a build
        or a removal that was cut short left it.

        One whose image Docker will not remove, or not answer for, stays for the next build to
        clear, and is named, so that this never hides why a build failed.
        """
        for partial in sorted(self.folder.glob(f"{_PARTIAL}*")):
            try:
                why = self._freed(partial.name.removeprefix(_PARTIAL))
            except Refusal as refusal:
                why = str(refusal)
            if why:
                print(f"{partial} is left: {why}", flush=True)
            else:
                shutil.rmtree(partial)

    def _freed(self, stamp: str) -> str | None:
        """Take the image of the build ``stamp`` out of Docker, if it is there: None once it is
        not, and otherwise why it stays.

        Raises Refusal when Docker does not answer.
        """
        name = image_name(stamp)
        return self.docker.remove(name) if self.docker.holds(name) else None
