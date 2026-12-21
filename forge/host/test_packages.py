"""The package convention: which packages a commit holds, and the version it gives them."""

from pathlib import Path

import pytest

from fetch import fetch
from packages import names, version
from refusal import Refusal
from sources import Source
from throwaway import Repository

PKGBUILD = 'pkgver="${HOMELAB_APPLY_PKGVER:?homelab-apply builds this package}"\npkgrel=1\n'


def test_each_folder_with_a_pkgbuild_is_a_package(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """``packages/NAME/PKGBUILD`` is the package NAME, whatever else its folder holds."""
    commit = shekel.commit("packages", {"packages/backup/PKGBUILD": PKGBUILD,
                                        "packages/backup/units/backup.service": "",
                                        "packages/firewall/PKGBUILD": PKGBUILD,
                                        "forge/PKGBUILD": PKGBUILD})
    fetched = fetch(sources, commit, tmp_path / "mirrors")
    assert names(fetched.mirror, commit) == ["backup", "firewall"]


@pytest.mark.parametrize(("stray", "refused"), [
    ("packages/notes/README.md", "a folder under packages/ holds no PKGBUILD: notes"),
    ("packages/backup/units/PKGBUILD", "a folder under packages/ holds no PKGBUILD: backup"),
    ("packages/README.md", "packages/README.md is not in a package's folder"),
])
def test_a_stray_under_packages_is_refused(sources: list[Source], shekel: Repository,
                                           tmp_path: Path, stray: str, refused: str) -> None:
    """A folder under ``packages`` with no PKGBUILD of its own, or a file beside the folders."""
    commit = shekel.commit("packages", {"packages/firewall/PKGBUILD": PKGBUILD, stray: ""})
    fetched = fetch(sources, commit, tmp_path / "mirrors")
    with pytest.raises(Refusal, match=refused):
        names(fetched.mirror, commit)


def test_a_commit_with_no_packages_holds_none(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A repository with no ``packages`` folder builds nothing."""
    commit = shekel.commit("nothing")
    assert not names(fetch(sources, commit, tmp_path / "mirrors").mirror, commit)


def test_the_version_is_the_commits_count_and_id(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """The first commit's child is the history's second: ``r2.`` and its id's first 12."""
    commit = shekel.commit("second")
    assert version(fetch(sources, commit, tmp_path / "mirrors").mirror, commit) == (
        f"r2.{commit[:12]}")


def test_a_descendant_has_the_greater_count_across_a_merge(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A merge counts both lines' commits, so it outranks the newest commit of either."""
    shekel.switch("side", create=True)
    side = [shekel.commit(f"side {number}") for number in range(3)]
    shekel.switch("dev")
    shekel.commit("main line")
    shekel.git("merge", "--quiet", "--no-edit", "side")
    merge = shekel.git("rev-parse", "HEAD").strip()
    fetched = fetch(sources, merge, tmp_path / "mirrors")
    assert version(fetched.mirror, merge).startswith("r6.")
    assert version(fetched.mirror, side[-1]).startswith("r4.")
