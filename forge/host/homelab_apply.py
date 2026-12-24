#!/usr/bin/python3 -EsB
"""homelab-apply COMMIT: the one way a change reaches what root runs on this host (ruling#5335).

Josh runs it as root, with the full id of a commit a session pushed.  It refuses while an upgrade
would not leave the homelab's packages alone (``convention.unprotected``).  It fetches the commit
into root's own mirror of the source holding it, refusing one that breaks the source's rule
(``fetch.py``, ``sources.py``).  Of the packages the commit holds, it builds those a branch taking
the commit names (``convention.py``), as a throwaway account with no network, from the commit and
the downloads it fetches for them (``downloads.py``), and re-packs each itself (``build.py``).  It
shows him each package it leaves out and why, then every change the install makes to the machine
(``diff.py``), and goes on only when he types the commit's first characters back
(``approval.py``).  Then it installs them in one transaction, unless what he was shown is no longer
what the install does, records the commit, restarts what changed, starts what a changed package
enables and moves the branch root keeps (``install.py``).

Started as ``shekel-install`` (``SHEKEL_INSTALL``), it is production's installer, homelab-apply's
code by a second name (ruling#5413): it takes only a commit Shekel's ``main`` takes, installs and
records only what ``main`` may, refuses a commit that holds none of that, and asks for no typed
characters, opening no terminal, so a session may run it on Josh's word until his approval
reaches his phone (ruling#5295).  It fetches Shekel's source alone, so no other source being out
of reach stops a release; nor does pacman.conf lacking the line homelab-apply refuses to run
without, which the check that ends every install finds missing.  It shows what it changes as an
apply does.  The ``sudo`` rule names it, never homelab-apply.  The name is the file the kernel
started, which ``sudo`` resolves, never an argument.

Its sources are the file ``sources.toml`` beside the program, which its own package installs
(``packages/homelab-apply``), so the homelab-apply installed, never the commit it applies, says
what each branch may install.  Its first install runs this program from a root-only export of the
commit, which reads the export's own file (``README.md``).  Its mirrors, builds and lock are under
``/var/lib/homelab-apply``, a folder only root reads.

One install is made at a time, and none while production's deploy runs, which holds the same lock
for its whole run (``alone.py``).  An apply holds it for its install alone, never while it fetches,
builds or waits for Josh, so a prompt he leaves open stops no deploy and no release (task#6014).
Another may then install before he answers, so once it holds the lock it asks again what he was
shown: the same source, each branch still taking the commit, and the same diff.  Any other answer
installs nothing.
"""

import argparse
import os
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from alone import LOCK, alone
from approval import TERMINAL, confirm, open_terminal
from build import Built, build
from convention import Selection, select, unprotected
from diff import Diff, diff
from fetch import Fetched, declines, fetch
from install import follow, install
from machine import THIS, Machine
from mirror import MIRRORS
from refusal import Refusal, Unfinished
from sandbox import Sandbox, systemd_run
from sources import read_sources
from terminal import visible_lines

# Beside the program's own file, a link's target: /usr/lib/homelab-apply once installed.
SOURCES = Path(__file__).resolve().with_name("sources.toml")
BUILDS = Path("/var/lib/homelab-apply/builds")

# The second name, production's installer, and the source and branch it alone installs from
# (ruling#5413, ruling#5295).
SHEKEL_INSTALL = "shekel-install"
PRODUCTION = ("shekel", "main")


@dataclass(frozen=True)
class Host:
    """Where an apply runs: root's sources file, the folders of its mirrors and builds, the lock
    one install, or production's deploy, holds, the sandbox a build and its downloads run in, the
    machine it installs onto, and the terminal Josh approves it at."""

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

    Raises Refusal when it will not go on, as when he does not approve, when what he was shown has
    changed, when a deploy is running or when an upgrade would replace what it installs, and
    Unfinished when the install is done but a step after it fails.
    """
    if wrong := unprotected(host.machine):
        raise Refusal(f"{wrong}. Add the line, then apply again")
    # The terminal is opened first, so an apply that cannot be approved fetches and builds nothing.
    with open_terminal(host.terminal) as terminal:
        fetched = fetch(read_sources(host.sources), commit, host.mirrors)
        _install(fetched, _selected(fetched), host, lambda: confirm(commit, terminal))


def install_production(commit: str, host: Host) -> None:
    """shekel-install: install, from ``commit``, the packages Shekel's ``main`` installs on
    ``host``'s machine, showing what it changes, with no typed characters (ruling#5295).

    Raises Refusal when it will not go on, as when ``main`` does not take the commit, the commit
    holds none of the packages ``main`` installs, or another install or a deploy is running, and
    Unfinished when the install is done but a step after it fails.
    """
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

    The lock is held for the install alone, and what was shown is asked again once it is.  Raises
    Refusal when it will not go on, and Unfinished when the install is done but a step
    after it fails.
    """
    host.builds.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=host.builds) as folder:
        built = build(fetched, selection.chosen, Path(folder), host.sandbox)
        changes = diff(built, host.machine)
        print("\n".join([*selection.shown(), changes.shown()]), flush=True)
        if approve is not None:
            approve()
        with alone(host.lock):
            _refuse_changed(fetched, built, changes, host)
            done = install(fetched, built, host.machine)
        follow(done, fetched, changes, host.machine)


def _refuse_changed(fetched: Fetched, built: list[Built], shown: Diff, host: Host) -> None:
    """Return when installing ``built``, ``fetched``'s packages, still does what ``shown`` says, by
    the rules it was fetched under: another apply may have installed since.

    Raises Refusal when ``fetched``'s source is not in root's sources file as it was, when a branch
    that took the commit no longer does, or when the diff is another.
    """
    mirror = fetched.mirror
    changed = [f"{name} no longer takes it: {why}" for name, why in declines(
        mirror, fetched.taking, fetched.commit).items()]
    if mirror.source not in read_sources(host.sources):
        changed.append(f"the sources file no longer names {mirror.source.name} as it did")
    if diff(built, host.machine) != shown:
        changed.append("the machine is not as it was, so the install would not do what it shows")
    if changed:
        raise Refusal(f"since {fetched.commit}'s diff was shown, " + "; ".join(changed)
                      + ": nothing is installed; run it again to see what it does now")


if __name__ == "__main__":
    # The file the kernel started, as sudo resolved it: /usr/bin/shekel-install, or homelab-apply.
    sys.exit(main(Path(sys.argv[0]).name, sys.argv[1:]))
