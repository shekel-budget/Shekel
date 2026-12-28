"""The daily update queue's decisions, whichever host holds the pull requests (ruling#2449,
ruling#4995): which of the updates' open pull requests lands by itself, which waits, and what the
plan tracker is told of each that waits.

**Two hosts hold them** (:class:`Host`): GitHub (:mod:`tools.update.queue`) until the switch-over
(step#4383), and the Gitea on this computer (:mod:`tools.update.gitea_queue`).  A host reads its
pull requests, makes or fetches each one's trial merge, and puts one in its merge queue; every
decision is here, once, so the two cannot come to differ.

**The order each is decided in** (:func:`queued`, then :func:`_judged`):

1. One not into ``dev``: the host's to place or leave (:meth:`Host.placed`).
2. A draft, or one in the merge queue already: left.
3. One the host removed from the merge queue at the head it has now: left, and told, until that
   head changes (ruling#2468).
4. One with no trial merge to judge (it conflicts, say): left, saying why.
5. One whose trial merge does more than move pinned versions, none across a major, by the
   landing check's own walk over every file it changes (``unversioned_between``, through quill's
   door): left, and told, as it waits for a card (ruling#2450).
6. One whose own change does more, by the same walk over its head against the commit its change
   is made on (:meth:`Host.made_on`), though its trial merge does not: what it was opened for
   is in ``dev`` already, as when a session takes a prepared major into ``dev`` in a commit of
   its own while the Monday update's pull request for it is open.  Left, told nothing and never
   queued, until it is closed: the Monday publish deletes a branch of its own whose change is
   gone (ruling#5556), and another's waits to be closed.  Its checks decide nothing, whatever
   they say: where they ran while ``dev`` lacked its change, the landing check refused that
   change with no card, so they failed by design.
7. One that moves pinned versions alone: put in the merge queue, at the head judged and no other,
   once every check there passed; told where one failed; left until tomorrow otherwise.

**The one wait** (:func:`_waited`, ruling#2764).  A host tries each pull request's merge for
itself, in the background, and a run can come before it has (:meth:`Host.trying`): GitHub's try is
the trial merge step 4 needs, and Gitea's stands between step 7 and its queue.  The run waits for
every such pull request together, once it has been through the rest: each is read again in rounds,
up to :data:`REREADS` of them :data:`REREAD_SECONDS` apart, so the run sleeps that many times at
most however many there are, beside one read a round of each its host has not tried yet.  Then
each is judged, and one not tried by then is left until tomorrow.

**What is told** goes to the plan tracker, one ``told`` alert for each pull request that waits
(:func:`_told`), by the run's own way to it (:attr:`Judge.tell`).  The tracker files a card for
the pull request, or puts what is new on the card open for it, and takes nothing it took before
(ruling#3619, ruling#3620, ruling#3722).  So a run reads nothing back, and tells each thing
every day it still holds:

- **removed** and **red** are told for the head, so a new head is told afresh;
- **waiting for a card** is told for each thing it waits on
  (:class:`~tools.quill.door.Reason`), so a new major is told once however often its branch is
  made again, and a later major on the same pull request is told again.

Each alert's place names the pull request with its repository (ruling#4320), since a number
restarts with its repository.  Its marks are digests (:func:`tools.update.app.mark`), since a
wait can be a whole sentence, past the 100 characters a mark holds.
"""
from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import ClassVar

from tools.ci.gitcmd import GitError
from tools.quill.door import Reason, described, unversioned_between
from tools.update.app import INTO, mark
from tools.update.teller import Untaken, block, capped

#: How many rounds a run reads again each pull request whose merge its host is still trying, and
#: how many seconds apart.
REREADS = 6
REREAD_SECONDS = 10


@dataclass(frozen=True)
class Standing:
    """How far an open pull request has come: whether it is a ``draft``, or ``queued`` already;
    ``checks``, the state of every check at its head in its host's word, None where none is
    reported there; and ``removed``, why its host removed it from the merge queue at that head,
    None where it did not."""

    draft: bool
    queued: bool
    checks: str | None
    removed: str | None


@dataclass(frozen=True)
class Pull:
    """An open pull request as the decisions read it: its ``number``; its page's ``url`` and its
    ``title``, which what is told of it names; its head ``branch``; its ``base`` branch and
    ``head`` commit; and its ``standing``."""

    number: int
    url: str
    title: str
    branch: str
    base: str
    head: str
    standing: Standing


@dataclass(frozen=True)
class Trial:
    """The merge of a pull request's head onto its base that a run judges: ``merge``, its commit
    or tree, and ``onto``, the commit of the base it merges the head onto."""

    onto: str
    merge: str


class Host[P: Pull](ABC):
    """What holds the updates' pull requests, ``P`` how it reads one.  Each call that reads or
    writes the host raises one of :attr:`refusals` where the host refuses it or cannot be
    reached, or :class:`~tools.ci.gitcmd.GitError` where git fails."""

    #: The host's name, as a sentence says it.
    name: ClassVar[str]
    #: What a call to the host raises when it is refused or goes unanswered.
    refusals: ClassVar[tuple[type[Exception], ...]]
    #: The host's word for every check at a commit having passed, and its words for one failing.
    passed: ClassVar[str]
    failed: ClassVar[frozenset[str]]
    #: What gives a pull request a new commit, for one that waits for it.
    moves: ClassVar[str]
    #: What the host had not done for a pull request the run waited for in vain, as the rest of a
    #: sentence that opens with the host's name.
    untried: ClassVar[str]

    @property
    @abstractmethod
    def accounts(self) -> frozenset[str]:
        """The accounts whose pull requests are the updates'."""

    @abstractmethod
    def opened(self) -> tuple[list[P], int]:
        """Each open pull request by one of :attr:`accounts`, none from a fork, in the host's
        order; and how many are open in all."""

    @abstractmethod
    def placed(self, pull: P) -> str | None:
        """What is done with ``pull`` for the branch it merges into, its line's text; None where
        that is :data:`~tools.update.app.INTO`, so it is judged."""

    def read(self, pull: P) -> P:
        """``pull`` with what :meth:`opened` left unread of it, read for one the run goes on to
        judge, so a read refused fails that pull request alone.  A host whose listing holds
        everything leaves this as it is."""
        return pull

    @abstractmethod
    def trial(self, root: Path, pull: P) -> Trial | str | None:
        """``pull``'s trial merge, its commits held in the checkout at ``root``; why it has none
        to judge; or None while the host is still making it (:meth:`trying`)."""

    @abstractmethod
    def made_on(self, root: Path, pull: P, trial: Trial) -> str:
        """The commit ``pull``'s head's own change is made on, held in the checkout at ``root``:
        the head's merge base with ``trial``'s ``onto``.  That is the head's one parent for a
        branch made as one commit on ``dev``, as the Monday publish makes each
        (:mod:`tools.update.publishing`), and still the commit its change was made on where the
        branch holds another's commit on top, as a branch of either host's may."""

    @abstractmethod
    def trying(self, pull: P) -> bool:
        """Whether the host had still to try ``pull``'s merge for itself when it was last read, so
        the run waits for it (:func:`_waited`) before it does what needs that."""

    @abstractmethod
    def again(self, pull: P) -> P:
        """``pull`` read again, for whether the host has tried its merge since."""

    def unmade(self) -> str:
        """Why a pull request is left once the run has waited for it in vain."""
        return f"{self.name} {self.untried} after {REREADS} reads {REREAD_SECONDS} s apart"

    @abstractmethod
    def enqueue(self, pull: P) -> None:
        """Put ``pull``, whose merge the host has tried, in its base branch's merge queue, only at
        its head as read."""

    @abstractmethod
    def by_hand(self, pull: P) -> str:
        """What puts ``pull`` back in the merge queue by hand."""


@dataclass(frozen=True)
class Judge[P: Pull]:
    """One run: the ``host`` that holds the pull requests; the ``repository`` they are in, as
    what is told names it; ``root``, the checkout each trial merge is judged in; ``tell``, how an
    alert's inputs reach the plan tracker, which answers with what the plan did and raises
    :class:`~tools.update.teller.Untaken` where it took nothing; and ``sleep``, its wait between
    rounds (:func:`_waited`)."""

    host: Host[P]
    repository: str
    root: Path
    tell: Callable[[Mapping[str, object]], str]
    sleep: Callable[[float], None]


def _body(judge: Judge, pull: Pull, words: str) -> str:
    """The text of what is told of ``pull``: which pull request of the run's repository it is,
    its link, its title in a code block (:func:`tools.update.teller.block`), which may hold
    anything, then ``words``, the run's own sentences, joined onto one line, which each caller
    opens with a word of its own: so no line of them opens a construct of Markdown that spans
    lines (a code fence, an HTML block), and the plan's own lines after them are read as its own
    (the contract, step#4280's comment 1572)."""
    return "\n".join([
        f"The daily update queue tells this of pull request {pull.number} of "
        f"{judge.repository}, <{pull.url}>, titled:", "", block(pull.title), "",
        " ".join(words.splitlines())])


def _told(judge: Judge, pull: Pull, things: Sequence[str], words: str) -> str:
    """Tell the plan tracker each of ``things`` of ``pull``, saying ``words``: one ``told``
    alert, its place the pull request and its marks the digest of each: the plan's answer, for
    the pull request's line.

    Raises:
        tools.update.teller.Untaken: when the plan took nothing of it, saying why.
    """
    said = judge.tell({
        "kind": "told",
        "place": f"{judge.repository} PR {pull.number}",
        "marks": [mark(thing) for thing in things],
        "title": capped(f"Shekel PR {pull.number}: ", pull.title),
        "body": _body(judge, pull, words),
    })
    return f"told the plan: {said}"


def _removed(judge: Judge, pull: Pull) -> str:
    """Tell for its head that the host removed ``pull`` from the merge queue there, where it
    waits for a new head (ruling#2468): its line's text."""
    host = judge.host
    said = _told(judge, pull, [f"removed {pull.head}"],
                 f"{host.name} removed this pull request from the merge queue at "
                 f"{pull.head[:12]} ({pull.standing.removed}). The daily update queue leaves it "
                 f"until its commit changes ({host.moves}); {host.by_hand(pull)} puts it back by "
                 "hand (ruling#2468).")
    return (f"left: {host.name} removed it from the merge queue at {pull.head[:12]} "
            f"({pull.standing.removed}), so it waits for a new commit; {said}")


def _waiting(judge: Judge, pull: Pull, reasons: Sequence[Reason]) -> str:
    """Tell for each thing it waits on that ``pull`` waits for a card for ``reasons``
    (ruling#2450): its line's text."""
    clauses = "; ".join(reason.clause for reason in reasons)
    said = _told(judge, pull, sorted({f"card {reason.waits_on}" for reason in reasons}),
                 f"This pull request waits for a card: {clauses}. A session reads the "
                 f"changelog, claims a card and takes its change; until then the daily update "
                 f"queue leaves it (ruling#2351, ruling#2450).")
    return f"left: it does more than move pinned versions: {clauses}; {said}"


def _in_dev(reasons: Sequence[Reason]) -> str:
    """The line of a pull request whose own change waits for a card for ``reasons`` and whose
    trial merge waits for none: what it was opened for is in ``dev`` already, so nothing is told
    of it and it is never queued (ruling#5556)."""
    clauses = "; ".join(reason.clause for reason in reasons)
    return (f"left: what it was opened for is in {INTO} already: its own change waits for a "
            f"card ({clauses}), its merge onto {INTO} for none; nothing is told, and it is left "
            f"until it is closed (the Monday update deletes a branch of its own)")


def _red(judge: Judge, pull: Pull) -> str:
    """Tell for its head that ``pull`` moves pinned versions alone but a check failed there: its
    line's text."""
    said = _told(judge, pull, [f"red {pull.head}"],
                 f"This pull request moves pinned versions alone, but its checks at "
                 f"{pull.head[:12]} are {pull.standing.checks}. The daily update queue puts it in "
                 f"the merge queue once every check at that commit passes, and judges it afresh "
                 f"at a new one (ruling#2351).")
    return (f"left: it moves pinned versions alone, but its checks at {pull.head[:12]} are "
            f"{pull.standing.checks}; {said}")


def _checked(judge: Judge, pull: Pull) -> str | None:
    """What the run does with ``pull``, whose trial merge moves pinned versions alone, by its
    checks at its head: its line's text; None where it is ready to queue but for the host still
    trying its merge."""
    if pull.standing.checks in judge.host.failed:
        return _red(judge, pull)
    if pull.standing.checks != judge.host.passed:
        return (f"left: it moves pinned versions alone, but its checks at {pull.head[:12]} "
                f"are {pull.standing.checks or 'not reported'}")
    if judge.host.trying(pull):
        return None
    judge.host.enqueue(pull)
    return f"queued at {pull.head[:12]}"


def _judged(judge: Judge, pull: Pull) -> str | None:
    """What the run does with ``pull`` by its trial merge, then its own change: its line's text;
    None where that waits for the host, still trying its merge."""
    trial = judge.host.trial(judge.root, pull)
    if trial is None:
        return None
    if isinstance(trial, str):
        return f"left: {trial}"
    if reasons := unversioned_between(judge.root, trial.onto, trial.merge):
        return _waiting(judge, pull, reasons)
    if own := unversioned_between(judge.root, judge.host.made_on(judge.root, pull, trial),
                                  pull.head):
        return _in_dev(own)
    return _checked(judge, pull)


def queued(judge: Judge, pull: Pull) -> str | Pull:
    """What ``judge`` does with ``pull``, one of the updates' pull requests, in the module's
    order: its line's text; or ``pull`` as it was read, where it waits for the host to try its
    merge, which the run waits for beside every other such (:func:`_waited`).

    Raises:
        tools.ci.gitcmd.GitError: when git cannot fetch, merge or read it.
        tools.update.teller.Untaken: when the plan took nothing told of it.
        Exception: each of the host's own :attr:`Host.refusals`.
    """
    if (said := judge.host.placed(pull)) is not None:
        return said
    if pull.standing.draft:
        return "left: a draft"
    pull = judge.host.read(pull)
    if pull.standing.queued:
        return "left: in the merge queue already"
    if pull.standing.removed is not None:
        return _removed(judge, pull)
    return _judged(judge, pull) or pull


def _failed(pull: Pull, why: str) -> int:
    """Print that a read or a write of ``pull`` failed, and ``why``: one failure, counted."""
    print(f"#{pull.number} ({pull.branch}): failed: {why}", file=sys.stderr)
    return 1


def _tried(judge: Judge, pull: Pull, act: Callable[[], str | Pull]) -> int | Pull:
    """Do ``act``, what the run does with ``pull``, printing its line: 0 done; 1 where a read or
    a write failed, or the plan took nothing told of it (:func:`_failed`), each other pull
    request still tried; or the pull request ``act`` says waits for the host, printing nothing."""
    try:
        done = act()
    except Untaken as error:
        return _failed(pull, str(error))
    except (*judge.host.refusals, GitError) as error:
        return _failed(pull, described(error))
    if isinstance(done, Pull):
        return done
    print(f"#{pull.number} ({pull.branch}): {done}")
    return 0


def _waited(judge: Judge, pulls: Sequence[Pull]) -> tuple[list[Pull], list[tuple[Pull, str]]]:
    """``pulls``, each last read while the host was trying its merge, waited for together (the
    module's one wait, ruling#2764).  Each as last read, in order; and each whose read
    failed, read no more, with why."""
    last, unread = list(pulls), []
    for _ in range(REREADS):
        if not any(judge.host.trying(pull) for pull in last):
            break
        judge.sleep(REREAD_SECONDS)
        read = []
        for pull in last:
            if not judge.host.trying(pull):
                read.append(pull)
                continue
            try:
                read.append(judge.host.again(pull))
            except judge.host.refusals as error:
                unread.append((pull, described(error)))
        last = read
    return last, unread


def _each(judge: Judge, pulls: Sequence[Pull]) -> int:
    """Do with each of ``pulls`` what :func:`queued` says, each that waits for the host waited for
    beside every other such and judged after them: how many failed, each other still tried."""
    failed, waiting = 0, []
    for pull in pulls:
        done = _tried(judge, pull, partial(queued, judge, pull))
        if isinstance(done, Pull):
            waiting.append(done)
        else:
            failed += done
    waited, unread = _waited(judge, waiting)
    for pull, why in unread:
        failed += _failed(pull, why)
    for pull in waited:
        failed += _tried(judge, pull, lambda pull=pull: (
            _judged(judge, pull) or f"left: {judge.host.unmade()}"))
    return failed


def run(judge: Judge) -> int:
    """Put each of the updates' open pull requests that moves pinned versions alone in the merge
    queue, or tell the plan tracker why not (:func:`queued`), printing a line for each: 0 each
    one read and done; 1 where a read or a write failed, or the plan took nothing told of one,
    each other still tried."""
    try:
        ours, total = judge.host.opened()
    except judge.host.refusals as error:
        print(f"update queue: nothing was read: {described(error)}", file=sys.stderr)
        return 1
    failed = _each(judge, ours)
    print(f"update queue: {len(ours)} of {total} open pull requests are by "
          f"{' or '.join(sorted(judge.host.accounts))}; {failed} failed")
    return 1 if failed else 0
