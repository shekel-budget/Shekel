"""Controls for ``ci.yml``'s wiring to the CI modules: every grader is judged, nothing fails green.

Each set of files is graded in full once, by the merge queue (step#7592): the first job,
``owed``, says which jobs a run leaves out, each job's own condition says the same, and the
``lint-and-test`` aggregate judges every job through ``ci_verdict``, red unless exactly the
jobs the run owes passed.  No condition reads which files a change touches (ruling
``balance:R-BAL399``).  (Expressed over jobs since ``bank_import:X-gy`` split the single
job, the developer confirming the change under rule 5, 2026-09-22.)  Two events trigger the
workflow, a pull request and the merge queue's ``merge_group``.
Since M2 the ``landing`` job judges the ship markers the merge it checked out
writes, for the one pull request its event names, which it reads through the
job's own token (ruling balance:R-BAL359).  Since step 9.1 (card step#4279) it
asks the plan tracker's ``/ci/landing`` door for rule 7 with three secrets of
its own, in place of the GitHub tracker's token L9d minted (ruling
balance:R-BAL311).
"""
from __future__ import annotations

import re
import subprocess
import time
import tomllib
from pathlib import Path

import yaml

from tools.ci import ci_verdict, owed, repo_root
from tools.quill import landing
from tools.update import workflow_audit


# ---------------------------------------------------------------- the wiring


#: The tax-law job's one grading step (ruling salary:R-SAL74).
TAX_LAW_STEP = "Is next year's tax law in? (refuses from December 1)"

#: The rehearsal job's one grading step.
REHEARSAL_STEP = "Run the rehearsal kit's cluster tests"

#: The step conditions a graded job may carry, each for its own reason.  A step
#: skipped by its own ``if:`` leaves its job ``success``, so ``ci_verdict`` would
#: read a skipped GRADER as green: every other step in a graded job runs
#: unconditionally.  The serial benchmarks run on one shard.
STEP_CONDITIONS = {
    ("test", "Run audit-trigger benchmarks (serial)"): "strategy.job-index == 0",
}

#: The jobs whose every step grades: the nine ``lint-and-test`` needs, and the
#: aggregate itself.
GRADED_JOBS = ("owed", "landing", "tools", "tax-law", "lint", "tests-lint", "test", "rehearsal",
               "image", "lint-and-test")

#: The tools job's one grading step.
TOOLS_STEP = "Lint and test every tools package"

#: GitHub's ``timeout-minutes`` for a job that names none, and the most a job on a
#: GitHub-hosted runner may run.
GITHUB_DEFAULT_TIMEOUT_MINUTES = 360

#: The checkout action, the first step of every job that judges a change or runs on a schedule
#: here (ruling#5131; :mod:`tools.ci.test_checkout_action`), by the ``$/`` form
#: :data:`INSTALL_LOCK` is called by.
CHECKOUT = "$/.github/actions/checkout"
#: The step that calls it, named alike in every job.
CHECKOUT_STEP = "Checkout code"

#: The install action every job that runs Python calls, by the ``$/`` form GitHub loads from
#: the workflow's own commit (ruling#2375).
INSTALL_LOCK = "$/.github/actions/install-lock"
#: The step that calls it, named alike in every job.
INSTALL_STEP = "Install the lock"

#: The action that puts what the suite runs beside the lock on PATH (finding#5643), which every
#: job running the suite calls before it, by the same form.
SUITE_TOOLS = "$/.github/actions/suite-tools"
#: How a step runs the suite: the wrapper, at a line's start (ruling R-BI40).
SUITE_RUN = "./scripts/test.sh "

#: What each job installs from the lock: every job but the release's build of the app image,
#: which runs no Python on the runner, and the update alerts (:data:`RUNNER_PYTHON`), which
#: install nothing so a failed install cannot stop them (task#2481).  None restores a cache, as
#: no workflow does (ruling#2471).
INSTALLS = {
    ("ci.yml", "owed"): {"install": "python"},
    ("ci.yml", "landing"): {"install": "landing"},
    ("ci.yml", "tools"): {"install": "all"},
    ("ci.yml", "tax-law"): {"install": "runtime"},
    ("ci.yml", "lint"): {"install": "all"},
    ("ci.yml", "tests-lint"): {"install": "all"},
    ("ci.yml", "test"): {"install": "all"},
    ("ci.yml", "rehearsal"): {"install": "all"},
    ("ci.yml", "image"): {"install": "python"},
    ("ci.yml", "lint-and-test"): {"install": "python"},
    ("ci.yml", "polyglot-lint"): {"install": "all"},
    ("calendar-sweep.yml", "sweep"): {"install": "all"},
    ("tax-law.yml", "watch"): {"install": "runtime"},
    ("docker-publish.yml", "tax-law"): {"install": "runtime"},
    ("updates.yml", "refresh"): {"install": "landing"},
    ("updates.yml", "publish"): {"install": "landing"},
    ("updates.yml", "queue"): {"install": "landing"},
    ("updates.yml", "due"): {"install": "landing"},
}

#: The triggers under which a step's PATH write lets a pull request's code run with the
#: base's authority (zizmor's github-env audit): no workflow calling the install action may
#: run on one (ruling#2376).
DANGEROUS_TRIGGERS = frozenset({"pull_request_target", "workflow_run"})

#: The jobs that run Python with no install, so the runner's own: the update alerts, the
#: dependency update's and the weekly rebuild's (ruling#3724), each of which installs
#: nothing so a failed install cannot stop it, and runs on the standard library alone
#: (task#2481);
#: :class:`tools.ci.test_updates_workflow.TestTheUpdateWorkflowKeepsItsKeyFromPackageCode` and
#: :class:`tools.ci.test_release_image_workflow.TestTheWeeklyRebuild` hold their ``run`` lines.
RUNNER_PYTHON = frozenset({("updates.yml", "alert"), ("docker-publish.yml", "alert")})

#: Where a step's shell starts a command, as the checks below read it: a line's start, after
#: ``;``, ``&``, ``|``, ``(`` or a backtick (so ``&&``, ``||`` and ``$(`` too), a ``-c``
#: string's start, or after a word that runs the next (``if``, ``elif``, ``then``, ``do``,
#: ``else``, ``while``, ``until``, ``{``, ``!``, ``exec``, ``env``, ``sudo``, ``xargs``,
#: ``time``, ``command``, ``nohup``) and the options that follow it, the command's variable
#: assignments skipped.  A command started any other way (``timeout 5 uv``, a ``case`` arm,
#: a function, an option's argument such as ``sudo -u root``, a script that runs one) is
#: not read.
COMMAND = (r"(?:^|[;&|(`]|-c\s+[\"']|(?<![\w-])(?:if|elif|then|do|else|while|until|\{|!|exec"
           r"|env|sudo|xargs|time|command|nohup)\s+(?:-\S+\s+)*)\s*(?:\w+=\S*\s+)*")
#: Python run as a command (:data:`COMMAND`): ``python``, ``python3`` or ``python3.N`` (a
#: free-threaded ``t`` build too), by name or by path, or a ``.py`` file.
PYTHON_COMMAND = re.compile(
    rf"{COMMAND}(?:(?:\S*/)?python(?:3(?:\.\d+t?)?)?|\S*\.py)(?![\w.-])", re.MULTILINE)
#: Python's ``-m``, alone or the last of a group of one-letter options (``-Im``).
RUN_MODULE = r"(?<![\w-])-[A-Za-z]*m\s*"
#: An installer run as a command (:data:`COMMAND`): ``uv``, ``uvx``, ``pip``, ``pip3[.N]``,
#: ``pip-`` anything (pip-compile) or ``pipx``, by name or by path; or Python's ``-m``
#: (:data:`RUN_MODULE`) with pip, ensurepip, venv or uv, anywhere.
INSTALLER_COMMAND = re.compile(
    rf"{COMMAND}(?:\S*/)?(?:uvx?|pip(?:x|3(?:\.\d+)?)?)(?![\w.])"
    rf"|{RUN_MODULE}(?:pip|ensurepip|venv|uv)\b", re.MULTILINE)


def _jobs() -> dict[str, dict]:
    """Read the jobs out of the live workflow file."""
    text = (repo_root.REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["jobs"]


def _steps(job: str) -> dict[str, dict]:
    """One job's steps, keyed by name."""
    return {step["name"]: step for step in _jobs()[job]["steps"]}


def _run_step(run: str, env: dict[str, str], cwd: Path | None = None,
              ) -> subprocess.CompletedProcess:
    """Run a step's ``run`` text as GitHub runs a ``shell: bash`` step, in ``cwd``.

    ``bash --noprofile --norc -eo pipefail`` is GitHub's invocation for an
    explicit ``shell: bash``, and for every ``run`` step of a composite action,
    which must name its shell; a workflow step with NO ``shell:`` gets ``bash -e``
    instead, which is why the wiring tests require ``shell: bash`` on each
    workflow step this runs.
    """
    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", run],
        env={"PATH": "/usr/bin:/bin", **env}, cwd=cwd,
        capture_output=True, text=True, check=False,
    )


def _workflows() -> dict[str, dict]:
    """Every workflow file, read, by its file name."""
    folder = repo_root.REPO / ".github/workflows"
    return {path.name: yaml.safe_load(path.read_text(encoding="utf-8"))
            for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")])}


def _every_step() -> list[tuple[tuple[str, str | int], dict]]:
    """Each step of every workflow, keyed by the workflow's file name and the job's name, and
    of every action of this repository's, keyed by the action's directory name and the step's
    place in it."""
    found = [((name, job_name), step) for name, workflow in _workflows().items()
             for job_name, job in workflow["jobs"].items() for step in job.get("steps", [])]
    for path in sorted((repo_root.REPO / ".github/actions").glob("*/action.y*ml")):
        steps = yaml.safe_load(path.read_text(encoding="utf-8"))["runs"].get("steps", [])
        found += [((path.parent.name, at), step) for at, step in enumerate(steps)]
    return found


def _is_a_limit(value: object) -> bool:
    """Whether ``value`` is a ``timeout-minutes`` that limits: a whole number of minutes above
    none and under :data:`GITHUB_DEFAULT_TIMEOUT_MINUTES`, as a limit of 360 or more is no
    limit.  ``True`` is an ``int`` to Python but no number of minutes to GitHub."""
    return (isinstance(value, int) and not isinstance(value, bool)
            and 0 < value < GITHUB_DEFAULT_TIMEOUT_MINUTES)


def _path_writers() -> set[str]:
    """The actions of this repository's whose steps write the job's PATH (``GITHUB_PATH``),
    each by the folder it is called by."""
    return {f".github/actions/{path.parent.name}"
            for path in (repo_root.REPO / ".github/actions").glob("*/action.y*ml")
            if "GITHUB_PATH" in path.read_text(encoding="utf-8")}


def _calls_a_path_writer(job: dict, writers: set[str]) -> bool:
    """Whether a job has a step naming one of ``writers`` (:func:`_path_writers`), in any
    form."""
    return any(step.get("uses", "").rstrip("/").endswith(tuple(writers))
               for step in job.get("steps", []))


def _suite_runs_without_tools(workflows: dict[str, dict]) -> list[tuple[str, str]]:
    """The jobs, by ``(workflow, job)``, with a step running the suite (:data:`SUITE_RUN`)
    that no earlier step calling :data:`SUITE_TOOLS` precedes."""
    found = []
    for name, workflow in workflows.items():
        for job_name, job in workflow["jobs"].items():
            tools = False
            for step in job.get("steps", []):
                tools = tools or step.get("uses") == SUITE_TOOLS
                runs = [line.lstrip() for line in _shell(step).splitlines()]
                if not tools and any(line.startswith(SUITE_RUN) for line in runs):
                    found.append((name, job_name))
                    break
    return found


def _shell(step: dict) -> str:
    """A step's ``run`` text, each line a trailing backslash continues joined to the next."""
    return step.get("run", "").replace("\\\n", " ")


def _runs_python(step: dict, default_shell: str) -> bool:
    """Whether a ``run`` step runs Python: its shell, its own or ``default_shell``, naming
    Python as a word (``python``, ``/usr/bin/env python3 {0}``), or :data:`PYTHON_COMMAND`."""
    return "run" in step and bool(
        re.search(r"(?:^|[\s/])python", step.get("shell", default_shell))
        or PYTHON_COMMAND.search(_shell(step)))


def _runner_python(workflows: dict[str, dict]) -> set[tuple[str, str]]:
    """The jobs, by ``(workflow, job)``, with a step that runs Python (:func:`_runs_python`)
    before any install action has run: in a job with none, any step; in one with it, a step
    before it.  A step's shell defaults to its job's ``defaults``, then its workflow's."""
    found = set()
    for name, workflow in workflows.items():
        for job_name, job in workflow["jobs"].items():
            shell = next((place["defaults"]["run"]["shell"] for place in (job, workflow)
                          if "shell" in place.get("defaults", {}).get("run", {})), "")
            for step in job.get("steps", []):
                if "install-lock" in step.get("uses", ""):
                    break
                if _runs_python(step, shell):
                    found.add((name, job_name))
    return found


def _dangerous_callers(workflows: dict[str, dict]) -> list[str]:
    """The workflows that call an action writing the PATH (:func:`_path_writers`) and run on
    a :data:`DANGEROUS_TRIGGERS`.

    PyYAML reads the bare key ``on`` as the boolean True (YAML 1.1); a trigger written
    alone, as a list or as a mapping is a trigger all the same.
    """
    found, writers = [], _path_writers()
    for name, workflow in workflows.items():
        on = workflow.get(True, workflow.get("on"))
        triggers = {on} if isinstance(on, str) else set(on or ())
        if triggers & DANGEROUS_TRIGGERS and any(
                _calls_a_path_writer(job, writers) for job in workflow["jobs"].values()):
            found.append(name)
    return found


class TestTheWorkflowIsWiredToTheAnswer:
    """Claim 4: read ``ci.yml`` and hold every job to what it must run."""

    #: What a job's ``if:`` says, by the answers that leave it out (:data:`owed.SKIPS`).
    CONDITIONS = {
        frozenset({owed.QUEUED, owed.LANDED}): "needs.owed.outputs.suite == 'everything'",
        frozenset({owed.QUEUED}): "needs.owed.outputs.suite != 'queued'",
    }

    def test_each_job_runs_on_exactly_the_answers_that_owe_it(self):
        """A job some answer leaves out waits for ``owed`` and runs on the rest; every other
        job but the aggregate waits for nothing and runs on every event, so the landing and
        tax-law checks and the polyglot linters judge every pull request.  The two spellings
        fail closed: with no answer the ``owed`` job has failed, GitHub skips each job that
        needs it, and the verdict owes every job."""
        assert (owed.EVERYTHING, owed.QUEUED) == ("everything", "queued")
        jobs = _jobs()
        assert frozenset().union(*owed.SKIPS.values()) <= set(jobs)
        for name, job in jobs.items():
            if name == "lint-and-test":
                continue
            left_out = frozenset(answer for answer, skips in owed.SKIPS.items() if name in skips)
            assert job.get("if") == self.CONDITIONS.get(left_out), name
            assert job.get("needs") == ("owed" if left_out else None), name

    def test_every_job_carries_a_time_limit(self):
        """Every job carries a whole ``timeout-minutes`` under GitHub's default
        (ruling#2328; its size, twice the job's longest recorded run, is ruling#2330's, which
        this test does not grade).

        Every job here holds a merge: each grader through the aggregate, and the
        aggregate and the polyglot linters as the required checks.  One with no limit waits
        out GitHub's 360 minutes behind a stalled runner (:func:`_is_a_limit`).
        """
        for name, job in _jobs().items():
            limit = job.get("timeout-minutes")
            assert _is_a_limit(limit), (name, limit)

    def test_the_code_graders_keep_their_steps(self):
        """Both lint jobs, the test job and the rehearsal job each still hold every grading
        step they run."""
        graders = {
            "lint": [
                "Lint with pylint",
                "Lint scripts with pylint",
                "Lint the checkers and the files in no package with pylint",
                "Lint each migration by itself",
                "Lint verification harnesses with pylint",
                "Test the custom pylint checkers",
                "Cross-tree duplicate-code (pylint app/ + scripts/)",
            ],
            "tests-lint": ["Refuse a new lint fault in tests/"],
            "test": [
                "Run tests",
                "Run audit-trigger benchmarks (serial)",
            ],
            "rehearsal": [REHEARSAL_STEP],
        }
        for job, names in graders.items():
            steps = _steps(job)
            for name in names:
                assert name in steps, f"{name!r} is no longer in the {job!r} job"

    def test_this_package_is_linted_and_tested(self):
        """``tools/ci`` holds the verdict this workflow's required check runs, so its own
        floor and tests run in the tools job."""
        run = _steps("tools")[TOOLS_STEP]["run"]
        assert "pylint tools/ci/ --fail-under=10 --fail-on=E,F" in run
        assert "pytest tools/ci -c /dev/null -q" in run

    def test_the_release_tool_is_linted_and_tested(self):
        """``tools/release`` (step X-cx's L9a) holds the same floor in the same step."""
        run = _steps("tools")[TOOLS_STEP]["run"]
        assert "pylint tools/release/ --fail-under=10 --fail-on=E,F" in run
        assert "pytest tools/release -c /dev/null -q" in run

    def test_the_rehearsal_kit_is_linted_and_tested(self):
        """``tools/rehearsal`` (step X-cx's K1) holds the same floor in the same step, and its
        tests run there with the ``cluster`` ones deselected (the K1 leaf-plan ruling, item 3)."""
        run = _steps("tools")[TOOLS_STEP]["run"]
        assert "pylint tools/rehearsal/ --fail-under=10 --fail-on=E,F" in run
        assert 'pytest tools/rehearsal -c /dev/null -q -m "not cluster"' in run

    def test_the_update_tool_is_linted_and_tested(self):
        """``tools/update`` (the Monday lock refresh, ruling#2351) holds the same floor
        in the same step."""
        run = _steps("tools")[TOOLS_STEP]["run"]
        assert "pylint tools/update/ --fail-under=10 --fail-on=E,F" in run
        assert "pytest tools/update -c /dev/null -q" in run

    def test_every_folder_of_the_forge_s_python_is_linted_and_tested(self):
        """Each folder of ``forge/`` holding Python, a program the forge runs on its host
        (``forge/ci-inputs``, step#4458; ``forge/updates``, step#4379;
        ``forge/scheduled-checks``, step#4378), holds the same floor in the same step: one
        added and not named there would be linted and tested nowhere."""
        run = _steps("tools")[TOOLS_STEP]["run"]
        folders = {path.parent.name for path in (repo_root.REPO / "forge").glob("*/*.py")}
        assert "ci-inputs" in folders
        for folder in folders:
            assert f"pylint forge/{folder}/*.py --fail-under=10 --fail-on=E,F" in run, folder
            assert f"pytest forge/{folder} -c /dev/null -q" in run, folder

    def test_homelab_apply_and_its_check_are_linted_and_tested(self):
        """``forge/host`` (step#5337), homelab-apply and root-inputs-check, which root runs on the
        host, holds the same floor in the same step."""
        run = _steps("tools")[TOOLS_STEP]["run"]
        assert "pylint forge/host/*.py --fail-under=10 --fail-on=E,F" in run
        assert "pytest forge/host -c /dev/null -q" in run

    def test_the_build_of_production_s_image_is_linted_and_tested(self):
        """``forge/app-image`` (step#4380), which builds production's image from ``main`` as root,
        holds the same floor in the same step."""
        run = _steps("tools")[TOOLS_STEP]["run"]
        assert "pylint forge/app-image/*.py --fail-under=10 --fail-on=E,F" in run
        assert "pytest forge/app-image -c /dev/null -q" in run

    def test_every_package_with_a_test_of_its_own_is_linted_and_tested(self):
        """Each folder of ``packages/`` holding Python, a package whose test builds it through
        homelab-apply's build and so needs the makepkg this job installs (production's,
        ``packages/homelab-shekel``, task#5459; the forge's, ``packages/homelab-forge``,
        task#6281), holds the same floor in the same step: one added and not named there would be
        linted and tested nowhere."""
        run = _steps("tools")[TOOLS_STEP]["run"]
        folders = {path.parent.name for path in (repo_root.REPO / "packages").glob("*/*.py")}
        assert {"homelab-shekel", "homelab-forge"} <= folders
        for folder in folders:
            assert f"pylint packages/{folder}/*.py --fail-under=10 --fail-on=E,F" in run, folder
            assert f"pytest packages/{folder} -c /dev/null -q" in run, folder

    def test_each_package_s_tests_run_on_every_processor_but_the_one_that_forks(self):
        """``-n logical`` on each pytest line of the tools job's step but ``forge/host``'s,
        whose test forks: Python warns that a fork can deadlock in a process with threads, and
        a pytest-xdist worker is one (step#7592)."""
        ran = [line for line in _steps("tools")[TOOLS_STEP]["run"].splitlines()
               if line.startswith("pytest ")]
        assert [line for line in ran if not line.endswith(" -n logical")] == [
            "pytest forge/host -c /dev/null -q"]

    def test_the_rehearsal_kit_s_cluster_tests_run_in_a_job_of_their_own(self):
        """The ``cluster`` tests the tools job deselects run in the rehearsal job, which holds
        nothing else, so no share of the suite waits behind them (step#7592, step#2362)."""
        assert _jobs()["rehearsal"]["steps"] == [
            {"name": CHECKOUT_STEP, "uses": CHECKOUT},
            {"name": INSTALL_STEP, "uses": INSTALL_LOCK, "with": {"install": "all"}},
            {"name": REHEARSAL_STEP, "run": "pytest tools/rehearsal -c /dev/null -q -m cluster"},
        ]

    def test_no_step_in_a_graded_job_carries_a_condition_of_its_own(self):
        """Every step of a graded job runs, bar the test job's benchmarks, on one shard.

        A step skipped by its own ``if:`` leaves its job ``success`` -- the
        skipped-reads-as-passing hole ``lint-and-test`` exists to close, one
        level down.  The single job held this over EVERY step condition; this
        is that claim over the jobs.
        """
        for name in GRADED_JOBS:
            for step in _jobs()[name]["steps"]:
                assert step.get("if") == STEP_CONDITIONS.get((name, step["name"])), (
                    name, step["name"], step.get("if"),
                )

    def test_no_graded_step_or_job_may_fail_without_failing(self):
        """``continue-on-error`` would turn a red grader green before the verdict sees it."""
        for name in GRADED_JOBS:
            job = _jobs()[name]
            assert "continue-on-error" not in job, name
            for step in job["steps"]:
                assert "continue-on-error" not in step, (name, step["name"])

    def test_the_tax_law_check_runs_at_the_refuse_stage(self):
        """From December 1 every pull request waits for next year's tax law (R-SAL74).

        Unconditional and waiting on nothing, because the ruling refuses EVERY
        release; and at the REFUSE stage, never the notice stage, which would
        start refusing a month early.  The weekly watch is the NOTICE stage, on a
        schedule.
        """
        job = _jobs()["tax-law"]
        assert "if" not in job and "needs" not in job
        assert _steps("tax-law")[TAX_LAW_STEP]["run"].strip() == (
            "python -m scripts.check_tax_law refuse"
        )
        text = (repo_root.REPO / ".github/workflows/tax-law.yml").read_text(encoding="utf-8")
        watch = yaml.safe_load(text)
        # PyYAML reads the bare key ``on`` as the boolean True (YAML 1.1).
        assert "schedule" in watch[True]
        job = watch["jobs"]["watch"]
        runs = [step.get("run", "") for step in job["steps"]]
        assert "python -m scripts.check_tax_law notice" in runs
        # A watch that may fail without failing emails nobody.
        assert "continue-on-error" not in job and "if" not in job
        for step in job["steps"]:
            assert "continue-on-error" not in step and "if" not in step, step.get("name")

    def test_the_release_image_waits_for_the_tax_law_check(self):
        """No image is built from December 1 without next year (ruling salary:R-SAL88).

        The pull-request check is judged when a PR is pushed, not when it
        merges, and a tag skips PRs; the publish workflow's own check is judged
        when the image is built.  It is a separate job holding read-only
        permissions (its install runs third-party code, and the build job can
        sign and push), the build NEEDS it, and nothing lets it skip or fail
        green.  The one job that does not wait for it is the alert, which runs
        only after a failure and can publish nothing (ruling#3724): it holds
        neither ``packages`` nor ``id-token``.
        """
        text = (repo_root.REPO / ".github/workflows/docker-publish.yml").read_text(
            encoding="utf-8",
        )
        jobs = yaml.safe_load(text)["jobs"]
        check = jobs["tax-law"]
        assert check["permissions"] == {"contents": "read"}
        assert "if" not in check and "needs" not in check and "continue-on-error" not in check
        runs = [step.get("run", "") for step in check["steps"]]
        assert "python -m scripts.check_tax_law refuse" in runs
        for step in check["steps"]:
            assert "continue-on-error" not in step and "if" not in step, step.get("name")
        # EVERY other job but the alert waits for the check: a second publishing
        # job added beside the build would otherwise escape it.  The alert runs
        # after the check fails, so it must be unable to publish: its token
        # reads the code, and nothing else (it tells the plan tracker,
        # ruling#4318; test_release_image_workflow holds the secrets it names).
        for name, job in jobs.items():
            if name == "alert":
                assert job["permissions"] == {"contents": "read"}
                continue
            if name != "tax-law":
                assert job.get("needs") == "tax-law", name
                assert "if" not in job, f"an if: could run {name!r} after the check failed"
                assert "continue-on-error" not in job, f"{name!r} could fail green"
        # A re-run of only the failed build reuses a check judged earlier, so
        # the check hands over the instant its refusal starts and the build's
        # FIRST step -- before any checkout or login -- refuses once it has.
        assert check["outputs"] == {"refuse_from": "${{ steps.refuse_from.outputs.epoch }}"}
        emit = next(step for step in check["steps"] if step.get("id") == "refuse_from")
        assert "python -m scripts.check_tax_law refuse --starts-epoch" in emit["run"]
        gate = jobs["build-and-push"]["steps"][0]
        assert gate["env"] == {"REFUSE_FROM": "${{ needs.tax-law.outputs.refuse_from }}"}
        # No step of the build may run past a failed gate or fail green: an
        # ``if: always()`` on the build step would build after the refusal.
        for step in jobs["build-and-push"]["steps"]:
            assert "if" not in step and "continue-on-error" not in step, step.get("name")
        # Both executed steps name ``bash``, so GitHub runs them the way
        # ``_run_step`` does (pipefail included).
        assert gate["shell"] == "bash" and emit["shell"] == "bash"

    @staticmethod
    def _publish_jobs() -> dict[str, dict]:
        """Read the jobs out of the live release-image workflow."""
        text = (repo_root.REPO / ".github/workflows/docker-publish.yml").read_text(
            encoding="utf-8",
        )
        return yaml.safe_load(text)["jobs"]

    def test_the_build_gate_lets_only_a_future_instant_through(self):
        """The build's first step, RUN: through only while the refusal instant is ahead.

        A re-run of only the failed build reuses a check judged earlier
        (ruling R-SAL88), so this step is what refuses it.  Every value that
        is not a well-formed future instant must refuse -- an empty output, a
        malformed one, one bash cannot compare -- because a check that handed
        nothing has vouched for nothing.
        """
        run = self._publish_jobs()["build-and-push"]["steps"][0]["run"]
        now = int(time.time())
        future = str(now + 3600)
        malformed = "no usable refusal instant"
        missing = "Next year's tax law is missing"
        # value -> (exit status, the reason it must give)
        cases = {
            future: (0, "Before the tax-law refusal"),
            str(now - 1): (1, missing),
            str(now): (1, missing),
            "0": (1, missing),
            "": (1, malformed),
            "abc": (1, malformed),
            # Malformed FUTURE instants: each is what only the digits-only
            # check refuses, and each stays in the future on every run.
            " " + future: (1, malformed),
            future + " ": (1, malformed),
            "+" + future: (1, malformed),
            "-5": (1, malformed),
            "0x10": (1, malformed),
            "\uff11" + future[1:]: (1, malformed),
            "9" * 19: (1, malformed),
            "9" * 23: (1, malformed),
        }
        for value, (expected, reason) in cases.items():
            result = _run_step(run, {"REFUSE_FROM": value})
            assert result.returncode == expected, (value, result.stdout, result.stderr)
            assert reason in result.stdout + result.stderr, (value, result.stdout, result.stderr)

    def test_the_check_hands_its_instant_to_the_build(self, tmp_path):
        """The check job's output step, RUN: it writes the script's answer, or fails.

        A stand-in ``python`` prints what ``check_tax_law.py refuse
        --starts-epoch`` would; a failing one must fail the step and write
        nothing, so the build is handed no instant and refuses.
        """
        jobs = self._publish_jobs()
        emit = next(step for step in jobs["tax-law"]["steps"] if step.get("id") == "refuse_from")
        stand_in = tmp_path / "python"
        output = tmp_path / "github_output"
        env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "GITHUB_OUTPUT": str(output)}

        # A value the real law never yields, so an emit step that hard-codes
        # today's answer cannot pass.
        stand_in.write_text(
            '#!/bin/sh\n'
            'test "$*" = "-m scripts.check_tax_law refuse --starts-epoch" || exit 9\n'
            'echo 4242424242\n',
        )
        stand_in.chmod(0o755)
        output.write_text("")
        result = _run_step(emit["run"], env)
        assert result.returncode == 0, result.stderr
        assert output.read_text() == "epoch=4242424242\n"

        # A failing script writes NOTHING, silent or not: a value printed
        # before a failure is no answer.
        for failing in ("exit 1\n", "echo 4242424242\nexit 1\n"):
            stand_in.write_text("#!/bin/sh\n" + failing)
            output.write_text("")
            result = _run_step(emit["run"], env)
            assert result.returncode != 0, failing
            assert output.read_text() == "", failing

class TestTheEventIsReadWhereItIsUsed:
    """The merge queue's trigger, and the one pull request the landing check judges."""

    #: The landing check's ``PULL``: a pull request's number on its own event and a queue
    #: group's branch on its, read from the event in the step that uses it (the scope job
    #: that handed it over went with R-BAL399).
    PULL = "${{ github.event.pull_request.number || github.event.merge_group.head_ref || '' }}"

    def test_the_merge_queue_triggers_the_workflow(self):
        """``merge_group`` beside ``pull_request``, neither filtered, and nothing else: a push
        to ``main`` brings the commit its queue has just graded (step#7592).  A branch filter
        on ``pull_request`` (``branches: [main]``) would stop the landing check on every pull
        request into ``dev`` (the L9d delta review's LOW-5)."""
        text = (repo_root.REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        # PyYAML reads the bare key ``on`` as the boolean True (YAML 1.1), and a bare
        # trigger, one with no filter, as None.
        triggers = yaml.safe_load(text)[True]
        assert triggers == {"pull_request": None, "merge_group": None}

    def test_the_landing_check_reads_its_pull_request_from_its_own_event(self):
        """Each event carries only its own field, so the first non-empty one is the event's;
        and the two forms it hands over are the ones the landing check reads as that pull
        request (a queue group's branch ends with the number of the one it merges)."""
        check = _steps("landing")["Ship markers against the write rule"]
        assert check["env"]["PULL"] == self.PULL
        number = "594"
        queued = f"refs/heads/gh-readonly-queue/dev/pr-{number}-{'b' * 40}"
        for event, pull in (("pull_request", number), ("merge_group", queued)):
            assert landing.named([event, "a" * 40, pull]) == int(number), event

    def test_only_a_pull_request_s_newer_run_cancels_an_older(self):
        """A pull request's runs share one group, keyed by its number, and each other run is
        a group of its own, keyed by its run's id, so a newer push cancels only a pull
        request's older run (task#5147).  One shared by queue groups would cancel a group the
        queue is judging.  The two keys' prefixes differ, so pull request 19 and run 19 never
        meet."""
        text = (repo_root.REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        concurrency = yaml.safe_load(text)["concurrency"]
        assert concurrency == {
            "group": "ci-${{ github.event_name == 'pull_request'"
                     " && format('pull-{0}', github.event.pull_request.number)"
                     " || format('run-{0}', github.run_id) }}",
            "cancel-in-progress": True,
        }


class TestTheLandingCheckAsksTheDoorWithSecretsOfItsOwn:
    """The ``landing`` job: the plan tracker's ``/ci/landing`` door asked with three secrets
    handed to the check alone.

    Step 9.1 (card step#4279): rule 7 is the tracker's to judge, and the check asks its door
    with Cloudflare Access's service token and the tracker's landing key, each a repository secret
    handed to the check step's env under the name the door's client reads it by
    (:data:`tools.quill.landing.DOOR_VARIABLES`).  They replaced step X-cx's L9d token, minted
    from the GitHub tracker's reader App (ruling balance:R-BAL311), whose two steps went with
    it.  Since M2 the check also reads the pull request it judges through the job's own token,
    which the job widens by ``pull-requests: read`` alone.
    """

    CHECK = "Ship markers against the write rule"
    #: Every key each step may hold.  A ``shell:`` could run something other than the
    #: check and exit 0, an ``env:`` could hand a step a secret or move uv's index, and a
    #: ``continue-on-error`` could fail green: none may be added unseen.
    SHAPES = {
        CHECKOUT_STEP: {"name", "uses"},
        INSTALL_STEP: {"name", "uses", "with"},
        CHECK: {"name", "env", "run"},
    }

    def test_the_job_judges_the_merge_checked_out_over_full_history_in_order(self):
        """Unconditional, waiting on nothing, the checkout, which holds the whole history and
        a pull request's merge (:mod:`tools.ci.test_checkout_action`), the install, and the
        check handed the event, the commit checked out (``HEAD``, never ``github.sha``, which
        on Gitea is a pull request's head and no merge; ruling#5131), the pull request the
        event names, the job's own token and the door's three secrets, each under the name the
        check reads it by."""
        job = _jobs()["landing"]
        assert "needs" not in job and "if" not in job
        assert [step["name"] for step in job["steps"]] == [
            CHECKOUT_STEP, INSTALL_STEP, self.CHECK,
        ]
        assert job["steps"][0]["uses"] == CHECKOUT
        check = _steps("landing")[self.CHECK]
        assert check["env"] == {"EVENT_NAME": "${{ github.event_name }}",
                                "PULL": TestTheEventIsReadWhereItIsUsed.PULL,
                                landing.PULL_TOKEN_VARIABLE: "${{ github.token }}",
                                **{name: f"${{{{ secrets.{name} }}}}"
                                   for name in landing.DOOR_VARIABLES}}
        # EXACTLY this, with no condition: the check decides whether the door must be
        # asked, and a ``|| true`` would let a refusal fall on the floor.
        assert "if" not in check
        assert check["run"].strip() == (
            'python -m tools.quill.landing "${EVENT_NAME}" "$(git rev-parse HEAD)" "${PULL}"'
        )

    def test_the_job_and_every_step_hold_exactly_their_keys(self):
        """Nothing beyond these keys on the job or any step, and every action one of this
        repository's own two, which GitHub loads from the workflow's own commit (``$/``,
        ruling#2375).

        A job-level ``env`` would hand every step what it holds, a job-level ``defaults`` (a
        ``shell:`` for every step) could make the check exit 0 unrun, and a wider
        ``permissions:`` widen the job's GitHub token, as each step's extra key could
        (:attr:`SHAPES`): the job's token reads the code and the pull request, and nothing
        else.  Its ``timeout-minutes`` is every job's
        (:meth:`TestTheWorkflowIsWiredToTheAnswer.test_every_job_carries_a_time_limit`).
        """
        job = _jobs()["landing"]
        assert set(job) == {"runs-on", "timeout-minutes", "permissions", "steps"}
        assert job["permissions"] == {"contents": "read", "pull-requests": "read"}
        assert {step["name"]: set(step) for step in job["steps"]} == self.SHAPES
        assert [step["uses"] for step in job["steps"] if "uses" in step] == [
            CHECKOUT, INSTALL_LOCK]

    def test_no_step_but_the_check_is_handed_a_secret(self):
        """Of the steps, the check alone names a secret (the door's three,
        :meth:`test_the_job_judges_the_merge_checked_out_over_full_history_in_order`).

        No step writes GITHUB_ENV or GITHUB_PATH, through which a value set once would
        reach every later step, but the install action's one line putting the
        workspace's own venv first on PATH, which holds no value of any input
        (:class:`tools.ci.test_install_action.TestTheInstallActionInstallsTheLock`).  Either
        context, by attribute or by index (``secrets['PLAN_CI_KEY']``), counts.
        """
        for step in _jobs()["landing"]["steps"]:
            text = yaml.safe_dump(step)
            assert "GITHUB_ENV" not in text and "GITHUB_PATH" not in text, step["name"]
            if step["name"] != self.CHECK:
                assert not re.search(r"\bsecrets\b", text), step["name"]

    def test_the_install_takes_the_landing_group_alone(self):
        """The install step syncs pyproject.toml's ``landing`` group alone: exactly the one
        package the check imports (``requests``), with the indirect packages it needs, at the
        lock's versions and hashes.  It is held to its range by its entry in the runtime
        ``dependencies``, so the group names which package and never a version."""
        assert _steps("landing")[INSTALL_STEP] == {
            "name": INSTALL_STEP, "uses": INSTALL_LOCK, "with": {"install": "landing"},
        }
        project = tomllib.loads((repo_root.REPO / "pyproject.toml").read_text(encoding="utf-8"))
        group = project["dependency-groups"]["landing"]
        assert group == ["requests"]
        runtime = {re.match(r"[\w.-]+", entry)[0] for entry in project["project"]["dependencies"]}
        assert set(group) <= runtime, group


class TestTheRequiredCheckJudgesEveryGrader:
    """``lint-and-test`` -- the check branch protection requires -- answers for every job.

    GitHub counts a SKIPPED required check as passing, so the aggregate must
    run whatever happened and hand every result to ``ci_verdict``.
    """

    def test_the_aggregate_runs_always_and_needs_every_grader(self):
        """``if: always()``, and ``needs`` is exactly the jobs ``ci_verdict`` grades.

        And EVERY job in the workflow but the aggregate and the separately
        required polyglot linters: a grading job left out of ``needs`` is
        judged by no required check at all.  In the single-job era any new
        step was inside the required check by construction; this is what
        keeps a new JOB there.
        """
        jobs = _jobs()
        job = jobs["lint-and-test"]
        assert job.get("if") == "always()"
        assert set(job["needs"]) == set(ci_verdict.GRADERS)
        assert set(jobs) - {"lint-and-test", "polyglot-lint"} == set(job["needs"])

    def test_the_aggregate_hands_the_whole_needs_context_to_the_verdict(self):
        """The verdict step pipes ``toJSON(needs)`` into ``ci_verdict.py`` and names the run's
        event, which the answer it judges by must fit."""
        step = _steps("lint-and-test")["Verdict"]
        assert step["env"] == {"NEEDS": "${{ toJSON(needs) }}",
                               "EVENT_NAME": "${{ github.event_name }}"}
        # EXACTLY this: a ``|| true`` or a second command after the pipe would
        # let the verdict's exit 1 fall on the floor.
        assert step["run"].strip() == (
            "printf '%s' \"${NEEDS}\" | python -m tools.ci.ci_verdict \"${EVENT_NAME}\""
        )


def test_the_polyglot_job_runs_each_shell_hook_over_every_file():
    """finding#4469: CI's shellcheck and shfmt picked their files by name, ``*.sh``, where the
    commit hooks pick any shell script, so a script with no ``.sh`` was linted by its committer's
    hooks alone.  Each of the two steps is now ``pre-commit run`` of its hook over every tracked
    file, and each hook picks its files by pre-commit's type ``shell`` and nothing else: a
    ``files`` or ``exclude`` of its own would make a name the rule again."""
    steps = _steps("polyglot-lint")
    assert steps["shellcheck (shell)"]["run"] == "pre-commit run shellcheck --all-files"
    assert steps["shfmt (shell format check)"]["run"] == "pre-commit run shfmt --all-files"
    config = yaml.safe_load(
        (repo_root.REPO / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    assert not {"files", "exclude"} & set(config)
    hooks = {hook["id"]: hook for repo in config["repos"] for hook in repo["hooks"]}
    for name in ("shellcheck", "shfmt"):
        assert hooks[name]["types"] == ["shell"], name
        assert not {"files", "exclude", "types_or", "exclude_types"} & set(hooks[name]), name


def test_the_gate_s_own_tests_run_in_a_check_nothing_leaves_out():
    """The tests of what says which jobs a run owes run in the polyglot job, a required check of
    its own that waits for nothing and runs on every event, beside the verdict they test
    (step#7592's review): in the tools job alone, an answer broken into ``landed`` would leave
    them out with everything else.  They name each module the answer goes through."""
    job = _jobs()["polyglot-lint"]
    assert not {"if", "needs", "continue-on-error"} & set(job)
    step = _steps("polyglot-lint")["The tests of what says which jobs a run may leave out"]
    assert set(step) == {"name", "run"}
    assert step["run"] == (
        "pytest tools/ci/test_owed.py tools/ci/test_ci_verdict.py tools/ci/test_ci_workflow.py "
        "tools/ci/test_checkout_action.py tools/ci/test_gitcmd.py -c /dev/null -q")


def test_ci_runs_the_offline_workflow_audit_and_hands_it_no_token():
    """ruling#5134: the required check runs zizmor offline on both hosts, as the commit hook
    does, so CI's sealed machines need no internet and a GitHub outage blocks no merge; its checks
    that ask GitHub run daily on the host Gitea runs on (``tools/update/workflow_audit.py``,
    finding#4795).

    The step is ``pre-commit run zizmor --all-files`` and nothing more, so the offline command is
    spelled in ``.pre-commit-config.yaml`` alone; its job sets no variable and the workflow none
    of the three zizmor reads a token from, so no token reaches it; and the hook runs the lock's
    zizmor, the one the daily audit runs, offline over the whole ``.github/`` tree."""
    workflow = yaml.safe_load(
        (repo_root.REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    assert "env" not in workflow["jobs"]["polyglot-lint"]
    assert not {"GH_TOKEN", "GITHUB_TOKEN", "ZIZMOR_GITHUB_TOKEN"} & set(workflow["env"])
    assert _steps("polyglot-lint")["zizmor (workflow security)"] == {
        "name": "zizmor (workflow security)", "run": "pre-commit run zizmor --all-files"}
    config = yaml.safe_load(
        (repo_root.REPO / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    hooks = {hook["id"]: hook for repo in config["repos"] for hook in repo["hooks"]}
    assert hooks["zizmor"]["entry"] == f"{workflow_audit.ZIZMOR} --offline .github/"
    assert hooks["zizmor"]["pass_filenames"] is False


class TestEveryJobInstallsTheLock:
    """Every job that runs Python installs it through ``.github/actions/install-lock``, but
    the update alerts (:data:`RUNNER_PYTHON`).

    Ruling balance:R-BAL294 (ruling#1027) as X-em's task#2327 builds it: the job's Python is
    ``.python-version``'s and its packages ``uv.lock``'s, installed by one recipe, so no
    job states a version of its own.  The action is called by the ``$/`` form
    (ruling#2375), and its PATH write is safe only while no caller runs on a trigger that
    hands a pull request's code the base's authority (ruling#2376).
    """

    def test_each_job_that_runs_python_installs_its_set_right_after_its_checkout(self):
        """Exactly the jobs :data:`INSTALLS` names call the action, each once, as the step
        straight after its checkout (the action reads the checkout's Dockerfile and lock),
        with its install set alone; no other job calls it."""
        calls = {}
        for name, workflow in _workflows().items():
            for job_name, job in workflow["jobs"].items():
                steps = job["steps"]
                at = [i for i, step in enumerate(steps) if "install-lock" in step.get("uses", "")]
                if not at:
                    continue
                assert len(at) == 1, (name, job_name, at)
                assert at[0] >= 1, (name, job_name)
                before = steps[at[0] - 1]["uses"]
                assert before == CHECKOUT or before.startswith("actions/checkout@"), (
                    name, job_name)
                assert steps[at[0]]["name"] == INSTALL_STEP, (name, job_name)
                calls[(name, job_name)] = steps[at[0]]["with"]
        assert calls == INSTALLS

    def test_the_action_is_called_by_the_self_repository_form(self):
        """``$/``, which GitHub loads from the workflow's own commit, never ``./``, which
        reads whatever the checkout holds when the step runs (ruling#2375)."""
        uses = [step["uses"] for workflow in _workflows().values()
                for job in workflow["jobs"].values() for step in job["steps"]
                if "install-lock" in step.get("uses", "")]
        assert len(uses) == len(INSTALLS)
        assert set(uses) == {INSTALL_LOCK}

    def test_no_job_runs_python_with_no_install_but_the_update_alerts(self):
        """A job that runs Python before any install runs the runner's own, at whatever
        version the runner holds and with none of the lock's packages: the update alerts
        alone do.  The check sees each spelling it reads in a job with no install and
        before one, and none after one, nor Python run inside a container, nor the word as
        an argument."""
        assert _runner_python(_workflows()) == RUNNER_PYTHON
        install, ran = {"uses": INSTALL_LOCK}, {("x.yml", "j")}

        def one_job(*steps: dict, **job) -> dict[str, dict]:
            return {"x.yml": {"jobs": {"j": {"steps": list(steps), **job}}}}

        for step in ({"run": "python -m tools.x"}, {"run": 'python3 -S -m tools.x "${RUN}"'},
                     {"run": "cd tools && python3.14 x.py"}, {"run": 'v="$(python -c 1)"'},
                     {"run": "/usr/bin/python3 x"}, {"run": "./scripts/check_tax_law.py notice"},
                     {"run": "echo start\nenv PYTHONPATH=. python x"},
                     {"run": "docker pull img \\\n  && python x"}, {"run": 'bash -c "python x"'},
                     {"run": "if python3 -c 1; then :; fi"},
                     {"run": "while python3 x; do :; done"},
                     {"run": "until python3 x; do :; done"}, {"run": "{ python3 x; }"},
                     {"run": "sudo -E python3 x"}, {"run": "env -i python3 x"},
                     {"run": "python3.14t x"}, {"shell": "python", "run": "print(1)"},
                     {"shell": "/usr/bin/env python3 {0}", "run": "print(1)"}):
            assert _runner_python(one_job(step)) == ran, step
            assert _runner_python(one_job(step, install)) == ran, step
            assert not _runner_python(one_job(install, step)), step
        python = {"run": {"shell": "python"}}
        assert _runner_python(one_job({"run": "print(1)"}, defaults=python)) == ran
        assert _runner_python({"x.yml": {"defaults": python, "jobs": {
            "j": {"steps": [{"run": "print(1)"}]}}}}) == ran
        assert not _runner_python(one_job({"uses": "actions/checkout@v9"}, defaults=python))
        for run in ("docker run --rm --entrypoint python img -c 'print(1)'", "echo python",
                    "docker run --rm --entrypoint \\\n    python img", "pythonista x"):
            assert not _runner_python(one_job({"run": run})), run

    def test_no_workflow_installs_python_or_packages_any_other_way(self):
        """No ``setup-python``, no ``python-version``, no ``actions/cache`` step (read by that
        prefix, so its ``restore`` and ``save`` actions pass) and no installer run
        (:data:`INSTALLER_COMMAND`): a second recipe would be a second home of what it
        installs."""
        for name, workflow in _workflows().items():
            for job_name, job in workflow["jobs"].items():
                for step in job["steps"]:
                    where = (name, job_name, step.get("name"))
                    uses = step.get("uses", "")
                    assert not uses.startswith(("actions/setup-python@", "actions/cache@")), where
                    assert "python-version" not in step.get("with", {}), where
                    assert not INSTALLER_COMMAND.search(_shell(step)), where

    def test_the_installer_check_refuses_each_spelling_it_reads_and_passes_an_argument(self):
        """Each installer :data:`INSTALLER_COMMAND` names is refused wherever :data:`COMMAND`
        reads a command start; uv named as an argument, as the image job runs it inside the
        image, passes, and so do a word that only starts like one and Python's other modules."""
        for run in ("pip install requests", "pip3 install requests", "pip3.14 install x",
                    "python -m pip install x", "python3 -mpip install x", "uv pip install x",
                    "uv tool install ruff", "uvx ruff check", "uv run --with ruff ruff check",
                    "pipx install ruff", "pipx run ruff", "pip-compile requirements.in",
                    "python -m ensurepip", "python -m venv .venv", "python -m uv sync",
                    "cd app && uv sync", 'v="$(uvx ruff --version)"', "sudo pip install x",
                    "env UV_SYSTEM_PYTHON=1 uv pip install x", 'bash -c "uvx ruff check"',
                    '"${HOME}/.local/bin/uv" sync', "echo start\nuv tool install ruff",
                    "docker pull img \\\n  && uvx ruff", "if uv sync; then :; fi",
                    "while uvx ruff; do :; done", "{ uv tool install ruff; }",
                    "sudo -H pip install x", "xargs -n1 pip install < reqs.txt",
                    "python3 -Im pip install x", "python3 -sm ensurepip"):
            assert INSTALLER_COMMAND.search(_shell({"run": run})), run
        for run in ('docker run --rm --entrypoint uv "${IMAGE}" sync --check',
                    'docker buildx build --target uv --output "type=local,dest=${T}/uv" .',
                    'docker run --volume "${T}/uv/uv:/usr/local/bin/uv:ro" img',
                    "docker run --rm --entrypoint \\\n    uv img sync --check",
                    'cp "${RUNNER_TEMP}/uv" out', "set -o pipefail", 'echo "pip install"',
                    "find / -name pip",
                    "uvicorn app:app", 'python -m tools.update.refresh "${RUNNER_TEMP}/update"'):
            assert not INSTALLER_COMMAND.search(_shell({"run": run})), run

    def test_no_caller_runs_on_a_trigger_that_makes_the_path_write_dangerous(self):
        """The reason zizmor's github-env flag is ignored on the PATH line of each action of
        this repository's that writes one (ruling#2376), the install action's and
        :data:`SUITE_TOOLS`'s, checked: no workflow calling one runs on ``pull_request_target``
        or ``workflow_run``.  The check is shown to refuse each spelling of such a trigger, a
        caller of either action, and to pass one that calls neither."""
        assert _path_writers() == {INSTALL_LOCK.removeprefix("$/"), SUITE_TOOLS.removeprefix("$/")}
        assert not _dangerous_callers(_workflows())
        calling = {"j": {"steps": [{"uses": INSTALL_LOCK}]}}
        for on in ("workflow_run", ["push", "pull_request_target"],
                   {"pull_request_target": {"branches": ["dev"]}}):
            assert _dangerous_callers({"x.yml": {True: on, "jobs": calling}}) == ["x.yml"], on
        assert _dangerous_callers({"x.yml": {"on": "workflow_run", "jobs": calling}}) == ["x.yml"]
        tools = {"j": {"steps": [{"uses": SUITE_TOOLS}]}}
        assert _dangerous_callers({"x.yml": {True: "workflow_run", "jobs": tools}}) == ["x.yml"]
        other = {"j": {"steps": [{"uses": "actions/checkout@" + "a" * 40}]}}
        assert not _dangerous_callers({"x.yml": {True: "workflow_run", "jobs": other}})


def test_each_job_running_the_suite_takes_its_tools_before_it():
    """ci.yml's test job and the calendar sweep run the suite, and each calls
    :data:`SUITE_TOOLS` before it: the forge's tests fail without the gitleaks it installs, and
    the calendar sweep once ran the suite with none, so every date failed (finding#5643).  The
    check is shown to refuse a job that runs the suite first or never calls the action, and to
    pass one that runs no suite."""
    workflows = _workflows()
    assert not _suite_runs_without_tools(workflows)
    running = {(name, job_name) for name, workflow in workflows.items()
               for job_name, job in workflow["jobs"].items() for step in job["steps"]
               if any(line.lstrip().startswith(SUITE_RUN)
                      for line in _shell(step).splitlines())}
    assert running == {("ci.yml", "test"), ("calendar-sweep.yml", "sweep")}
    suite = {"run": "./scripts/test.sh -q"}
    for steps in ([suite], [suite, {"uses": SUITE_TOOLS}],
                  [{"uses": "./.github/actions/suite-tools"}, suite]):
        found = _suite_runs_without_tools({"x.yml": {"jobs": {"j": {"steps": steps}}}})
        assert found == [("x.yml", "j")], steps
    assert not _suite_runs_without_tools(
        {"x.yml": {"jobs": {"j": {"steps": [{"run": "pytest tools/ci -q"}]}}}})
