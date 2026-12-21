"""Whether the Monday update still runs (ruling plan#2351): a release is refused once the
update has published no lock refreshed in the last :data:`STALE_AFTER`, so a script that
silently stopped surfaces at the next release.  Where it runs is production's tree's answer:
GitHub's update workflow (:data:`WORKFLOW`) while the tree holds it, else this host (plan#4379).

**The last update is read, never stored**: on GitHub, the newest run of the update workflow
(:data:`WORKFLOW`) on ``main`` whose ``publish`` job (:data:`JOB`) succeeded, dated by when
its ``refresh`` job (:data:`REFRESH`), which the publish needs, started: uv resolved the lock
then, so a re-run cannot make an old lock look new.  GitHub lists a run's jobs as its latest
attempt's, each job that attempt did not repeat listed again at its own earlier times
(measured 2026-11-01 on CI run 35939186713, two attempts: 11 jobs, all of attempt 2, nine
of them started in attempt 1), so neither the run's ``created_at`` nor its
``run_started_at`` dates the refresh: a re-run that does not repeat the refresh moves the
second and not the refresh's start.  A week with nothing to move still runs the publish,
which publishes nothing and succeeds, so a quiet week is no stopped update; a run whose
refresh or publish failed, and a day's run of the queue and the due job, whose publish is
skipped, are none.  A commit the update made would date it too, but a quiet week makes none.

**Read with no credential**: the repository is public, and GitHub serves its Actions runs to
anyone (measured 2026-10-31: answered 200, 60 reads an hour per address), so the read goes
through quill's one HTTP path with no token (:func:`anonymous`).  Made private, the repository
would refuse it, and the release would be judged on nothing (exit 2), never passed.

**GitHub's runs only while production holds the workflow**: GitHub runs a scheduled workflow
only from the default branch, and a dispatched one only when the default branch holds its file
("Scheduled workflows will only run on the default branch"; "This event will only trigger a
workflow run if the workflow file exists on the default branch", GitHub's events page, read
2026-10-31), and ``main`` is the default.  Once production's tree lacks the file, no run of it
can be scheduled, and the update is this host's (below).

**The window**: the runs are read newest first by when GitHub created each, the listing's
order, and the walk ends at the first created more than :data:`STALE_AFTER` ago, so a
refusal names the window, not the date of an older update.  A run's refresh starts no
earlier than the run was created, so a run created before the window holds an update inside
it only where a re-run repeated its refresh since: that run is not read, and the release is
refused, failing closed, until a fresh run (:data:`START`) publishes.  The update named is
the newest run by creation whose publish succeeded, which a release needs only one of: an
older run re-run since can hold a later refresh, which is not looked for.

**On this host**, once the switch-over to Gitea has deleted the workflow from production's tree
(plan#4383), the update runs from ``forge/updates/`` (plan#4379), and its record is the
journal's, read as the image scan's is (:mod:`tools.release._journal`): the newest run of each
of its three steps (:data:`HOST`), refusing the release when any failed, ended more than
:data:`STALE_AFTER` before, or is not on record.  Each step starts the next once it has
succeeded (``OnSuccess=``), as their sources say beside them, so a step that fails leaves no run
of those after it, whose last runs stand as they were: so each is read, and the first that
refuses answers for the update.  A publish started again by hand cannot make an old lock look
new, as the refresh that made it is read too.  A week with nothing to move publishes nothing and
is ``done``: the refresh and the publish each exit 0 then.  Unlike GitHub's reading, a newer
failed run refuses the release though one before it in the window was ``done``: the newest run
is the one judged, as the scan's is.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from tools.ci.gitcmd import MAIN, GitError, git
from tools.quill.door import GitHub, reading
from tools.release import _journal
from tools.release._journal import Judged, Scheduled
from tools.release._model import ReleaseError

#: The update workflow, as production's tree holds it, and its file's name, by which GitHub
#: names it.
WORKFLOW = ".github/workflows/updates.yml"
NAME = WORKFLOW.rpartition("/")[2]
#: The job whose success is a Monday update: it opens the week's pull requests, or finds
#: none to open.
JOB = "publish"
#: The job :data:`JOB` needs, which resolves the week's lock: its start dates the update.
REFRESH = "refresh"
#: The branch GitHub runs the workflow from.
BRANCH = MAIN.partition("/")[2]
#: How old the last update may be before a release is refused (ruling plan#2351).
STALE_AFTER = timedelta(days=8)
#: What starts an update run by hand, from ``main``.
START = f"gh workflow run {NAME} --ref {BRANCH}"
#: GitHub's page size for a listing of runs, its largest.
PAGE = 100
#: The update on this host, read once production's tree lacks :data:`WORKFLOW`: its three steps,
#: each of which starts the next, and the timer that starts the first (``forge/updates/``,
#: plan#4379).
HOST = tuple(Scheduled(f"{step} of the Monday update", unit, "shekel-update-prepare.timer",
                       STALE_AFTER)
             for step, unit in (("preparation", "shekel-update-prepare.service"),
                                ("refresh", "shekel-update-refresh.service"),
                                ("publish", "shekel-update-publish.service")))
#: A GitHub remote's URL, as ``git remote get-url`` prints it over SSH or HTTPS, and the
#: repository it names, ``owner/name``.
_REMOTE = re.compile(r"(?:git@github\.com:|(?:https|ssh)://(?:git@)?github\.com/)"
                     r"(?P<repository>[^/]+/[^/]+?)(?:\.git)?/?")


@dataclass(frozen=True)
class Actions:
    """Where the update workflow's runs are read: through ``github``, from the repository
    ``owner/name``."""

    github: GitHub
    repository: str


@dataclass(frozen=True)
class Published:
    """A Monday update: when its refresh job started, resolving the lock it published, and
    the page of its run."""

    started: datetime
    run: str


@dataclass(frozen=True)
class Update:
    """The Monday update as a release reads it on GitHub at ``now``, production's tree holding
    the workflow: its runs' page and the newest update in the window (``published``, None when
    there is none)."""

    now: datetime
    page: str
    published: Published | None

    @property
    def refusals(self) -> tuple[str, ...]:
        """Why the update refuses the release: none, or the one reason it has stopped.  No
        earlier cut answers it, being no cut's."""
        if self.published is None:
            return (f"no Monday update published from {BRANCH} in the {STALE_AFTER.days} days "
                    f"to {self.now:%Y-%m-%d %H:%M} UTC, so the update has stopped or never "
                    f"started: read why at {self.page}, and `{START}` starts one",)
        return ()


def anonymous(root: Path) -> Actions:
    """The runs read with no credential, from the repository ``root``'s ``origin`` names
    (:func:`repository`)."""
    return Actions(GitHub(None), repository(root))


def repository(root: Path) -> str:
    """``owner/name``, the GitHub repository the checkout at ``root`` fetches as ``origin``.

    Raises:
        ReleaseError: when ``origin`` is no remote, or names no GitHub repository.
    """
    try:
        url = git(root, "remote", "get-url", "origin").strip()
    except GitError as error:
        raise ReleaseError(f"the checkout has no remote origin to read the update workflow's "
                           f"runs from: {error}") from error
    if (named := _REMOTE.fullmatch(url)) is None:
        raise ReleaseError(f"origin is {url!r}, which names no GitHub repository to read the "
                           "update workflow's runs from")
    return named["repository"]


def read(root: Path, base: str, now: datetime, actions: Callable[[], Actions] | None,
         read_journal: Callable[[str], str] | None = None) -> Update | Judged:
    """The Monday update at ``now``: while production's tree ``base`` holds the workflow, as
    its runs on GitHub say (``actions``), and this host's journal is not read; else as the
    journal ``read_journal`` answers for each of :data:`HOST`, and GitHub is not read: the first
    step that refuses the release, or the last, the publish, where none does.

    Raises:
        ReleaseError: when the one that must be read was given no way to read it, ``base``'s
            repository cannot be named (:func:`repository`), or a record of the journal is
            refused (:func:`tools.release._journal.runs`).
        tools.quill.door.GitHubError, requests.RequestException: when GitHub cannot be read.
        subprocess.CalledProcessError, OSError: when the journal cannot be read.
    """
    if not git(root, "ls-tree", "--name-only", base, "--", WORKFLOW).strip():
        steps = [_journal.read(step, now, read_journal) for step in HOST]
        return next((step for step in steps if step.refusals), steps[-1])
    if actions is None:
        raise ReleaseError(f"production's tree holds {WORKFLOW}, and no way to read its runs "
                           "was given")
    reader = actions()
    page = f"https://github.com/{reader.repository}/actions/workflows/{NAME}"
    return Update(now, page, _newest(reader, now - STALE_AFTER))


def _newest(reader: Actions, since: datetime) -> Published | None:
    """The newest run on :data:`BRANCH` created at or after ``since`` whose :data:`JOB`
    succeeded, as GitHub lists its jobs, dated by when the :data:`REFRESH` listed beside it
    started; None when there is none."""
    for run in _runs(reader, since):
        with reading(f"the jobs of the update workflow's run {run['id']}"):
            jobs = reader.github.rest(
                "GET", f"/repos/{reader.repository}/actions/runs/{run['id']}/jobs")["jobs"]
        if any(job["name"] == JOB and job["conclusion"] == "success" for job in jobs):
            refreshed = next(job["started_at"] for job in jobs if job["name"] == REFRESH)
            return Published(datetime.fromisoformat(refreshed), run["html_url"])
    return None


def _runs(reader: Actions, since: datetime) -> Iterator[dict]:
    """The update workflow's runs on :data:`BRANCH`, newest first, as far back as the first
    created before ``since``, which is not yielded."""
    number = 1
    while True:
        with reading(f"the update workflow's runs on {BRANCH}, page {number}"):
            runs = reader.github.rest(
                "GET", f"/repos/{reader.repository}/actions/workflows/{NAME}/runs"
                f"?branch={BRANCH}&per_page={PAGE}&page={number}")["workflow_runs"]
        for run in runs:
            if datetime.fromisoformat(run["created_at"]) < since:
                return
            yield run
        if len(runs) < PAGE:
            return
        number += 1
