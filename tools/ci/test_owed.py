"""Controls for ``owed``: which jobs a run may leave out, read from real throwaway repositories.

Each history below is one the queues make: ``dev`` and ``main`` each a line of merges, a card,
a release and its resync each a merge onto one of them, checked out as the queue's run holds it.
The job that asks the module is read from ``ci.yml`` and its step RUN.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from tools.ci import owed
from tools.ci.gitcmd import DEV, tracking
from tools.ci.scratch import commit_files, point_dev, point_main, repository, run
from tools.ci.test_ci_workflow import (
    CHECKOUT, CHECKOUT_STEP, INSTALL_LOCK, INSTALL_STEP, _jobs, _run_step)


@dataclass(frozen=True)
class _Landed:
    """The repository at ``root``: ``main`` and ``dev``, each branch's newest commit, where
    ``dev`` holds a card ``main`` does not, and ``older``, the ``dev`` before that card."""

    root: Path
    main: str
    older: str
    dev: str


def _files(root: Path, commit: str) -> str:
    """The tree of ``commit``."""
    return run(root, "rev-parse", f"{commit}^{{tree}}")


def _merge(root: Path, files: str, *parents: str) -> str:
    """A merge of ``parents``, checked out, holding exactly the files of ``files``; its sha."""
    flags = [flag for parent in parents for flag in ("-p", parent)]
    merge = run(root, "commit-tree", _files(root, files), *flags, "-m", "a merge")
    run(root, "checkout", "--quiet", "--detach", merge)
    return merge


@pytest.fixture(name="repo")
def _repo(tmp_path: Path) -> _Landed:
    """``main``'s release, then two cards merged into ``dev``."""
    root = repository(tmp_path)
    run(root, "commit", "--quiet", "--allow-empty", "-m", "the first commit")
    main = commit_files(root, "HEAD", "the release", {"app.py": "1\n"})
    older = _card(root, main, "one", {"app.py": "2\n"})
    dev = _card(root, older, "two", {"app.py": "3\n"})
    point_main(root, main)
    point_dev(root, dev)
    return _Landed(root, main, older, dev)


def _card(root: Path, tip: str, name: str, files: dict[str, str | None]) -> str:
    """The merge onto ``tip`` of a card's branch cut from it, checked out; its sha."""
    branch = commit_files(root, tip, name, files)
    return _merge(root, branch, tip, branch)


class TestAQueueGroupOfFilesThatLandedIsKnown:
    """The two merges a release makes hold files a queue has passed."""

    def test_a_release_holds_the_files_dev_took(self, repo):
        """``dev`` merged into ``main``, which ``dev`` already holds: the merge's files are
        ``dev``'s, reached through its second parent."""
        _merge(repo.root, repo.dev, repo.main, repo.dev)
        assert owed.landed(repo.root) == repo.dev

    def test_a_release_cut_before_dev_s_newest_card_is_known(self, repo):
        """A cut is a commit of ``dev``'s own line, wherever on it."""
        _merge(repo.root, repo.older, repo.main, repo.older)
        assert owed.landed(repo.root) == repo.older

    def test_a_release_branch_that_merged_main_first_is_known(self, repo):
        """The release's branch may merge ``main`` in before its pull request: the cut is then
        two steps back, each holding the same files."""
        branch = _merge(repo.root, repo.dev, repo.dev, repo.main)
        _merge(repo.root, repo.dev, repo.main, branch)
        assert owed.landed(repo.root) == repo.dev

    def test_a_resync_holds_the_files_main_took(self, repo):
        """The release brought back into a ``dev`` nothing has landed in since."""
        release = _merge(repo.root, repo.dev, repo.main, repo.dev)
        point_main(repo.root, release)
        _merge(repo.root, repo.dev, repo.dev, release)
        assert owed.landed(repo.root) in (repo.dev, release)

    def test_a_hotfix_s_resync_holds_files_main_alone_took(self, repo):
        """A hotfix landed in ``main`` after a release, brought back into a ``dev`` nothing has
        landed in since: ``main``'s queue passed those files, and ``dev`` never held them."""
        release = _merge(repo.root, repo.dev, repo.main, repo.dev)
        point_dev(repo.root, _merge(repo.root, repo.dev, repo.dev, release))
        hotfix = _card(repo.root, release, "a hotfix", {"fix.py": "1\n"})
        point_main(repo.root, hotfix)
        _merge(repo.root, hotfix, run(repo.root, "rev-parse", tracking(DEV)), hotfix)
        assert owed.landed(repo.root) == hotfix

    def test_a_resync_into_a_dev_that_moved_on_is_known(self, repo):
        """A card landed in ``dev`` during the release: the merge holds ``dev``'s newest
        files, which its queue passed with that card."""
        release = _merge(repo.root, repo.dev, repo.main, repo.dev)
        newer = _card(repo.root, repo.dev, "three", {"app.py": "4\n"})
        point_main(repo.root, release)
        point_dev(repo.root, newer)
        _merge(repo.root, newer, newer, release)
        assert owed.landed(repo.root) == newer


class TestAnyOtherCommitIsNotTakenForALandedOne:
    """Each way the proof fails leaves every job owed."""

    def test_new_files_are_not_known(self, repo):
        """A card's merge, and a release merged with a hotfix ``dev`` lacks, hold files no
        branch has taken."""
        _card(repo.root, repo.dev, "three", {"app.py": "4\n"})
        assert owed.landed(repo.root) is None
        hotfix = _card(repo.root, repo.main, "a hotfix", {"fix.py": "1\n"})
        point_main(repo.root, hotfix)
        both = commit_files(repo.root, repo.dev, "both", {"fix.py": "1\n"})
        _merge(repo.root, both, hotfix, repo.dev)
        assert owed.landed(repo.root) is None

    def test_the_files_of_a_card_still_in_the_queue_are_not_known(self, repo):
        """A resync queued behind a card: its group is built on the card's, which no branch
        holds until it lands, and which may yet fail.  Once it has landed, they are."""
        release = _merge(repo.root, repo.dev, repo.main, repo.dev)
        point_main(repo.root, release)
        queued = _card(repo.root, repo.dev, "three", {"app.py": "4\n"})
        _merge(repo.root, queued, queued, release)
        assert owed.landed(repo.root) is None
        point_dev(repo.root, queued)
        assert owed.landed(repo.root) == queued

    def test_the_files_of_an_older_landed_commit_are_not_known(self, repo):
        """A card that undoes the newest one holds the files ``dev`` held before it, which
        passed beside an older ``dev``: ``tests-lint`` compares them with today's."""
        branch = commit_files(repo.root, repo.dev, "undo", {"app.py": "2\n"})
        _merge(repo.root, branch, repo.dev, branch)
        assert _files(repo.root, "HEAD") == _files(repo.root, repo.older)
        assert owed.landed(repo.root) is None

    def test_a_card_s_own_commit_is_not_a_landed_one(self, repo):
        """A card's merge whose files are its branch's: the commit holding them is in
        ``dev``'s history once it lands, but never on its own line, and no queue ran on it."""
        card = commit_files(repo.root, repo.dev, "three", {"app.py": "4\n"})
        landed = _merge(repo.root, card, repo.dev, card)
        point_dev(repo.root, landed)
        run(repo.root, "checkout", "--quiet", "--detach", card)
        again = _merge(repo.root, card, repo.main, card)
        assert _files(repo.root, again) == _files(repo.root, landed)
        assert owed.landed(repo.root) is None

    def test_the_commit_judged_is_no_proof_of_itself(self, repo):
        """``HEAD`` on ``dev``'s own line, new files and all, proves nothing by being there:
        the walk starts at its parents."""
        point_dev(repo.root, _card(repo.root, repo.dev, "three", {"app.py": "4\n"}))
        assert owed.landed(repo.root) is None


class TestWhatEachRunOwes:
    """The event and the branch a pull request merges into choose the answer."""

    @pytest.mark.parametrize("base", ["dev", "main"])
    def test_a_pull_request_into_a_queue_s_branch_leaves_the_slow_jobs_to_it(self, repo, base):
        """Whatever files it holds."""
        assert owed.owed(repo.root, "pull_request", base) == (
            "queued", f"{base}'s merge queue runs the rest on the merge that lands")

    @pytest.mark.parametrize("base", ["card/1", "origin/dev", "development", ""])
    def test_a_pull_request_into_any_other_branch_owes_everything(self, repo, base):
        """No queue will ever run on it, even where its files have landed."""
        _merge(repo.root, repo.dev, repo.main, repo.dev)
        assert owed.owed(repo.root, "pull_request", base) == (
            "everything",
            "it is neither a pull request into dev or main nor a queue group of landed files")

    def test_a_queue_group_owes_everything_until_its_files_have_landed(self, repo):
        """A release's group, then a card's."""
        _merge(repo.root, repo.dev, repo.main, repo.dev)
        assert owed.owed(repo.root, "merge_group", "") == (
            "landed", f"{repo.dev} holds exactly these files, and a merge queue passed it")
        _card(repo.root, repo.dev, "three", {"app.py": "4\n"})
        assert owed.owed(repo.root, "merge_group", "")[0] == "everything"

    @pytest.mark.parametrize("event", ["push", "workflow_dispatch", ""])
    def test_any_other_event_owes_everything(self, repo, event):
        """Even on files that have landed, and with a queue's branch named."""
        _merge(repo.root, repo.dev, repo.main, repo.dev)
        assert owed.owed(repo.root, event, "dev")[0] == "everything"


class TestTheCommandLine:
    """What ``ci.yml``'s first job runs, its standard output the job's outputs."""

    def test_the_answer_alone_goes_to_the_outputs(self, repo, capsys):
        """One ``name=value`` line on stdout, the reason on stderr."""
        assert owed.main(["pull_request", "dev"], repo.root) == 0
        assert capsys.readouterr() == (
            "suite=queued\n",
            "queued: dev's merge queue runs the rest on the merge that lands\n")

    def test_git_that_cannot_be_read_exits_one_with_no_answer(self, repo, capsys):
        """A checkout with no ``dev`` in it: the job fails, so the check is red, rather than
        guess."""
        run(repo.root, "update-ref", "-d", tracking(DEV))
        assert owed.main(["merge_group", ""], repo.root) == 1
        out, err = capsys.readouterr()
        assert out == ""
        assert err.startswith("what this run owes could not be read from git: git rev-list ")


def test_ci_s_first_job_asks_the_module_and_hands_its_answer_on(tmp_path):
    """``ci.yml``'s ``owed`` job, whose output every slow job's condition and the verdict
    read: exactly its three steps and keys, with the token it is given by default.  The
    question names the run's event and the branch its pull request merges into, by the
    fields each event carries; its step is RUN here over a stand-in ``python``, whose
    standard output alone reaches the job's outputs and whose failure fails the step."""
    job = _jobs()["owed"]
    assert set(job) == {"runs-on", "timeout-minutes", "outputs", "steps"}
    assert job["outputs"] == {"suite": "${{ steps.owed.outputs.suite }}"}
    ask = {
        "name": "What this run owes", "id": "owed",
        "env": {"EVENT_NAME": "${{ github.event_name }}",
                "BASE": "${{ github.event.pull_request.base.ref || '' }}"},
        "run": 'python -m tools.ci.owed "${EVENT_NAME}" "${BASE}" >> "${GITHUB_OUTPUT}"',
    }
    assert job["steps"] == [
        {"name": CHECKOUT_STEP, "uses": CHECKOUT},
        {"name": INSTALL_STEP, "uses": INSTALL_LOCK, "with": {"install": "python"}},
        ask,
    ]
    python = tmp_path / "python"
    python.write_text('#!/bin/sh\necho "suite=$*"\necho why >&2\nexit "${CODE}"\n',
                      encoding="utf-8")
    python.chmod(0o755)
    for code in (0, 1):
        outputs = tmp_path / f"outputs {code}"
        ran = _run_step(ask["run"], {
            "PATH": f"{tmp_path}:/usr/bin:/bin", "EVENT_NAME": "merge_group", "BASE": "",
            "GITHUB_OUTPUT": str(outputs), "CODE": str(code)})
        assert (ran.returncode, ran.stdout, ran.stderr) == (code, "", "why\n")
        assert outputs.read_text(encoding="utf-8") == (
            "suite=-m tools.ci.owed merge_group \n")
