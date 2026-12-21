"""Whether a unit a timer starts still runs, as a release reads it from this host's journal: the
daily image scan's (:mod:`tools.release._scans`) and, once production's tree lacks GitHub's update
workflow, each step of the Monday update (:mod:`tools.release._updates`).  A release is refused
while the unit's newest run failed, or ended more than its window ago, or none is on record, so a
timer that stopped quietly surfaces at the next release.

**The record is systemd's** (ruling plan#4027): PID 1 writes the end of each run's start job, its
``JOB_RESULT`` (``done``, or how it failed: ``failed`` for an exit other than 0), at the instant it
ended, with the run's ``INVOCATION_ID`` (measured 2026-11-13 on ``shekel-plan-sync.service``'s 145
runs: one end record each, 141 ``done`` and 4 ``failed``, beside each start's record, which holds
no result).  The release reads those records (:func:`command`) and stores nothing.  ``systemctl
show``'s last result is no record: it lives in PID 1's memory and is gone at a reboot.  The journal
is kept on disk across boots (``/var/log/journal``, 30 days on this host), and the matches name
PID 1 by ``_PID``, a field journald adds itself and no client can write
(``systemd.journal-fields(7)``), so no other process's line can pass for a run.

**What counts.**  Each unit read is ``Type=oneshot``, whose start job ends only when its process
does, so a run ``done`` is a run of its command that exited 0; a unit of another type ends its
start job ``done`` as its process starts, which would read every run as done whatever the command
did: this reading rests on that type, as each unit's source says beside it.  A run whose job ended
any other way, whatever systemd names the result, is failed until a later run is done.  The newest
run by when it ended is the one judged: a run still going has no end yet, so the run before it is
judged.  None on record refuses the release too, saying how to start one: the timer not installed,
or this user unable to read the system's journal, whose runs it then cannot see.  A record not as
PID 1 writes it is refused whole (:class:`~tools.release._model.ReleaseError`), and journalctl
failing judges nothing: the release's exit 2, never a pass.

**No unit read requires another service**, so each end of its start job is a run's, and names it.
A unit that never started, because one it requires failed, has an end too, which names no run or
the one before it (measured 2026-12-20 on josh's user manager, systemd 262, whose job code is
PID 1's): an end naming none is refused whole.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from operator import attrgetter

from tools.release._model import ReleaseError

#: The result of a start job that ended as asked: the unit's process exited 0.
DONE = "done"
#: What each field read of a record holds, as PID 1 writes it: the instant in microseconds since
#: the epoch, a job's result as one of systemd's lowercase words, a run's 128-bit id in hex.
_FIELDS = {"__REALTIME_TIMESTAMP": re.compile(r"[0-9]+"), "JOB_RESULT": re.compile(r"[a-z]+"),
           "INVOCATION_ID": re.compile(r"[0-9a-f]{32}")}
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Scheduled:
    """A oneshot unit a timer starts, itself or by way of the units each of which starts the next,
    as a release judges it: what its refusals call it (``name``), the unit, the timer, named for
    the unit it starts itself, and how long before a release its newest run may have ended
    (``stale_after``)."""

    name: str
    unit: str
    timer: str
    stale_after: timedelta

    @property
    def start(self) -> str:
        """What starts a run by hand, as the timer does."""
        return f"sudo systemctl start {self.timer.removesuffix('.timer')}.service"


@dataclass(frozen=True)
class Ran:
    """One run of a unit, as PID 1 recorded its start job's end: when it ended, its result
    (:data:`DONE`, or how it failed) and the run's invocation id."""

    finished: datetime
    result: str
    invocation: str


@dataclass(frozen=True)
class Judged:
    """A scheduled unit as a release reads it at ``now``: its newest run to end, None when the
    journal holds none."""

    scheduled: Scheduled
    now: datetime
    newest: Ran | None

    @property
    def refusals(self) -> tuple[str, ...]:
        """Why the unit refuses the release: none, or that no run is on record, or that the
        newest failed, or ended more than its window before ``now``, or both."""
        unit, start = self.scheduled.unit, self.scheduled.start
        if self.newest is None:
            return (f"no run of the {self.scheduled.name} ({unit}) is in the journal this user "
                    f"reads, so its timer is not installed or has never run: `{start}` starts "
                    "one",)
        at = f"{self.newest.finished:%Y-%m-%d %H:%M} UTC"
        reasons = []
        if self.newest.result != DONE:
            reasons.append(f"the newest {self.scheduled.name}, ended {at}, {self.newest.result}: "
                           "read why with "
                           f"`journalctl _SYSTEMD_INVOCATION_ID={self.newest.invocation}`, and "
                           f"once that is fixed `{start}` starts one")
        if self.newest.finished < self.now - self.scheduled.stale_after:
            reasons.append(f"the newest {self.scheduled.name} ended {at}, more than "
                           f"{self.scheduled.stale_after.days} days before "
                           f"{self.now:%Y-%m-%d %H:%M} UTC, so its timer has stopped: "
                           f"`systemctl status {self.scheduled.timer}` says why, and `{start}` "
                           "starts one")
        return tuple(reasons)


def command(unit: str) -> tuple[str, ...]:
    """The journal's records of the ends of ``unit``'s start jobs, as PID 1 writes them, one
    JSON object a line; each start's own record is read too, and holds no ``JOB_RESULT``."""
    return ("journalctl", "--output=json", "--no-pager", "_PID=1", f"UNIT={unit}",
            "JOB_TYPE=start")


def journal(unit: str) -> str:
    """The journal's answer to :func:`command` for ``unit``, on this host.

    Raises:
        subprocess.CalledProcessError: when journalctl exits non-zero.
        OSError: when it cannot be run.
    """
    return subprocess.run(command(unit), capture_output=True, text=True, check=True).stdout


def runs(answer: str, unit: str) -> list[Ran]:
    """Each run of ``unit`` whose end the journal's ``answer`` to :func:`command` records.

    Raises:
        ReleaseError: when a line is no JSON object, or a record of a run's end does not hold
            each field read as PID 1 writes it.
    """
    found = []
    for line in answer.splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise ReleaseError(f"the journal's answer holds a line that is no JSON record "
                               f"({error}): {line[:200]!r}") from error
        if not isinstance(record, dict):
            raise ReleaseError(f"the journal's answer holds a line that is no JSON record: "
                               f"{line[:200]!r}")
        if "JOB_RESULT" in record:
            found.append(_ran(record, unit))
    return found


def _ran(record: Mapping[str, object], unit: str) -> Ran:
    """The run of ``unit`` whose end ``record`` is.

    Raises:
        ReleaseError: when a field read is missing or not as PID 1 writes it.
    """
    stamp, result, invocation = (_field(record, unit, name) for name in _FIELDS)
    return Ran(_EPOCH + timedelta(microseconds=int(stamp)), result, invocation)


def _field(record: Mapping[str, object], unit: str, name: str) -> str:
    """The field ``name`` of the record of a run of ``unit``.

    Raises:
        ReleaseError: when it is missing or not as PID 1 writes it.
    """
    value = record.get(name)
    if not isinstance(value, str) or not _FIELDS[name].fullmatch(value):
        raise ReleaseError(f"the journal's record of a run of {unit} holds {name} as "
                           f"{value!r}, which is not how PID 1 writes a run's")
    return value


def read(scheduled: Scheduled, now: datetime,
         read_journal: Callable[[str], str] | None) -> Judged:
    """The unit ``scheduled`` at ``now``, as the journal ``read_journal`` answers for its unit
    says.

    Raises:
        ReleaseError: when no way to read the journal was given, or a record is refused
            (:func:`runs`).
        subprocess.CalledProcessError, OSError: when the journal cannot be read.
    """
    if read_journal is None:
        raise ReleaseError(f"a release reads the runs of the {scheduled.name} from this "
                           "host's journal, and no way to read it was given")
    found = runs(read_journal(scheduled.unit), scheduled.unit)
    return Judged(scheduled, now, max(found, key=attrgetter("finished"), default=None))
