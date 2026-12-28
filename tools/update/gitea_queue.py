"""The daily update queue on this computer's Gitea (step#4379; ruling#4995, ruling#4996): each
open pull request of Renovate's or of the Monday refresh's read, and put in ``dev``'s merge queue
or told to the plan tracker, as the decisions every host shares say (:mod:`tools.update.judge`).

**Two accounts open them.**  Renovate's (:data:`RENOVATE`) pushes branches and opens pull requests,
and may merge nothing into ``dev``.  The other is the account this runs as, which publishes the
Monday refresh and is on ``dev``'s list of who may merge.  So Renovate's token lands nothing.

**What differs from GitHub**, read in Gitea's source on 2026-12-20, at 28.4.0, which this computer
runs, and on ``main``, which becomes 29, the first with a merge queue:

- **The trial merge is made here** (:meth:`_OnGitea.trial`).  28.4.0 hands out none, and one made
  here from the head fetched and ``dev`` as it is now is a merge of that head by construction.
  So is the merge base a pull request's own change is judged from (:meth:`_OnGitea.made_on`),
  as the clone holds the history of both, where GitHub's shallow checkout asks GitHub.
- **The merge queue takes the head judged**: ``POST /pulls/{index}/merge-queue`` with
  ``head_commit_id``, refused with a 409 where the head has moved since.
- **It takes none that Gitea has not tried to merge for itself**, and answers 405 for one.  Each
  move of ``dev`` leaves every open pull request untried.  Gitea then tries one untouched for 7
  days (``DELAY_CHECK_FOR_INACTIVE_DAYS``) only once it is read alone, which a listing is not
  (``services/pull/check.go``).  So each is read alone (:meth:`_OnGitea.again`), and one ready to
  queue waits for Gitea's try of it (:func:`tools.update.judge._waited`).
- **A removal names no commit** (:func:`_removal`).  The pull request's timeline holds it, with a
  word for why, among the pushes: one with a push after it was of an earlier head, and so was one
  whose word is that the head changed.
- **The state of every check at a commit is worked out here** (:func:`_checks`), by Gitea's own
  rule: Gitea's answer combines the checks of one page alone.

**A pull request is named with its host** in what is told (:func:`_named`).  Gitea's numbers start
again from 1, and the plan holds a thing told at a place for good, so a place GitHub's queue used
would silence this one's.

Usage, at the root of a full clone (no depth) whose ``origin`` is the repository, git able to read
it::

    CREDENTIALS_DIRECTORY=<folder> python -m tools.update.gitea_queue \\
        http://127.0.0.1:3000/<owner>/<name>.git

The folder holds ``gitea``, the account and its token in the two lines git's credential helpers
answer with (``username=`` and ``password=``), as systemd hands it to the unit.  It prints a line
for each pull request it reads, what it did and why.  Exit status: 0 each one read and done; 1 a
read or a write failed, or the plan took nothing it was told of one, each other still tried, or
the credential cannot be read.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from tools.ci.gitcmd import DEV, GitError, git, tracking
from tools.ci.gitcmd import run as git_run
from tools.ci.repo_root import REPO
from tools.update import host_teller, judge
from tools.update.app import INTO
from tools.update.gitea import NOT_FOUND, Gitea, GiteaError, opened
from tools.update.gitea_access import CREDENTIALS_VARIABLE, credential
from tools.update.teller import UPDATE

#: The account Renovate opens its pull requests as (``forge/updates/renovate.yaml``'s
#: ``gitAuthor``).
RENOVATE = "shekel-renovate"

#: Gitea's words for the state of a check that has passed, and of one that has not.
_GREEN = frozenset({"success", "skipped"})
_RED = frozenset({"error", "failure", "warning"})
#: Its words for every check at a commit together: all passed, one failed, or neither yet.
_PASSED, _FAILED, _PENDING = "success", "failure", "pending"
#: A timeline's names for a push to a pull request and for its removal from the merge queue, and
#: the removal's word for a head that changed.
_PUSH, _REMOVED, _HEAD_CHANGED = "pull_push", "removed_from_merge_queue", "head_changed"


def _checks(statuses: Sequence[Mapping[str, object]]) -> str | None:
    """The state of every check at a commit whose latest ``statuses`` Gitea lists, one for each
    check, by Gitea's own rule (``CommitStatusStates.Combine``): failed where one did, passed
    where all did; None where none is reported."""
    states = {status["status"] for status in statuses}
    if not states:
        return None
    if states & _RED:
        return _FAILED
    return _PASSED if states <= _GREEN else _PENDING


def _removal(timeline: Sequence[Mapping[str, object]]) -> str | None:
    """Why Gitea removed a pull request from the merge queue at the head it has now, in Gitea's
    word, as its ``timeline``, oldest first, says; None where it did not."""
    last = next((event for event in reversed(timeline) if event["type"] in (_PUSH, _REMOVED)),
                None)
    if last is None or last["type"] == _PUSH or last["body"] == _HEAD_CHANGED:
        return None
    return str(last["body"])


@dataclass(frozen=True)
class Pull(judge.Pull):
    """An open pull request as the run reads it from Gitea, beside what the decisions read of it
    (:class:`tools.update.judge.Pull`): ``mergeable``, whether Gitea has tried to merge it into its
    base as that is now, and could."""

    mergeable: bool


def _pull(listed: Mapping) -> Pull:
    """A pull request as Gitea's listing describes it, what the listing leaves out
    (:meth:`_OnGitea.read`) not read yet."""
    return Pull(
        number=listed["number"], url=listed["html_url"], title=listed["title"],
        branch=listed["head"]["label"], base=listed["base"]["ref"], head=listed["head"]["sha"],
        standing=judge.Standing(listed["draft"], queued=False, checks=None, removed=None),
        mergeable=listed["mergeable"])


class _OnGitea(judge.Host[Pull]):
    """Gitea, as the decisions ask it (:class:`tools.update.judge.Host`)."""

    name = "Gitea"
    refusals = (GiteaError,)
    passed, failed = _PASSED, frozenset({_FAILED})
    moves = ("the next Monday's update, if dev or the update itself has moved by then; Renovate "
             "leaves a branch that holds another's commit")
    untried = "had not found that it merges"

    def __init__(self, gitea: Gitea, account: str) -> None:
        """Ask ``gitea`` as ``account``, whose token it sends."""
        self._gitea = gitea
        self._account = account

    @property
    def accounts(self) -> frozenset[str]:
        """Renovate's, and the one this runs as."""
        return frozenset({RENOVATE, self._account})

    def opened(self) -> tuple[list[Pull], int]:
        """Each open pull request by one of :attr:`accounts` from a branch of the repository's
        own, the oldest first, and how many are open in all."""
        pulls = self._gitea.listed("/pulls", state="open", sort="oldest")
        return [_pull(pull) for pull in pulls if pull["user"]["login"] in self.accounts
                and pull["head"]["repo_id"] == pull["base"]["repo_id"]], len(pulls)

    def placed(self, pull: Pull) -> str | None:
        """One into any branch but ``dev`` left: neither account opens one."""
        return None if pull.base == INTO else f"left: it merges into {pull.base}, not {INTO}"

    def read(self, pull: Pull) -> Pull:
        """``pull`` with its checks, whether it is in the merge queue, its removal from it, and
        whether Gitea finds that it merges."""
        return replace(self.again(pull), standing=judge.Standing(
            pull.standing.draft, queued=self._queued(pull),
            checks=_checks(self._statuses(pull.head)),
            removed=_removal(self._gitea.listed(f"/issues/{pull.number}/timeline"))))

    def _queued(self, pull: Pull) -> bool:
        """Whether ``pull`` is in the merge queue: Gitea holds an entry of it there, and answers
        404 where it holds none, as 28.4.0, with no merge queue, does for every one."""
        try:
            self._gitea.ask("GET", f"/pulls/{pull.number}/merge-queue")
        except GiteaError as error:
            if error.status == NOT_FOUND:
                return False
            raise
        return True

    def _statuses(self, commit: str) -> list[dict]:
        """The latest status of each check at ``commit``, every page of them."""
        found: list[dict] = []
        for page in self._gitea.pages(f"/commits/{commit}/status"):
            if not page["statuses"]:
                break
            found += page["statuses"]
        return found

    def trial(self, root: Path, pull: Pull) -> judge.Trial | str:
        """The merge of ``pull``'s head onto ``dev`` as it is now, both fetched into ``root``, made
        there as Gitea makes its own (``git merge-tree --write-tree``)."""
        ref = f"refs/remotes/origin/pull/{pull.number}"
        git(root, "fetch", "--quiet", "--no-tags", "origin",
            f"+refs/heads/{INTO}:{tracking(DEV)}", f"+refs/pull/{pull.number}/head:{ref}",
            environment={"GIT_TERMINAL_PROMPT": "0"})
        onto, head = git(root, "rev-parse", tracking(DEV), ref).split()
        if head != pull.head:
            return f"its head moved to {head[:12]} from {pull.head[:12]} while it was read"
        merged = git_run(root, "merge-tree", "--write-tree", "--no-messages", onto, head)
        if merged.returncode == 1:
            return f"it conflicts with {INTO}"
        if merged.returncode:
            raise GitError(f"git merge-tree {onto} {head}: {merged.stderr.strip()}")
        return judge.Trial(onto, merged.stdout.strip())

    def made_on(self, root: Path, pull: Pull, trial: judge.Trial) -> str:
        """As git finds it in ``root``, whose fetch of both (:meth:`trial`), at no depth in a full
        clone, holds their history."""
        return git(root, "merge-base", trial.onto, pull.head).strip()

    def trying(self, pull: Pull) -> bool:
        """Whether Gitea had not found that it merges.  Its answer is the same where it has yet to
        try, and where its try failed or conflicted (``PullRequest.Mergeable``); the trial merge
        made here has already left one that conflicts."""
        return not pull.mergeable

    def again(self, pull: Pull) -> Pull:
        """``pull`` with whether Gitea finds that it merges now, by a read of it alone, which has
        Gitea try one it has not."""
        alone = self._gitea.ask("GET", f"/pulls/{pull.number}")
        return replace(pull, mergeable=alone["mergeable"])

    def enqueue(self, pull: Pull) -> None:
        """Put ``pull`` in ``dev``'s merge queue, only at its head as read."""
        self._gitea.ask("POST", f"/pulls/{pull.number}/merge-queue",
                        body={"head_commit_id": pull.head})

    def by_hand(self, pull: Pull) -> str:
        """The page's own button."""
        return "the merge button on its page"


def _named(repository: str) -> str:
    """``repository`` as what is told names it, its host first."""
    return f"Gitea's {repository}"


def run(gitea: Gitea, account: str, root: Path,
        sleep: Callable[[float], None] = time.sleep) -> int:
    """Put each open update of ``gitea``'s repository that moves pinned versions alone in the merge
    queue as ``account``, or tell the plan tracker why not, judged in the clone at ``root`` and
    waiting by ``sleep`` (:func:`tools.update.judge.run`); exit as the module says."""
    return judge.run(judge.Judge(_OnGitea(gitea, account), _named(gitea.repository), root,
                                 partial(host_teller.told, UPDATE), sleep))


def main(argv: Sequence[str] | None = None, root: Path = REPO) -> int:
    """Run over the repository the command line names, under the credential systemd handed the
    unit."""
    parser = argparse.ArgumentParser(prog="python -m tools.update.gitea_queue",
                                     description="The daily update queue on this computer's "
                                                 "Gitea (step#4379).")
    parser.add_argument("repository", help="the address git fetches the repository from")
    args = parser.parse_args(argv)
    try:
        held = credential(os.environ.get(CREDENTIALS_VARIABLE, ""))
    except (OSError, ValueError) as error:
        print(f"update queue: no credential, so nothing was read: {error}", file=sys.stderr)
        return 1
    return run(opened(args.repository, held), held.account, root)


if __name__ == "__main__":
    sys.exit(main())
