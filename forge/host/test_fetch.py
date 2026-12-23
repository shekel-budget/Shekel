"""homelab-apply's fetch: a commit found in each kind of source, and each refusal."""

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from fetch import fetch, newest
from install import record
from mirror import Mirror
from refusal import Refusal
from sources import DESCENDS, REACHABLE, Branch, Source
from throwaway import Repository

HERE = Path(__file__).resolve().parent


def _install(sources: list[Source], mirrors: Path, commit: str) -> None:
    """Record ``commit`` as the one installed from each branch that takes it, as an install
    does."""
    record(fetch(sources, commit, mirrors))


def test_a_commit_its_branch_holds_is_found_in_a_reachable_source(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A commit dev holds, though not its newest, is Shekel's, and its mirror holds it."""
    landed = shekel.commit("landed")
    shekel.commit("newer")
    fetched = fetch(sources, landed, tmp_path / "mirrors")
    assert fetched.mirror == Mirror(sources[0], tmp_path / "mirrors" / "shekel.git")
    assert fetched.commit == landed
    assert (fetched.taking, fetched.declining) == (sources[0].branches, {})
    assert fetched.mirror.output("cat-file", "-t", landed) == "commit\n"


def test_a_commit_off_its_branch_is_refused_in_a_reachable_source(
        sources: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A commit pushed to a branch of Shekel's that has not landed in dev is refused."""
    shekel.switch("card/1", create=True)
    unlanded = shekel.commit("unlanded")
    with pytest.raises(Refusal, match=f"^the commit {unlanded} is shekel's, but none of its "
                                      f"branches takes it:\ndev does not hold it$"):
        fetch(sources, unlanded, tmp_path / "mirrors")


def test_a_commit_only_dev_holds_is_taken_by_dev_alone(
        released: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """Of one source's two branches, the one holding the commit takes it, and the other says
    why it does not."""
    unreleased = shekel.commit("unreleased")
    fetched = fetch(released, unreleased, tmp_path / "mirrors")
    assert fetched.taking == released[0].branches[:1]
    assert fetched.declining == {"main": "main does not hold it"}


def test_a_commit_both_branches_hold_is_taken_by_both(
        released: list[Source], shekel: Repository, tmp_path: Path) -> None:
    """A commit main holds, and dev after it, is taken by both, and each branch is fetched."""
    on_main = shekel.git("rev-parse", "main").strip()
    newer = shekel.commit("newer")
    fetched = fetch(released, on_main, tmp_path / "mirrors")
    assert (fetched.taking, fetched.declining) == (released[0].branches, {})
    assert fetched.mirror.output("rev-parse", "refs/heads/dev", "refs/heads/main").split() == [
        newer, on_main]


def test_a_commit_from_main_is_found_in_a_descending_source_with_nothing_installed(
        sources: list[Source], homelab: Repository, tmp_path: Path) -> None:
    """Before anything is installed from the homelab, a commit on a branch of its own, made from
    main, is found."""
    homelab.switch("change", create=True)
    change = homelab.commit("change")
    assert fetch(sources, change, tmp_path / "mirrors").mirror.source == sources[1]


@pytest.mark.parametrize("ahead", [0, 2])
def test_a_commit_descending_from_the_installed_one_is_found(
        sources: list[Source], homelab: Repository, tmp_path: Path, ahead: int) -> None:
    """The installed commit itself, or one that descends from it on another branch, is found."""
    last = homelab.commit("installed")
    _install(sources, tmp_path / "mirrors", last)
    homelab.switch("change", create=True)
    commit = last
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
    last = homelab.commit("installed")
    _install(sources, tmp_path / "mirrors", last)
    commit = {"older": older, "beside": beside}[which]
    with pytest.raises(Refusal, match=f"^the commit {commit} is homelab's, but none of its "
                                      f"branches takes it:\nit does not descend from {last}, "
                                      f"the one installed from main: installing it would undo "
                                      f"what that one installed$"):
        fetch(sources, commit, tmp_path / "mirrors")


@pytest.mark.parametrize("installed", [True, False])
def test_a_commit_main_has_moved_past_is_refused_in_a_descending_source(
        sources: list[Source], homelab: Repository, tmp_path: Path, installed: bool) -> None:
    """Another push moved the homelab's main on: a commit that does not descend from it is
    refused, installed from or not, since root's move of main to it would drop that push."""
    last = homelab.commit("last")
    if installed:
        _install(sources, tmp_path / "mirrors", last)
    homelab.switch("change", create=True)
    change = homelab.commit("change")
    homelab.switch("main")
    pushed = homelab.commit("pushed")
    with pytest.raises(Refusal, match=f"^the commit {change} is homelab's, but none of its "
                                      f"branches takes it:\nit does not descend from {pushed}, "
                                      f"main's newest commit: once it is installed, root moves "
                                      f"main to it, which would drop that commit$"):
        fetch(sources, change, tmp_path / "mirrors")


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
    both = [*sources, Source("copy", str(shekel.path), (Branch("dev", REACHABLE, ()),))]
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
    gone = Source("gone", str(tmp_path / "nowhere"), (Branch("main", DESCENDS, ()),))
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


# The account a test's source gives.  No account of the machine's running the tests need hold it:
# ``_setpriv`` stands in for the program that becomes it.
ACCOUNT = 1100

# The options with which root's git has a folder read as ``ACCOUNT``: its number and its group's,
# no other group, and no right of root's.
AS_THE_ACCOUNT = [f"--reuid={ACCOUNT}", f"--regid={ACCOUNT}", "--clear-groups", "--no-new-privs",
                  "--bounding-set=-all", "--"]


@pytest.fixture(name="read_as")
def _read_as(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stands in for setpriv, which only root may use to become another account: it notes each
    argument it is given, a line each, in the file returned, then runs the command after ``--``."""
    noted = tmp_path / "noted"
    setpriv = tmp_path / "setpriv"
    setpriv.write_text(f"""#!/bin/sh
printf '%s\\n' "$@" >>'{noted}'
while [ "$1" != -- ]; do shift; done
shift
exec "$@"
""", encoding="utf-8")
    setpriv.chmod(0o755)
    monkeypatch.setattr("mirror.SETPRIV", str(setpriv))
    return noted


def _folder(repository: Repository) -> Source:
    """``repository`` as a source whose folder is ``ACCOUNT``'s, taking commits of its main."""
    return Source("shekel", str(repository.path), (Branch("main", REACHABLE, ()),), ACCOUNT)


def test_a_side_branch_a_pull_request_and_a_tag_named_main_are_never_the_newest_of_main(
        homelab: Repository, tmp_path: Path) -> None:
    """main's newest commit is fetched, whatever a side branch, a pull request and a tag that is
    named main hold, and nothing but main is fetched (step#4380)."""
    homelab.commit("landed")
    landed = homelab.commit("newest")
    homelab.switch("side", create=True)
    other = homelab.commit("never landed")
    homelab.git("update-ref", "refs/pull/1/head", other)
    homelab.git("tag", "main", other)
    homelab.git("branch", "refs/heads/main", other)
    source = Source("shekel", str(homelab.path), (Branch("main", REACHABLE, ()),))
    fetched, commit = newest(source, "main", tmp_path / "mirrors")
    assert commit == landed
    assert fetched == Mirror(source, tmp_path / "mirrors" / "shekel.git")
    assert fetched.output("for-each-ref", "--format=%(objectname) %(refname)").splitlines() == [
        f"{landed} refs/heads/main"]


@pytest.mark.parametrize("ref", ["refs/heads/refs/heads/main", "refs/tags/refs/heads/main"])
def test_a_ref_whose_name_ends_as_main_s_does_never_stands_in_for_it(
        homelab: Repository, tmp_path: Path, ref: str) -> None:
    """While main is gone, a branch or a tag that is itself called refs/heads/main is refused, not
    taken for it, though it descends from the main last fetched: git takes one so when it is asked
    for main by name."""
    source = Source("shekel", str(homelab.path), (Branch("main", REACHABLE, ()),))
    mirror, landed = newest(source, "main", tmp_path / "mirrors")
    homelab.switch("side", create=True)
    homelab.git("update-ref", ref, homelab.commit("never landed"))
    homelab.git("update-ref", "-d", "refs/heads/main")
    with pytest.raises(Refusal, match=r"^shekel's branch main cannot be fetched from .*: "
                                      r"it has no refs/heads/main$"):
        newest(source, "main", tmp_path / "mirrors")
    assert mirror.newest("main") == landed


def test_the_newest_commit_is_asked_again_each_time_and_never_goes_backwards(
        homelab: Repository, tmp_path: Path) -> None:
    """A branch that moved on is followed, and one that then moved back is refused, not taken."""
    source = Source("shekel", str(homelab.path), (Branch("main", REACHABLE, ()),))
    first = homelab.git("rev-parse", "HEAD").strip()
    assert newest(source, "main", tmp_path / "mirrors")[1] == first
    second = homelab.commit("second")
    assert newest(source, "main", tmp_path / "mirrors")[1] == second
    homelab.git("reset", "--quiet", "--hard", first)
    with pytest.raises(Refusal, match=r"(?s)^shekel's branch main cannot be fetched from .*"
                                      r"\(non-fast-forward\)"):
        newest(source, "main", tmp_path / "mirrors")


def test_a_folder_that_gives_its_account_is_read_as_that_account(
        homelab: Repository, tmp_path: Path, read_as: Path) -> None:
    """Every read of the folder, for a branch and for a commit no branch of the source holds, is
    ``git upload-pack`` run as the folder's account; root's own git never opens it."""
    landed = homelab.commit("landed")
    homelab.switch("side", create=True)
    unlanded = homelab.commit("unlanded")
    source = _folder(homelab)
    assert newest(source, "main", tmp_path / "mirrors")[1] == landed
    with pytest.raises(Refusal, match="main does not hold it"):
        fetch([source], unlanded, tmp_path / "mirrors")
    once = [*AS_THE_ACCOUNT, "/usr/bin/git-upload-pack", str(homelab.path)]
    noted = read_as.read_text(encoding="utf-8").splitlines()
    # Where main is, then its commit; where it is again, then the other commit.  Whether git reads
    # the folder once more for a commit it holds already is git's affair.
    assert noted == once * (len(noted) // len(once)) and len(noted) >= 4 * len(once)


def test_a_bundle_in_the_folder_s_place_is_not_read_by_root(
        homelab: Repository, tmp_path: Path, read_as: Path) -> None:
    """A git bundle where the folder should be is left to the folder's account, whose git refuses
    it: root's own reads one itself when it is given a path (step#4380)."""
    bundle = tmp_path / "bundle"
    homelab.git("bundle", "create", "--quiet", str(bundle), "main")
    source = Source("shekel", str(bundle), (Branch("main", REACHABLE, ()),), ACCOUNT)
    with pytest.raises(Refusal, match="^shekel's branch main cannot be fetched from "):
        newest(source, "main", tmp_path / "mirrors")
    assert read_as.read_text(encoding="utf-8").splitlines() == [
        *AS_THE_ACCOUNT, "/usr/bin/git-upload-pack", str(bundle)]


def test_a_source_that_gives_no_account_is_read_as_the_caller(
        homelab: Repository, tmp_path: Path, read_as: Path) -> None:
    """The control of the test above: with no account given, nothing becomes another."""
    source = Source("shekel", str(homelab.path), (Branch("main", REACHABLE, ()),))
    newest(source, "main", tmp_path / "mirrors")
    assert not read_as.exists()


def test_nothing_that_answers_on_a_port_stands_in_for_the_folder(
        tmp_path: Path, read_as: Path) -> None:
    """A source that gives an account reads a folder alone: a program listening at the address
    given in its place is never connected to (step#4380)."""
    with socket.create_server(("127.0.0.1", 0)) as listening:
        address = f"http://127.0.0.1:{listening.getsockname()[1]}/shekel-budget/Shekel.git"
        source = Source("shekel", address, (Branch("main", REACHABLE, ()),), ACCOUNT)
        with pytest.raises(Refusal, match="^shekel's branch main cannot be fetched from http:"):
            newest(source, "main", tmp_path / "mirrors")
        listening.setblocking(False)
        with pytest.raises(BlockingIOError):
            listening.accept()
    assert read_as.exists()
