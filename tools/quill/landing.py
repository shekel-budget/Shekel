"""Refuse a pull request whose merge writes a ship marker, or a task's done file, it may not,
or changes what production runs, more than its pinned versions, and writes none: CI's one
write rule (ruling ``balance:R-BAL359``, the ship marker; step X-cx's M2; ``R-BAL386``, a
task's done file; and ``R-BAL362``, production's files, narrowed by ruling#2351), judged at
the one gate every change into ``dev`` or ``main`` passes, since each takes a change only
through its merge queue (``R-BAL322``).

**A card shipped when its marker ``plan/ships/N`` is on ``dev`` or ``main``**
(:func:`_git.shipped`), and a release counts the money changes it carries from the markers
it brings to ``main`` (``tools/release``).  So which change may write a marker decides
what every card's state and every release's count say.  Git cannot say which change may
write a path; this check is that one rule, judged once, where the change lands, and never
reconciled after.

**What is judged is the merge that lands.**  A merge-queue group runs on the merge commit
its target becomes, and a pull request's run on the merge its job's checkout made
(``.github/actions/checkout``, ruling#5131): each a merge M whose first parent is the
target's tip, a pull request's as its event found it, and whose second the pull request's
head (a queue run's measured 2026-10-23 on every one so far, each of one pull request; X-cx
L8's ``m2_plan.md`` s.1).  So the change judged is ``M^1 -> M``
(:func:`_git.changes`): what the pull request lands, never what its branch merged from the
target.  Its number comes from the event, a queue group's from the group's branch
``gh-readonly-queue/<base>/pr-<N>-<sha>`` (:func:`named`); its base, head branch and head
commit from the forge running the job, GitHub or Gitea, at the API address its runner names
(:func:`pull_from_environment`, with the job's own token).  A merge
whose second parent is not that head -- a group of several pull requests might build one
(unmeasured) -- is not judged (exit 2), so the gate fails closed whatever GitHub builds.  A
pull request into a branch other than ``dev`` or ``main`` lands nothing on either: what it
carries is judged when that branch's own pull request lands it (exit 0, said).  A push to
``main`` was judged in ``main``'s queue, its only way in (exit 0, said).

**The rule, over each entry under ``plan/ships/`` the change writes (rules 1-7), and each
it leaves as it was (rule 8):**

1. **An entry that is no card's marker** is refused, as M's tree reads it by quill's one
   reading of a tree's markers (:func:`_git.lines_in`): a name that is no card number
   (:func:`_git.card_of`), a file in a directory below, ``plan/ships`` itself a file, or no
   file at all, a submodule's commit (a gitlink), which every reader of the markers names
   no card's.
2. **A delete passes, from any branch**: an undo, a revert of the card's merge or a
   person's "not done".  Rules 1 and 3-6 read only what a change adds or changes.
3. **A line the target branch's own line held once never comes back**, from any branch,
   the card's own included (:func:`_git.landings`, read at M's first parent).  A revert of
   the revert would re-ship the card with no change to its record, so a release would count
   none of the code it brings back (the ruling's report, finding 1).  A card undone ships
   again from a fresh claim, which writes a new line.
4. **A line the OTHER integration branch's own line took in passes only as carried from
   it**, from any branch, the card's own included -- a release, a resync, a branch that
   merged the other in: when the change BRINGS a commit of that line through which it took
   the line in (M holds it and M's first parent does not), and does not hold the commit of
   that line through which the branch later undid it (:func:`_git.landings`); that is, the
   merge that landed the card's code and marker together, judged where it landed.  A copy
   of the line, or a merge of the claim commit alone, brings no such commit, and would put
   the record where the code is not (measured 2026-10-23, ``m2_probe/f4.sh`` cases 7 and 8),
   as would a copy made after a release that brought the card's landing and its revert
   together; and a revert of the other branch's revert would re-ship the card with no
   change to its record, then refused by rule 3 at every release (M2's review, HIGH-1 and
   MEDIUM-3, measured).  A cherry-pick is a copy too: a picked marker is refused, and the
   line arrives through the merge that took it in.  Rule 7 is not asked of a carried line:
   it was judged where it first landed, and the plan has changed since (``R-BAL184``).
5. **Any other line only from ``card/N``**, card N's own claim (:func:`_git.claimed_card`), a
   branch of this repository: one of another repository is no claim.  And a change from
   ``card/N`` must add or change ``plan/ships/N``: a branch pushed again after its merge
   records nothing (the report's 5c).  Of another card's markers a claim writes, but by rule
   6's door, only a finding's whose one owner (``R-BAL395``) is N, a step, written with the
   fix by ``quill finding-file`` (ruling#1777), which only the plan says, so rule 7
   judges it: any other is refused, naming the finding's owner's branch beside its own
   claim.
6. **The records-only door** (``R-BAL363``): a change into ``main`` whose every entry, at
   any path, ADDS a card's marker may add one from any branch, for a card no commit of
   ``dev`` or ``main`` ever marked (:func:`_git.ever_marked`) and no claim was ever made for
   (:func:`_git.ever_claimed`): work that landed before records existed, vouched for by
   whoever writes the change.  A claimed card's work is the records' own, recorded by its
   claim.  It is deleted once the history cards (``R-BAL353``) are recorded.
7. **Every card rule 5 or 6 lets a change record, and every task's done file a claim
   writes, is judged by the plan tracker** (the tracker's ``QUESTIONS.md``, Q115 A), at its
   ``/ci/landing`` door, which holds the rules joining git's facts to the cards, the ones the
   sessions' commands use (the tracker's ``server/landing.py``).  This check sends the door
   git's facts of the merge (:func:`sent`, through :mod:`_ci_door`) and prints each sentence
   it answers, in its order: a card the plan lacks, or that is no work (a container, a
   ruling, a question or a task); another card's marker a claim writes that is no finding
   its card owns (rule 5's arm); a done file naming no task under the claim's card; and for
   ``card/N`` recording card N, each task under N neither done nor dropped, each commit of
   the claim naming no task under N, each finding N or a step above N owes
   (ruling#1777 and ruling#1784), and each finding a step rule 6's door records owes.  Whether a
   card shipped, which decides whether a finding is owed, is git's answer once M and the
   other branch meet (the merge of the two, AFTER below), as ``quill sync`` reads it once
   they have.
8. **No marker the change leaves as M's first parent holds it may change what ``dev`` and
   ``main`` together say of its card** (``R-BAL385``, widened by ``R-BAL390``), which rules
   1-7, reading what a change writes, never see.  A resync built by hand writes nothing on
   ``dev``'s line, yet one that keeps the marker a hotfix on ``main`` deleted would make the
   card read shipped again with no change to its record, and the next release would count
   none of its code (X-cx L8's resync probe, measured 2026-10-23); one that drops the
   marker of a hotfix ``main`` holds, keeping its code, would make the card read not
   shipped while its code runs; and one that keeps ``dev``'s line where ``main`` undid it
   and shipped the card again on a new one would leave the next release refused by rule 3
   (L1's review, measured).  So what BEFORE (the merge of M's first parent with the other
   branch) says of each card -- not shipped, shipped on a line, or a conflict -- is
   compared with what AFTER (the merge of M with it) says, each git's one merge that says
   what shipped (:func:`_git.merge`), and a card they answer differently, at a marker M
   leaves, is refused (:func:`_unwritten`), **unless the change shows the delete**
   (``R-BAL391``): where M holds no marker and AFTER settles none, a card BEFORE says
   shipped on a line passes when a commit the change brings -- M's, and neither its first
   parent's nor the other branch's -- deletes that very line in a change of its own, no
   merge (:func:`_shown`), as a delete on the target's own line passes by rule 2: a revert
   made in a branch that merged the other in, or a person's "not done".  A merge's
   resolution shows no delete, whichever its first parent, so a marker one drops is refused
   where no such commit deletes that very line, and so is a delete of an older line.  **A
   known hole** (R-BAL391's review, its M1; left open when the developer rescinded
   ``R-BAL393``, for step ``balance:X-ex``): the pass asks whether such a commit ever
   deleted that very line, never whether its delete stands at M, so a merge whose result is
   edited by hand to drop a marker, which git's own merge of its two parents keeps, lands
   where the branch deleted that line before and took it back (a revert, then a revert of
   that revert), or wrote a copy of it and deleted the copy; the card then reads not shipped
   while its code runs (measured 2026-10-23).  At such a marker the two merges differ only
   when their merge bases do, and those differ only when M brings a commit of the other
   branch its first parent lacks -- a resync, a release, a branch that merged the other in
   -- so a change bringing none can never trip it.  A marker that conflicts BEFORE is
   settled by the change: it passes, whatever AFTER settles it as -- ``dev`` re-shipped the
   card from a fresh claim while ``main`` deleted its old line, and a resync keeps
   ``dev``'s, the ruling's own pass case, a line judged where it landed -- unless the line
   AFTER holds is one the other branch's own line held once and undid, which rule 4
   refuses where a change writes it.  One that conflicts AFTER and not BEFORE refuses to
   judge; one that conflicts in both is passed over, so an app change lands in a week the
   two disagree.
9. **A change to what production runs must add, change or delete a ship marker**
   (``R-BAL362``; its reach, ``R-BAL364``, ``R-BAL400`` and ``R-BAL401``), from any branch,
   so a release counts every change production gets from the cards it brings: where
   production built from M differs from production built from M's first parent
   (:func:`_production.changed`: the files the image holds, read from its ignore file by
   Docker's own rules, and the files outside it that build or run production,
   :data:`_production.RECIPE`, each action the publish workflow loads, each file it or such
   an action names outside a comment (ruling#2573), and ``deploy/`` but its
   ``README.md`` files), a change writing no marker is refused
   (:func:`_unrecorded.refused`).  Which marker it writes, and from which branch, rules 1-8
   judge.  A release and a resync change production only with the markers they bring, which
   rules 3 and 4 judge as carried; one that brings none and still changes
   production carries code ``dev`` kept after deleting its card's marker, which no release
   could count, so it is refused as well, and a fresh claim recording that code (a marker,
   no code) lets it pass.  **The rule is per change, as ruled**, so a change writing any
   marker passes it whole, and production code recording no card rides beside that marker:
   in a release bringing another card's marker, code ``dev`` kept after a hand-written "not
   done" deleted its own card's (no quill command deletes a marker alone); in a branch that
   merged in ``main``'s hotfix, whose marker it carries, the branch's own change (S3b's
   review, its finding 3, and part 5's residual (b); both named, neither built).  And a
   change writing none is refused whatever rule 8 passes: a shown delete (``R-BAL391``) of
   the marker of a hotfix the branch merged in, keeping its code, is refused where that
   code is in the image, as ``dev`` then gains production code recording no card; resync
   first, then delete the marker on ``dev``'s own line (S3b's review, its finding 4).
   **But a change that moves pinned versions alone lands with none** (ruling#2351,
   which narrows ``R-BAL362`` so a weekly update needs no card; the release lists what
   moved, task#2353): one that changes no plan record (a marker passes rule 9 anyway; an
   update writes no record, so a change that does is judged as any other), and whose every
   path where production differs is a file that pins versions, changed in its versions
   alone, none across a major: ``uv.lock`` with no package added or removed (so no
   ``pyproject.toml`` edit beside it), a ``FROM`` line of the ``Dockerfile``, an ``image:``
   line of ``docker-compose.yml`` and a ``uses:`` line of the publish workflow, its commit the
   one its release's tag names on GitHub (:mod:`tools.quill._versions` says what each may
   move).  Anything else, a major
   included, still records a card, and where the change touches a file that pins versions
   the refusal says what more it does.

**A task's done file ``plan/tasks/T`` is judged by the same rules** (``R-BAL386``): a
task is a piece of one card, a commit inside its one pull request, done when its file is in
the merge of ``dev`` and ``main`` (``_git.shipped``) or in its card's live claim.  Rules 1-4
and 8 read each entry under ``plan/tasks/`` as they read a marker, in a task's words, in the
same walk of git's history: an entry that is no task's done file is refused, a delete passes,
a line the target held once never comes back (a task undone is done again from a fresh done
file, ``quill task-file``, never a revert of its revert), and a line of the other branch
comes only through the merge that took it in.  Rule 5 lets only a claim write one, and rule
7 then judges the task: written on ``card/N``, it must be a task under N, so the file of a
task since moved under another card is refused on N's branch.  Rule 6 is the markers' alone:
a task's file makes a change no records-only one.  And rule 7 refuses **a change from
``card/N`` recording card N while a task under N that was not dropped lacks its done file in
M**, and **while a commit of its claim names no task under N**, the commit hook's backstop:
which of the claim's commits are held to naming one is git's (:func:`_stamps.work`).  The
release tool never reads a task.

**The file naming a card's task in progress, ``plan/doing/N``, is judged in the same walk**
(ruling#2009 and ruling#2022; :mod:`tools.quill._doing`): only ``card/N`` adds or changes
it, a release or a resync carrying it as rule 4 carries a marker; a delete passes, from any
branch; and an entry there that is no card's file, or a file naming no task, is refused.

**The plan tracker's door is asked only when a card or a task must be judged**: when the
change records a card by rule 5 or 6, or a claim writes a task's done file, and only once
AFTER settles every marker, since what shipped is defined only then.  Its request carries
secrets the job is handed (:mod:`tools.ci.plan_door`): the tracker's landing key and, where it
goes through Cloudflare, Access's service token.  A run handed none (GitHub documents that a
Dependabot run and a fork's pull request get no Actions secrets) asks nothing, so there a change
that needs the door refuses to judge, and one that needs none is judged without it.

**What cannot be read refuses to judge** (exit 2): a command line naming no pull request;
the pull request, when no token, repository or API address is set, the forge answers an error
or cannot be reached, or its answer lacks a field; a merge that is not the pull request's; git; an
ignore file Docker refuses, where rule 9 reads it (:class:`_production.IgnoreFileError`); a marker
or task's done file the change leaves that conflicts AFTER and not BEFORE (rule 8); when a
card or task must be judged, a marker that conflicts AFTER; and the plan tracker's door, when
the address a job on CI's own machines is told of it is no address
(:data:`tools.ci.plan_door.DOOR`), a secret its request carries is not set or holds what no
header can, it cannot be reached, or it answers anything but its refusals, still down for now
after about a minute of asking again (:func:`_ci_door.refusals`).

Usage, at the repository root::

    python -m tools.quill.landing <event> <merge-sha> <pull>

``<event>`` is the workflow's event name, ``<merge-sha>`` the commit the job checked out, and
``<pull>`` a pull request's number or a queue group's branch.  Exit status: 0 nothing
refused; 1 refused, each reason printed; 2 nothing judged, saying why.
"""
from __future__ import annotations

import re
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property
from operator import attrgetter
from pathlib import Path

import requests

from tools.ci import plan_door
from tools.ci.arcs import REPO
from tools.ci.environment import NotSet, variable
from tools.ci.gitcmd import DEV, FULL_ID, MAIN, GitError, git, is_ancestor, tracking
from tools.ci.plan_door import DoorError
from tools.quill import _ci_door, _doing, _git, _names, _production, _stamps, _unrecorded
from tools.quill._ci_door import Merge
from tools.quill._exits import described
from tools.quill._github import GitHub, GitHubError, reading

#: The environment variable holding the job's own token, which reads the pull request.
PULL_TOKEN_VARIABLE = "GITHUB_TOKEN"
#: The environment variable naming the repository the run is of (a runner default).
REPOSITORY_VARIABLE = "GITHUB_REPOSITORY"
#: The environment variable holding the address of the REST API of the forge running the job (a
#: runner default, on GitHub and on Gitea), so nothing here tells one from the other.
API_VARIABLE = "GITHUB_API_URL"
#: The environment variables holding the three secrets the plan tracker's door is asked with,
#: as its client reads them (:mod:`tools.ci.plan_door`, its landing route's, through
#: Cloudflare): the job hands each to the check under its name.
DOOR_VARIABLES = (plan_door.ACCESS_ID, plan_door.ACCESS_SECRET, plan_door.LANDING.key)
#: Each integration branch, by the name a pull request's base gives it, with its full name.
BRANCHES = {branch.partition("/")[2]: tracking(branch) for branch in (DEV, MAIN)}
#: A pull request's number, as an event names it.
_PULL = re.compile(r"(?P<number>[1-9][0-9]*)")
#: A merge-queue group's branch, which names the last pull request it merges.
_QUEUED = re.compile(r"(?:refs/heads/)?gh-readonly-queue/.+/pr-(?P<number>[1-9][0-9]*)"
                     rf"-(?:{FULL_ID.pattern})")
#: The verb each status of a written entry reads as.
_VERBS = {"A": "adds", "M": "changes", "T": "changes the type of"}


@dataclass(frozen=True)
class _Said:
    """How a sentence names one kind of record the rule judges: ``noun`` (``card``),
    ``record`` (``marker``) and ``state`` (``shipped``); ``again``, making one read so again
    with no change to its record, ``{s}`` the verb's ending and ``{it}`` what it is said of
    (``re-ship{s} {it}``); ``redo``, how one undone is so again from a new line, and
    ``fresh``, the command writing one, each ``{n}`` its number; and ``whether``, what a
    conflict on such records leaves unknown (``those cards shipped``)."""

    noun: str
    record: str
    state: str
    again: str
    redo: str
    fresh: str
    whether: str


@dataclass(frozen=True)
class _Kind:
    """One kind of record the rule judges, each a file under ``directory``: ``path``, the
    file of a number, and ``of``, the number a path names, None for any other path;
    ``conflicts``, its paths that conflict in a merge (:class:`_git.Merged`); ``counted``,
    whether a release counts the code one records; and ``said``, its words."""

    directory: str
    path: Callable[[int], str]
    of: Callable[[str], int | None]
    conflicts: Callable[[_git.Merged], tuple[str, ...]]
    counted: bool
    said: _Said


#: A card's ship marker (R-BAL359), whose code a release counts (``tools/release``).
_CARDS = _Kind(_git.MARKERS, _git.marker, _git.card_of, attrgetter("conflicts"), True, _Said(
    "card", "marker", "shipped", "re-ship{s} {it}",
    "a card undone ships again from a fresh claim (quill claim {n}), which writes a new line",
    "claim card {n} again (quill claim {n}), which writes a new line", "those cards shipped"))
#: A task's done file (R-BAL386), which no release reads.
_TASKS = _Kind(_git.TASKS, _git.task_file, _names.task_of, attrgetter("task_conflicts"), False,
               _Said("task", "done file", "done", "mark{s} {it} done again",
                     "a task undone is done again from a fresh done file (quill task-file "
                     "task#{n}), which writes a new line",
                     "write task {n}'s done file again (quill task-file task#{n}), which writes "
                     "a new line", "those tasks are done"))
#: Each kind of record, cards first, the order the rule names them in.
_KINDS = (_CARDS, _TASKS)
#: Each kind's directory, which one walk of git's history reads together.
_DIRECTORIES = tuple(kind.directory for kind in _KINDS)
#: Each kind's directory and the one holding each card's file naming its task in progress
#: (:mod:`_doing`): what M's tree is read for, and the other branch's one walk.
_WALKED = (*_DIRECTORIES, _names.DOING)


class CannotJudge(ValueError):
    """What the forge says of the pull request, or the merge checked out, cannot be judged."""


@dataclass(frozen=True)
class PullRequest:
    """What the forge says of the pull request a run judges: its ``number``; ``base``, the
    branch it merges into; ``head``, its branch, None when that branch is not this
    repository's (a fork's, or one since deleted), so no claim; and ``head_sha``, the
    commit it merges."""

    number: int
    base: str
    head: str | None
    head_sha: str


@dataclass(frozen=True)
class Landing:
    """One pull request's merge as the rule reads it: in ``root``, ``merge`` (M) lands
    ``pull`` on ``onto``, M's first parent; ``entries``, every entry M changes against it
    (:func:`_git.changes`).  What the rules read of git beyond these is read once, when a
    rule first asks (a frozen dataclass admits ``cached_property``, which writes the
    instance's dict directly), so rules 3, 4 and 8 read one walk of each line."""

    root: Path
    merge: str
    onto: str
    pull: PullRequest
    entries: tuple[_git.Entry, ...]

    @property
    def target(self) -> str:
        """The branch the pull request lands on, by its full name."""
        return BRANCHES[self.pull.base]

    @property
    def claim(self) -> int | None:
        """The card whose claim the pull request's head is (:func:`_git.claimed_card`), if
        any: a branch of another repository is none."""
        return _git.claimed_card(self.pull.head) if self.pull.head else None

    @property
    def other(self) -> str:
        """The other integration branch, by its full name."""
        return next(ref for name, ref in BRANCHES.items() if name != self.pull.base)

    @cached_property
    def lines(self) -> Mapping[str, Mapping[int, str]]:
        """By directory, each card whose marker M's tree holds, each task whose done file it
        holds and each card whose file naming its task in progress it holds, with that file's
        line, by quill's one reading of a tree's records (:func:`_git.lines_in`)."""
        return {directory: _git.lines_in(self.root, self.merge, directory)[0]
                for directory in _WALKED}

    @cached_property
    def records(self) -> Mapping[str, tuple[_git.Entry, ...]]:
        """By directory, as :attr:`lines` reads them, each entry M changes there: an add, a
        change or a delete of a record, or of a path there that is none (rule 1)."""
        return {directory: tuple(entry for entry in self.entries if _under(entry.path, directory))
                for directory in _WALKED}

    @cached_property
    def held(self) -> Mapping[tuple[str, str], tuple[_git.Took, ...]]:
        """The lines of markers and task files the target's own line took in, read at M's
        first parent, with the commits that took each in and undid it
        (:func:`_git.landings`)."""
        return _git.landings(self.root, self.onto, _DIRECTORIES)

    @cached_property
    def carried(self) -> Mapping[tuple[str, str], tuple[_git.Took, ...]]:
        """The lines of markers, task files and files naming a card's task in progress the
        other branch's own line took in, with the commits that took each in and undid it
        (:func:`_git.landings`)."""
        return _git.landings(self.root, self.other, _WALKED)

    def carries(self, entry: _git.Entry) -> bool:
        """Rule 4: whether ``entry``, a line the change writes, is one the other branch's own
        line took in that the change carries from it (:func:`_carried`)."""
        took = self.carried.get((entry.path, entry.blob))
        return bool(took) and _carried(self, took)

    @cached_property
    def deleted(self) -> frozenset[tuple[str, str]]:
        """Each line of a marker or a task file, as ``(path, blob)``, that a commit the change
        brings deletes there, in a change of its own: a commit M holds and neither its first
        parent nor the other branch does, and no merge (:func:`_git.marker_changes`), so a
        delete it shows in history (``R-BAL391``).  A merge's resolution is never one,
        whichever its first parent: a marker it drops shows no delete.  A delete counts
        whether or not a later commit brings that line back (the module's rule 8, its known
        hole)."""
        brought = (self.merge, f"^{self.onto}", f"^{self.other}")
        return frozenset((change.entry.path, change.was)
                         for change in _git.marker_changes(self.root, brought, no_merges=True,
                                                           directories=_DIRECTORIES)
                         if change.entry.blob is None and change.was is not None)

    @cached_property
    def facts(self) -> _Facts:
        """What rule 6 reads of git for the change (:func:`_facts`), read once: rules 5 and 7
        each ask it."""
        return _facts(self)

    def of(self, kind: _Kind, entry: _git.Entry) -> int | None:
        """The card or task whose record of ``kind`` ``entry``, an entry M changes, is, as
        M's tree reads it (:attr:`lines`), so rule 1 gives every reader of the records'
        answer: None for a delete, and for an entry that is no such record -- a name that is
        no number (``kind.of``), or no file, a submodule's commit (a gitlink)."""
        number = kind.of(entry.path)
        if number is None or entry.blob is None:
            return None
        return number if number in self.lines[kind.directory] else None


@dataclass(frozen=True)
class _Facts:
    """What rule 6 reads of git for a change that writes a marker or a task's done file:
    ``records_only``, whether the change is one it reads (into ``main``, every entry an
    added marker); and for such a change, ``claimed``, the cards a claim was ever made for,
    and ``door``, its cards neither that, nor ever marked on ``dev`` or ``main``, nor the
    card of the pull request's own claim."""

    records_only: bool
    claimed: frozenset[int]
    door: frozenset[int]


def pull_request(number: int, answer: object, repository: str) -> PullRequest:
    """Pull request ``number`` as the forge's REST answer ``answer`` describes it, in the one
    shape GitHub and Gitea share, its head branch read as a claim only when it is a branch of
    ``repository``.

    Raises:
        CannotJudge: when the answer lacks a field the rule reads, or holds one that is no
            text.
    """
    try:
        base, head = answer["base"]["ref"], answer["head"]
        branch, sha, repo = head["ref"], head["sha"], head["repo"]
        owner = None if repo is None else repo["full_name"]
    except (KeyError, TypeError) as error:
        raise CannotJudge(
            f"the forge's answer for pull request #{number} lacks {error}") from error
    if not all(isinstance(value, str) for value in (base, branch, sha)) or not isinstance(
            owner, str | None):
        raise CannotJudge(f"the forge's answer for pull request #{number} holds a base, head or "
                          "head repository that is no text")
    return PullRequest(number, base, branch if owner == repository else None, sha)


def pull_from_environment(number: int) -> PullRequest:
    """Pull request ``number`` of the repository :data:`REPOSITORY_VARIABLE` names, read
    from the API :data:`API_VARIABLE` names with the token :data:`PULL_TOKEN_VARIABLE` holds
    (:func:`pull_request`).

    Raises:
        NotSet: when any of the three variables is unset or empty.
        CannotJudge: as :func:`pull_request` raises it.
        _github.GitHubError: when the forge answers the read with an error.
        requests.RequestException: when the forge cannot be reached.
    """
    token = variable(PULL_TOKEN_VARIABLE, "the pull request cannot be read")
    repository = variable(REPOSITORY_VARIABLE, "the pull request cannot be read")
    api = variable(API_VARIABLE, "the pull request cannot be read")
    with reading(f"pull request #{number} of {repository}"):
        answer = GitHub.at(api, token).rest("GET", f"/repos/{repository}/pulls/{number}")
    return pull_request(number, answer, repository)


def named(args: list[str]) -> int | None:
    """The pull request a command line names (the module's usage): a pull request's number
    for ``pull_request``, the number a queue group's branch ends with for ``merge_group``,
    each beside a full commit id; None for any other command line."""
    if len(args) != 3 or not FULL_ID.fullmatch(args[1]):
        return None
    event, _, pull = args
    found = {"pull_request": _PULL, "merge_group": _QUEUED}.get(event)
    match = found.fullmatch(pull) if found else None
    return int(match.group("number")) if match else None


def _landing(root: Path, merge: str, pull: PullRequest) -> Landing:
    """What the merge ``merge`` lands of ``pull`` (:class:`Landing`).

    Raises:
        CannotJudge: when ``merge`` is not a merge of two parents whose second is
            ``pull``'s head.
        tools.ci.gitcmd.GitError: when git cannot read ``merge`` or its change.
    """
    _, *parents = git(root, "rev-list", "--parents", "-n", "1", merge).split()
    if len(parents) != 2 or parents[1] != pull.head_sha:
        raise CannotJudge(
            f"{merge[:12]} is not a merge of pull request #{pull.number}'s head "
            f"{pull.head_sha[:12]} into its base (its parents: "
            f"{', '.join(parent[:12] for parent in parents) or 'none'})")
    return Landing(root, merge, parents[0], pull, _git.changes(root, parents[0], merge))


def _under(path: str, directory: str) -> bool:
    """Whether ``path`` is under ``directory``, as git's pathspec reads it there: the
    directory's own name, or any path below it."""
    return path == directory or path.startswith(f"{directory}/")


def _kind_of(path: str) -> _Kind | None:
    """The kind of record whose directory ``path`` is under (:func:`_under`); None for any
    other path."""
    return next((kind for kind in _KINDS if _under(path, kind.directory)), None)


def _facts(landing: Landing) -> _Facts:
    """What rule 6 reads of git for ``landing``'s written markers (:class:`_Facts`): an entry
    that is no marker, a task's file among them, makes a change no records-only one.  The
    head's own claim is a claim made for its card, whether or not this clone tracks its
    branch, so its card never passes the door (the door's contract refuses a request saying
    it does, as CI's defect)."""
    root, entries = landing.root, landing.entries
    records_only = landing.target == tracking(MAIN) and all(
        entry.status == "A" and landing.of(_CARDS, entry) is not None for entry in entries)
    claimed = _git.ever_claimed(root) if records_only else frozenset()
    door = (frozenset(landing.of(_CARDS, entry) for entry in entries) - _git.ever_marked(root)
            - claimed - {landing.claim} if records_only else frozenset())
    return _Facts(records_only, claimed, door)


def _carried(landing: Landing, took: Iterable[_git.Took]) -> bool:
    """Rule 4: whether the change brings one of the commits ``took`` names, through which
    the other branch's own line took a line in, without the commit through which it undid
    it."""
    root, merge = landing.root, landing.merge
    return any(is_ancestor(root, each.sha, merge) and not is_ancestor(root, each.sha, landing.onto)
               and (each.until is None or not is_ancestor(root, each.until, merge))
               for each in took)


def _unclaimed(landing: Landing, entry: _git.Entry, number: int) -> str:
    """Why ``entry``, a written marker of card ``number`` that no rule passes, is refused."""
    facts = landing.facts
    if facts.records_only:
        before = (f"a claim was made for card {number}" if number in facts.claimed
                  else f"card {number} was marked on {DEV} or {MAIN} before")
        return (f"{entry.path}: a change that only adds markers records work landed before "
                f"records existed, but {before}, so only {_git.card_branch(number)} may "
                "record it")
    return (f"{entry.path}: {landing.pull.head or 'a branch of another repository'} "
            f"{_VERBS.get(entry.status, 'writes')} it, but only card {number}'s own claim, "
            f"{_git.card_branch(number)}, may record it")


def _stray(kind: _Kind, entry: _git.Entry) -> str:
    """Rule 1: why ``entry``, which the change adds or changes under ``kind``'s directory and
    which is no record of it (:meth:`Landing.of`), is refused."""
    said = kind.said
    if (number := kind.of(entry.path)) is None:
        return (f"{entry.path}: no {said.noun}'s {said.record} is named so (a {said.record} is "
                f"the file {kind.directory}/<{said.noun} number>), so no change may add or "
                "change it")
    return (f"{entry.path}: a {said.record} is a file, and what this change writes there is "
            f"none (a submodule's commit), which no reader counts as {said.noun} {number}'s "
            f"{said.record}, so no change may add or change it")


def _unfiled(landing: Landing, entry: _git.Entry, number: int) -> str:
    """Rule 5: why ``entry``, task ``number``'s done file, written by a change from no claim,
    is refused."""
    return (f"{entry.path}: {landing.pull.head or 'a branch of another repository'} "
            f"{_VERBS.get(entry.status, 'writes')} it, but a task's done file is written only "
            f"on the claim of the card the task is under (quill task-file task#{number} writes "
            "it there)")


def _claimed(landing: Landing, kind: _Kind, entry: _git.Entry,
             number: int) -> tuple[str | None, int | None]:
    """Rules 5 and 6 over ``entry``, card or task ``number``'s file of ``kind``, which no
    earlier rule settled: why it is refused, or None; and the card or task rule 7 must judge,
    or None.  A marker passes through the records-only door, and from a claim when it is the
    claim's own card's, or a finding the claim's card owns, which rule 7 then judges; a
    task's done file from a claim, whose card rule 7 then judges the task is under."""
    if landing.claim is not None or (kind is _CARDS and number in landing.facts.door):
        return None, number
    if kind is _TASKS:
        return _unfiled(landing, entry, number), None
    return _unclaimed(landing, entry, number), None


def _written(landing: Landing, kind: _Kind, entry: _git.Entry) -> tuple[str | None, int | None]:
    """Rules 1 and 3-6 over ``entry``, a path the change adds or changes under ``kind``'s
    directory: why it is refused, or None; and the card or task rule 7 must judge, or
    None."""
    if (number := landing.of(kind, entry)) is None:
        return _stray(kind, entry), None
    said, it = kind.said, f"{kind.said.noun} {number}"
    if (entry.path, entry.blob) in landing.held:
        counted = ", and a release would count none of the code it brings back"
        return (f"{entry.path}: {_git.shown(landing.target)} held this very line once and undid "
                f"it, so it would {said.again.format(s='', it=it)} with no change to its "
                f"record{counted if kind.counted else ''}: {said.redo.format(n=number)}"), None
    if landing.carries(entry):
        return None, None
    if (entry.path, entry.blob) in landing.carried:
        other = _git.shown(landing.other)
        return (f"{entry.path}: {other} took this very line in, but this change does not bring "
                "the commit through which it did, or holds the one through which it undid it, "
                f"so it would record {it} where its code is not, or "
                f"{said.again.format(s='', it='it')} with no change to its record: the line "
                f"comes from {other} only through the merge that took it in, and "
                f"{said.redo.format(n=number)}"), None
    return _claimed(landing, kind, entry, number)


def _judged(landing: Landing) -> tuple[list[str], dict[str, set[int]]]:
    """One sentence for each refusal of rules 1-6 over ``landing``'s entries under
    :data:`_git.MARKERS` and :data:`_git.TASKS`, then of :mod:`_doing`'s over those under
    :data:`_names.DOING`, and the cards it records and the tasks it writes a done file of that
    rule 7 must judge, by directory."""
    written = [(kind, entry) for entry in landing.entries
               if entry.blob is not None and (kind := _kind_of(entry.path)) is not None]
    claim = landing.claim
    reasons = []
    if claim is not None and not any(landing.of(_CARDS, entry) == claim
                                     for _, entry in written):
        reasons.append(f"{landing.pull.head} adds or changes no {_git.marker(claim)}, so it "
                       f"records nothing, though a change from {landing.pull.head} records "
                       f"card {claim} (pushed again after its merge? later work is a card of "
                       "its own)")
    read: dict[str, set[int]] = {directory: set() for directory in _DIRECTORIES}
    for kind, entry in written:
        why, number = _written(landing, kind, entry)
        if why:
            reasons.append(why)
        if number is not None:
            read[kind.directory].add(number)
    reasons += _doing.refused(landing, landing.records[_names.DOING])
    return reasons, read


def _settled(root: Path, merged: _git.Merged, kind: _Kind) -> dict[int, str]:
    """Each card the merge ``merged`` says shipped, or task it says is done, by ``kind``,
    with its file's line there: each whose file its tree holds (:func:`_git.lines_in`) and
    does not conflict there, where the tree holds no settled record (:class:`_git.Merged`)."""
    conflicts = kind.conflicts(merged)
    return {number: line
            for number, line in _git.lines_in(root, merged.tree, kind.directory)[0].items()
            if kind.path(number) not in conflicts}


def _undid(landing: Landing, line: tuple[str, str | None]) -> bool:
    """Whether the other integration branch's own line held ``line``, a marker's or a task
    file's ``(path, blob)``, and holds it no longer (:attr:`Landing.carried`)."""
    took = landing.carried.get(line)
    return bool(took) and all(each.until is not None for each in took)


def _reads(said: _Said, number: int, was: str | None, now: str | None, meet: str) -> str:
    """How rule 8 says what one record would read once the change and the other branch
    ``meet``, where BEFORE settles it as ``was`` and AFTER as ``now`` (:func:`_moved`)."""
    one = f"{said.noun} {number}"
    if was is None:
        return f"{one} would read {said.state} {meet}, as it does not"
    if now is None:
        return f"{one} would read not {said.state} {meet}, where it reads {said.state}"
    return f"{one} would read {said.state} on another line {meet} than"


def _moved(landing: Landing, kind: _Kind, number: int, was: str | None, now: str | None) -> str:
    """Rule 8's sentence for card or task ``number`` of ``kind``, whose file the change
    leaves as its first parent holds it, where BEFORE settles that file as ``was`` and AFTER
    as ``now``, which differ: each its line, or None where the merge holds none.

    A settled merge of one file holds one side's state of it, or a line git merged from the
    two: so where AFTER holds M's own (the target's, which M leaves as it was, ``kept``),
    the change keeps it against what git's merge of the two takes (BEFORE); and where AFTER
    holds another, what the change brings of the other branch moves their merge's answer."""
    said, one = kind.said, f"{kind.said.noun} {number}"
    path, kept = kind.path(number), landing.lines[kind.directory].get(number)
    target, other = _git.shown(landing.target), _git.shown(landing.other)
    reads = _reads(said, number, was, now, f"once this change and {other} meet")
    if now != kept and kept is None:
        why = (f"{target} deleted it, and what this change brings of {other} makes their merge "
               f"take {other}'s line instead, which {other} holds again after a commit of its "
               f"history held none, with no change to its record; revert on {other} what took "
               f"it back (a revert deletes the {said.record} with its code), or leave out what "
               f"this change brings of {other}")
    elif now != kept:
        why = (f"what it brings of {other} moves their merge's answer, with no change to its "
               f"record; leave out what it brings of {other}")
    elif was is None:
        counted = ", so a release would count none of its code" if kind.counted else ""
        why = (f"a merge keeping a {said.record} the other side deleted "
               f"{said.again.format(s='s', it=f'a {said.noun}')} with no change to its "
               f"record{counted}; take the delete their merge takes, or "
               f"{said.fresh.format(n=number)}")
    elif now is None:
        why = (f"it drops {one}'s {said.record}, which {other} holds, with no change to its "
               "record, and no commit it brings, merges aside, deletes that very line; if this "
               f"change keeps {one}'s code, take {other}'s file, merging {other} itself if this "
               f"change has not; if it drops {one}'s code too, take {other}'s file, then revert "
               f"{one} in a commit that is no merge (a revert deletes the {said.record} with "
               "its code)")
    else:
        undid = f", which {other} held once and undid," if _undid(landing, (path, now)) else ""
        why = (f"it keeps {target}'s line{undid} where their merge takes another, with no "
               "change to its record; take the line their merge takes")
    return (f"{path}: {reads} once {target} and {other} do, though this change writes no line "
            f"of it: {why}")


def _shown(landing: Landing, kind: _Kind, number: int, was: str | None,
           now: str | None) -> bool:
    """Whether the file of card or task ``number`` of ``kind``, which BEFORE settles as
    ``was`` and AFTER as ``now``, is a delete shown in history (``R-BAL391``): M holds no
    such file and AFTER none, and a commit the change brings deletes BEFORE's very line in a
    change of its own (:attr:`Landing.deleted`) -- a revert made in a branch that merged the
    other in, or a person's "not done".  Where M holds one the change deletes none, so
    whatever moves AFTER's answer is what it brings of the other branch."""
    return (was is not None and now is None and number not in landing.lines[kind.directory]
            and (kind.path(number), was) in landing.deleted)


def _unsettled(landing: Landing, kind: _Kind, before: _git.Merged,
               now: Mapping[int, str]) -> list[str]:
    """Rule 8 over the files of ``kind`` (:func:`_unwritten`): one sentence for each the
    change leaves where BEFORE (``before``) and AFTER (which settles the lines ``now``)
    answer otherwise."""
    target, other = _git.shown(landing.target), _git.shown(landing.other)
    left = {entry.path for entry in landing.entries}
    was, said = _settled(landing.root, before, kind), kind.said
    reasons = []
    for number in sorted(set(was) | set(now)):
        path = kind.path(number)
        if path in left or was.get(number) == now.get(number):
            continue
        if path not in kind.conflicts(before):
            if not _shown(landing, kind, number, was.get(number), now.get(number)):
                reasons.append(_moved(landing, kind, number, was.get(number), now.get(number)))
        elif _undid(landing, (path, now[number])):
            counted = ", and a release would count none of its code" if kind.counted else ""
            reasons.append(
                f"{path}: {target} and {other} conflict on it, and this change "
                f"settles it on a line {other} held once and undid, though it writes no line "
                f"of it, so it would {said.again.format(s='', it=f'{said.noun} {number}')} "
                f"with no change to its record{counted}: {said.redo.format(n=number)}")
    return reasons


def _unwritten(landing: Landing, after: _git.Merged,
               now: Mapping[str, Mapping[int, str]]) -> list[str]:
    """Rule 8 (``R-BAL385``, widened by ``R-BAL390``): one sentence for each card whose
    marker, and each task whose done file, the change leaves as its first parent holds it,
    where AFTER (``after``, the merge of M with the other branch, which settles the lines
    ``now``, by directory) answers otherwise than BEFORE (the merge of M's first parent with
    it): not shipped (not done), or shipped (done) on a line (:func:`_unsettled`, a kind at a
    time).  Refused where BEFORE settles it (:func:`_moved`), unless the change shows the
    delete in a commit of its own (:func:`_shown`, ``R-BAL391``); and where BEFORE conflicts
    on it, refused only when AFTER settles it on a line the other branch's own line held
    once and undid (:func:`_undid`).  AFTER's line there is the target's own (M's, which it
    holds), the other's (a card shipped there, which their merge reports as it is), or git's
    merge of the two, which neither held: so only the first can re-ship what a branch undid,
    and only the other branch can have.

    Raises:
        _git.MarkerConflict: When a marker or a task's done file the change leaves conflicts
            AFTER and not BEFORE.
        tools.ci.gitcmd.GitError: When git cannot merge or read either.
    """
    target, other = _git.shown(landing.target), _git.shown(landing.other)
    before = _git.merge(landing.root, (landing.onto, landing.other))
    left = {entry.path for entry in landing.entries}
    if brought := tuple(sorted(path for kind in _KINDS for path in set(kind.conflicts(after))
                               - set(kind.conflicts(before)) - left)):
        what = " or ".join(kind.said.whether for kind in _KINDS
                           if any(_under(path, kind.directory) for path in brought))
        raise _git.MarkerConflict(
            f"{_git.shown(landing.merge)} and {other} merge with a conflict on "
            f"{', '.join(brought)}, "
            f"which {target} and {other} merge without, though this change "
            f"writes none of them, so whether {what} would be unknown once it "
            f"lands: settle it by merging {other} into this change first", brought)
    return [reason for kind in _KINDS
            for reason in _unsettled(landing, kind, before, now[kind.directory])]


def sent(landing: Landing, read: Mapping[str, set[int]], shipped: Iterable[int]) -> Merge:
    """Git's facts of ``landing`` that rule 7 is judged over, as the plan tracker's door reads
    them (:class:`_ci_door.Merge`): ``read`` holds the cards the change records by rule 5 or 6
    (under :data:`_git.MARKERS`) and the tasks whose done files a claim writes (under
    :data:`_git.TASKS`), and ``shipped`` is every card whose marker AFTER holds once it
    settles.  The claim's commits held to naming a task (:func:`_stamps.work`) are sent only
    when the change records the claim's own card, whose tasks alone they are held to.

    Raises:
        tools.ci.gitcmd.GitError: when git cannot read the claim's commits.
    """
    claim, records = landing.claim, frozenset(read[_git.MARKERS])
    commits = (tuple(_stamps.work(landing.root, landing.pull.head_sha, claim))
               if claim is not None and claim in records else ())
    return Merge(head=landing.pull.head, records=records, door=landing.facts.door,
                 tasks=frozenset(read[_git.TASKS]), done=frozenset(landing.lines[_git.TASKS]),
                 commits=commits, shipped=frozenset(shipped))


def problems(root: Path, merge: str, pull: PullRequest,
             ask: Callable[[Merge], list[str]]) -> tuple[dict[str, int], list[str]]:
    """How many entries under :data:`_git.MARKERS`, and under :data:`_git.TASKS`, the merge
    ``merge`` of ``pull`` writes or deletes, by directory, and one sentence for each refusal
    (the module's rules); rule 7's are those ``ask`` answers over the merge's facts
    (:func:`sent`), asked only when the change records a card by rule 5 or 6, or a claim
    writes a task's done file.  The merge of ``merge`` with the other branch (AFTER) is made
    once, and what it says shipped read once, by rules 7 and 8.

    Raises:
        CannotJudge: as :func:`_landing` raises it.
        tools.ci.gitcmd.GitError: when git cannot read the merge, its change, a branch's
            line or the claim's commits, or merge either tip with the other branch; or a
            marker or a task's done file conflicts AFTER where :func:`_unwritten` says, or a
            marker anywhere once a card or task must be read.
        _production.IgnoreFileError: as :func:`_unrecorded.refused` raises it.
        NotSet, DoorError: as ``ask`` raises them (:func:`_ci_door.refusals`).
    """
    landing = _landing(root, merge, pull)
    reasons, read = _judged(landing)
    after = _git.merge(root, (merge, landing.other))
    now = {kind.directory: _settled(root, after, kind) for kind in _KINDS}
    reasons += _unwritten(landing, after, now)
    reasons += _unrecorded.refused(landing)
    if any(read.values()):
        after.settled()  # rule 7 reads which leaves shipped, unknown where a marker conflicts
        reasons += ask(sent(landing, read, now[_git.MARKERS].keys()))
    return {directory: len(landing.records[directory]) for directory in _DIRECTORIES}, reasons


def _verdict(root: Path, merge: str, pull: PullRequest,
             ask: Callable[[Merge], list[str]]) -> int:
    """Judge the merge ``merge`` of ``pull``, asking ``ask`` for rule 7; print each refusal
    and the verdict, or why nothing was judged; exit as the module says.  The verdict counts
    the ship markers the change writes or deletes, and its task done files where it writes or
    deletes any."""
    try:
        changed, reasons = problems(root, merge, pull, ask)
    except (CannotJudge, GitError, _production.IgnoreFileError) as error:
        print(f"landing check: {merge[:12]} could not be judged, so nothing was checked: "
              f"{error}", file=sys.stderr)
        return 2
    except (NotSet, DoorError) as error:
        print("landing check: the plan tracker's ci door judged nothing, so nothing was "
              f"checked: {described(error)}", file=sys.stderr)
        return 2
    for reason in reasons:
        print(f"REFUSED -- {reason}")
    tasks = f", {changed[_git.TASKS]} task done file change(s)" if changed[_git.TASKS] else ""
    print(f"landing check: pull request #{pull.number} into {pull.base} from "
          f"{pull.head or 'a branch of another repository'}: {changed[_git.MARKERS]} ship "
          f"marker change(s){tasks}, {len(reasons)} refused")
    return 1 if reasons else 0


def main(argv: list[str] | None = None,
         ask: Callable[[Merge], list[str]] = _ci_door.refusals,
         pulls: Callable[[int], PullRequest] = pull_from_environment, root: Path = REPO) -> int:
    """Judge the pull request the command line names, asking ``ask`` for rule 7 (the plan
    tracker's door, :func:`_ci_door.refusals`); print each refusal; exit as the module
    says."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 3 and args[0] == "push":
        print("landing check: a push to main is judged in main's merge queue, its only way in "
              "(R-BAL322), so nothing is judged here")
        return 0
    if (number := named(args)) is None:
        print("usage: python -m tools.quill.landing <event> <merge-sha> <pull> (pull_request "
              "and a pull request's number, or merge_group and its queue branch, beside the "
              f"full commit id checked out; or push); given {args!r}", file=sys.stderr)
        return 2
    try:
        pull = pulls(number)
    except (NotSet, CannotJudge, GitHubError, requests.RequestException) as error:
        print(f"landing check: pull request #{number} could not be read, so nothing was "
              f"checked: {described(error)}", file=sys.stderr)
        return 2
    if pull.base not in BRANCHES:
        print(f"landing check: pull request #{number} merges into {pull.base}, neither dev nor "
              f"main: what it carries is judged when {pull.base}'s own pull request lands it")
        return 0
    return _verdict(root, args[1], pull, ask)


if __name__ == "__main__":
    sys.exit(main())
