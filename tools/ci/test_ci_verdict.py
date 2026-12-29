"""Controls for ``ci_verdict``: the ``lint-and-test`` check fails closed.

The ``needs`` shapes below are the real ones.  Captured on the hosted runner
2026-09-22 (run 35813806288, a throwaway probe workflow): a matrix job with
one failing leg of three reports ``"failure"`` for the whole job, a job whose
dependency failed reports ``"skipped"``, and a job skipped by its own ``if:``
reports ``"skipped"`` too -- which is why ``skipped`` passes only for a job the
run's answer leaves out (step#7592), and is red for every other.  Every
entry carries ``result`` and ``outputs``.
"""
from __future__ import annotations

import io
import json

import pytest

from tools.ci import ci_verdict

#: Every job the verdict grades.
JOBS = ("owed", "landing", "tools", "tax-law", "lint", "tests-lint", "test", "rehearsal", "image")
#: Each kind of run: the answer of its ``owed`` job, its event and the jobs it leaves out.
RUNS = {
    "a card's queue group": ("everything", "merge_group", ()),
    "a pull request into a branch with no queue": ("everything", "pull_request", ()),
    "a pull request into dev or main": (
        "queued", "pull_request", ("tools", "lint", "tests-lint", "test", "rehearsal", "image")),
    "a release's queue group": (
        "landed", "merge_group", ("tools", "lint", "tests-lint", "test", "rehearsal")),
}


def _needs(run: str = "a card's queue group", **results: str) -> dict:
    """The ``needs`` context of one of :data:`RUNS`: each job it leaves out skipped and every
    other succeeded, unless overridden.

    Args:
        run: The kind of run.
        **results: ``job_id=result`` overrides; an underscore stands for the
            hyphen (``tax_law`` names the ``tax-law`` job).
    """
    answer, _, left_out = RUNS[run]
    needs = {job: {"result": "skipped" if job in left_out else "success", "outputs": {}}
             for job in JOBS}
    needs["owed"]["outputs"] = {"suite": answer}
    for job, result in results.items():
        needs[job.replace("_", "-")]["result"] = result
    return needs


class TestARunIsGreenOnlyWhenExactlyTheJobsItOwesPassed:
    """Each job owed must have succeeded, and each other must have been skipped."""

    @pytest.mark.parametrize("run", RUNS)
    def test_each_kind_of_run_has_one_green_shape(self, run):
        """The jobs it owes succeeded, and the rest were skipped."""
        assert not ci_verdict.verdict(_needs(run), RUNS[run][1])

    @pytest.mark.parametrize("job", JOBS)
    @pytest.mark.parametrize("run", RUNS)
    def test_any_other_result_of_any_job_is_red(self, run, job):
        """A failed or cancelled job turns every run red.  So does one SKIPPED that the run
        owes: ``test`` skipped is the case this module exists for, since a shard's job
        skipped because a dependency failed would otherwise read as a pass.  And so does
        one that SUCCEEDED where the run leaves it out: the workflow and the verdict then
        disagree on what the run was."""
        _, event, left_out = RUNS[run]
        must = "skipped" if job in left_out else "success"
        for result in {"failure", "cancelled", "skipped", "success"} - {must}:
            needs = _needs(run, **{job.replace("-", "_"): result})
            assert ci_verdict.verdict(needs, event) == [
                f"{job}: {result!r}, where it must be {must!r}"]


class TestAnAnswerIsTakenOnlyFromTheRunThatMayGiveIt:
    """A run whose answer cannot be right owes every job."""

    @pytest.mark.parametrize(("run", "event"), [
        ("a pull request into dev or main", "merge_group"),
        ("a pull request into dev or main", "push"),
        ("a release's queue group", "pull_request"),
        ("a release's queue group", "push"),
    ])
    def test_an_answer_leaving_jobs_out_is_red_on_any_other_event(self, run, event):
        """``queued`` on the queue's own run would land a change no suite ever ran on: the
        verdict checks it, whatever the ``owed`` job said."""
        answer, _, left_out = RUNS[run]
        assert ci_verdict.verdict(_needs(run), event) == [
            f"owed: {answer!r} is no answer for {event!r}, so every job is owed",
            *(f"{job}: 'skipped', where it must be 'success'" for job in left_out)]

    @pytest.mark.parametrize("answer", ["", "Everything", "none"])
    def test_an_answer_that_is_none_of_the_three_is_red(self, answer):
        """Even where every job succeeded."""
        needs = _needs()
        needs["owed"]["outputs"] = {"suite": answer}
        assert ci_verdict.verdict(needs, "merge_group") == [
            f"owed: {answer!r} is no answer for 'merge_group', so every job is owed"]

    def test_a_first_job_that_failed_is_red_for_every_job_it_let_skip(self):
        """Git that could not be read: ``owed`` failed and gave no output, and GitHub skipped
        each job that needs it."""
        slow = ("tools", "lint", "tests_lint", "test", "rehearsal", "image")
        needs = _needs(owed="failure", **dict.fromkeys(slow, "skipped"))
        needs["owed"]["outputs"] = {}
        assert ci_verdict.verdict(needs, "merge_group") == [
            "owed: None is no answer for 'merge_group', so every job is owed",
            "owed: 'failure', where it must be 'success'",
            "tools: 'skipped', where it must be 'success'",
            "lint: 'skipped', where it must be 'success'",
            "tests-lint: 'skipped', where it must be 'success'",
            "test: 'skipped', where it must be 'success'",
            "rehearsal: 'skipped', where it must be 'success'",
            "image: 'skipped', where it must be 'success'",
        ]


class TestTheVerdictKnowsExactlyWhatItGrades:
    """An unknown job or a missing one is red: nothing is graded by default."""

    def test_a_job_the_verdict_does_not_name_is_red(self):
        """A grader added to ``needs`` without a rule here is refused."""
        needs = {**_needs(), "benchmarks": {"result": "success", "outputs": {}}}
        assert ci_verdict.verdict(needs, "merge_group") == [
            "benchmarks: a job this verdict does not know how to grade",
        ]

    @pytest.mark.parametrize("job", JOBS[1:])
    def test_a_named_job_missing_from_needs_is_red(self, job):
        """Dropping a grader from ``needs`` cannot quietly stop grading it."""
        needs = _needs()
        del needs[job]
        assert ci_verdict.verdict(needs, "merge_group") == [
            f"{job}: absent from needs, so it was never graded"]

    def test_the_first_job_missing_from_needs_is_red_twice(self):
        """Without ``owed`` there is no answer either."""
        needs = _needs()
        del needs["owed"]
        assert ci_verdict.verdict(needs, "merge_group") == [
            "owed: None is no answer for 'merge_group', so every job is owed",
            "owed: absent from needs, so it was never graded"]


class TestTheCommandLine:
    """What ``ci.yml``'s aggregate job actually runs."""

    @staticmethod
    def _run(monkeypatch, needs: dict, event: str) -> int:
        """The command on ``needs`` as JSON on stdin and ``event`` as its one argument; its
        exit status."""
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(needs)))
        monkeypatch.setattr("sys.argv", ["ci_verdict", event])
        return ci_verdict.main()

    def test_green_exits_zero_and_says_so(self, monkeypatch, capsys):
        """The real JSON shape on stdin; exit 0 and a GREEN line."""
        assert self._run(monkeypatch, _needs("a pull request into dev or main"),
                         "pull_request") == 0
        out = capsys.readouterr().out
        assert out.splitlines()[-1] == "lint-and-test: GREEN"
        assert "landing: success" in out and "test: skipped" in out

    def test_red_exits_one_and_names_the_defect(self, monkeypatch, capsys):
        """A failed shard: exit 1, the job named, RED last."""
        assert self._run(monkeypatch, _needs(test="failure"), "merge_group") == 1
        out = capsys.readouterr().out.splitlines()
        assert "RED -- test: 'failure', where it must be 'success'" in out
        assert out[-1] == "lint-and-test: RED"
