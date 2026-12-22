"""The package convention: where a repository keeps what homelab-apply builds, and each version.

Every piece root runs is a local Arch package (ruling#5333), built from the commit Josh approved:

- **Where:** a repository's packages are its folders ``packages/NAME/``, each holding a
  ``PKGBUILD`` and the files it installs.  NAME is the package's name.
- **Its version** is made from the commit it is built from, ``rCOUNT.ID``: COUNT the number of
  commits in the commit's history, ID its whole id, so the installed version names the commit
  exactly (ruling#5434).  A commit's history holds every commit its parents' does, and itself, so
  a commit that descends from another always makes the greater version, and pacman ranks its
  package newer.  makepkg is given it in its environment, as ``VERSION_VARIABLE``, so a
  ``PKGBUILD`` begins::

      pkgver="${HOMELAB_APPLY_PKGVER:?homelab-apply builds this package}"
      pkgrel=1

- **Config files and units** are files the ``PKGBUILD``'s ``package()`` installs, like any other:
  units in ``UNITS``, config files under ``etc``.  An apply restarts the running units of each
  package it changes (``diff.py``).  None is listed in ``backup=``.  pacman keeps a ``backup=``
  file someone changed, writes the approved one beside it as ``.pacnew``, and ``pacman -Qkk``
  does not count it altered, so the machine would drift from the repository unseen.  A file made
  by hand on this host, such as a secret, is in no package.
"""

import re

from mirror import Mirror
from refusal import Refusal

FOLDER = "packages"
VERSION_VARIABLE = "HOMELAB_APPLY_PKGVER"
UNITS = "usr/lib/systemd/system"

_PKGBUILD = re.compile(rf"{FOLDER}/([^/]+)/PKGBUILD")


def names(mirror: Mirror, commit: str) -> list[str]:
    """The names of the packages ``commit``, in ``mirror``, holds.

    Raises Refusal when a folder under ``packages`` holds no ``PKGBUILD``, or a file lies in
    ``packages`` itself.
    """
    listed = mirror.output("ls-tree", "-r", "--name-only", commit, "--", f"{FOLDER}/")
    built = set()
    folders = set()
    for path in listed.splitlines():
        parts = path.split("/")
        if len(parts) < 3:
            raise Refusal(f"in {commit}, {path} is not in a package's folder")
        folders.add(parts[1])
        if match := _PKGBUILD.fullmatch(path):
            built.add(match[1])
    if strays := sorted(folders - built):
        raise Refusal(f"in {commit}, a folder under {FOLDER}/ holds no PKGBUILD: "
                      f"{', '.join(strays)}")
    return sorted(built)


def version(mirror: Mirror, commit: str) -> str:
    """The version of every package built from ``commit``, in ``mirror``."""
    return f"r{mirror.output('rev-list', '--count', commit).strip()}.{commit}"
