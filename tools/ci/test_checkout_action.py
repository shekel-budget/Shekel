"""Controls for ``.github/actions/checkout``, the commit a job judges (ruling#5131): its steps
read, its merge step RUN on throwaway repositories, and its callers.

What each forge hands a pull request's jobs was measured 2026-12-21 on GitHub and on Gitea
28.4.0 (the action's header): GitHub a merge it made, with an event whose ``base.sha`` is the
base's tip when the pull request was opened; Gitea the head, with one whose ``base.sha`` is the
tip at the event.  :func:`_given` stands up both.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from tools.ci import arcs
from tools.ci.scratch import commit_files, repository, run
from tools.ci.test_ci_workflow import CHECKOUT, CHECKOUT_STEP, _is_a_limit, _run_step, _workflows
from tools.update.scheduled_alert import CHECKS

#: The file that defines the action.
ACTION_FILE = arcs.REPO / ".github/actions/checkout/action.yml"
#: The workflows whose every job starts with it: the ones both forges run on their own
#: machines.  The release's and the updates' check out as they did.
CALLERS = ("calendar-sweep.yml", "ci.yml", "tax-law.yml")
#: The action's two steps.
GIVEN = "The commit the run is of, with the whole history"
MERGE = "A pull request's merge with its base"


def _action_steps() -> dict[str, dict]:
    """The action's steps, keyed by name."""
    action = yaml.safe_load(ACTION_FILE.read_text(encoding="utf-8"))
    return {step["name"]: step for step in action["runs"]["steps"]}


@dataclass(frozen=True)
class _Pull:
    """A pull request in the repository at ``root``: ``opened``, its base's tip when it was
    opened; ``base``, that branch's tip now; and ``head``, its own."""

    root: Path
    opened: str
    base: str
    head: str


@pytest.fixture(name="pull")
def _pull(tmp_path: Path) -> _Pull:
    """A pull request whose base moved after it was opened, each side changing a file of its
    own and one line of a file they share, far from the other's."""
    root = repository(tmp_path)
    lines = [f"line {at}" for at in range(20)]
    opened = commit_files(root, _first(root), "opened on", {"shared": "\n".join(lines) + "\n"})
    head = commit_files(root, opened, "the head", {
        "head": "1\n", "shared": "\n".join(["of the head", *lines[1:]]) + "\n"})
    base = commit_files(root, opened, "the base moves", {
        "base": "1\n", "shared": "\n".join([*lines[:-1], "of the base"]) + "\n"})
    return _Pull(root, opened, base, head)


def _first(root: Path) -> str:
    """A first commit of no file in ``root``; its sha."""
    tree = run(root, "hash-object", "-w", "-t", "tree", "/dev/null")
    return run(root, "commit-tree", tree, "-m", "first")


def _given(pull: _Pull, forge: str) -> tuple[str, str]:
    """The commit ``forge`` hands ``pull``'s jobs, and the ``base.sha`` of its event."""
    if forge == "Gitea":
        return pull.head, pull.base
    run(pull.root, "checkout", "--quiet", "--detach", pull.base)
    run(pull.root, "merge", "--quiet", "--no-ff", "-m", "GitHub's own", pull.head)
    return run(pull.root, "rev-parse", "HEAD"), pull.opened


def _merge(root: Path, given: str, head: str, event_base: str) -> subprocess.CompletedProcess:
    """RUN the merge step in ``root``, checked out at ``given``, for an event naming ``head``
    and ``event_base``, with the step's own environment."""
    run(root, "checkout", "--quiet", "--detach", given)
    step = _action_steps()[MERGE]
    return _run_step(step["run"], {**step["env"], "HEAD": head, "EVENT_BASE": event_base},
                     cwd=root)


def _parents(root: Path) -> list[str]:
    """The parents of the commit ``root`` is checked out at."""
    return run(root, "show", "--no-patch", "--format=%P", "HEAD").split()


class TestTheActionsSteps:
    """The action's two steps, read."""

    def test_it_takes_no_input_and_hands_on_nothing(self):
        """No input and no output: a job cannot ask it for another commit, or a part of the
        history."""
        action = yaml.safe_load(ACTION_FILE.read_text(encoding="utf-8"))
        assert set(action) == {"name", "description", "runs"}
        assert action["runs"]["using"] == "composite"
        assert list(_action_steps()) == [GIVEN, MERGE]

    def test_the_first_step_checks_out_the_run_s_commit_with_all_history(self):
        """The pinned action, on every event, at its default ref, the commit the run is of;
        the whole history; and the job's token left in no file."""
        step = _action_steps()[GIVEN]
        assert set(step) == {"name", "uses", "with"}
        assert re.fullmatch(r"actions/checkout@[0-9a-f]{40}", step["uses"])
        assert step["with"] == {"fetch-depth": 0, "persist-credentials": False}

    def test_the_merge_step_runs_on_a_pull_request_alone(self):
        """On a pull request's event and no other, handed the event's two commits and an
        author, a committer and dates that no job can differ in; and no secret or token."""
        step = _action_steps()[MERGE]
        assert set(step) == {"name", "if", "shell", "env", "run"}
        assert step["if"] == "github.event_name == 'pull_request'"
        assert step["shell"] == "bash"
        who = {f"GIT_{role}_{what}": value for role in ("AUTHOR", "COMMITTER") for what, value in
               (("NAME", "Shekel CI"), ("EMAIL", "ci@shekel.invalid"),
                ("DATE", "2000-01-01T00:00:00Z"))}
        assert step["env"] == {"HEAD": "${{ github.event.pull_request.head.sha }}",
                               "EVENT_BASE": "${{ github.event.pull_request.base.sha }}", **who}
        text = yaml.safe_dump(step)
        assert not re.search(r"\bsecrets\b|\btoken\b|GITHUB_ENV|GITHUB_PATH", text)


class TestTheMergeAJobMakes:
    """The merge step, RUN as each forge hands it its commit."""

    @pytest.mark.parametrize("forge", ["GitHub", "Gitea"])
    def test_it_merges_the_head_into_the_base_s_tip_at_the_event(self, pull, forge):
        """Checked out clean at a merge whose parents are the base's tip and the head, in that
        order, holding both sides' changes: on GitHub too, whose event names the tip the pull
        request was opened on."""
        given, event_base = _given(pull, forge)
        result = _merge(pull.root, given, pull.head, event_base)
        assert result.returncode == 0, result.stderr
        assert _parents(pull.root) == [pull.base, pull.head]
        shared = (pull.root / "shared").read_text(encoding="utf-8").splitlines()
        assert (shared[0], shared[-1]) == ("of the head", "of the base")
        assert (pull.root / "head").exists() and (pull.root / "base").exists()
        assert run(pull.root, "status", "--porcelain") == ""
        assert run(pull.root, "rev-parse", "HEAD") in result.stdout

    def test_every_job_makes_the_one_commit(self, pull, tmp_path):
        """One sha from two clones, one of whose git names another user: the commit depends
        on its parents alone, so GitHub's jobs and Gitea's make the same one too."""
        made = set()
        for at, forge in enumerate(("GitHub", "Gitea", "Gitea")):
            given, event_base = _given(pull, forge)
            clone = tmp_path / f"job-{at}"
            run(tmp_path, "clone", "--quiet", "--no-checkout", str(pull.root), str(clone))
            run(clone, "fetch", "--quiet", "origin", given, pull.base, pull.head)
            run(clone, "config", "user.name", f"job {at}")
            result = _merge(clone, given, pull.head, event_base)
            assert result.returncode == 0, result.stderr
            made.add(run(clone, "rev-parse", "HEAD"))
        assert len(made) == 1

    @pytest.mark.parametrize("forge", ["GitHub", "Gitea"])
    def test_a_head_that_took_its_base_in_is_merged_all_the_same(self, pull, forge):
        """A branch that merged its base in could be fast-forwarded to, which ``git merge``
        does unless told not to: the commit is still a merge of the two, which is what the
        landing check judges, and its tree is the head's."""
        run(pull.root, "checkout", "--quiet", "--detach", pull.head)
        run(pull.root, "merge", "--quiet", "--no-ff", "-m", "takes the base in", pull.base)
        ahead = _Pull(pull.root, pull.opened, pull.base, run(pull.root, "rev-parse", "HEAD"))
        given, event_base = _given(ahead, forge)
        result = _merge(ahead.root, given, ahead.head, event_base)
        assert result.returncode == 0, result.stderr
        assert _parents(ahead.root) == [ahead.base, ahead.head]
        assert run(ahead.root, "rev-parse", "HEAD^{tree}") == run(
            ahead.root, "rev-parse", f"{ahead.head}^{{tree}}")

    def test_a_conflict_fails_the_job_and_names_the_file(self, pull):
        """A head and a base that change one line apart: the step fails, saying which files
        and what to do, and the checkout is left where it was, no merge made.  (GitHub starts
        no job for such a pull request, having no merge to hand it.)"""
        base = commit_files(pull.root, pull.base, "the same line", {"shared": "of the base\n"})
        result = _merge(pull.root, pull.head, pull.head, base)
        assert result.returncode == 1
        assert f"{pull.head} conflicts with its base {base}" in result.stderr
        assert "CONFLICT (content): Merge conflict in shared" in result.stderr
        assert run(pull.root, "rev-parse", "HEAD") == pull.head

    def test_a_commit_that_is_neither_the_head_nor_its_merge_is_refused(self, pull):
        """The base cannot be told from the commit the run is of: the base's own tip, a merge
        of another head, and a merge the head is the FIRST parent of are each refused."""
        other = commit_files(pull.root, pull.opened, "another head", {"other": "1\n"})
        for given in (pull.base,
                      _given(_Pull(pull.root, pull.opened, pull.base, other), "GitHub")[0],
                      _given(_Pull(pull.root, pull.opened, pull.head, pull.base), "GitHub")[0]):
            result = _merge(pull.root, given, pull.head, pull.base)
            assert result.returncode == 1, given
            assert "neither the pull request's head" in result.stderr, given
            assert run(pull.root, "rev-parse", "HEAD") == given

    def test_a_base_that_cannot_be_read_is_no_conflict(self, pull):
        """An event naming no base, and one naming a commit the checkout does not hold, fail
        the step without calling it a conflict to settle."""
        for event_base, why in (("", "the event names no base"),
                                ("f" * 40, "git could not merge")):
            result = _merge(pull.root, pull.head, pull.head, event_base)
            assert result.returncode != 0, event_base
            assert why in result.stderr and "conflicts with" not in result.stderr, event_base
            assert run(pull.root, "rev-parse", "HEAD") == pull.head


class TestEveryJobStartsWithIt:
    """The action's callers: a job that judged another commit would grade another tree."""

    def test_every_job_of_the_three_workflows_checks_out_through_it_first(self):
        """Each job's first step, under one name, with nothing beside the call but, in the two
        scheduled checks (:data:`tools.update.scheduled_alert.CHECKS`), the time limit their
        every step carries (ruling#5417), and no other checkout in the job; no other workflow
        calls it."""
        for name, workflow in _workflows().items():
            for job_name, job in workflow["jobs"].items():
                where = [at for at, step in enumerate(job["steps"])
                         if "checkout" in step.get("uses", "")]
                if name in CALLERS:
                    assert where == [0], (name, job_name)
                    first = dict(job["steps"][0])
                    if name in CHECKS:
                        assert _is_a_limit(first.pop("timeout-minutes", None)), (name, job_name)
                    assert first == {"name": CHECKOUT_STEP, "uses": CHECKOUT}, (name, job_name)
                else:
                    assert CHECKOUT not in [job["steps"][at]["uses"] for at in where], (
                        name, job_name)
