"""Controls for :mod:`tools.update.scheduled_alert`, a failed scheduled run of the calendar sweep
or the tax-law watch on this computer's Gitea, told to the plan (ruling#5416, ruling#5417).  Gitea
is stood in for by what it answered on a throwaway 28.4.0 (2026-12-21), and ``quill alert`` by a
callable; the reader's own tests ask a server on this machine's loopback, so nothing reaches a
network.
"""
from __future__ import annotations

import http.server
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from tools.ci.arcs import REPO
from tools.ci.test_ci_workflow import _workflows
from tools.update import alert, gitea_access, scheduled_alert
from tools.update.gitea_access import CREDENTIAL, CREDENTIALS_VARIABLE
from tools.update.scheduled_alert import (CHECKS, REPOSITORY_VARIABLE, STATE, STATE_VARIABLE,
                                          Unread, main, reader)
from tools.update.teller import CALENDAR_SWEEP, TAX_LAW, Untaken

#: The two checks' workflow files.
SWEEP, WATCH = "calendar-sweep.yml", "tax-law.yml"
#: Where a run is seen, as Gitea gives its page.
_PAGE = "http://127.0.0.1:3000/shekel-budget/Shekel/actions/runs/{}"
#: What the plan's answer says, as the stand-in gives it.
_FILED = "filed step#5501 for 1 thing told at the calendar sweep"
#: A sweep's jobs, one date red.
_SWEPT = [("sweep (2028-02-29)", "failure"), ("sweep (2026-12-31)", "success")]


class _Gitea:
    """Gitea's answers as :func:`scheduled_alert.reader` reads them: for each workflow its
    newest scheduled run that ended, if any (``runs``), and each run's jobs (``jobs``), paged as
    Gitea pages them, each request kept in ``asked``; ``broken``, the workflows whose listing
    cannot be read."""

    def __init__(self, runs: dict[str, int], jobs: dict[int, list[tuple[str, str]]],
                 broken: frozenset[str] = frozenset()) -> None:
        """Hold what Gitea holds."""
        self.runs, self.jobs, self.broken = runs, jobs, broken
        self.asked: list[tuple[str, dict]] = []

    def __call__(self, path: str, query: dict) -> object:
        """Answer one read as Gitea does."""
        self.asked.append((path, dict(query)))
        if path.startswith("/actions/workflows/"):
            workflow = path.split("/")[3]
            if workflow in self.broken:
                raise Unread(f"GET {path} -> 500: broken")
            number = self.runs.get(workflow)
            found = [] if number is None else [{"id": number, "event": "schedule",
                                                 "status": "completed",
                                                 "html_url": _PAGE.format(number)}]
            return {"total_count": len(found), "workflow_runs": found}
        number = int(path.split("/")[3])
        page, size = query["page"], query["limit"]
        listed = self.jobs[number][(page - 1) * size:page * size]
        return {"total_count": len(self.jobs[number]),
                "jobs": [{"name": name, "conclusion": ended} for name, ended in listed]}


class _Quill:
    """``quill alert`` as :func:`tools.update.host_teller.told` returns its answer: each alert
    kept in ``sent``, answered :data:`_FILED`, or ``refusal`` raised."""

    def __init__(self, refusal: Untaken | None = None) -> None:
        """Hold the refusal to raise, if any."""
        self.refusal = refusal
        self.sent: list[tuple[str, object]] = []

    def __call__(self, teller: str, inputs: object) -> str:
        """Keep the alert; answer it."""
        self.sent.append((teller, inputs))
        if self.refusal is not None:
            raise self.refusal
        return _FILED


@pytest.fixture(name="state")
def _state(tmp_path):
    """The unit's state folder, empty, as systemd hands it."""
    return {STATE_VARIABLE: str(tmp_path)}


def _kept(state: dict[str, str]) -> object:
    """What the state folder keeps, read."""
    return json.loads((Path(state[STATE_VARIABLE]) / STATE).read_text(encoding="utf-8"))


def test_a_failed_run_is_told_once_as_its_check_s_teller(state, capsys):
    """A sweep run with a red date is told as the sweep's teller at its place: its page and each
    job's result (:func:`alert.inputs`); a watch run all green tells nothing.  Both are kept as
    read, so the next run of the command tells neither again, whatever became of the card."""
    gitea = _Gitea({SWEEP: 41, WATCH: 40}, {41: _SWEPT, 40: [("watch", "success")]})
    quill = _Quill()
    assert main([], state, quill, gitea) == 0
    assert quill.sent == [(CALENDAR_SWEEP, alert.inputs(CALENDAR_SWEEP, _PAGE.format(41), _SWEPT))]
    assert _kept(state) == {SWEEP: 41, WATCH: 40}
    assert capsys.readouterr().out == (
        f"scheduled alert: {SWEEP}: run 41 failed: {_FILED}\n"
        f"scheduled alert: {WATCH}: run 40 had no failed job, so nothing was told\n")
    assert main([], state, quill, gitea) == 0
    assert len(quill.sent) == 1
    assert capsys.readouterr().out == (f"scheduled alert: {SWEEP}: run 41 was read before\n"
                                       f"scheduled alert: {WATCH}: run 40 was read before\n")


def test_it_asks_for_each_check_s_newest_scheduled_run_that_ended(state):
    """The listing is GitHub's, which Gitea 28.4.0 filters by event and status (measured
    2026-12-21); a run's jobs are read page by page to the first empty one."""
    gitea = _Gitea({SWEEP: 41, WATCH: 40}, {41: _SWEPT, 40: [("watch", "success")]})
    main([], state, _Quill(), gitea)
    schedule = {"event": "schedule", "status": "completed", "limit": 1}
    assert gitea.asked == [
        (f"/actions/workflows/{SWEEP}/runs", schedule),
        ("/actions/runs/41/jobs", {"page": 1, "limit": 50}),
        ("/actions/runs/41/jobs", {"page": 2, "limit": 50}),
        (f"/actions/workflows/{WATCH}/runs", schedule),
        ("/actions/runs/40/jobs", {"page": 1, "limit": 50}),
        ("/actions/runs/40/jobs", {"page": 2, "limit": 50})]


def test_every_page_of_a_run_s_jobs_is_read(state, monkeypatch):
    """A failed job on a later page is told with every job before it."""
    monkeypatch.setattr(gitea_access, "PAGE", 2)
    jobs = [("sweep (2028-02-29)", "success"), ("sweep (2026-12-31)", "success"),
            ("sweep (2027-01-01)", "failure")]
    quill = _Quill()
    assert main([], state, quill, _Gitea({SWEEP: 41}, {41: jobs})) == 0
    assert quill.sent == [(CALENDAR_SWEEP, alert.inputs(CALENDAR_SWEEP, _PAGE.format(41), jobs))]


@pytest.mark.parametrize("jobs", [
    [("watch", "cancelled")],
    [("sweep (2028-02-29)", "cancelled"), ("sweep (2026-12-31)", "success")],
])
def test_a_run_whose_jobs_were_cancelled_tells_nothing(state, jobs):
    """A job cancelled, by hand or at its own limit, is no failure (ruling#5417); the run is
    kept as read."""
    quill = _Quill()
    assert main([], state, quill, _Gitea({WATCH: 40}, {40: jobs})) == 0
    assert not quill.sent
    assert _kept(state) == {WATCH: 40}


def test_a_failed_job_beside_a_cancelled_one_is_told(state):
    """A job failed: the run is told, the cancelled job's result among the rest."""
    jobs = [("sweep (2028-02-29)", "failure"), ("sweep (2026-12-31)", "cancelled")]
    quill = _Quill()
    assert main([], state, quill, _Gitea({SWEEP: 41}, {41: jobs})) == 0
    assert quill.sent == [(CALENDAR_SWEEP, alert.inputs(CALENDAR_SWEEP, _PAGE.format(41), jobs))]


def test_a_newer_run_is_read_and_an_older_never(state):
    """Kept as read up to run 41, the sweep's run 47 is read; a newest run older than the one
    kept is not."""
    (Path(state[STATE_VARIABLE]) / STATE).write_text(
        json.dumps({SWEEP: 41, WATCH: 44}), encoding="utf-8")
    quill = _Quill()
    gitea = _Gitea({SWEEP: 47, WATCH: 43}, {47: _SWEPT, 43: [("watch", "failure")]})
    assert main([], state, quill, gitea) == 0
    assert [teller for teller, _ in quill.sent] == [CALENDAR_SWEEP]
    assert _kept(state) == {SWEEP: 47, WATCH: 44}


def test_with_no_run_ended_nothing_is_told_or_kept(state, capsys):
    """A check with no scheduled run that has ended yet: nothing told, nothing kept for it."""
    assert main([], state, _Quill(), _Gitea({}, {})) == 0
    assert _kept(state) == {}
    assert capsys.readouterr().out == (
        f"scheduled alert: {SWEEP}: no scheduled run has ended\n"
        f"scheduled alert: {WATCH}: no scheduled run has ended\n")


def test_a_failure_the_plan_took_nothing_of_is_read_again(state, capsys):
    """The plan took nothing: the run is not kept, the command exits 1 saying why, and the
    other check is still read; the next run of the command tells the failure."""
    gitea = _Gitea({SWEEP: 41, WATCH: 40}, {41: _SWEPT, 40: [("watch", "success")]})
    assert main([], state, _Quill(Untaken("quill alert exited 1: down")), gitea) == 1
    assert _kept(state) == {WATCH: 40}
    assert capsys.readouterr().err == (
        f"scheduled alert: {SWEEP}: nothing was told: quill alert exited 1: down\n")
    quill = _Quill()
    assert main([], state, quill, gitea) == 0
    assert [teller for teller, _ in quill.sent] == [CALENDAR_SWEEP]
    assert _kept(state) == {SWEEP: 41, WATCH: 40}


def test_a_check_gitea_cannot_read_leaves_the_other_told(state, capsys):
    """The sweep's listing cannot be read: exit 1 saying so, and the watch's failure is told."""
    quill = _Quill()
    gitea = _Gitea({SWEEP: 41, WATCH: 40}, {40: [("watch", "failure")]}, frozenset({SWEEP}))
    assert main([], state, quill, gitea) == 1
    assert [teller for teller, _ in quill.sent] == [TAX_LAW]
    assert _kept(state) == {WATCH: 40}
    assert capsys.readouterr().err == (
        f"scheduled alert: {SWEEP}: nothing was told: GET /actions/workflows/{SWEEP}/runs -> "
        "500: broken\n")


@pytest.mark.parametrize(("held", "said"), [
    ("{", "cannot be read"),
    (json.dumps({"ci.yml": 3}), "not each check's run number"),
    (json.dumps({SWEEP: "41"}), "not each check's run number"),
    (json.dumps([41]), "not each check's run number"),
])
def test_a_state_that_cannot_be_read_reads_nothing(state, capsys, held, said):
    """What was read before cannot be read: nothing is read or told, and it exits 1."""
    (Path(state[STATE_VARIABLE]) / STATE).write_text(held, encoding="utf-8")
    quill = _Quill()
    assert main([], state, quill, _Gitea({SWEEP: 41}, {41: _SWEPT})) == 1
    assert not quill.sent
    err = capsys.readouterr().err
    assert err.startswith("scheduled alert: nothing was read: ") and said in err


@pytest.mark.parametrize("unset", [STATE_VARIABLE, CREDENTIALS_VARIABLE, REPOSITORY_VARIABLE])
def test_without_what_its_unit_hands_it_nothing_is_read(tmp_path, capsys, unset):
    """The state folder, the credential's folder or the repository unset: exit 1, saying so."""
    (tmp_path / CREDENTIAL).write_text("username=reader\npassword=t0ken\n", encoding="utf-8")
    environment = {STATE_VARIABLE: str(tmp_path), CREDENTIALS_VARIABLE: str(tmp_path),
                   REPOSITORY_VARIABLE: "http://127.0.0.1:3000/shekel-budget/Shekel.git"}
    del environment[unset]
    assert main([], environment, _Quill()) == 1
    assert capsys.readouterr().err == f"scheduled alert: nothing was read: {unset} is not set\n"


class _Forge(http.server.BaseHTTPRequestHandler):
    """Gitea on this machine's loopback: each request kept in the server's ``asked``, answered
    with the server's ``answer``, a status, its headers and a body."""

    def do_GET(self):  # pylint: disable=invalid-name
        """Keep the request; answer it.

        Pylint: invalid-name -- ``http.server`` calls a handler's method by this name."""
        self.server.asked.append((self.path, self.headers["Authorization"]))
        status, headers, body = self.server.answer
        self.send_response(status)
        for name, value in {**headers, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        """Say nothing of a request."""


def _served(answer: tuple[int, dict[str, str], bytes], path: str = "/actions/x",
            query: dict | None = None) -> tuple[object, list]:
    """One read through :func:`reader`, of a server on this machine's loopback answering
    ``answer``: what it returned (or the :class:`Unread` it raised), and what the server was
    asked."""
    with http.server.HTTPServer(("127.0.0.1", 0), _Forge) as server:
        server.asked, server.answer = [], answer
        threading.Thread(target=server.serve_forever, daemon=True).start()
        read = reader(f"http://127.0.0.1:{server.server_port}/shekel-budget/Shekel.git", "t0ken")
        try:
            got: object = read(path, query or {"page": 1})
        except Unread as error:
            got = error
        finally:
            server.shutdown()
    return got, server.asked


def test_the_reader_asks_the_repository_s_api_with_the_token():
    """A GET under ``/api/v1/repos/OWNER/NAME``, the query in its address, the token in Gitea's
    form; the JSON answer returned."""
    got, asked = _served((200, {}, b'{"jobs": []}'), "/actions/runs/41/jobs",
                         {"page": 2, "limit": 50})
    assert got == {"jobs": []}
    assert asked == [("/api/v1/repos/shekel-budget/Shekel/actions/runs/41/jobs?page=2&limit=50",
                      "token t0ken")]


@pytest.mark.parametrize(("answer", "said"), [
    ((302, {"Location": "/elsewhere"}, b""), " -> 302: "),
    ((404, {}, b'{"message": "not found"}'), ' -> 404: {"message": "not found"}'),
    ((200, {}, b"<html>"), " -> 200 with a body that is not JSON: b'<html>'"),
])
def test_the_reader_refuses_what_it_cannot_read(answer, said):
    """A redirect, never followed, an error and a body that is not JSON are each an
    :class:`Unread` naming the request; the server is asked once."""
    got, asked = _served(answer)
    assert isinstance(got, Unread) and said in str(got)
    assert str(got).startswith("GET http://127.0.0.1:")
    assert len(asked) == 1


@pytest.mark.parametrize("address", ["https://127.0.0.1:3000/shekel-budget/Shekel.git",
                                     "http://127.0.0.1:3000/", "127.0.0.1:3000/o/n.git"])
def test_the_reader_takes_only_an_http_address_naming_a_repository(address):
    """The Gitea on this computer is asked over plain HTTP on its loopback: an address that is
    not ``http://HOST:PORT/OWNER/NAME.git`` is refused before anything is sent."""
    with pytest.raises(Unread, match=f"^REPOSITORY is {address!r}, not http://"):
        reader(address, "t0ken")


def test_the_checks_are_the_two_scheduled_workflows():
    """Each check names a workflow file that runs on a schedule, and its teller's failure has a
    place of its own (:data:`alert.FAILURES`)."""
    workflows = _workflows()
    assert CHECKS == {SWEEP: CALENDAR_SWEEP, WATCH: TAX_LAW}
    for workflow in CHECKS:
        # PyYAML reads the key ``on`` as True.
        assert workflows[workflow][True]["schedule"], workflow
    assert set(CHECKS.values()) <= set(alert.FAILURES)


def test_the_module_runs_with_no_package_installed():
    """Run as its unit runs it, by an interpreter given no installed package (``-S``; ``-E`` so
    no variable of this run's puts one back), the module imports and answers (task#2481)."""
    done = subprocess.run([sys.executable, "-E", "-S", "-m", scheduled_alert.__name__, "--help"],
                          cwd=REPO, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("usage: python3 -S -m tools.update.scheduled_alert ")
