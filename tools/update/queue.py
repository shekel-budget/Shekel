"""The daily update queue on GitHub (ruling#2449): each open pull request of Dependabot or the
update App read, and put in ``dev``'s merge queue or told to the plan tracker as the decisions
every host shares say (:mod:`tools.update.judge`).  The switch-over to this computer's Gitea
(step#4383) deletes this module; :mod:`tools.update.gitea_queue` is Gitea's.

**It runs main's own code** (``.github/workflows/updates.yml``'s ``queue`` job), holding the
update App's token (ruling#2448), the secrets the tracker's door takes
(:mod:`tools.ci.plan_door`), and only the ``landing`` group's packages; GitHub hands the App's
key and the tracker's alerts' key only to a job of a run on ``main`` (the environment
``update``, ruling#2472), so they are used by code already released and never by a pull
request's.

**Which pull requests**: each open one of this repository (none from a fork) opened by
Dependabot or by the App, as GraphQL names a bot: by its slug, ``dependabot``, where REST says
``dependabot[bot]`` (measured on #626, 2026-10-31); the App's is the one the mint of its token
names (:data:`tools.update.app.SLUG_VARIABLE`, ruling#4394), so the App whose key the run
holds is the App whose pull requests it judges.

- **Into ``main``**: a Dependabot security update, which ignores the config's
  ``target-branch``, is retargeted to ``dev`` (:func:`_retarget`) and judged on a later run,
  once GitHub has made its trial merge there.
- **Into ``dev``**: judged on its trial merge (``potentialMergeCommit``), fetched by its sha,
  whose second parent must be the head GitHub named (:func:`_onto`); where that waits for no
  card, on its own change too, from the merge base GitHub's compare names for the head and that
  merge's first parent, fetched alone by its sha (:func:`_made_on`); and put in the merge queue
  by ``enqueuePullRequest`` with ``expectedHeadOid`` (:func:`_enqueue`), so GitHub adds it only
  at that head, and the entry records the head it merges (``MergeQueueEntry.headCommit``).

**Removed from the merge queue at its head**: GitHub took it out of the queue (a check failed on
top of ``dev``, say) after testing the head it has now, which the removal says: it names the
merge queue's own trial merge, whose second parent is the head tested (measured 2026-11-01 on
#589 and #592).  A removal that tested another head, as one a push causes does (the publish
moving a queued ``update/lock``), or that names no merge, is none at the new head, which is
judged afresh.

**One refusal is told once per pull request**: a change the Monday refresh prepares alone whose
moved requirement uv cannot lock carries ``pyproject.toml`` alone, which pins no version, so the
walk reads no major in it and it waits on that one refusal, whichever major its requirement
later moves to.  Such a pull request's own checks fail by design (the landing check refuses it
with no card), so they tell nothing more, nor do those of any change the refresh prepares alone:
not while its trial merge waits for a card, nor once a session has taken its change into
``dev``, when its trial merge waits for none but its own change still does, so it is left, told
nothing, until the Monday publish deletes its branch (:mod:`tools.update.judge`'s sixth
decision, ruling#5556).

**Why the queue and not auto-merge** (measured 2026-10-31): GitHub's ``AutoMergeRequest`` holds
no head commit, and its documentation turns auto-merge off on a push only when the pusher has
no write access, so a pull request auto-merge was enabled on would later merge a head this run
never judged.

**A trial merge GitHub has not made** reads ``UNKNOWN`` while GitHub makes it in the
background, which the read itself starts (measured on #626 and #628: a read seconds later held
it); GitHub's documentation directs a re-read after a wait, which is the one every host shares
(:func:`tools.update.judge._waited`).

Usage, at the root of a checkout whose ``origin`` is this repository, which serves each trial
merge with no credential, being public::

    UPDATE_TOKEN=<token> UPDATE_APP_SLUG=<the App's slug> GITHUB_REPOSITORY=<owner>/<name> \
        PLAN_CI_ACCESS_ID=<id> PLAN_CI_ACCESS_SECRET=<secret> PLAN_ALERT_KEY=<key> \
        python -m tools.update.queue

It prints a line for each pull request it reads, what it did and why, and the plan's answer for
each it told.  Exit status: 0 each one read and done; 1 a read or a write failed, or the plan
took nothing it was told of one (a door secret unset among the reasons), each other pull request
still tried, or a variable it starts with is unset, saying which.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import requests

from tools.ci.gitcmd import MAIN, git
from tools.ci.plan_door import Answer, Route, posted
from tools.ci.repo_root import REPO
from tools.quill.door import GitHub, GitHubError, paged, reading
from tools.update import judge
from tools.update.app import (
    INTO,
    REPOSITORY_VARIABLE,
    SLUG_VARIABLE,
    TOKEN_VARIABLE,
    bot_of,
    unset,
)
from tools.update.teller import UPDATE, told

#: Dependabot, as GraphQL names its bot (measured on #626, 2026-10-31).
DEPENDABOT = "dependabot"
#: The branch a security update is moved off.
OFF = MAIN.partition("/")[2]

#: GitHub's ``mergeable`` for a trial merge it has made, for one it is still making, and for
#: a head that conflicts with its base.
_MADE, _MAKING, _CONFLICTS = "MERGEABLE", "UNKNOWN", "CONFLICTING"
#: GitHub's ``statusCheckRollup`` state when every check at a commit passed, and the states
#: when one failed or errored.
_PASSED = "SUCCESS"
_FAILED = frozenset({"FAILURE", "ERROR"})
#: GitHub's name for a removal from the merge queue, whose ``beforeCommit`` is the merge queue's
#: own trial merge, its second parent the head it tested (measured 2026-11-01 on #589 and #592,
#: each removed for ``failed_checks``).
_REMOVED = "RemovedFromMergeQueueEvent"

#: What the run reads of each pull request.
_FIELDS = """number id url title headRefName isDraft isCrossRepository isInMergeQueue baseRefName
headRefOid mergeable author { __typename login } potentialMergeCommit { oid }
commits(last: 1) { nodes { commit { oid statusCheckRollup { state } } } }
timelineItems(last: 1, itemTypes: [REMOVED_FROM_MERGE_QUEUE_EVENT]) { nodes { __typename
... on RemovedFromMergeQueueEvent { reason beforeCommit { parents(first: 2) { nodes { oid } }
} } } }"""
#: A page of the repository's open pull requests.
_OPEN = """query($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 100, after: $after) {
      nodes { %s }
      pageInfo { hasNextPage endCursor }
    }
  }
}""" % _FIELDS
#: One pull request, read again.
_ONE = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) { %s } }
}""" % _FIELDS
#: A pull request put in its base branch's merge queue only at the head named.
_ENQUEUE = """mutation($id: ID!, $head: GitObjectID!) {
  enqueuePullRequest(input: {pullRequestId: $id, expectedHeadOid: $head}) {
    mergeQueueEntry { position }
  }
}"""


@dataclass(frozen=True)
class Pull(judge.Pull):
    """An open pull request as the run reads it from GitHub, beside what the decisions read of it
    (:class:`tools.update.judge.Pull`): its GraphQL ``node`` id; ``bot``, the slug of the bot that
    opened it, None when no bot did; whether it is from a ``fork``; and GitHub's ``mergeable``
    and its trial ``merge`` (None until made)."""

    node: str
    bot: str | None
    fork: bool
    mergeable: str
    merge: str | None


def _tested(removal: dict) -> str | None:
    """The head the merge queue tested before ``removal``, a removal from it as GraphQL
    answers :data:`_FIELDS`: its trial merge's second parent; None where it names no merge of
    two parents."""
    merge = removal.get("beforeCommit")
    parents = [parent["oid"] for parent in merge["parents"]["nodes"]] if merge else []
    return parents[1] if len(parents) == 2 else None


def _pull(node: dict) -> Pull:
    """A pull request as GraphQL's answer to :data:`_FIELDS` describes it."""
    last = node["commits"]["nodes"]
    rollup = (last[0]["commit"]["statusCheckRollup"]
              if last and last[0]["commit"]["oid"] == node["headRefOid"] else None)
    latest = node["timelineItems"]["nodes"]
    removal = latest[0] if latest and latest[0]["__typename"] == _REMOVED else None
    return Pull(
        number=node["number"], node=node["id"], url=node["url"], title=node["title"],
        branch=node["headRefName"], base=node["baseRefName"], head=node["headRefOid"],
        standing=judge.Standing(
            node["isDraft"], node["isInMergeQueue"],
            checks=rollup["state"] if rollup else None,
            removed=(removal["reason"] if removal and _tested(removal) == node["headRefOid"]
                     else None)),
        bot=bot_of(node), fork=node["isCrossRepository"], mergeable=node["mergeable"],
        merge=(node["potentialMergeCommit"] or {}).get("oid"),
    )


def _open(github: GitHub, repository: str) -> list[Pull]:
    """Every open pull request of ``repository``, page by page."""
    owner, name = repository.split("/", 1)
    nodes, _ = paged(partial(github.graphql, _OPEN, owner=owner, name=name),
                     lambda answer: answer["repository"]["pullRequests"],
                     f"the open pull requests of {repository}")
    return [_pull(node) for node in nodes]


def _read(github: GitHub, repository: str, number: int) -> Pull:
    """Pull request ``number`` of ``repository``, read again."""
    owner, name = repository.split("/", 1)
    with reading(f"pull request #{number} of {repository}"):
        answer = github.graphql(_ONE, owner=owner, name=name, number=number)
    return _pull(answer["repository"]["pullRequest"])


@dataclass(frozen=True)
class Queue:
    """One run of the queue: ``github``, under the App's token; the ``repository`` it reads;
    ``app``, the App's slug, as GraphQL names the bot that opens its pull requests; ``root``,
    the checkout it judges each trial merge in; ``sleep``, its wait between reads of a trial
    merge GitHub has not made (:class:`tools.update.judge.Judge`); and ``send``, how it posts what
    it tells to the plan tracker's door (:func:`tools.ci.plan_door.posted`)."""

    github: GitHub
    repository: str
    app: str
    root: Path
    sleep: Callable[[float], None]
    send: Callable[[Route, object], Answer]


def _fetched(root: Path, commit: str, depth: int) -> None:
    """Fetch ``commit`` by its sha into the repository at ``root``: with ``depth`` generations of
    it alone where that repository is shallow already (the workflow's checkout, at depth 1),
    since a fetch with no depth there pulls each commit of ``dev`` the checkout cannot see; and
    with no depth in a full clone, where a fetch with one records each commit at that depth as a
    shallow boundary however much of its history the clone holds, cutting every walk across it
    (measured 2026-11-01: run in a worktree, it turned the object store every worktree shares
    shallow, ``dev`` read as one commit).

    Raises:
        tools.ci.gitcmd.GitError: when git cannot fetch it.
    """
    shallow = git(root, "rev-parse", "--is-shallow-repository").strip() == "true"
    git(root, "fetch", "--quiet", "--no-tags", *([f"--depth={depth}"] if shallow else []),
        "origin", commit)


def _onto(root: Path, pull: Pull) -> str | None:
    """The commit ``pull``'s trial merge, fetched into the repository at ``root`` by its sha with
    its two parents (:func:`_fetched`), merges its head onto: its first parent; None when it is
    no merge of the head judged (its second parent not ``pull``'s head).

    Raises:
        tools.ci.gitcmd.GitError: when git cannot fetch or read it.
    """
    _fetched(root, pull.merge, 2)
    parents = git(root, "rev-parse", f"{pull.merge}^@").split()
    return parents[0] if len(parents) == 2 and parents[1] == pull.head else None


def _made_on(github: GitHub, repository: str, root: Path, onto: str, head: str) -> str:
    """The commit ``head``'s own change is made on, its merge base with ``onto``, as GitHub's
    compare of the two in ``repository`` names it (``merge_base_commit``: measured 2026-12-21 on
    #91, its head's one parent, as git found it too), fetched alone into the repository at
    ``root`` (:func:`_fetched`): a shallow checkout holds too little of either's history for git
    to find it there.

    Raises:
        tools.quill.door.GitHubError: when GitHub refuses the compare.
        requests.RequestException: when GitHub cannot be reached.
        tools.ci.gitcmd.GitError: when git cannot fetch it.
    """
    compared = github.rest("GET", f"/repos/{repository}/compare/{onto}...{head}")
    base = compared["merge_base_commit"]["sha"]
    _fetched(root, base, 1)
    return base


def _retarget(github: GitHub, repository: str, pull: Pull) -> None:
    """Move ``pull``'s base from :data:`OFF` to :data:`INTO`."""
    github.rest("PATCH", f"/repos/{repository}/pulls/{pull.number}", {"base": INTO})


def _enqueue(github: GitHub, pull: Pull) -> None:
    """Put ``pull`` in its base branch's merge queue, only at its head as read."""
    github.graphql(_ENQUEUE, id=pull.node, head=pull.head)


class _OnGitHub(judge.Host[Pull]):
    """GitHub, as the decisions ask it (:class:`tools.update.judge.Host`), for one ``queue``."""

    name = "GitHub"
    refusals = (GitHubError, requests.RequestException)
    passed, failed = _PASSED, _FAILED
    moves = "a Dependabot rebase, or the next Monday's update"
    untried = "had made no trial merge of it"

    def __init__(self, queue: Queue) -> None:
        """Ask GitHub as ``queue`` does."""
        self._queue = queue

    @property
    def accounts(self) -> frozenset[str]:
        """Dependabot, and the App whose token the run holds."""
        return frozenset({DEPENDABOT, self._queue.app})

    def opened(self) -> tuple[list[Pull], int]:
        """Each open pull request by one of :attr:`accounts`, and how many are open in all."""
        pulls = _open(self._queue.github, self._queue.repository)
        return [pull for pull in pulls if pull.bot in self.accounts and not pull.fork], len(pulls)

    def placed(self, pull: Pull) -> str | None:
        """One into :data:`OFF` moved to :data:`~tools.update.app.INTO`; one into any other
        branch left."""
        if pull.base == OFF:
            _retarget(self._queue.github, self._queue.repository, pull)
            return (f"retargeted from {OFF} to {INTO}, and judged on a later run, once GitHub "
                    f"has made its trial merge there")
        if pull.base != INTO:
            return f"left: it merges into {pull.base}, neither {INTO} nor {OFF}"
        return None

    def trial(self, root: Path, pull: Pull) -> judge.Trial | str | None:
        """GitHub's own trial merge of ``pull``, fetched into ``root`` (:func:`_onto`)."""
        if pull.mergeable == _CONFLICTS:
            return f"it conflicts with {INTO}"
        if self.trying(pull):
            return None
        if pull.mergeable != _MADE or pull.merge is None:
            return self.unmade()
        if (onto := _onto(root, pull)) is None:
            return (f"its trial merge {pull.merge[:12]} is not a merge of its head "
                    f"{pull.head[:12]}")
        return judge.Trial(onto, pull.merge)

    def made_on(self, root: Path, pull: Pull, trial: judge.Trial) -> str:
        """As GitHub's compare names it, fetched into ``root`` (:func:`_made_on`)."""
        return _made_on(self._queue.github, self._queue.repository, root, trial.onto, pull.head)

    def trying(self, pull: Pull) -> bool:
        """Whether GitHub was still making its trial merge."""
        return pull.mergeable == _MAKING

    def again(self, pull: Pull) -> Pull:
        """All of it, read again (:func:`_read`)."""
        return _read(self._queue.github, self._queue.repository, pull.number)

    def enqueue(self, pull: Pull) -> None:
        """:func:`_enqueue`."""
        _enqueue(self._queue.github, pull)

    def by_hand(self, pull: Pull) -> str:
        """``gh``'s command for it."""
        return f"`gh pr merge {pull.number} --merge`"


def run(queue: Queue) -> int:
    """Put each pull request of ``queue``'s repository by Dependabot or its App that moves
    pinned versions alone in the merge queue, or tell the plan tracker why not
    (:func:`tools.update.judge.run`); exit as the module says."""
    return judge.run(judge.Judge(_OnGitHub(queue), queue.repository, queue.root,
                                 partial(told, UPDATE, send=queue.send), queue.sleep))


def main(argv: Sequence[str] | None = None, root: Path = REPO,
         sleep: Callable[[float], None] = time.sleep,
         send: Callable[[Route, object], Answer] = posted) -> int:
    """Run the queue over the repository and with the token the environment names, as the App
    whose slug it names beside the token, telling the plan tracker by ``send``."""
    argparse.ArgumentParser(prog="python -m tools.update.queue",
                            description="The daily update queue (ruling#2449).",
                            ).parse_args(argv)
    if missing := unset(TOKEN_VARIABLE, SLUG_VARIABLE, REPOSITORY_VARIABLE):
        print(f"update queue: {', '.join(missing)} unset, so nothing was read",
              file=sys.stderr)
        return 1
    return run(Queue(GitHub(os.environ[TOKEN_VARIABLE]), os.environ[REPOSITORY_VARIABLE],
                     os.environ[SLUG_VARIABLE], root, sleep, send))


if __name__ == "__main__":
    sys.exit(main())
