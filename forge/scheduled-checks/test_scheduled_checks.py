"""What install.sh puts on the host, and the units it installs, against the programs they run:
the scheduled checks' alert (``tools/update/scheduled_alert.py``) and the two workflows it reads,
and the workflow audit (``tools/update/workflow_audit.py``, by ``workflow-audit.sh``, which
``test_workflow_audit_runner.py`` runs) and its alert (``tools/update/host_alert.py``).

The install itself needs root and systemd, so it is checked on the host (README.md, "Check it").
"""
from __future__ import annotations

import http.server
import json
import math
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from tools.ci.test_ci_workflow import _workflows
from tools.update import (alert, gitea_access, host_alert, host_teller, scheduled_alert,
                          workflow_audit)
from tools.update.teller import CALENDAR_SWEEP, WORKFLOW_AUDIT

HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parents[1]
SCRIPT = (HERE / "install.sh").read_text(encoding="utf-8")
#: A failed sweep's run, as Gitea lists it, and its jobs.
_RUN = 41
_JOBS = [("sweep (2028-02-29)", "failure"), ("sweep (2026-12-31)", "success")]
#: The repository the stand-in Gitea serves, and where it says the run is seen.
_REPOSITORY = "shekel-budget/Shekel"
_PAGE = f"http://127.0.0.1:3000/{_REPOSITORY}/actions/runs/{_RUN}"


def assigned(name: str) -> list[str]:
    """The words of install.sh's ``readonly NAME=(...)`` or ``readonly NAME=WORD``."""
    found = re.search(rf"^readonly {name}=(\(([^)]*)\)|(\S+))$", SCRIPT, re.MULTILINE)
    return (found[2] or found[3]).split()


def unit(name: str) -> dict[str, dict[str, str | list[str]]]:
    """The unit file ``name`` in this folder: each section's keys and the value each is given,
    or for ``Environment``, which a unit gives once for each variable, every value in order."""
    sections: dict[str, dict[str, str | list[str]]] = {}
    section: dict[str, str | list[str]] = {}
    for line in (HERE / name).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if line.startswith("["):
            section = sections.setdefault(line.strip("[]"), {})
            continue
        key, _, value = line.partition("=")
        if key == "Environment":
            section.setdefault(key, []).append(value)
            continue
        assert key not in section, f"{name}: {key}= given twice"
        section[key] = value
    return sections


def environment(service: dict[str, str | list[str]]) -> dict[str, str]:
    """The variables the ``[Service]`` section ``service`` sets by ``Environment=``."""
    return dict(value.split("=", 1) for value in service["Environment"])


def minutes(service: dict[str, str | list[str]]) -> int:
    """The time limit of the ``[Service]`` section ``service``, given in whole minutes."""
    return int(re.fullmatch(r"(\d+)min", service["TimeoutStartSec"])[1])


SERVICE, AUDIT, AUDIT_ALERT = (unit(name) for name in assigned("SERVICES"))
TIMER, AUDIT_TIMER = (unit(name) for name in assigned("TIMERS"))
#: The folders install.sh's ``remove`` deletes that systemd makes, by the variable each sets.
_MADE_BY = {"StateDirectory": "/var/lib/", "CacheDirectory": "/var/cache/"}
#: The fetch, the uv export and the sync, the audit's steps with no limit of their own: 8.3 s
#: together on a first run on this host (2026-12-21), so twice that up to a whole 5 minutes
#: (ruling#2330).  A step's own limit moves the unit's.
_AUDIT_SETUP_SECONDS = 5 * 60
#: zizmor's checks that ask GitHub, in zizmor 1.32.0, each told at most once a run: the others
#: find nothing at a dev that CI's required check passed (shekel-workflow-audit.service).
_ONLINE_CHECKS = 5


def test_every_unit_here_is_installed() -> None:
    """A unit added to this folder and not to install.sh would never reach the host, and each
    timer starts its own service."""
    assert set(assigned("SERVICES")) | set(assigned("TIMERS")) == {
        path.name for pattern in ("*.service", "*.timer") for path in HERE.glob(pattern)}
    assert [timer["Timer"]["Unit"] for timer in (TIMER, AUDIT_TIMER)] == assigned("SERVICES")[:2]


def test_remove_deletes_each_folder_systemd_makes() -> None:
    """install.sh's ``MADE`` is each service's state and cache folder, so ``remove`` leaves none
    behind and deletes nothing else."""
    made = [prefix + service["Service"][key] for service in (SERVICE, AUDIT, AUDIT_ALERT)
            for key, prefix in _MADE_BY.items() if key in service["Service"]]
    assert made == assigned("MADE")


class _Gitea(http.server.BaseHTTPRequestHandler):
    """Gitea on this machine's loopback, as 28.4.0 answered (2026-12-21): the sweep's newest
    scheduled run that ended is :data:`_RUN`, with :data:`_JOBS` on its first page of jobs, and
    the watch has none.  Each request's path and token are kept in the server's ``asked``."""

    def do_GET(self):  # pylint: disable=invalid-name
        """Keep the request; answer it.

        Pylint: invalid-name -- ``http.server`` calls a handler's method by this name."""
        self.server.asked.append((self.path, self.headers["Authorization"]))
        listed = "/actions/workflows/{}/runs?event=schedule&status=completed&limit=1"
        jobs = f"/actions/runs/{_RUN}/jobs?page={{}}&limit={gitea_access.PAGE}"
        answers = {
            listed.format("calendar-sweep.yml"): {"workflow_runs": [{"id": _RUN,
                                                                     "html_url": _PAGE}]},
            listed.format("tax-law.yml"): {"workflow_runs": []},
            jobs.format(1): {"jobs": [{"name": name, "conclusion": ended}
                                      for name, ended in _JOBS]},
            jobs.format(2): {"jobs": []}}
        answer = answers.get(self.path.removeprefix(f"/api/v1/repos/{_REPOSITORY}"))
        body = json.dumps(answer if answer is not None else {"message": "not found"}).encode()
        self.send_response(200 if answer is not None else 404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        """Say nothing of a request."""


def test_the_program_runs_from_its_installed_files_alone(tmp_path: Path) -> None:
    """In a folder holding what install.sh lists and nothing else, run as the service runs it
    and handed what the service hands it, the program reads Gitea with the credential's token,
    tells the plan of the sweep's failed run through ``quill`` and keeps the run as read: a file
    it loads and the list lacks would stop it (ruling#5159).  ``quill`` here keeps what it was
    handed; Gitea is a server on this machine's loopback."""
    lib, credentials, state = tmp_path / "lib", tmp_path / "credentials", tmp_path / "state"
    for name in assigned("PROGRAM"):
        (lib / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(CHECKOUT / name, lib / name)
    client = tmp_path / "bin" / "quill"
    client.parent.mkdir()
    client.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" >'{tmp_path}/argv'\n"
                      f"cat >'{tmp_path}/told'\necho filed\n", encoding="utf-8")
    client.chmod(0o755)
    credentials.mkdir()
    (credentials / gitea_access.CREDENTIAL).write_text("username=reader\npassword=t0ken\n",
                                                       encoding="utf-8")
    state.mkdir()
    service = SERVICE["Service"]
    with http.server.HTTPServer(("127.0.0.1", 0), _Gitea) as server:
        server.asked = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            done = subprocess.run(
                [sys.executable, *service["ExecStart"].split()[1:]], cwd=lib,
                env={"PATH": f"{client.parent}:/usr/bin:/bin",
                     scheduled_alert.REPOSITORY_VARIABLE:
                         f"http://127.0.0.1:{server.server_port}/{_REPOSITORY}.git",
                     gitea_access.CREDENTIALS_VARIABLE: str(credentials),
                     scheduled_alert.STATE_VARIABLE: str(state)},
                capture_output=True, text=True, check=False, timeout=60)
        finally:
            server.shutdown()
    assert (done.returncode, done.stderr) == (0, "")
    assert {token for _, token in server.asked} == {"token t0ken"}
    assert json.loads((tmp_path / "told").read_text(encoding="utf-8")) == alert.inputs(
        CALENDAR_SWEEP, _PAGE, _JOBS)
    assert (tmp_path / "argv").read_text(encoding="utf-8").split() == list(
        host_teller.command(CALENDAR_SWEEP)[1:])
    assert json.loads((state / scheduled_alert.STATE).read_text(encoding="utf-8")) == {
        "calendar-sweep.yml": _RUN}


def test_the_service_hands_the_program_what_it_reads() -> None:
    """It runs the module from where install.sh puts it, as josh, whom the plan's local door
    admits alone; systemd hands it the credential by the name the program reads, and a state
    folder (``StateDirectory=`` sets the variable the program reads, ``STATE_DIRECTORY``); the
    repository comes from the file install.sh checks says ``REPOSITORY=``."""
    service = SERVICE["Service"]
    assert service["ExecStart"].split()[1:] == ["-S", "-m", scheduled_alert.__name__]
    assert service["WorkingDirectory"] == assigned("LIB")[0]
    assert (service["User"], service["Group"]) == ("josh", "josh")
    assert service["LoadCredential"].split(":")[0] == gitea_access.CREDENTIAL
    assert service["StateDirectory"]
    assert scheduled_alert.STATE_VARIABLE == "STATE_DIRECTORY"
    assert [service["EnvironmentFile"],
            service["LoadCredential"].split(":", 1)[1]] == _by_hand()[:2]
    assert f'grep -qE "^{scheduled_alert.REPOSITORY_VARIABLE}=' in SCRIPT


def _by_hand() -> list[str]:
    """The files install.sh checks were made by hand, their paths whole."""
    conf = assigned("CONF")[0]
    return [word.strip('"').replace("${CONF}", conf) for word in assigned("BY_HAND")]


def test_the_audit_is_handed_what_it_reads() -> None:
    """It runs the runner install.sh installs, as josh, whom the plan's local door admits alone.
    systemd hands it the token by the name the audit reads, from the file install.sh checks;
    a state folder, the variable the runner keeps its clone under; and a cache folder, the
    variable the audit hands zizmor.  The runner is handed the repository it fetches."""
    service = AUDIT["Service"]
    assert service["ExecStart"] == f"{assigned('LIB')[0]}/{assigned('RUNNER')[0]}"
    assert (service["User"], service["Group"]) == ("josh", "josh")
    name, path = service["LoadCredential"].split(":", 1)
    assert (name, path) == (workflow_audit.CREDENTIAL, _by_hand()[2])
    assert workflow_audit.CREDENTIALS_VARIABLE == "CREDENTIALS_DIRECTORY"
    assert service["StateDirectory"] and service["CacheDirectory"]
    assert workflow_audit.CACHE_VARIABLE == "CACHE_DIRECTORY"
    runner = (HERE / assigned("RUNNER")[0]).read_text(encoding="utf-8")
    assert "${STATE_DIRECTORY}/clone" in runner
    assert environment(service)["REPOSITORY"].startswith("https://")
    assert "${REPOSITORY}" in runner


def test_its_result_is_the_program_s_and_its_failure_reaches_josh() -> None:
    """A oneshot that does not stay active ends when the program exits, so a run that exited 1
    has failed, and its failure starts the push (``notify-failure@``), an instance for it.  The
    audit's failure starts its alert, an instance for the audit's unit, whose own failure starts
    the push."""
    for service in (SERVICE, AUDIT, AUDIT_ALERT):
        assert service["Service"]["Type"] == "oneshot"
        assert "RemainAfterExit" not in service["Service"]
    assert [service["Unit"]["OnFailure"] for service in (SERVICE, AUDIT, AUDIT_ALERT)] == [
        "notify-failure@%n.service",
        assigned("SERVICES")[2].replace("@.service", "@%n.service"),
        "notify-failure@%n.service"]


def test_the_audit_s_alert_tells_as_the_audit_s_teller() -> None:
    """It runs host_alert from where install.sh puts it, as josh, naming the teller the audit
    tells as, which host_alert knows."""
    service = AUDIT_ALERT["Service"]
    assert service["ExecStart"].split() == [
        "/usr/bin/python3", "-S", "-m", host_alert.__name__, WORKFLOW_AUDIT]
    assert WORKFLOW_AUDIT in host_alert.FAILURES
    assert service["WorkingDirectory"] == assigned("LIB")[0]
    assert (service["User"], service["Group"]) == ("josh", "josh")
    assert minutes(service) * 60 > host_teller.ALERT_SECONDS


def test_the_audit_s_alert_runs_from_its_installed_files_alone(tmp_path: Path) -> None:
    """In a folder holding what install.sh lists and nothing else, as on a host where no audit
    has ever run, the alert tells the plan of the audit's failure: a file it loads and the list
    lacks would stop it (ruling#5159).  ``quill`` here keeps what it was handed."""
    for name in assigned("PROGRAM"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(CHECKOUT / name, tmp_path / name)
    client = tmp_path / "bin" / "quill"
    client.parent.mkdir()
    client.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" >'{tmp_path}/argv'\n"
                      f"cat >'{tmp_path}/told'\necho filed\n", encoding="utf-8")
    client.chmod(0o755)
    done = subprocess.run(
        [sys.executable, *AUDIT_ALERT["Service"]["ExecStart"].split()[1:]], cwd=tmp_path,
        env={"PATH": f"{client.parent}:/usr/bin:/bin",
             "MONITOR_UNIT": assigned("SERVICES")[1], "MONITOR_INVOCATION_ID": "a1",
             "MONITOR_SERVICE_RESULT": "timeout"},
        capture_output=True, text=True, check=False, timeout=60)
    assert (done.returncode, done.stderr) == (0, "")
    assert json.loads((tmp_path / "told").read_text(encoding="utf-8")) == host_alert.inputs(
        WORKFLOW_AUDIT, {"MONITOR_UNIT": assigned("SERVICES")[1], "MONITOR_INVOCATION_ID": "a1",
                         "MONITOR_SERVICE_RESULT": "timeout"})
    assert (tmp_path / "argv").read_text(encoding="utf-8").split() == list(
        host_teller.command(WORKFLOW_AUDIT)[1:])


def test_the_audit_s_time_limit_is_its_steps_limits() -> None:
    """With every step hung: the steps with no limit of their own, zizmor, and one
    ``quill alert`` for each check that asks GitHub, as the unit's comment derives it."""
    assert minutes(AUDIT["Service"]) * 60 == (
        _AUDIT_SETUP_SECONDS + workflow_audit.ZIZMOR_SECONDS
        + _ONLINE_CHECKS * host_teller.ALERT_SECONDS)


def _jobs(workflow: dict) -> int:
    """How many jobs a run of ``workflow`` has: each job once for each of its matrix's
    combinations."""
    return sum(math.prod(len(values) for values in job.get("strategy", {}).get(
        "matrix", {}).values()) for job in workflow["jobs"].values())


def test_its_time_limit_holds_every_step_hung() -> None:
    """For each check: its newest run, then its one page of jobs and the empty page after it,
    each read waiting its limit, and one ``quill alert`` waiting its own.  Each check's run has
    fewer jobs than a page holds, or it would be read more times."""
    workflows = _workflows()
    for workflow in scheduled_alert.CHECKS:
        assert _jobs(workflows[workflow]) < gitea_access.PAGE, workflow
    reads = 3
    hung = len(scheduled_alert.CHECKS) * (
        reads * gitea_access.TIMEOUT_SECONDS + host_teller.ALERT_SECONDS)
    assert hung < minutes(SERVICE["Service"]) * 60


def test_the_timer_reads_daily_after_both_checks_start() -> None:
    """Every day, at a time of day after each check's Monday schedule in UTC, the time Gitea
    reads it in; a missed day is run at the next boot."""
    timer = TIMER["Timer"]
    found = re.fullmatch(r"\*-\*-\* (\d\d):(\d\d):00 UTC", timer["OnCalendar"])
    reads_at = (int(found[1]), int(found[2]))
    workflows = _workflows()
    for workflow in scheduled_alert.CHECKS:
        # PyYAML reads the key ``on`` as True.
        (schedule,) = workflows[workflow][True]["schedule"]
        minute, hour, *_ = schedule["cron"].split()
        assert (int(hour), int(minute)) < reads_at, workflow
    assert timer["Persistent"] == "true"


def test_the_audit_runs_daily() -> None:
    """Every day, and a missed day at the next boot."""
    timer = AUDIT_TIMER["Timer"]
    assert re.fullmatch(r"\*-\*-\* \d\d:\d\d:00", timer["OnCalendar"])
    assert timer["Persistent"] == "true"
