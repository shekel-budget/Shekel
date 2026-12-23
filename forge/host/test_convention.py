"""The package convention: which packages a commit holds, which of them an apply installs, and
the version it gives them."""

from collections.abc import Callable
from pathlib import Path

import pytest

from convention import Selection, names, select, unprotected, version
from fetch import fetch
from homelab_apply import apply
from machine import Machine
from refusal import Refusal
from sources import Source
from throwaway import (NAMED, Repository, directly, from_repository, host, in_repository,
                       not_ignoring, stranger, terminal, upgrade)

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
    """The whole apply of a commit only dev holds: makepkg is run for alpha alone, to list what it
    downloads and then to build it, Josh is shown why beta is left out and alpha's diff alone, and
    nothing is installed."""
    shekel.git("branch", "main")
    commit = shekel.commit("packages", NAMED)
    sources = write_sources(f'[shekel]\nurl = "{shekel.path}"\n'
                            f'[shekel.branches.dev]\nrule = "reachable from branch"\n'
                            f'packages = ["homelab-alpha"]\n'
                            f'[shekel.branches.main]\nrule = "reachable from branch"\n'
                            f'packages = ["homelab-beta"]\n')
    asked = []

    def recording(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """The build run as the test, noting which packages makepkg is run for."""
        asked.append(command[command.index("homelab-apply-build") + 1:])
        return directly(command, environment, network)
    with terminal(f"{'0' * 7}\n") as path:
        with pytest.raises(Refusal, match="is not the first 7 or more characters"):
            apply(commit, host(tmp_path, sources, machine, path, recording))
    assert asked == [["homelab-alpha"], ["homelab-alpha"]]
    shown = capsys.readouterr().out.splitlines()
    assert shown[1:3] == ["homelab-beta: left out: only main installs it, and main does not "
                          "hold it", "homelab-alpha:"]
    assert not [line for line in shown if "beta.conf" in line]
    assert not machine.installed()


@pytest.mark.parametrize("offered", [
    [("homelab-alpha", "1-1")],
    [("other", "1-1", "replaces = homelab-alpha")],
    [("homelab-alpha", "1-1"), ("needing", "2-1", "depend = homelab-alpha>=1")]],
    ids=["its name", "one that replaces it", "one that needs a newer one"])
def test_an_upgrade_leaves_a_homelab_package_alone_while_pacman_ignores_it(
        machine: Machine, tmp_path: Path, offered: list[tuple[str, ...]]) -> None:
    """homelab-alpha is installed at a commit's version, and the machine's repository then gains
    a package that would replace it: an upgrade leaves it, until the line is taken out."""
    approved = f"r2.{'a' * 40}-1"
    from_repository(machine, [stranger(tmp_path, "needing", "1-1")])
    machine.install([stranger(tmp_path, "homelab-alpha", approved).path])
    in_repository(machine, [stranger(tmp_path, *package) for package in offered])
    assert not unprotected(machine)
    assert upgrade(machine).get("homelab-alpha") == approved
    not_ignoring(machine)
    assert upgrade(machine).get("homelab-alpha") != approved


def test_an_apply_is_refused_while_an_upgrade_would_replace_what_it_installs(
        shekel: Repository, write_sources: Callable[[str], Path], machine: Machine,
        tmp_path: Path) -> None:
    """pacman.conf lacks the line: the apply is refused, saying which, before it opens a terminal
    or fetches."""
    not_ignoring(machine)
    commit = shekel.commit("packages", NAMED)
    sources = write_sources(f'[shekel]\nurl = "{shekel.path}"\n[shekel.branches.dev]\n'
                            f'rule = "reachable from branch"\npackages = ["homelab-alpha"]\n')
    with pytest.raises(Refusal, match=(
            r"^/etc/pacman\.conf has no line IgnorePkg = homelab-\* under \[options\]: yay would "
            r"replace a homelab package with one of its name that anyone publishes in the AUR\. "
            r"Add the line, then apply again$")):
        apply(commit, host(tmp_path, sources, machine, tmp_path / "no terminal"))
    assert not (tmp_path / "mirrors").exists()
    assert not machine.installed()
