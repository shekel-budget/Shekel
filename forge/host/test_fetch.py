"""homelab-apply's fetch: a commit found in each kind of source, and each refusal."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from fetch import fetch
from mirror import INSTALLED, Mirror
from refusal import Refusal
from sources import DESCENDS, REACHABLE, Source
from throwaway import Repository

HERE = Path(__file__).resolve().parent


def _install(sources: list[Source], mirrors: Path, commit: str) -> None:
    """Record ``commit`` as the one installed from the source that holds it, as an install does."""
    fetched = fetch(sources, commit, mirrors)
    fetched.mirror.output("update-ref", INSTALLED, commit)


def test_a_commit_its_branch_holds_is_found_in_a_reachable_source(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A commit dev holds, though not its newest, is Shekel's, and its mirror holds it."""
    landed = shekel.commit("landed")
    shekel.commit("newer")
    fetched = fetch(sources, landed, tmp_path / "mirrors")
    assert fetched.mirror == Mirror(sources[0], tmp_path / "mirrors" / "shekel.git")
    assert fetched.commit == landed
    assert fetched.mirror.output("cat-file", "-t", landed) == "commit\n"


def test_a_commit_off_its_branch_is_refused_in_a_reachable_source(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A commit pushed to a branch of Shekel's that has not landed in dev is refused."""
    shekel.switch("card/1", create=True)
    unlanded = shekel.commit("unlanded")
    with pytest.raises(Refusal, match=f"{unlanded} is shekel's, but its branch dev does not"):
        fetch(sources, unlanded, tmp_path / "mirrors")


def test_any_commit_is_found_in_a_descending_source_with_nothing_installed(
        sources: list[Source], homelab: Repository, tmp_path: Path) -> None:
    """Before anything is installed from the homelab, a commit on a branch of its own is found."""
    homelab.switch("change", create=True)
    change = homelab.commit("change")
    assert fetch(sources, change, tmp_path / "mirrors").mirror.source == sources[1]


@pytest.mark.parametrize("ahead", [0, 2])
def test_a_commit_descending_from_the_installed_one_is_found(
        sources: list[Source], homelab: Repository, tmp_path: Path, ahead: int) -> None:
    """The installed commit itself, or one that descends from it on another branch, is found."""
    installed = homelab.commit("installed")
    _install(sources, tmp_path / "mirrors", installed)
    homelab.switch("change", create=True)
    commit = installed
    for number in range(ahead):
        commit = homelab.commit(f"change {number}")
    assert fetch(sources, commit, tmp_path / "mirrors").commit == commit


@pytest.mark.parametrize("which", ["older", "beside"])
def test_a_commit_not_descending_from_the_installed_one_is_refused(
        sources: list[Source], homelab: Repository, tmp_path: Path, which: str) -> None:
    """A commit the installed one descends from, or one beside it, would undo it: refused."""
    older = homelab.commit("older")
    homelab.switch("beside", create=True)
    beside = homelab.commit("beside")
    homelab.switch("main")
    installed = homelab.commit("installed")
    _install(sources, tmp_path / "mirrors", installed)
    commit = {"older": older, "beside": beside}[which]
    with pytest.raises(Refusal, match=f"does not descend from {installed}, the one installed"):
        fetch(sources, commit, tmp_path / "mirrors")


def test_an_unknown_commit_is_refused(sources: list[Source], tmp_path: Path) -> None:
    """A commit no source holds is refused, saying what each source answered."""
    with pytest.raises(Refusal,
                       match=r"(?s)no source holds the commit 0{40}:\nshekel: .*\nhomelab: "):
        fetch(sources, "0" * 40, tmp_path / "mirrors")


def test_the_id_of_a_tree_is_refused(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """The id of a tree a source holds names no commit: refused."""
    tree = shekel.git("rev-parse", "HEAD^{tree}").strip()
    with pytest.raises(Refusal, match=f"(?s)no source holds the commit {tree}:\\n"
                                      f"shekel: {tree} is not a commit\\n"):
        fetch(sources, tree, tmp_path / "mirrors")


def test_a_commit_two_sources_hold_is_refused(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A commit both sources hold is refused, since which rule it keeps would be a guess."""
    landed = shekel.commit("landed")
    both = [*sources, Source("copy", str(shekel.path), "dev", REACHABLE)]
    with pytest.raises(Refusal, match=f"{landed} is held by more than one source: shekel, copy"):
        fetch(both, landed, tmp_path / "mirrors")


@pytest.mark.parametrize("commit", ["dev", "a" * 39, "a" * 41, "A" * 40, f"{'a' * 40}^",
                                    f"-{'a' * 39}"])
def test_anything_but_a_full_commit_id_is_refused(
        sources: list[Source], tmp_path: Path, commit: str) -> None:
    """A branch's name, a prefix, an id in capitals or with more after it: refused, unfetched."""
    with pytest.raises(Refusal, match="is not a full commit id"):
        fetch(sources, commit, tmp_path / "mirrors")
    assert not (tmp_path / "mirrors").exists()


def test_a_source_that_cannot_be_fetched_is_refused(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A source whose address answers nothing is refused, though another holds the commit."""
    landed = shekel.commit("landed")
    gone = Source("gone", str(tmp_path / "nowhere"), "main", DESCENDS)
    with pytest.raises(Refusal, match="gone's branch main cannot be fetched from"):
        fetch([*sources, gone], landed, tmp_path / "mirrors")


def test_a_branch_moved_backwards_is_refused(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """dev rewritten after a fetch is refused, rather than taken as the rule's branch."""
    first = shekel.git("rev-parse", "HEAD").strip()
    landed = shekel.commit("landed")
    fetch(sources, landed, tmp_path / "mirrors")
    shekel.git("reset", "--quiet", "--hard", first)
    with pytest.raises(Refusal, match="shekel's branch dev cannot be fetched"):
        fetch(sources, first, tmp_path / "mirrors")


def test_the_fetch_reads_none_of_the_callers_git_settings(
        sources: list[Source], shekel: Repository, tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """A caller's setting that sends Shekel's address elsewhere is not read: dev is still found."""
    landed = shekel.commit("landed")
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS",
                       f"'url.{tmp_path / 'nowhere'}.insteadOf'='{shekel.path}'")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nowhere"))
    assert fetch(sources, landed, tmp_path / "mirrors").commit == landed


def test_a_caller_that_is_not_root_is_refused() -> None:
    """The program refuses anyone but root, before it reads or fetches anything."""
    assert os.geteuid() != 0, "this test proves the refusal of an account that is not root"
    ran = subprocess.run([sys.executable, "-EsB", HERE / "homelab_apply.py", "a" * 40],
                         check=False, capture_output=True, text=True, cwd=HERE)
    assert (ran.returncode, ran.stdout) == (1, "")
    assert ran.stderr == (
        "homelab-apply: refused: it runs only as root: sudo homelab-apply COMMIT\n")
