"""The package convention: which packages a commit holds, which of them an apply installs, and
the version it gives them."""

from collections.abc import Callable
from pathlib import Path

import pytest

from fetch import fetch
from homelab_apply import Host, apply
from machine import Machine
from packages import Selection, names, select, version
from refusal import Refusal
from sources import Source
from throwaway import BOTH, Repository, directly, terminal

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
    """The first commit's child is the history's second: ``r2.`` and its whole id."""
    commit = shekel.commit("second")
    assert version(fetch(sources, commit, tmp_path / "mirrors").mirror, commit) == f"r2.{commit}"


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


def test_a_package_no_branch_names_is_left_out(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """dev names alpha and beta: gamma, which the commit holds too, is left out."""
    commit = shekel.commit("packages", {"packages/alpha/PKGBUILD": PKGBUILD,
                                        "packages/beta/PKGBUILD": PKGBUILD,
                                        "packages/gamma/PKGBUILD": PKGBUILD})
    assert select(fetch(sources, commit, tmp_path / "mirrors")) == Selection(
        ["alpha", "beta"], {"gamma": "no branch of shekel names it"})


def test_a_package_only_main_installs_is_left_out_of_a_commit_main_does_not_hold(
        released: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A commit only dev holds installs alpha, which dev names, and not beta, which main does."""
    commit = shekel.commit("packages", {"packages/alpha/PKGBUILD": PKGBUILD,
                                        "packages/beta/PKGBUILD": PKGBUILD})
    selection = select(fetch(released, commit, tmp_path / "mirrors"))
    assert selection == Selection(["alpha"], {"beta": "only main installs it, and main does "
                                                      "not hold it"})
    assert selection.shown() == ["beta: left out: only main installs it, and main does not "
                                 "hold it"]


def test_a_commit_both_branches_take_installs_what_each_names(
        released: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """Once main holds the commit too, beta is installed beside alpha, and nothing is left
    out."""
    commit = shekel.commit("packages", {"packages/alpha/PKGBUILD": PKGBUILD,
                                        "packages/beta/PKGBUILD": PKGBUILD})
    shekel.git("branch", "--force", "main", commit)
    assert select(fetch(released, commit, tmp_path / "mirrors")) == Selection(["alpha", "beta"],
                                                                                {})


def test_an_apply_builds_and_shows_only_what_a_branch_taking_the_commit_names(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The whole apply of a commit only dev holds: the build is asked for alpha alone, Josh is
    shown why beta is left out and alpha's diff alone, and nothing is installed."""
    shekel.git("branch", "main")
    commit = shekel.commit("packages", BOTH)
    sources = write_sources(f'[shekel]\nurl = "{shekel.path}"\n'
                            f'[shekel.branches.dev]\nrule = "reachable from branch"\n'
                            f'packages = ["alpha"]\n'
                            f'[shekel.branches.main]\nrule = "reachable from branch"\n'
                            f'packages = ["beta"]\n')
    asked = []

    def recording(command: list[str], environment: dict[str, str]) -> list[str]:
        """The build run as the test, noting which packages it is asked to build."""
        asked.append(command[command.index("homelab-apply-build") + 1:])
        return directly(command, environment)
    with terminal(f"{'0' * 7}\n") as path:
        with pytest.raises(Refusal, match="is not the first 7 or more characters"):
            apply(commit, Host(sources, tmp_path / "mirrors", tmp_path / "builds", recording,
                               machine, path))
    assert asked == [["alpha"]]
    shown = capsys.readouterr().out.splitlines()
    assert shown[1:3] == ["beta: left out: only main installs it, and main does not hold it",
                          "alpha:"]
    assert not [line for line in shown if "beta.conf" in line]
    assert not machine.installed()
