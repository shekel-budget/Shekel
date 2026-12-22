#!/usr/bin/python3 -EsB
"""homelab-apply COMMIT: the one way a change reaches what root runs on this host (ruling#5335).

Josh runs it as root, with the full id of a commit a session pushed.  It fetches the commit into
root's own mirror of the source holding it, refusing one that breaks the source's rule
(``fetch.py``, ``sources.py``).  Of the packages the commit holds, it builds those a branch taking
the commit names (``convention.py``), as a throwaway account, and re-packs each itself
(``build.py``).  It shows him each package it leaves out and why, then every change the install
makes to the machine (``diff.py``), and goes on only when he types the commit's first characters
back (``approval.py``).  Then it installs them in one transaction, records the commit, restarts
what changed, starts what a changed package enables and moves the branch root keeps
(``install.py``).

Started as ``shekel-install`` (``SHEKEL_INSTALL``), it is production's installer, homelab-apply's
code by a second name (ruling#5413): it takes only a commit Shekel's ``main`` takes, installs and
records only what ``main`` may, refuses a commit that holds none of that, and asks for no typed
characters, opening no terminal, so a session may run it on Josh's word until his approval
reaches his phone (ruling#5295).  It fetches Shekel's source alone, so no other source being out
of reach stops a release.  It shows what it changes as an apply does.  The ``sudo`` rule
names it, never homelab-apply.  The name is the file the kernel started, which ``sudo`` resolves,
never an argument.

Its sources are the file ``sources.toml`` beside the program, which its own package installs
(``packages/homelab-apply``), so the homelab-apply installed, never the commit it applies, says
what each branch may install.  Its first install runs this program from a root-only export of the
commit, which reads the export's own file (``README.md``).  Its mirrors, builds and lock are under
``/var/lib/homelab-apply``, a folder only root reads.  One apply runs at a time, and none while
production's deploy runs: the lock is held from before the fetch to the end, so no other apply
installs between the diff Josh reads and the install he approves, and production's deploy holds
the same lock for its whole run (``deploy/shekel-deploy-launcher.sh``), so no install replaces a
file a deploy is reading, and no deploy starts during an install.
"""

import argparse
import fcntl
import os
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from approval import TERMINAL, confirm, open_terminal
from build import Sandbox, build, systemd_run
from convention import Selection, select
from diff import diff
from fetch import Fetched, fetch
from install import install
from machine import THIS, Machine
from mirror import MIRRORS
from refusal import Refusal, Unfinished
from sources import read_sources
from terminal import visible_lines

# Beside the program's own file, a link's target: /usr/lib/homelab-apply once installed.
SOURCES = Path(__file__).resolve().with_name("sources.toml")
BUILDS = Path("/var/lib/homelab-apply/builds")
# Production's deploy takes it too, by this path (deploy/shekel-deploy-launcher.sh).
LOCK = Path("/var/lib/homelab-apply/lock")

# The second name, production's installer, and the source and branch it alone installs from
# (ruling#5413, ruling#5295).
SHEKEL_INSTALL = "shekel-install"
PRODUCTION = ("shekel", "main")


@dataclass(frozen=True)
class Host:
    """Where an apply runs: root's sources file, the folders of its mirrors and builds, the lock
    one apply, or production's deploy, holds, the sandbox a build runs in, the machine it
    installs onto, and the terminal Josh approves it at."""

    sources: Path
    mirrors: Path
    builds: Path
    lock: Path
    sandbox: Sandbox
    machine: Machine
    terminal: Path


HOST = Host(SOURCES, MIRRORS, BUILDS, LOCK, systemd_run, THIS, TERMINAL)


def main(name: str, arguments: list[str]) -> int:
    """Run the program, started as the file ``name``, with the command line ``arguments``; its
    exit status.

    Started as ``SHEKEL_INSTALL`` it is shekel-install, and by any other name homelab-apply.
    """
    installing = name == SHEKEL_INSTALL
    command = SHEKEL_INSTALL if installing else "homelab-apply"
    parser = argparse.ArgumentParser(prog=command, description=(
        f"{SHEKEL_INSTALL} COMMIT: install production's package from a commit of Shekel's main"
        if installing else __doc__.splitlines()[0]))
    parser.add_argument("commit", help="the full id of the commit to install")
    commit = parser.parse_args(arguments).commit
    try:
        if os.geteuid() != 0:
            raise Refusal(f"it runs only as root: sudo {command} COMMIT")
        # Nothing it makes is anyone else's to read, and no relative path means the caller's
        # folder.
        os.umask(0o077)
        os.chdir("/")
        (install_production if installing else apply)(commit, HOST)
    except Refusal as refusal:
        # What it quotes, a build's log, git's or pacman's message or what was typed, is the
        # commit's, the source's, the machine's or the terminal's.
        print(f"{command}: refused: {visible_lines(str(refusal))}", file=sys.stderr)
        return 1
    except Unfinished as unfinished:
        print(f"{command}: {visible_lines(str(unfinished))}", file=sys.stderr)
        return 1
    return 0


def apply(commit: str, host: Host) -> None:
    """Show Josh what installing ``commit`` changes on ``host``'s machine, and install it once he
    approves.

    Raises Refusal when it will not go on, as when he does not approve or another apply or a
    deploy is running, and Unfinished when the install is done but a step after it fails.
    """
    # The terminal is opened first, so an apply that cannot be approved fetches and builds nothing.
    with _alone(host.lock), open_terminal(host.terminal) as terminal:
        fetched = fetch(read_sources(host.sources), commit, host.mirrors)
        _install(fetched, _selected(fetched), host, lambda: confirm(commit, terminal))


def install_production(commit: str, host: Host) -> None:
    """shekel-install: install, from ``commit``, the packages Shekel's ``main`` installs on
    ``host``'s machine, showing what it changes, with no typed characters (ruling#5295).

    Raises Refusal when it will not go on, as when ``main`` does not take the commit, the commit
    holds none of the packages ``main`` installs, or another apply or a deploy is running, and
    Unfinished when the install is done but a step after it fails.
    """
    with _alone(host.lock):
        # Its own source alone: another, out of reach, must not stop a release.
        sources = [source for source in read_sources(host.sources) if source.name == PRODUCTION[0]]
        fetched = _production(fetch(sources, commit, host.mirrors))
        selection = _selected(fetched)
        if not selection.chosen:
            # A commit from before production's package was kept here: installing nothing and
            # recording it would say main's packages are that commit's.
            raise Refusal(f"{commit} holds none of the packages {PRODUCTION[1]} installs, "
                          f"{', '.join(fetched.taking[0].packages)}: nothing is installed")
        _install(fetched, selection, host, None)


def _production(fetched: Fetched) -> Fetched:
    """``fetched``, a commit of Shekel's, as shekel-install takes it: taken by ``main`` alone, so
    it builds, installs and records only what ``main`` may, though ``dev``, which holds every
    commit of ``main``, takes the commit too.

    Raises Refusal when ``main`` does not take it.
    """
    source, branch = PRODUCTION
    taking = [other.name for other in fetched.taking]
    if branch not in taking:
        why = fetched.declining.get(branch, f"the sources file names no branch {branch}")
        raise Refusal(f"{SHEKEL_INSTALL} installs only from {source}'s {branch}, and {why}")
    return replace(
        fetched, taking=tuple(other for other in fetched.taking if other.name == branch),
        declining=fetched.declining | {other: f"{SHEKEL_INSTALL} installs from {branch} alone"
                                       for other in taking if other != branch})


def _selected(fetched: Fetched) -> Selection:
    """Say where ``fetched``'s commit was fetched; which of its packages the apply installs.

    Raises Refusal when the commit's packages break the convention.
    """
    print(f"{fetched.commit} is {fetched.mirror.source.name}'s, fetched into "
          f"{fetched.mirror.path}")
    return select(fetched)


def _install(fetched: Fetched, selection: Selection, host: Host,
             approve: Callable[[], None] | None) -> None:
    """Build ``selection``'s packages of ``fetched``'s commit, show what installing them changes
    on ``host``'s machine, and install them once ``approve`` returns, or at once when it is None.

    Raises Refusal when it will not go on, and Unfinished when the install is done but a step
    after it fails.
    """
    host.builds.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=host.builds) as folder:
        built = build(fetched, selection.chosen, Path(folder), host.sandbox)
        changes = diff(built, host.machine)
        print("\n".join([*selection.shown(), changes.shown()]), flush=True)
        if approve is not None:
            approve()
        install(fetched, built, changes, host.machine)


@contextmanager
def _alone(lock: Path) -> Iterator[None]:
    """Hold the lock at ``lock`` while the apply runs.

    Raises Refusal when another apply, or production's deploy, holds it.
    """
    lock.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise Refusal(f"another apply, or production's deploy, is running, holding "
                          f"{lock}: one of them runs at a time") from error
        yield
    finally:
        # Closing it lets the lock go.
        os.close(descriptor)


if __name__ == "__main__":
    # The file the kernel started, as sudo resolved it: /usr/bin/shekel-install, or homelab-apply.
    sys.exit(main(Path(sys.argv[0]).name, sys.argv[1:]))
