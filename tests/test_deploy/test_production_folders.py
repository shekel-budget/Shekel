"""The folders root's programs write production's files into are the ones its package makes
(step#5223, step#4380).

The deploy writes its dumps into ``BACKUP_DIR`` and its record of checked versions into
``CHECKED_VERSIONS``, each defaulting to production's place on the script's own line, and never
makes either folder: a dumps folder a run made would be readable by every account, where
ruling#5487 lets one group alone read it.  Production's package makes both, by a tmpfiles.d entry,
and the group, by a sysusers.d entry, each a file beside its PKGBUILD that pacman's hooks apply at
the install.  The build of production's image keeps each build in ``BUILDS``
(``forge/app-image/builds.py``), which the package makes by the same file.  The two homes of each
path, the program's own line and the package's entry, are held to each other here, since production
meets a difference only at its first deploy, or its first build.
"""
from __future__ import annotations

import re

from tests._repo_root import REPO_ROOT
from tests.test_deploy._repository import DEPLOY_SCRIPT

#: Production's package's folder, whose two files beside its PKGBUILD make the group and folders.
PACKAGE = REPO_ROOT / "packages" / "homelab-shekel"

#: The builder's record of the images it built, whose own line names its folder.
RECORD_OF_BUILDS = REPO_ROOT / "forge" / "app-image" / "builds.py"

#: The group that alone may read production's dumps (ruling#5487).
DUMPS_GROUP = "shekel-dumps"


def _default(variable: str, setting: str) -> str:
    """The value the deploy script's line ``VARIABLE="${SETTING:-value}"`` defaults to.

    Raises:
        AssertionError: when the script holds no such line, or more than one.
    """
    found = re.findall(rf'^{variable}="\$\{{{setting}:-([^}}]+)\}}"$',
                       DEPLOY_SCRIPT.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(found) == 1, f"{DEPLOY_SCRIPT} sets {variable}'s default on {len(found)} lines"
    return found[0]


def _builds() -> str:
    """The folder the builder keeps its builds in, by its own line ``BUILDS = Path("...")``.

    Raises:
        AssertionError: when it holds no such line, or more than one.
    """
    found = re.findall(r'^BUILDS = Path\("([^"]+)"\)$',
                       RECORD_OF_BUILDS.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(found) == 1, f"{RECORD_OF_BUILDS} sets BUILDS on {len(found)} lines"
    return found[0]


def _entries(name: str) -> list[list[str]]:
    """The entries of the package's file ``name``, each split on blanks, comments left out."""
    text = (PACKAGE / name).read_text(encoding="utf-8")
    return [line.split() for line in text.splitlines() if line and not line.startswith("#")]


def test_the_package_makes_each_folder_the_deploy_and_the_build_write_into() -> None:
    """The dumps folder is root's, readable by the dumps group alone and writable by root alone;
    the record's folder and the builds' are root's and readable by all, a build holding public code
    and no secret; and the package makes nothing else."""
    dumps = _default("BACKUP_DIR", "SHEKEL_BACKUP_DIR")
    record = _default("CHECKED_VERSIONS", "SHEKEL_CHECKED_VERSIONS")
    record_folder = record.rsplit("/", 1)[0]
    assert _entries("homelab-shekel.tmpfiles") == [
        ["d", record_folder, "0755", "root", "root", "-"],
        ["d", dumps, "0750", "root", DUMPS_GROUP, "-"],
        ["d", _builds(), "0755", "root", "root", "-"],
    ]


def test_the_package_makes_the_dumps_group() -> None:
    """The group the dumps folder names is one the package makes, a system group of its own.
    The package makes the sudo rule's group too (ruling#5828), which its own test holds."""
    assert ["g", DUMPS_GROUP, "-"] in _entries("homelab-shekel.sysusers")
