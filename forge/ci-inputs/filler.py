#!/usr/bin/env python3
"""Fetches what each pushed commit's CI jobs download, before a job asks for it.

CI's job machines reach no internet, and no request of theirs may make this computer fetch
anything (ruling plan#4715).  So this program does, on its own: it looks at every branch of the
repositories in Gitea it is told to follow, reads what each one's commit pins (``pins.py``, which
runs none of the commit's code), and fetches into the store (``stock.py``) whatever is not there
yet.  The server (``server.py``) answers the jobs from the store, under another account and with no
network.

A pass looks at every branch once, and begins every few seconds.  The store is told when each
one began, so a job that asks for an input before the filler has looked for it waits for it.  An
input that cannot be fetched is logged and tried again later, and never stops the others.  A
repository that does not answer stops none either: its branches are taken as they last were.  But
the store is told of no pass until it answers, since a commit pushed to it would not have been
looked at.

Debian's packages are the exception: no commit pins them, so they are fetched anew each day
(``debian.py``).

An input no branch names is deleted once none has for a month, and sooner when the store is short
of room for new ones.

Usage, from its unit (``shekel-ci-filler.service``): filler.py STORE STATE REPOSITORY..., with
STATE a folder of this program's own, and each REPOSITORY the address git fetches one from.
"""

import json
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from debian import DebianPackages
from inputs import fetch_input
from pins import Pin, PinError, read_pins
from stock import Stock, git
from web import FetchError

# The wait between passes: a job that starts as its commit is pushed waits about this long for an
# input no earlier commit named.
_PASS_SECONDS = 10
# An input that failed is not tried again sooner than this, so a publisher is not asked every pass
# for what it does not have.
_RETRY_SECONDS = 600
# How long an input stays once no branch names it: a branch made again, or a release put back,
# then finds it here.
_KEEP = timedelta(days=30)
# The most the store may hold, and how much of that is kept free for what new commits bring: no
# download is let past the limit, so what is deleted only beyond it would never be.  One commit's
# inputs took 0.8 GB (measured 2026-12-16), most of them the next commit's too.
_SIZE_LIMIT = 20 * 1000 ** 3
_ROOM = 5 * 1000 ** 3
# What the log calls Debian's packages, and the key their next try is kept under.
_DEBIAN = "Debian's packages"


class Branches:
    """The branches of the repositories followed, in one bare copy of them all.

    A branch is there under its repository's name, as ``refs/heads/OWNER/NAME/BRANCH``.
    """

    def __init__(self, addresses: Iterable[str], copy: Path) -> None:
        """Follow the repositories at ``addresses`` in the folder ``copy``, made if need be.

        Whatever the copy holds of any other repository, followed once, is dropped.
        """
        self._addresses = {_name(address): address for address in addresses}
        self.copy = copy
        if not copy.is_dir():
            git("init", "--quiet", "--bare", "--template=", copy)
        followed = tuple(f"refs/heads/{name}/" for name in self._addresses)
        for ref in git("-C", copy, "for-each-ref", "--format=%(refname)").splitlines():
            if not ref.startswith(followed):
                git("-C", copy, "update-ref", "-d", ref)

    def update(self) -> dict[str, FetchError]:
        """Bring the copy up to date; the repositories that did not answer, each with why.

        The branches of such a one stay as they last were.
        """
        silent = {}
        for name, address in self._addresses.items():
            try:
                git("-C", self.copy, "fetch", "--quiet", "--prune", "--no-tags", "--", address,
                    f"+refs/heads/*:refs/heads/{name}/*")
            except FetchError as error:
                silent[name] = error
        return silent

    def commits(self) -> dict[str, str]:
        """Each branch's newest commit, with a branch it is on, as OWNER/NAME/BRANCH."""
        listed = git("-C", self.copy, "for-each-ref", "--format=%(objectname) %(refname:lstrip=2)",
                     "refs/heads")
        return dict(line.split(" ", 1) for line in listed.splitlines())


class Wanted:
    """Every input in the store, and the last day a branch named it, kept in a file."""

    def __init__(self, path: Path) -> None:
        """Read the days from the file at ``path``, if it is there."""
        self._path = path
        self._days: dict[Pin, date] = {}
        if path.exists():
            for kind, address, fingerprint, day in json.loads(path.read_text(encoding="utf-8")):
                self._days[Pin(kind, address, fingerprint)] = date.fromisoformat(day)

    def name(self, pins: set[Pin], today: date) -> bool:
        """Note that branches name ``pins`` on ``today``; whether that changed anything."""
        changed = any(self._days.get(pin) != today for pin in pins)
        self._days |= dict.fromkeys(pins, today)
        return changed

    def forget_before(self, day: date) -> None:
        """Forget every input no branch has named since ``day``."""
        self._days = {pin: last for pin, last in self._days.items() if last >= day}

    def oldest(self) -> date:
        """The day the input longest without a branch was last named."""
        return min(self._days.values())

    def pins(self) -> set[Pin]:
        """Every input not forgotten."""
        return set(self._days)

    def save(self) -> None:
        """Write the days to the file, replacing it whole."""
        rows = [(pin.kind, pin.address, pin.fingerprint, day.isoformat())
                for pin, day in sorted(self._days.items())]
        new = self._path.with_suffix(".new")
        new.write_text(json.dumps(rows, indent=1), encoding="utf-8")
        new.rename(self._path)


@dataclass
class Filler:
    """What fills ``stock`` with what ``branches`` name, and what it keeps from one pass to the
    next: ``wanted``, what each pass found named; ``debian``, Debian's packages; ``pins``, what
    each branch's commit pins, so a commit is read, and one that cannot be is logged, once and not
    every pass; ``failed``, when each thing that failed is tried again; and ``silent``, the
    repositories that did not answer the last pass.
    """

    branches: Branches
    stock: Stock
    wanted: Wanted
    debian: DebianPackages
    pins: dict[str, frozenset[Pin]] = field(default_factory=dict)
    failed: dict[Pin | str, float] = field(default_factory=dict)
    silent: set[str] = field(default_factory=set)


def started(branches: Branches, stock: Stock, wanted: Wanted) -> Filler:
    """A filler of ``stock`` that has made no pass yet."""
    return Filler(branches, stock, wanted, DebianPackages(stock))


def run_pass(filler: Filler) -> None:
    """Look at every branch once, and fetch what any of them names that is not stored."""
    began = time.time_ns()
    silent = filler.branches.update()
    for name in sorted(silent.keys() - filler.silent):
        _say(f"{name} does not answer: {silent[name]}")
    for name in sorted(filler.silent - silent.keys()):
        _say(f"{name} answers again")
    filler.silent = set(silent)
    commits = filler.branches.commits()
    filler.pins = {commit: filler.pins[commit] if commit in filler.pins
                   else _read(filler.branches, commit, name) for commit, name in commits.items()}
    named = set().union(*filler.pins.values())
    steps = {pin for pin in named if pin.kind == "debian"}
    named -= steps
    today = datetime.now(UTC).date()
    changed = filler.wanted.name(named, today)
    missing = [pin for pin in sorted(named) if not filler.stock.holds(pin)
               and time.monotonic() >= filler.failed.get(pin, 0)]
    if changed or missing:
        _tidy(filler.stock, filler.wanted, today)
    for pin in missing:
        _fetch(filler, pin)
    if filler.debian.due(steps) and time.monotonic() >= filler.failed.get(_DEBIAN, 0):
        _refresh_debian(filler, steps)
    if not silent:
        filler.stock.mark_pass(began)


def _read(branches: Branches, commit: str, name: str) -> frozenset[Pin]:
    """What ``commit``, on the branch ``name`` (OWNER/NAME/BRANCH), pins: nothing when its list
    cannot be read whole, which is logged.
    """
    try:
        return frozenset(read_pins(branches.copy, commit))
    except PinError as error:
        owner, repository, branch = name.split("/", 2)
        _say(f"nothing is fetched for {branch} ({commit}) of {owner}/{repository}: {error}")
        return frozenset()


def _fetch(filler: Filler, pin: Pin) -> None:
    """Put the input ``pin`` names in the store, or say why not and when it is tried again."""
    began = time.monotonic()
    try:
        fetch_input(filler.stock, pin)
    except FetchError as error:
        filler.failed[pin] = time.monotonic() + _RETRY_SECONDS
        _say(f"not stored, and tried again in {_RETRY_SECONDS} s: {pin.kind} {pin.address} "
             f"{pin.fingerprint}: {error}")
        return
    filler.failed.pop(pin, None)
    _say(f"stored {pin.kind} {pin.address} {pin.fingerprint} "
         f"in {time.monotonic() - began:.1f} s")


def _refresh_debian(filler: Filler, steps: set[Pin]) -> None:
    """Fetch Debian's packages anew for ``steps``, or say why not and when it tries again."""
    began = time.monotonic()
    try:
        refused = filler.debian.refresh(steps)
    except FetchError as error:
        filler.failed[_DEBIAN] = time.monotonic() + _RETRY_SECONDS
        _say(f"{_DEBIAN} not fetched anew, and tried again in {_RETRY_SECONDS} s: {error}")
        return
    for step, why in refused.items():
        _say(f"{_DEBIAN} left out those of a step apt refuses: apt-get {step.address}: {why}")
    _say(f"{_DEBIAN} fetched anew in {time.monotonic() - began:.1f} s")


def _tidy(stock: Stock, wanted: Wanted, today: date) -> None:
    """Delete what no branch has named for long enough, and more of it while room is short."""
    wanted.forget_before(today - _KEEP)
    stock.tidy(wanted.pins())
    while stock.size() > _SIZE_LIMIT - _ROOM and wanted.oldest() < today:
        wanted.forget_before(wanted.oldest() + timedelta(days=1))
        stock.tidy(wanted.pins())
    wanted.save()


def _name(address: str) -> str:
    """The name, OWNER/NAME, of the repository git fetches from ``address``."""
    return "/".join(urlsplit(address).path.removesuffix(".git").split("/")[-2:])


def _say(what: str) -> None:
    """Log a line."""
    print(what, flush=True)


def main() -> None:
    """Fill the store the command line names, pass after pass, until stopped."""
    if len(sys.argv) < 4:
        sys.exit(f"usage: {sys.argv[0]} STORE STATE REPOSITORY...")
    state = Path(sys.argv[2])
    filler = started(Branches(sys.argv[3:], state / "repository.git"),
                     Stock(Path(sys.argv[1]), _SIZE_LIMIT), Wanted(state / "wanted.json"))
    while True:
        run_pass(filler)
        time.sleep(_PASS_SECONDS)


if __name__ == "__main__":
    main()
