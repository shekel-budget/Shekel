"""Controls for the two scheduled checks, ``calendar-sweep.yml`` and ``tax-law.yml``: a hang in
either fails, so it is told (ruling#5416, ruling#5417).

On the Gitea on this project's computer a scheduled run of either is told to the plan tracker
from that computer (:mod:`tools.update.scheduled_alert`), which tells a run in which a job
failed, never one cancelled.  A step cut off by its own ``timeout-minutes`` ends ``failure``; a
job cut off by its own ends ``cancelled`` (measured on Gitea 28.4.0, 2026-12-21).  So, as in
``updates.yml`` (ruling#2761), every step carries a limit of its own, and each job's is longer
than all its steps' together (:func:`tools.ci.test_updates_workflow.steps_bound`): a hang ends
the step it is in, and the run fails.  How long each limit is, sized from the checks' runs on
both hosts (task#5147), is not graded here.
"""
from __future__ import annotations

from tools.ci.test_ci_workflow import _is_a_limit, _workflows
from tools.ci.test_updates_workflow import steps_bound
from tools.update.scheduled_alert import CHECKS


class TestAHangInAScheduledCheckFails:
    """Every job and step of each check :data:`tools.update.scheduled_alert.CHECKS` reads
    carries a limit, its job's the longer."""

    def test_the_checks_told_are_the_scheduled_workflows(self):
        """The checks the alert reads are exactly the workflows that run on a schedule and
        hold no alert job of their own (``updates.yml`` and ``docker-publish.yml`` tell their
        own, through ``main``'s environment on GitHub), so no scheduled check goes untold."""
        workflows = _workflows()
        scheduled = {name for name, workflow in workflows.items()
                     if "schedule" in workflow.get(True, workflow.get("on"))}
        assert set(CHECKS) == scheduled - {"updates.yml", "docker-publish.yml"}

    def test_each_step_s_limit_cuts_it_off_before_its_job_s_limit_could(self):
        """Each job's limit is :func:`steps_bound` of steps that each carry one (a whole
        number of minutes, :func:`tools.ci.test_ci_workflow._is_a_limit`)."""
        workflows = _workflows()
        for name in CHECKS:
            for job_name, job in workflows[name]["jobs"].items():
                limits = [step.get("timeout-minutes") for step in job["steps"]]
                assert all(_is_a_limit(limit) for limit in limits), (name, job_name, limits)
                limit = job.get("timeout-minutes")
                assert _is_a_limit(limit), (name, job_name, limit)
                assert limit == steps_bound(job), (name, job_name, limit, limits)

    def test_no_job_or_step_may_fail_without_failing(self):
        """``continue-on-error`` would leave a job green after a step cut off by its own
        limit, so the run would be told as passed (ruling#5417)."""
        workflows = _workflows()
        for name in CHECKS:
            for job_name, job in workflows[name]["jobs"].items():
                assert "continue-on-error" not in job, (name, job_name)
                for step in job["steps"]:
                    assert "continue-on-error" not in step, (name, job_name, step["name"])
