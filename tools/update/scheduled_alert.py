"""A failed scheduled run of the calendar sweep or the tax-law watch on the Gitea on this computer,
told to the plan tracker from this computer (ruling#5416, ruling#5417).

**Why from here, and not from a job.**  The alert jobs of ``updates.yml`` and
``docker-publish.yml`` hold the tracker's alerts' key, which GitHub hands only to a run on
``main`` (its ``update`` environment, ruling#2472).  Gitea 28.4.0 keeps no secret to an
environment: every job of every branch is handed every repository secret, a job naming none
included (measured on a throwaway Gitea, 2026-12-21).  So the key never enters Gitea.  This
command reads Gitea's own record of each check's runs, which no branch can write, and tells the
plan through the installed ``quill alert`` (:mod:`tools.update.host_teller`), the local door's
write, which admits josh alone.  GitHub's runs of the two checks are not told here: GitHub emails
their failures until the switch-over (step#4383).

**What it reads**, for each check of :data:`CHECKS`: its newest scheduled run that has ended
(GitHub's listing ``/actions/workflows/FILE/runs``, asked for ``event=schedule`` and
``status=completed``, which Gitea 28.4.0 answers and filters so, measured 2026-12-21), and that
run's jobs.  A scheduled run is of the default branch, ``main``.  A run still going is read once
it has ended.  A run older than the newest that ended is never read: one is lost only where two
of a weekly check's runs end between two of this command's daily runs.

**What it tells** (ruling#5417): a run in which a job's conclusion is ``failure``
(:data:`FAILED`), as the check's teller at its place (:data:`tools.update.alert.FAILURES`): the
run's page and each job's name and conclusion, by :func:`tools.update.alert.inputs`.  A run whose
jobs were cancelled tells nothing: by hand, at a job's own limit, or by Gitea where no runner took
a job for a day (its ``ABANDONED_JOB_TIMEOUT``, read in 28.4.0's source).  Each step of the two
checks has a limit of its own, so a hang fails its job (task#5147), and a slot that gives up alerts
by itself (``forge/ci-runner/README.md``, "The slots").  The plan files a card for the first
failure, and nothing while that card is open (ruling#4319).

**Each run is read once.**  The newest run read of each check is kept in :data:`STATE`, in the
folder systemd hands the unit, and is kept only once the run needed no telling or the plan took
it.  So a run whose reading or telling failed is read again by the next run of this command, and
a failed run whose card is done with files no second card.  With no state kept, the newest run
that ended is read.

**It installs nothing** (task#2481): the standard library alone, run by ``python3 -S`` from the
files its install (``forge/scheduled-checks/``, whose daily timer starts it) puts in place
(ruling#5159), so neither a broken install of packages nor a run that failed can stop it.  Its
reads of Gitea are ``http.client``'s, which follows no redirect, as :mod:`tools.update.gitea`
follows none; what both are handed is read by :mod:`tools.update.gitea_access`.

Usage, in its unit, in the folder that holds ``tools/``, with the installed ``quill`` on the
path, ``REPOSITORY`` the repository's address on this computer's Gitea
(``http://127.0.0.1:3000/OWNER/NAME.git``), and systemd's ``CREDENTIALS_DIRECTORY`` and
``STATE_DIRECTORY`` set::

    python3 -S -m tools.update.scheduled_alert

It prints a line for each check.  Exit status: 0 each check was read, and the plan took any
failure in it; 1 a check could not be read or told, or the state not read or kept, saying which.
A check that could not be read or told leaves the other to be read and told.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from tools.update import host_teller
from tools.update.alert import inputs
from tools.update import gitea_access
from tools.update.gitea_access import CREDENTIALS_VARIABLE, TIMEOUT_SECONDS, credential, located
from tools.update.teller import CALENDAR_SWEEP, TAX_LAW, Untaken

#: Each check this command reads, by its workflow's file, and the teller that tells its failure.
CHECKS = {"calendar-sweep.yml": CALENDAR_SWEEP, "tax-law.yml": TAX_LAW}
#: The conclusion Gitea gives a job that failed: the one that is told (ruling#5417).
FAILED = "failure"
#: The variable naming the repository's address.
REPOSITORY_VARIABLE = "REPOSITORY"
#: The variable naming the folder systemd keeps the unit's state in, and the file there.
STATE_VARIABLE = "STATE_DIRECTORY"
STATE = "read.json"

#: A read of Gitea: ``read(path, query)``, the JSON answer to a GET of ``path`` under the
#: repository, asked with ``query``.
Read = Callable[[str, Mapping[str, object]], object]
#: A telling: ``tell(teller, inputs)``, the plan's answer (:func:`host_teller.told`).
Tell = Callable[[str, Mapping[str, object]], str]


class Unread(RuntimeError):
    """Gitea could not be asked, refused, or answered what cannot be read; or the state kept
    cannot be read.  Its message says which."""


@dataclass(frozen=True)
class Run:
    """A run of a check: its ``number``, Gitea's id, and its ``page``, where it is seen."""

    number: int
    page: str


def reader(address: str, token: str) -> Read:
    """The read of the repository at ``address`` on this computer's Gitea, over plain HTTP,
    sending ``token`` with each request.

    Raises:
        Unread: when ``address`` is not an ``http://`` address.
    """
    origin, repository = located(address)
    host = urlsplit(origin)
    if host.scheme != "http" or not host.netloc or not repository:
        raise Unread(f"{REPOSITORY_VARIABLE} is {address!r}, not http://HOST:PORT/OWNER/NAME.git")
    headers = {"Accept": "application/json", "Authorization": f"token {token}"}

    def read(path: str, query: Mapping[str, object]) -> object:
        """One GET of ``path`` under the repository, asked with ``query``: its JSON answer.

        Raises:
            Unread: when Gitea cannot be reached, answers anything but a success (a redirect
                among them, never followed), or answers with what is not JSON.
        """
        target = f"/api/v1/repos/{repository}{path}?{urlencode(query)}"
        asked = f"GET {origin}{target}"
        connection = http.client.HTTPConnection(host.netloc, timeout=TIMEOUT_SECONDS)
        try:
            connection.request("GET", target, headers=headers)
            answer = connection.getresponse()
            status, body = answer.status, answer.read()
        except (OSError, http.client.HTTPException) as error:
            raise Unread(f"{asked} -> no answer: {error}") from error
        finally:
            connection.close()
        if not 200 <= status < 300:
            raise Unread(f"{asked} -> {status}: {body[:500].decode('utf-8', 'replace')}")
        try:
            return json.loads(body)
        except ValueError as error:  # JSONDecodeError and UnicodeDecodeError are ValueErrors
            raise Unread(f"{asked} -> {status} with a body that is not JSON: "
                         f"{body[:200]!r}") from error

    return read


def _listed(answer: object, field: str, what: str) -> list:
    """The list ``answer``'s ``field`` holds, a listing's entries.

    Raises:
        Unread: when ``answer`` is no object holding a list there.
    """
    listed = answer.get(field) if isinstance(answer, dict) else None
    if not isinstance(listed, list):
        raise Unread(f"Gitea's answer for {what} holds no list of {field}: {answer!r:.200}")
    return listed


def newest(read: Read, workflow: str) -> Run | None:
    """The newest scheduled run of ``workflow`` that has ended; None while none has.

    Raises:
        Unread: as ``read`` raises it, or when a run listed has no id or page.
    """
    what = f"{workflow}'s scheduled runs"
    runs = _listed(read(f"/actions/workflows/{workflow}/runs",
                        {"event": "schedule", "status": "completed", "limit": 1}),
                   "workflow_runs", what)
    if not runs:
        return None
    run = runs[0]
    number, page = (run.get("id"), run.get("html_url")) if isinstance(run, dict) else (None, None)
    if not (isinstance(number, int) and isinstance(page, str)):
        raise Unread(f"Gitea listed a run of {what} with no id or page: {run!r:.200}")
    return Run(number, page)


def results(read: Read, run: Run) -> list[tuple[str, str]]:
    """Each job of ``run``, its name and conclusion, in Gitea's order.

    Raises:
        Unread: as ``read`` raises it, or when a job listed has no name or conclusion.
    """
    found: list[tuple[str, str]] = []
    number = 1
    while jobs := _listed(read(f"/actions/runs/{run.number}/jobs",
                               {"page": number, "limit": gitea_access.PAGE}), "jobs",
                               f"run {run.number}"):
        for job in jobs:
            name, ended = (job.get("name"), job.get("conclusion")) if isinstance(job, dict) else (
                None, None)
            if not (isinstance(name, str) and isinstance(ended, str)):
                raise Unread(f"Gitea listed a job of run {run.number} with no name or "
                             f"conclusion: {job!r:.200}")
            found.append((name, ended))
        number += 1
    return found


def checked(read: Read, tell: Tell, workflow: str, last: int | None) -> tuple[int | None, str]:
    """``workflow``'s newest scheduled run that has ended, read if it is newer than ``last``, the
    run read before, and told as its check's teller if a job of it failed: the run to keep as
    read, and what was done.

    Raises:
        Unread: when Gitea could not be read.
        tools.update.teller.Untaken: when the plan took nothing of a failure told.
    """
    run = newest(read, workflow)
    if run is None:
        return last, f"{workflow}: no scheduled run has ended"
    if last is not None and run.number <= last:
        return last, f"{workflow}: run {run.number} was read before"
    said = results(read, run)
    if not any(ended == FAILED for _, ended in said):
        return run.number, f"{workflow}: run {run.number} had no failed job, so nothing was told"
    teller = CHECKS[workflow]
    answer = tell(teller, inputs(teller, run.page, said))
    return run.number, f"{workflow}: run {run.number} failed: {answer}"


def _kept(folder: str) -> dict[str, int]:
    """The run read before of each check, as :data:`STATE` in ``folder`` holds it; none where it
    holds nothing yet.

    Raises:
        Unread: when it cannot be read, or holds anything but each check's run number.
    """
    path = Path(folder) / STATE
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Unread(f"{path} cannot be read: {error}") from error
    if not (isinstance(held, dict) and set(held) <= set(CHECKS)
            and all(isinstance(number, int) for number in held.values())):
        raise Unread(f"{path} holds {held!r:.200}, not each check's run number")
    return held


def _keep(folder: str, read_runs: Mapping[str, int]) -> None:
    """``read_runs`` kept as :data:`STATE` in ``folder``, whole or not at all: written beside it,
    then moved over it.

    Raises:
        OSError: when it cannot be written or moved.
    """
    path = Path(folder) / STATE
    written = path.with_name(f".{STATE}.new")
    written.write_text(json.dumps(dict(read_runs), sort_keys=True) + "\n", encoding="utf-8")
    os.replace(written, path)


def _handed(environment: Mapping[str, str], name: str) -> str:
    """The value ``environment`` sets ``name`` to.

    Raises:
        ValueError: when it is unset or empty.
    """
    if not (value := environment.get(name, "")):
        raise ValueError(f"{name} is not set")
    return value


def main(argv: Sequence[str] | None = None, environment: Mapping[str, str] = os.environ,
         tell: Tell = host_teller.told, read: Read | None = None) -> int:
    """Read each check's newest scheduled run on the repository ``environment`` names, by
    ``read`` where it is given, and tell the plan by ``tell`` of each that failed, printing what
    was done; exit as the module says."""
    argparse.ArgumentParser(prog="python3 -S -m tools.update.scheduled_alert",
                            description="A failed scheduled run of the calendar sweep or the "
                                        "tax-law watch on this computer's Gitea, told to the "
                                        "plan tracker (ruling#5416).").parse_args(argv)
    try:
        folder = _handed(environment, STATE_VARIABLE)
        read_runs = _kept(folder)
        if read is None:
            held = credential(_handed(environment, CREDENTIALS_VARIABLE))
            read = reader(_handed(environment, REPOSITORY_VARIABLE), held.token)
    except (OSError, ValueError, Unread) as error:
        print(f"scheduled alert: nothing was read: {error}", file=sys.stderr)
        return 1
    failed = False
    for workflow in CHECKS:
        try:
            number, done = checked(read, tell, workflow, read_runs.get(workflow))
        except (Unread, Untaken) as error:
            print(f"scheduled alert: {workflow}: nothing was told: {error}", file=sys.stderr)
            failed = True
            continue
        if number is not None:
            read_runs[workflow] = number
        print(f"scheduled alert: {done}")
    try:
        _keep(folder, read_runs)
    except OSError as error:
        print(f"scheduled alert: what was read is not kept, so it is read again: {error}",
              file=sys.stderr)
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
