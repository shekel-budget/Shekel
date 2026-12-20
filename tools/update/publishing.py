"""The Monday update's publish, whichever host holds the branches (rulings plan#2351, plan#2448,
plan#2450): each change the refresh prepared made one commit on the ``dev`` commit the refresh
read, on its branch, its pull request into ``dev`` opened or refreshed, and each branch whose
change is gone deleted.

**Two hosts hold them** (:class:`Host`): GitHub (:mod:`tools.update.publish`) until the
switch-over (plan#4383), and the Gitea on this computer (:mod:`tools.update.gitea_publish`;
plan#4379).  A host makes trees, commits and branches and opens pull requests its own way;
every decision is here, once, so the two cannot come to differ.

**What it publishes is the folder the refresh wrote**, which ran package code and held no
secret (:mod:`tools.update.folder`), read as data and refused whole where it holds anything
else, before the host is asked anything.  The most a change can then do is open a pull
request, which the landing check and the daily queue (:mod:`tools.update.judge`) judge like any
other.

**Each change's one commit has the ``dev`` commit the refresh read as its one parent**, never
``dev``'s tip when the publish runs: a lock made from one ``dev`` and committed on a later one
would undo whatever the later one moved in it, where a commit on the one it was made from
merges with the later one as any branch does.  That commit must be ``dev``'s or in its history
(:meth:`Host.outside`), or nothing is published.  A branch already holding the change's tree
on that commit alone is left as it is, so publishing again starts no CI run and drops no pull
request from the merge queue.  A branch of the folder's layout (:func:`folder.ours`) that the
folder no longer names is deleted, which closes its pull request.

**No release the developer closed comes back** (rulings plan#2774, plan#2776: a close means
"not this release", for a new major and for any other move that needs a card).  For a package
prepared alone with no pull request open from its branch, the pull requests closed unmerged
from it are read: where the developer closed one, of this repository, while its head proposed
the release the change proposes, nothing is committed or opened (:func:`_declined`).  Any other
release, a close by anyone else (the publish closes one itself by deleting its branch) or a
merged one publishes the change as before, and reopening one is the developer's way back, as an
open one is refreshed.  The release a change proposes is read by one reading
(:func:`release_of`) from the files it carries and from those a closed head changed.

It prints a line for each branch, what it did.  Exit status: 0 published; 1 the folder or the
commit refused, a read or a write the host refused or a change's own lock or ``pyproject.toml``
that cannot be read (each other branch still tried).
"""
from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from tools.ci.gitcmd import FULL_ID
from tools.quill.door import LOCK, NotVersions, described, lock_pins
from tools.update import folder
from tools.update.app import INTO
from tools.update.pyproject import PYPROJECT, RequirementError, release, requirements

#: The files a change's release is read from (:func:`release_of`).
PROPOSING = (LOCK, PYPROJECT)


class Refused(ValueError):
    """What the publish was handed cannot be published; the message says why."""


@dataclass(frozen=True)
class Base:
    """The ``dev`` commit the refresh read, which each change's commit is made on: its
    ``commit`` id and its ``tree``."""

    commit: str
    tree: str


@dataclass(frozen=True)
class Closed:
    """A pull request into :data:`INTO` closed unmerged from a change's branch: its ``number``;
    its ``head`` commit as it was closed; whether it came from a ``fork``; and ``closer``, the
    account that closed it last, None where the host names none."""

    number: int
    head: str
    fork: bool
    closer: str | None


class Host(ABC):
    """What holds the update branches and their pull requests.  Each call that reads or writes
    the host raises one of :attr:`refusals` where the host refuses it or cannot be reached."""

    #: The host's name, as a sentence says it.
    name: ClassVar[str]
    #: What a call to the host raises when it is refused or goes unanswered.
    refusals: ClassVar[tuple[type[Exception], ...]]
    #: The developer's account there, whose close of a release keeps it closed.
    developer: ClassVar[str]

    @abstractmethod
    def outside(self, commit: str) -> str | None:
        """Why ``commit`` is neither :data:`INTO`'s tip nor in its history, in a few words;
        None where it is one or the other."""

    @abstractmethod
    def tree_of(self, commit: str) -> str:
        """The id of ``commit``'s tree."""

    @abstractmethod
    def branches(self) -> dict[str, str]:
        """Each branch whose name starts :data:`folder.PREFIX`, by name, with its commit."""

    @abstractmethod
    def tree(self, files: Mapping[str, str], base: Base) -> str:
        """The id of the tree that is ``base``'s with ``files`` (each by name, with its text) in
        it, made where the host does not hold it yet."""

    @abstractmethod
    def holds(self, commit: str, tree: str, base: Base) -> bool:
        """Whether ``commit`` holds ``tree`` and has ``base``'s commit as its one parent."""

    @abstractmethod
    def commit(self, message: str, tree: str, base: Base) -> str:
        """A new commit holding ``tree`` with ``base``'s commit as its one parent, saying
        ``message``: its id."""

    @abstractmethod
    def point(self, branch: str, commit: str, held: str | None) -> None:
        """``branch`` made at ``commit``, where ``held`` is None, or moved there from ``held``."""

    @abstractmethod
    def open_pull(self, branch: str) -> int | None:
        """The number of the pull request into :data:`INTO` open from ``branch`` of this
        repository; None where none is."""

    @abstractmethod
    def closed(self, branch: str) -> list[Closed]:
        """Each pull request into :data:`INTO` closed unmerged from ``branch``, the newest
        first."""

    @abstractmethod
    def proposing(self, commit: str) -> dict[str, str] | None:
        """Each of :data:`PROPOSING` that ``commit`` changes from its parent, by name, with its
        text at ``commit``; None where one of them holds no text (no UTF-8)."""

    @abstractmethod
    def refresh(self, number: int, change: folder.Change) -> None:
        """Pull request ``number``'s title and text made ``change``'s."""

    @abstractmethod
    def open(self, change: folder.Change) -> int:
        """``change``'s pull request into :data:`INTO` from its branch opened: its number."""

    @abstractmethod
    def delete(self, branch: str, held: str) -> None:
        """``branch``, which held ``held``, deleted."""


def _base(host: Host, commit: str) -> Base:
    """``commit``, the ``dev`` commit the refresh read, with its tree.

    Raises:
        Refused: when ``commit`` is no full commit id, or neither ``dev``'s tip nor in its
            history.
        Exception: each of the host's own :attr:`Host.refusals`.
    """
    if not FULL_ID.fullmatch(commit):
        raise Refused(f"{commit!r} is no full commit id")
    if (why := host.outside(commit)) is not None:
        raise Refused(f"{commit[:12]} is not {INTO}'s, nor in its history ({why})")
    return Base(commit, host.tree_of(commit))


def _committed(host: Host, change: folder.Change, base: Base, held: str | None) -> str:
    """``change`` as one commit on ``base`` on its branch, which held ``held`` (None when it
    did not exist): what was done."""
    tree = host.tree(change.files, base)
    if held is not None and host.holds(held, tree, base):
        return f"left at {held[:12]}, holding this change on {base.commit[:12]}"
    commit = host.commit(f"{change.title}\n", tree, base)
    host.point(change.branch, commit, held)
    if held is None:
        return f"made at {commit[:12]}"
    return f"moved from {held[:12]} to {commit[:12]}"


def release_of(package: str, files: Mapping[str, str]) -> str | None:
    """The release of ``package`` a change carrying ``files`` (each by name, with its text)
    proposes: its version in the lock where the change carries one (:func:`lock_pins`), else
    the release each of its capped requirements in ``pyproject.toml`` was moved to
    (:func:`release`), each of several joined; None where it proposes none.

    Raises:
        NotVersions: as :func:`lock_pins` raises it.
        RequirementError: as :func:`requirements` raises it.
    """
    if LOCK in files:
        found = {pin.version for pin in lock_pins(files[LOCK]) if pin.what == package}
    elif PYPROJECT in files:
        found = {moved for entry in requirements(files[PYPROJECT])
                 if entry.name == package and entry.capped
                 and (moved := release(entry)) is not None}
    else:
        found = set()
    return ", ".join(sorted(found)) or None


def _proposed_at(host: Host, package: str, commit: str) -> str | None:
    """The release of ``package`` ``commit`` proposes (:func:`release_of`), read from each file
    it reads that the commit changes from its parent: a head the publish made is one commit on
    the ``dev`` commit it read, so these are the files its change carried.  None where the
    commit proposes none, as a head someone else pushed onto the branch may not, or holds a file
    that cannot be read as one (no UTF-8, no TOML), so the change is published again rather than
    any later release stopped on it.

    Raises:
        Exception: each of the host's own :attr:`Host.refusals`, as a read raises it.
    """
    held = host.proposing(commit)
    if held is None:
        return None
    try:
        return release_of(package, held)
    except ValueError:
        return None


def _declined(host: Host, change: folder.Change) -> str | None:
    """Where ``change`` prepares a package alone: the newest pull request into :data:`INTO`
    from its branch, of this repository, that the developer closed unmerged while its head
    proposed the release the change proposes (:func:`release_of`, :func:`_proposed_at`), with
    that release, as a line names them; None where none did, and for the week's lock.  Every
    release he closed is held so, not only the newest: 14.0.0 closed, then 14.0.1 closed, then
    14.0.1 yanked, 14.0.0 stays closed.  The developer is his account, whoever acts as it: a
    session's close under his account counts.  The change's own release is read only once he
    has closed one, so its files are read as nothing more than text until then.

    Raises:
        NotVersions, RequirementError: as :func:`release_of` raises them for the change's own
            files.
        Exception: each of the host's own :attr:`Host.refusals`, as a read raises it.
    """
    if change.package is None:
        return None
    theirs = [pull for pull in host.closed(change.branch)
              if not pull.fork and pull.closer == host.developer]
    if not theirs or (proposed := release_of(change.package, change.files)) is None:
        return None
    for pull in theirs:
        if _proposed_at(host, change.package, pull.head) == proposed:
            return (f"pull request #{pull.number}, closed by {host.developer} at "
                    f"{change.package} {proposed}")
    return None


def _pulled(host: Host, change: folder.Change, number: int | None) -> str:
    """``change``'s pull request into :data:`INTO` opened, or the one open from its branch,
    ``number``, its title and text refreshed: what was done."""
    if number is not None:
        host.refresh(number, change)
        return f"pull request #{number} refreshed"
    return f"pull request #{host.open(change)} opened"


def _published(host: Host, change: folder.Change, base: Base, held: str | None) -> None:
    """``change`` published on ``base``, its branch holding ``held`` (None where it does not
    exist), or left where the developer declined its release, printing its line.

    Raises:
        NotVersions, RequirementError: as :func:`_declined` raises them.
        Exception: each of the host's own :attr:`Host.refusals`.
    """
    number = host.open_pull(change.branch)
    if number is None and (declined := _declined(host, change)):
        print(f"{change.branch}: left, as its {declined}; its next release is published")
        return
    done = _committed(host, change, base, held)
    print(f"{change.branch}: {done}; {_pulled(host, change, number)}")


def _deleted(host: Host, gone: Mapping[str, str]) -> int:
    """Delete each branch of ``gone``, by name with the commit it holds, printing a line for
    each: how many failed, each other still tried."""
    failed = 0
    for branch, held in sorted(gone.items()):
        try:
            host.delete(branch, held)
            print(f"{branch}: deleted, its change gone, which closes its pull request")
        except host.refusals as error:
            print(f"{branch}: failed: {described(error)}", file=sys.stderr)
            failed += 1
    return failed


def run(host: Host, out: Path, base: str) -> int:
    """Publish each change in the folder ``out``, prepared from ``dev``'s commit ``base``, to
    ``host``, and delete each branch whose change is gone, printing a line for each; exit as
    the module says."""
    try:
        changes = folder.read(out)
        made_on = _base(host, base)
        branches = {name: commit for name, commit in host.branches().items()
                    if folder.ours(name)}
    except (folder.FolderError, Refused, *host.refusals) as error:
        print(f"update publish: nothing was published: {described(error)}", file=sys.stderr)
        return 1
    failed = 0
    for change in changes:
        try:
            _published(host, change, made_on, branches.get(change.branch))
        except (*host.refusals, NotVersions, RequirementError) as error:
            print(f"{change.branch}: failed: {described(error)}", file=sys.stderr)
            failed += 1
    failed += _deleted(host, {branch: commit for branch, commit in branches.items()
                              if branch not in {change.branch for change in changes}})
    print(f"update publish: {len(changes)} changes from {base[:12]}; {failed} failed")
    return 1 if failed else 0
