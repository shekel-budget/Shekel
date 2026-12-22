"""The package convention: where a repository keeps what homelab-apply builds, which of a commit's
packages it installs, and each version.

Every piece root runs is a local Arch package (ruling#5333), built from the commit Josh approved:

- **Where:** a repository's packages are its folders ``packages/NAME/``, each holding a
  ``PKGBUILD``.  NAME is the package's name, which begins ``homelab-``: ``sources.py`` says why,
  and refuses any other.  Its ``package()`` installs files from its folder, or from elsewhere in
  the commit's tree, which the build unpacks whole (``build.py``), so a file the repository keeps
  for another use is installed from where it is kept.
- **Which:** an apply builds and installs, of the packages the commit holds, those named by a
  branch of its source that takes the commit (``select``, ``sources.py``), and leaves out the
  rest, saying why.
- **Its version** is made from the commit it is built from, ``rCOUNT.ID``: COUNT the number of
  commits in the commit's history, ID its whole id, so the installed version names the commit
  exactly (ruling#5434).  A commit's history holds every commit its parents' does, and itself, so
  a commit that descends from another always makes the greater version, and pacman ranks its
  package newer.  makepkg is given it in its environment, as ``VERSION_VARIABLE``, so a
  ``PKGBUILD`` begins::

      pkgver="${HOMELAB_APPLY_PKGVER:?homelab-apply builds this package}"
      pkgrel=1

- **Config files and units** are files the ``PKGBUILD``'s ``package()`` installs, like any other:
  units in ``UNITS``, config files under ``etc``.  A package enables a unit with its own link in
  ``UNITS/TARGET.wants/``, never by ``systemctl enable``, whose link under ``/etc`` no package
  holds; such a unit has no ``[Install]``.  An apply restarts the running units of each package it
  changes, and starts each unit such a package enables that is not running (``diff.py``).  None
  is listed in ``backup=``.  pacman keeps a ``backup=`` file someone changed, writes the approved
  one beside it as ``.pacnew``, and ``pacman -Qkk`` does not count it altered, so the machine
  would drift from the repository unseen.  A file made by hand on this host, such as a secret,
  is in no package.
"""

import re
from dataclasses import dataclass

from fetch import Fetched
from mirror import Mirror
from refusal import Refusal
from terminal import visible

FOLDER = "packages"
VERSION_VARIABLE = "HOMELAB_APPLY_PKGVER"
UNITS = "usr/lib/systemd/system"

_PKGBUILD = re.compile(rf"{FOLDER}/([^/]+)/PKGBUILD")


@dataclass(frozen=True)
class Selection:
    """Which of a commit's packages an apply builds and installs.

    ``chosen`` holds those a branch taking the commit names, by name, and ``left_out`` maps each
    other package the commit holds to why it is left out.
    """

    chosen: list[str]
    left_out: dict[str, str]

    def shown(self) -> list[str]:
        """A line for each package left out, saying why, as Josh is shown it before the diff:
        each character a terminal would act on escaped."""
        return [visible(f"{name}: left out: {why}") for name, why in self.left_out.items()]


def select(fetched: Fetched) -> Selection:
    """Which of the packages ``fetched``'s commit holds the apply builds and installs.

    Raises Refusal when the commit's ``packages`` folder breaks the convention (``names``).
    """
    source = fetched.mirror.source
    naming = {package: branch.name for branch in source.branches for package in branch.packages}
    taking = {branch.name for branch in fetched.taking}
    chosen = []
    left_out = {}
    for name in names(fetched.mirror, fetched.commit):
        branch = naming.get(name)
        if branch in taking:
            chosen.append(name)
        elif branch is None:
            left_out[name] = f"no branch of {source.name} names it"
        else:
            left_out[name] = f"only {branch} installs it, and {fetched.declining[branch]}"
    return Selection(chosen, left_out)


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
