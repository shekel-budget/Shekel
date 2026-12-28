"""What CI's landing check, the commit hook and the release and update tools ask of the code
repository's git about the plan's records.

The plan itself is the plan server's (``~/projects/shekel-tracker``); what git holds of it is
three kinds of file and one trailer, named in :mod:`tools.quill._names` and written by the
installed ``quill``.  This module reads them and writes none.

**Whether a card shipped is a TREE's answer** (ruling ``balance:R-BAL359``, the ship
marker, replacing the ``Ships:`` and ``Reopens:`` trailers).  Card N shipped when the file
``plan/ships/N`` is in the tree of the merge of ``dev`` and ``main`` (:func:`merged_tree`,
:func:`markers_in`): a hotfix on ``main`` counts before ``main`` is merged back into
``dev``, and a revert on ``dev`` counts before the release.  A marker's one line is the
instant its card was claimed, so every claim writes different content.  Which change may add
or change a marker is CI's one write rule, judged once where every change lands
(``tools/quill/landing.py``, step X-cx's M2): the card's own branch, or a release or resync
bringing the very commit through which the other branch took that marker in, and not the
one through which it undid it (:func:`landings`).  Every reader here takes the markers
``dev`` and ``main`` hold as they are.

**A task is done when its file ``plan/tasks/T`` is in that tree too** (ruling
``balance:R-BAL386``): a piece of one step or finding, a commit inside its card's one pull
request, whose file that commit writes.  A task file is read as a marker is
(:func:`lines_in`), and a revert of the commit that wrote it deletes it, so the task is no
longer done.  Which change may write one is the markers' write rule, judged in the same walk
(``tools/quill/landing.py``).

**A task is IN PROGRESS while its card's branch holds the file ``plan/doing/N`` naming it and
not the task's own done file** (ruling#1872, ruling#2009; :func:`in_progress`): the branch's
state, not its history, so a merge, a rebase or a cherry-pick of another card's work brings
that card's file, which this one never reads, and two copies of one branch that began
different tasks meet as a conflict on the one file.  ``quill start`` begins a piece with a
commit writing the file, and the commit that writes the task's done file ends it, done;
``quill drop`` of a task begun ends it dropped instead, with a commit deleting the file
(ruling#1900).  A commit names the piece it builds by the trailer ``Task: plan#T`` (read by
:func:`stamps`), which ``start`` and ``drop`` write and the commit hook stamps on each commit
of the piece (``tools/quill/commit_hook.py``): a record CI's landing check reads, which
decides nothing of what is in progress.

**A claim is the branch ``card/N`` on ``origin``**, which ``quill claim`` makes with a commit
adding the card's marker, and ``quill release`` keeps the work of on
``released/N/<instant>`` (:func:`ever_claimed`).

Every call starts git through :mod:`tools.ci.gitcmd`, so ``root`` alone decides which
repository is read.  Nothing here writes it but :func:`fetch`'s two tracking refs and the
objects of the merge :func:`merge` asks git for.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from tools.ci.gitcmd import DEV, FULL_ID, MAIN, GitError, git, run, tracking
from tools.quill._names import (CARD_BRANCH, MARKERS, RELEASED, TASK_TRAILER, TASKS, card_of,
                                claimed_card, doing_file, numbered, released_card, task_file,
                                task_named)

@dataclass(frozen=True)
class Entry:
    """One entry a change adds, changes or deletes, read from git's raw diff (:func:`_entry`):
    its ``status`` (``A`` added, ``M`` changed, ``D`` deleted, ``T`` its type changed), its
    ``path``, and the ``blob`` it holds after the change (None once deleted)."""

    status: str
    path: str
    blob: str | None


@dataclass(frozen=True)
class MarkerChange:
    """One change a commit made to an entry under :data:`MARKERS`, or another directory the
    walk names (:func:`marker_changes`):
    the commit's ``sha`` and ``subject``, the ``entry`` it changed, and the blob that entry
    held before the change (``was``, None where it held none), which a delete's ``entry``
    no longer names."""

    sha: str
    subject: str
    entry: Entry
    was: str | None


@dataclass(frozen=True)
class Took:
    """One commit of a branch's own line through which it took a record's blob in (``sha``),
    and the next commit of that line that changed that file again (``until``), None while the
    branch still holds it (:func:`landings`)."""

    sha: str
    until: str | None


@dataclass(frozen=True)
class Stamp:
    """One of a claim's own commits as its trailers name tasks (:func:`stamps`): its ``sha``,
    ``parents`` and ``subject``, and ``tasks``, each task its trailers ``Task: plan#T`` name
    (:func:`tools.quill._names.task_trailer`), in the order the message holds them."""

    sha: str
    parents: tuple[str, ...]
    subject: str
    tasks: tuple[int, ...]


class MarkerConflict(GitError):
    """Two commits merge with a conflict on a ship marker (:func:`merged_tree`), or a change
    leaves one on a marker or a task's done file (``tools/quill/landing.py``, rule 8), so
    whether those cards shipped or those tasks are done is unknown: ``paths`` names each file
    that conflicts."""

    def __init__(self, message: str, paths: tuple[str, ...]) -> None:
        """The error, saying ``message``, over the conflicting markers ``paths``."""
        super().__init__(message)
        self.paths = paths


def doing_named(root: Path, blob: str) -> int | None:
    """The task a ``plan/doing`` file holding ``blob`` names (:func:`task_named`): the ONE
    reading of its line, :func:`in_progress`'s and CI's (``tools/quill/_doing.py``)."""
    return task_named(git(root, "cat-file", "blob", blob))


def ever_claimed(root: Path) -> frozenset[int]:
    """Every card a claim was made for, as this clone's tracking refs of ``origin`` name its
    branches: ``card/<number>`` (:func:`claimed_card`), live or merged, and
    ``released/<number>/<when>`` (:func:`released_card`), where a release keeps the work.
    Read from the tracking refs, never asked of ``origin``: CI's checkout fetches every
    branch into them, and one a clone still tracks after ``origin`` deleted it names a card
    that WAS claimed, which this question counts."""
    out = git(root, "for-each-ref", "--format=%(refname)",
              f"refs/remotes/origin/{CARD_BRANCH.rstrip('/')}",
              f"refs/remotes/origin/{RELEASED.rstrip('/')}")
    branches = [ref.removeprefix("refs/remotes/origin/") for ref in out.splitlines()]
    return frozenset(number for branch in branches
                     if (number := claimed_card(branch) or released_card(branch)) is not None)


def instant(when: datetime) -> str:
    """``when`` in UTC to the second, as a marker records a claim: ``2026-10-22T13:30:00Z``."""
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch(root: Path, timeout: float | None = None) -> None:
    """Bring :data:`tools.ci.gitcmd.DEV` and :data:`tools.ci.gitcmd.MAIN` up to date in ONE
    fetch, each by its name into its own tracking ref and no other, so "shipped" is today's
    answer.  ``timeout`` caps it in seconds (:func:`tools.ci.gitcmd.run`); None waits however
    long it takes.

    Raises:
        tools.ci.gitcmd.GitError: when git fails, or has not finished within ``timeout``.
    """
    git(root, "fetch", "--quiet", "origin", f"+refs/heads/dev:{tracking(DEV)}",
        f"+refs/heads/main:{tracking(MAIN)}", timeout=timeout)


#: The two tips whose merge says what shipped: ``dev`` and ``main``, by their full names.
TIPS = (tracking(DEV), tracking(MAIN))


def shown(ref: str) -> str:
    """``ref`` as a sentence names it: a remote-tracking branch by its short name
    (``origin/dev``), a commit id by its first twelve characters."""
    return ref[:12] if FULL_ID.fullmatch(ref) else ref.removeprefix("refs/remotes/")


@dataclass(frozen=True)
class Merged:
    """The merge of two commits as git's three-way merge writes it (:func:`merge`): the two
    ``tips``, its ``tree``, ``conflicts``, each path under :data:`MARKERS` that conflicts
    there, and ``task_conflicts``, each under :data:`TASKS`, each sorted.  Where a marker
    conflicts the tree still holds a file, which is no settled record: the side that kept
    it, for a change against a delete, or git's conflict text, for two lines (measured
    2026-10-23, git 2.56), and so does a task's file.  So a reader of the tree reads the
    conflicts first.  CI's landing check (``tools/quill/landing.py``) asks after the tasks;
    the release tool reads markers alone and never reads a task (R-BAL386)."""

    tips: tuple[str, str]
    tree: str
    conflicts: tuple[str, ...]
    task_conflicts: tuple[str, ...]

    def settled(self) -> str:
        """``tree``, when no marker conflicts in it.

        Raises:
            MarkerConflict: When one does, naming each.
        """
        if self.conflicts:
            one, other = self.tips
            raise MarkerConflict(f"{shown(one)} and {shown(other)} merge with a conflict on "
                                 f"{', '.join(self.conflicts)}, so whether those cards shipped "
                                 f"is unknown: settle it in the merge of {MAIN} into {DEV} "
                                 "first", self.conflicts)
        return self.tree


def merge(root: Path, tips: tuple[str, str]) -> Merged:
    """The merge of the two ``tips`` as git's three-way merge writes it, with each marker and
    task file that conflicts there (:class:`Merged`), written to the object store and to no
    branch: the ONE merge :func:`merged_tree` settles, and the one CI's landing check reads
    before and after a change, conflicts and all
    (``tools/quill/landing.py``, rule 8).  A conflict outside :data:`MARKERS` and
    :data:`TASKS` is no record's, and is not named.  The merge detects no rename (``-X
    no-renames``, which no setting can turn back on): two markers hold the same line when
    claimed in the same second, so a marker deleted beside another added reads as a rename,
    and the other side's change to the deleted one would land silently in the added one,
    never the conflict it is (M1's review L1, measured).  So in that one case alone it
    differs from the merge GitHub's queue writes, which detects renames: it reads as the
    conflict it is what that merge would land in the wrong marker (M3's review, its 8).

    Raises:
        GitError: When the merge fails.  Git answers a tip it cannot merge with exit 1, as it
            answers a conflict, but prints no tree (measured 2026-12-28, git 2.98), so an
            answer holding none is a failure whatever its status.
    """
    one, other = tips
    done = run(root, "merge-tree", "--write-tree", "-X", "no-renames", "--name-only",
               "--no-messages", "-z", one, other)
    names = [name for name in done.stdout.split("\0") if name]
    if done.returncode not in (0, 1) or not names:
        raise GitError(f"git merge-tree {shown(one)} {shown(other)}: {done.stderr.strip()}")
    tree, *conflicted = names
    paths = {_conflicted(name, tips) for name in conflicted}
    return Merged(tips, tree, *(tuple(sorted(path for path in paths
                                             if path.startswith(f"{directory}/")))
                                for directory in (MARKERS, TASKS)))


def _conflicted(name: str, tips: tuple[str, str]) -> str:
    """The path that conflicts, for a name git's merge lists: where a file meets a directory
    at its path, git lists the file it moved aside as ``<path>~<tip>``, the tip as it was
    given with each ``/`` read as ``_`` (measured 2026-10-23, git 2.56), so two merges whose
    tips are spelled differently would name one conflict two ways (L1's review, its L1)."""
    for tip in tips:
        if name.endswith(suffix := f"~{tip.replace('/', '_')}"):
            return name.removesuffix(suffix)
    return name


def merged_tree(root: Path, tips: tuple[str, str]) -> str:
    """The tree of the merge of the two ``tips`` (:func:`merge`): what a release of a cut into
    ``main`` leaves production running (``tools/release/_cards.py``).  A conflict on a marker
    leaves that card's record unknown, so it is refused.

    Raises:
        MarkerConflict: When a path under :data:`MARKERS` conflicts.
        GitError: When the merge fails.
    """
    return merge(root, tips).settled()


def lines_in(root: Path, tree: str,
             directory: str = MARKERS) -> tuple[dict[int, str], tuple[str, ...]]:
    """Each card whose marker the tree ``tree`` holds (a commit names its own tree), with
    that marker's line (its blob): every file under :data:`MARKERS` whose name is a card
    number; and the path of each other entry there -- a name that is no number, a file in a
    directory below it, or :data:`MARKERS` itself a file.  Named :data:`TASKS` or :data:`DOING`
    as ``directory``, each task whose done file, or card whose file naming its task in
    progress, it holds, and every other entry there, alike.  The ONE reading of a tree's
    records: :func:`markers_in` names its cards, and CI's landing check compares the lines two
    merges hold (rule 8) and names each card's ``plan/doing`` file.

    Raises:
        GitError: When git cannot read ``tree``.
    """
    lines, strays = {}, []
    out = git(root, "ls-tree", "-r", "-z", tree, "--", directory)
    for entry in filter(None, out.split("\0")):
        meta, _, path = entry.partition("\t")
        _, kind, blob = meta.split(" ")
        if kind == "blob" and (number := numbered(path, directory)) is not None:
            lines[number] = blob
        else:
            strays.append(path)
    return lines, tuple(strays)


def markers_in(root: Path, tree: str) -> tuple[frozenset[int], tuple[str, ...]]:
    """The cards whose markers the tree ``tree`` holds, and the path of each other entry
    under :data:`MARKERS` there (:func:`lines_in`, its lines aside): the release tool reads what
    production holds before and after a release with it (``tools/release/_cards.py``), and which
    entries a release changes are markers; the image scan and the workflow audit, the cards the
    commit they read holds (``tools/update``).

    Raises:
        GitError: When git cannot read ``tree``.
    """
    lines, strays = lines_in(root, tree)
    return frozenset(lines), strays


def blob_at(root: Path, treeish: str, path: str) -> str | None:
    """The blob of the file at ``path`` in ``treeish`` (a commit or a tree); None when nothing
    is there, or no file is: a directory, or a submodule's commit (a gitlink).

    Raises:
        GitError: When git cannot read ``treeish``.
    """
    entry = git(root, "ls-tree", "-z", treeish, "--", path).rstrip("\0")
    if not entry or entry.split(" ")[1] != "blob":
        return None
    return entry.split(" ")[2].partition("\t")[0]


def _named(values: str) -> tuple[int, ...]:
    """Each task the trailer values ``values``, one a line, name (:func:`task_named`)."""
    return tuple(number for line in values.split("\n")
                 if (number := task_named(line)) is not None)


def stamps(root: Path, tip: str) -> list[Stamp]:
    """Each of the claim at ``tip``'s own commits, with the tasks its trailers name
    (:class:`Stamp`): those neither ``dev`` nor ``main`` holds, newest first (git's
    ``--topo-order``: a commit before each it grew from).  Git
    matches each key in any case, and a value naming no card (``plan#<number>``) names
    nothing (:func:`task_named`); one folded over several lines is one value, as the commit
    hook reads it.  Each commit's four parts end with NUL, the one character git refuses in a
    message, so nothing a message holds moves one into another (finding#4284).

    The ONE reading of what a claim's commits name, which CI's landing check sends the plan
    tracker's door, which refuses each naming no task under its card
    (``tools/quill/_stamps.py``); what is in progress is the branch's file, never these
    (:func:`in_progress`).

    Raises:
        GitError: When git cannot read ``tip``.
    """
    out = git(root, "log", "--topo-order", "-z",
              f"--format=%H%x00%P%x00%(trailers:key={TASK_TRAILER},valueonly,unfold)%x00%s",
              tip, "--not", *TIPS)
    fields = iter(out.split("\0")[:-1])
    return [Stamp(sha, tuple(parents.split()), subject, _named(named))
            for sha, parents, named, subject in zip(fields, fields, fields, fields, strict=True)]


def in_progress(root: Path, tip: str, number: int) -> int | None:
    """The task card ``number``'s branch at ``tip`` has in progress (ruling#1872,
    ruling#2009): the one its file ``plan/doing/<number>`` names (:func:`doing_file`, one line
    ``plan#T``, :func:`doing_named`), while ``tip`` holds no done file for it
    (:func:`task_file`); None when it holds neither, or that file names no task.  Only card
    ``number``'s own file is read, so another card's, which a merge, a rebase or a
    cherry-pick of its work brings, puts nothing in progress here.  Read from git alone, local
    refs and no network: the commit hook asks it before every commit on a card's branch.

    Raises:
        GitError: When git cannot read ``tip``.
    """
    if (blob := blob_at(root, tip, doing_file(number))) is None:
        return None
    task = doing_named(root, blob)
    return None if task is None or blob_at(root, tip, task_file(task)) is not None else task


def _blobs(meta: str) -> tuple[str | None, str | None, str]:
    """What a raw diff line says of its entry: ``meta`` is the line before its path,
    ``:<mode> <mode> <blob before> <blob after> <status>``, each blob in full (``--raw
    --no-abbrev``) and all zeros where the entry holds none (before it is added, once it is
    deleted).  The blob before and the blob after, each None where all zeros, and the status
    letter."""
    _, _, before, after, status = meta.split(" ")
    return (None if set(before) == {"0"} else before,
            None if set(after) == {"0"} else after, status[0])


def _entry(meta: str, path: str) -> Entry:
    """The entry at ``path`` a raw diff line names, ``meta`` the line before its path
    (:func:`_blobs`)."""
    _, after, status = _blobs(meta)
    return Entry(status, path, after)


def changes(root: Path, old: str, new: str, *paths: str) -> tuple[Entry, ...]:
    """Every entry the change from ``old`` to ``new`` (each a commit or a tree) adds, changes
    or deletes, at any path, or under ``paths`` when any are named, read as
    :func:`marker_changes` reads one: no rename detection (a moved file is deleted and added,
    never ``R``), each blob in full.

    Raises:
        GitError: When git cannot read either.
    """
    out = git(root, "diff", "--raw", "--no-abbrev", "-z", "--no-renames", old, new, "--",
              *paths)
    fields = out.split("\0")
    return tuple(_entry(meta, path)
                 for meta, path in zip(fields[0:-1:2], fields[1::2], strict=True))


def marker_changes(root: Path, refs: tuple[str, ...] = TIPS, *, first_parent: bool = False,
                   no_merges: bool = False,
                   directories: tuple[str, ...] = (MARKERS,)) -> list[MarkerChange]:
    """Every change a commit of ``refs``' history (``dev``'s and ``main``'s unless named) made
    to an entry under :data:`MARKERS`, or under each of ``directories`` when named (CI's
    landing check names :data:`TASKS`, R-BAL386, and :data:`DOING`), newest first
    (:class:`MarkerChange`); with
    ``first_parent``, of each ref's OWN line alone, its first-parent history, the states the
    branch itself was in; with ``no_merges``, of each commit that is no merge alone (one
    parent, or none: a root, which only adds), whose change is the one it shows in history,
    never a merge's resolution.  The ONE walk of the
    markers' history: :func:`ever_marked` and :func:`landings` both read it, the release tool
    reads it over a release's range (``<base>..<cut>``) for the commits
    there that changed each marker (``tools/release/_cards.py``), and CI's landing check
    reads its commits of one parent over what a change brings, for a delete shown in
    history (``tools/quill/landing.py``, rule 8, ``R-BAL391``); with :data:`TASKS` named, the
    same walk over each task's done file, which is read as a marker is.

    **It lists a commit for every marker any commit of that history ever held, and for every
    blob one held.**  Such a marker (or blob) arrived through a commit holding it whose
    parents do not: a
    commit of one parent, which ``--full-history`` lists wherever it sits -- git's default
    walk follows a merge through one parent alone when the merge matches it on the path, and
    so lost a ship and its revert on the side it pruned (M1's review H1: three histories,
    measured) -- or a merge none of whose parents holds it, whose change against its FIRST
    parent (``--diff-merges=first-parent``) lists it, as it lists every marker a merge
    brought into ``dev`` or ``main``.  Measured 2026-10-22 (git 2.56) on seven histories,
    one a marker a merge's resolution alone added and another's alone deleted, which
    ``--full-history`` without the merge's change missed.  (Git 2.56 also walked all seven
    fully with the merge's change and no ``--full-history``; nothing in git's manual says
    the one implies the other, so the walk states the flag its argument rests on.)  A blob
    is the same argument over a path's content: the first commit holding it at that path
    whose first parent does not lists it as the blob after its change.  On one line alone
    (``--first-parent``) every state is its first parent's plus that commit's change against
    it, so the walk lists every commit of the line through which the line took a marker or
    blob in.  With ``no_merges`` the walk keeps no such promise, by design: a marker a
    merge's resolution alone added or deleted is not listed, since no commit shows that
    change on its own.  Read with no rename detection, which git turns on by default, so a marker
    moved to another name reads as deleted and added, never ``R``; and each blob in full
    (``--raw --no-abbrev``).  Every part of the answer ends with NUL (:func:`_walked`)."""
    out = git(root, "log", "-z", "--format=%H%x00%s", "--raw", "--no-abbrev", "--no-renames",
              "--full-history", "--diff-merges=first-parent",
              *(("--first-parent",) if first_parent else ()),
              *(("--no-merges",) if no_merges else ()), *refs, "--", *directories)
    return _walked(out)


def _walked(out: str) -> list[MarkerChange]:
    """Each change :func:`marker_changes`' ``git log -z`` answered, in its order: a commit is
    its sha and its subject, then for each entry it changed the raw diff line before its path
    (:func:`_blobs`; the commit's first after a newline) and that path, each ended by NUL.
    NUL is the one character git refuses in a message, and each part is read by its place, so
    nothing a subject holds is read as a sha or a change (finding#4284)."""
    found, sha, subject = [], "", ""
    fields = iter(out.split("\0")[:-1])
    for first, second in zip(fields, fields, strict=True):
        meta = first.removeprefix("\n")
        if meta.startswith(":"):
            was, blob, status = _blobs(meta)
            found.append(MarkerChange(sha, subject, Entry(status, second, blob), was))
        else:
            sha, subject = first, second
    return found


def ever_marked(root: Path) -> frozenset[int]:
    """Every card whose marker a commit on ``dev`` or ``main`` ever held
    (:func:`marker_changes`): each card git ever said shipped, since "shipped" is a marker
    in the merge of the two, which holds no marker neither side does (no rename is
    detected).  So it holds every card a revert has since unshipped, and every card shipped
    NOW; CI's landing check passes a new marker from no claim only for a card it does not hold
    (``tools/quill/landing.py``, rule 6)."""
    cards = {card_of(change.entry.path) for change in marker_changes(root)}
    return frozenset(number for number in cards if number is not None)


def landings(root: Path, ref: str, directories: tuple[str, ...] = (MARKERS,)
             ) -> dict[tuple[str, str], tuple[Took, ...]]:
    """Each blob the branch ``ref`` itself ever held at an entry under :data:`MARKERS` (or
    under each of ``directories`` when named: CI names :data:`TASKS` and :data:`DOING` too), as
    ``(path, blob)``, with every commit of its OWN line (its first-parent history, the states
    the branch itself was in) through which it took that blob in, newest first, each beside
    the next commit of the line that changed that entry again (:class:`Took`), all read from
    the one walk (:func:`marker_changes`).  A commit beside the line is none of the branch's
    states: a claim commit holds its marker, but ``dev`` took it in only through the merge
    that landed the card, code and marker together.  CI's write rule asks it of both
    integration branches (``tools/quill/landing.py``): a marker passes as carried from the
    other branch only when the change brings the commit through which that branch took it in
    and not the one through which it undid it, and never when the target branch held it once
    and undid it."""
    found: dict[tuple[str, str], list[Took]] = {}
    newer: dict[str, str] = {}
    for change in marker_changes(root, (ref,), first_parent=True, directories=directories):
        path, blob = change.entry.path, change.entry.blob
        if blob is not None:
            found.setdefault((path, blob), []).append(Took(change.sha, newer.get(path)))
        newer[path] = change.sha
    return {key: tuple(took) for key, took in found.items()}


def checked_out(root: Path) -> str | None:
    """The branch checked out in ``root``'s working tree, by its short name; None when none
    is (a detached HEAD)."""
    done = run(root, "symbolic-ref", "--quiet", "--short", "HEAD")
    if done.returncode not in (0, 1):
        raise GitError(f"git symbolic-ref HEAD: {done.stderr.strip()}")
    return done.stdout.strip() if done.returncode == 0 else None
