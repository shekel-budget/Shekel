"""What homelab-apply does once Josh approves the diff: the install, and what follows it.

The first two are ``install``, which its caller makes holding the lock (``alone.py``), so it prints
nothing; the rest is ``follow``, once the lock is let go, since a unit or the network may keep it
waiting.

1. **The install.**  Every package the apply built, in one ``pacman -U`` transaction, so a package
   pacman refuses, such as for a file on the machine no package owns, refuses them all.  Nothing
   below happens unless it succeeds.
2. **The record.**  The commit becomes the one installed from each branch that takes it: its
   mirror's ref ``installed(BRANCH)`` (``mirror.py``).  A branch that does not take it keeps its
   record.
3. **The restart.**  systemd reads its units again, then restarts each unit the diff listed, those
   of each package the install changes, that is running, and each running instance of a template it
   listed (``Diff.restarted``).
4. **The start.**  systemd starts each unit the diff listed as enabled by a package the install
   changes (``Diff.started``), as a boot would.  A unit running already stays as it is.
5. **The branch.**  Each branch that takes the commit by ``descends from installed`` is moved to it
   at the source, with root's key, so the repository holds what the machine runs (ruling#5336).
   The fetch took the commit only if it descends from the branch (``fetch.py``), so the move is a
   fast-forward, and git refuses it if another push moved the branch since.
6. **The check.**  root-inputs-check runs (``root_inputs_check.py``): each thing it finds, as a
   file root acts on that another account can write, is a failure, and so is a check that cannot
   run.

Once the install is done, each step after it runs, though one before it failed, and their failures
are reported together (``Unfinished``).  The restart alone waits on what comes before it, the
reload: when systemd cannot read its units again, no unit is restarted on the definitions the
install replaced.
"""

from collections.abc import Callable
from dataclasses import dataclass

from build import Built
from diff import Diff
from fetch import Fetched
from machine import Machine
from mirror import installed
from refusal import Refusal, Unfinished
from root_inputs_check import check
from sources import DESCENDS, Branch
from terminal import visible, visible_lines


@dataclass(frozen=True)
class Installed:
    """An install that is done: what pacman printed, nothing when there was no package, and why
    its commit could not be recorded, None when it was."""

    printed: str
    unrecorded: Refusal | None


def install(fetched: Fetched, built: list[Built], machine: Machine) -> Installed:
    """Install ``built``, the packages of ``fetched``'s commit, on ``machine``, then record the
    commit.

    Raises Refusal when the install fails.
    """
    printed = machine.install([package.path for package in built]) if built else ""
    try:
        record(fetched)
    except Refusal as refusal:
        return Installed(printed, refusal)
    return Installed(printed, None)


def follow(done: Installed, fetched: Fetched, changes: Diff, machine: Machine) -> None:
    """Say what ``done``, the install of ``fetched``'s commit on ``machine``, did, then
    restart and start the units ``changes`` lists, move each branch root keeps and run the check.

    Raises Unfinished when the commit was not recorded, or a step after it fails.
    """
    commit = fetched.commit
    print(visible_lines(done.printed), end="")
    failed: list[str] = []
    if done.unrecorded is None:
        print(visible(f"{commit} is recorded as installed from "
                      f"{', '.join(branch.name for branch in fetched.taking)}"))
    else:
        failed.append(str(done.unrecorded))
    if changes.changes:
        restarted = changes.restarted()
        _then(failed, f"systemd reloaded its units; restarted if running: "
                      f"{', '.join(restarted) or 'no unit'}", machine.restart, restarted)
        if started := changes.started():
            _then(failed, f"systemd started if not running: {', '.join(started)}", machine.start,
                  started)
    for branch in fetched.taking:
        if branch.rule == DESCENDS:
            _then(failed, f"{fetched.mirror.source.name}'s {branch.name} is moved to {commit}",
                  _move, fetched, branch)
    _then(failed, "root-inputs-check finds no file root acts on that another account can write",
          _check, machine)
    if failed:
        raise Unfinished(f"{commit} is installed, but:\n" + "\n".join(failed))


def record(fetched: Fetched) -> None:
    """Record ``fetched``'s commit as the one installed from each branch that takes it.

    Raises Refusal, quoting git, when the mirror cannot record it.
    """
    for branch in fetched.taking:
        fetched.mirror.output("update-ref", installed(branch.name), fetched.commit)


def _move(fetched: Fetched, branch: Branch) -> None:
    """Move ``branch``, at ``fetched``'s source, to its commit, which descends from it.

    Raises Refusal, quoting git, when the push fails, as when another push moved the branch.
    """
    mirror = fetched.mirror
    mirror.output("push", "--quiet", "--", mirror.source.url,
                  f"{fetched.commit}:refs/heads/{branch.name}")


def _check(machine: Machine) -> None:
    """Run root-inputs-check on ``machine``.

    Raises Refusal, listing each finding, when it finds any, and when it cannot run.
    """
    if found := check(machine):
        raise Refusal(f"root-inputs-check finds {len(found)}:\n" + "\n".join(found))


def _then(failed: list[str], done: str, step: Callable[..., None], *arguments: object) -> None:
    """Run ``step`` with ``arguments``, a step after the install, then print ``done``.

    When it raises Refusal, its message is added to ``failed`` in place.
    """
    try:
        step(*arguments)
    except Refusal as refusal:
        failed.append(str(refusal))
    else:
        print(visible(done))
