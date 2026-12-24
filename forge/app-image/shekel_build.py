#!/usr/bin/python3 -EsB
"""Build production's image from Shekel's newest ``main``, and record it: what the root unit
``shekel-build.service`` runs (step#4380).

It is told nothing about what to build, so whoever may start the unit can only have it build
``main``:

1. ``main`` is fetched from Gitea's own data folder, as Gitea's account (``forge/host/mirror.py``),
   never from the port Gitea answers on, which any account here may take while Gitea is down.  A
   ``main`` that moved backwards, or onto another line of history, is refused.
2. One of CI's sealed machines, on a slot of its own, builds that commit's image
   (``forge/ci-runner/README.md``, "Building the app image").  Its console goes to CI's journal, as
   every machine's does.
3. Root writes again the archive the machine leaves, once it holds that one image and nothing else
   (``image_archive.py``), and Docker loads root's.
4. Docker is asked for the image by its digest, and must say it was built from that commit.
5. The build goes in root's record (``builds.py``), in one rename.

A build that fails at any step leaves the record as it was, takes its image out of Docker, and says
why, with the end of the machine's console once there is one.  It changes nothing that runs: only a
deploy does.

Usage, by the unit alone: shekel_build.py SLOT
"""

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from builds import ARCHIVE, BUILDS, Record, image_name, new_stamp, reference
from engine import Docker
from fetch import newest
from image_archive import rewrite
from refusal import Refusal
from sources import REACHABLE, Branch, Source
from terminal import visible_lines

# The branch every release is built from.
MAIN = "main"

# Shekel's repository in Gitea's data folder, and the account Gitea runs as, by number
# (``forge/gitea``'s compose files and ``config/app.ini``, which ``test_agreement.py`` holds this
# to).
GITEA = Source("shekel", "/var/lib/homelab-forge/data/git/repositories/shekel-budget/shekel.git",
               (Branch(MAIN, REACHABLE, ()),), 1100)

# What the image's provenance record names as its builder: this program, on this host.
BUILDER = "urn:shekel:shekel-build"

# CI's journal, which the machines' consoles go to (``forge/ci-runner/slot.sh``, LOG_NAMESPACE).
CONSOLES = "shekel-ci"

# How much of a console a refusal quotes: a build that fails says why in its last lines, and the
# kernel and Firecracker then write about ten more.
_LAST_LINES = 40


@dataclass(frozen=True)
class Commands:
    """The command lines that run CI's slots, send a program's output to a journal, and read a
    journal."""

    slot: tuple[str, ...] = ("/usr/local/sbin/shekel-ci-slot",)
    systemd_cat: tuple[str, ...] = ("/usr/bin/systemd-cat",)
    journalctl: tuple[str, ...] = ("/usr/bin/journalctl",)


@dataclass(frozen=True)
class Host:
    """Where a build runs: the source it is built from, the folder of root's mirror of it, a folder
    for what one build needs, the slot its machine is made on, the record it goes in, and the
    commands that make the machine."""

    source: Source
    mirrors: Path
    work: Path
    slot: str
    record: Record
    commands: Commands


@dataclass(frozen=True)
class Machine:
    """The sealed machine of one build, on CI's slot ``slot``.

    ``called`` names its console's lines in CI's journal, apart from every other machine's.  The
    journal also notes which unit a line came from, but not always for a program that ends at once
    (measured 2026-12-23), whose lines are the ones wanted.
    """

    slot: str
    called: str
    commands: Commands

    def prepare(self, source: Path, name: str) -> Path:
        """Make the machine, to build ``source``, what ``git archive`` wrote, as the image
        ``name``: the drive it will leave the image on.

        Raises Refusal when it cannot be made.
        """
        self._slot("prepare", self.slot)
        return Path(self._slot("source", self.slot, str(source), name, BUILDER).strip())

    def run(self) -> None:
        """Run the machine until it powers off.

        That says nothing of its build, whose machine powers off when it fails too.  Raises
        Refusal when the machine could not be run.
        """
        ran = subprocess.run([*self.commands.systemd_cat, f"--namespace={CONSOLES}",
                              f"--identifier={self.called}", "--level-prefix=no",
                              *self.commands.slot, "boot", self.slot],
                             check=False, stdin=subprocess.DEVNULL)
        if ran.returncode != 0:
            raise Refusal(f"the machine could not be run, exit {ran.returncode}")

    def console(self) -> str:
        """The end of its console, or why it cannot be read, and where the whole of it is."""
        reading = [*self.commands.journalctl, f"--namespace={CONSOLES}"]
        # The journal may not have written the last lines yet.
        subprocess.run([*reading, "--sync"], check=False, capture_output=True)
        asked = [*reading, "--quiet", "--no-pager", "--output=cat", f"--identifier={self.called}"]
        ran = subprocess.run([*asked, f"--lines={_LAST_LINES}"], check=False, capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
        lines = "\n".join(line.rstrip("\r") for line in (
            ran.stdout if ran.returncode == 0 else ran.stderr).rstrip("\n").split("\n"))
        return f"The machine's console ends:\n{lines}\nThe whole of it: {' '.join(asked)}"

    def _slot(self, *arguments: str) -> str:
        """What the slots' script prints for ``arguments``.

        Raises Refusal, quoting it, when it fails.
        """
        ran = subprocess.run([*self.commands.slot, *arguments], check=False, capture_output=True,
                             text=True, encoding="utf-8", errors="replace",
                             stdin=subprocess.DEVNULL)
        if ran.returncode != 0:
            raise Refusal(f"shekel-ci-slot {' '.join(arguments)}, exit {ran.returncode}: "
                          f"{ran.stderr.strip()}")
        return ran.stdout


def build(host: Host, stamp: str) -> Path:
    """Build ``main``'s newest commit on ``host``, as the build ``stamp``: its folder in the
    record.

    Raises Refusal, the record as it was, when it cannot.
    """
    mirror, commit = newest(host.source, MAIN, host.mirrors)
    name = image_name(stamp)
    print(f"building {name} from {commit}, {MAIN}'s newest commit", flush=True)
    source = host.work / "source.tar"
    source.write_bytes(mirror.export(commit))
    try:
        archive = host.record.begin(stamp) / ARCHIVE
        digest = _made(Machine(host.slot, f"shekel-build-{stamp}", host.commands), source, name,
                       commit, archive)
        host.record.docker.load(archive)
        said = host.record.docker.commit(reference(digest), digest)
        if said != commit:
            raise Refusal(f"docker reads the archive root wrote as an image of {said!r}, not of "
                          f"{commit}")
        return host.record.add(stamp, commit, digest)
    finally:
        host.record.clear()


def _made(machine: Machine, source: Path, name: str, commit: str, archive: Path) -> str:
    """Have ``machine`` build ``source``, of ``commit``, as ``name``, and write its image again at
    ``archive``: the image's digest.

    Raises Refusal, with the end of the machine's console once it has run, when there is no such
    image.
    """
    drive = machine.prepare(source, name)
    try:
        machine.run()
        return rewrite(drive, name, commit, archive)
    except Refusal as refusal:
        raise Refusal(f"{refusal}\n{machine.console()}") from refusal


def main(host: Host) -> int:
    """Build ``main`` on ``host``, saying what was built, or why nothing was; the exit status."""
    try:
        built = build(host, new_stamp())
    except (Refusal, OSError) as why:
        # An OSError is this host's: a full disk, or a command that is not installed.  What a
        # Refusal quotes, git's message or the machine's console, others wrote.
        print(f"shekel-build: nothing was built: {visible_lines(str(why))}", file=sys.stderr)
        return 1
    print(f"built {(built / 'reference').read_text(encoding='utf-8').strip()}, kept in {built}")
    return 0


if __name__ == "__main__":
    # The unit's own folders, which systemd makes and names (``shekel-build.service``).
    sys.exit(main(Host(GITEA, Path(os.environ["CACHE_DIRECTORY"]),
                       Path(os.environ["RUNTIME_DIRECTORY"]), sys.argv[1],
                       Record(BUILDS, Docker()), Commands())))
