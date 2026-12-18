"""The daily scan of the image production is running, told to the plan tracker (rulings
plan#4317, plan#4319, plan#4322): ``shekel-image-scan.timer`` runs this command on this host,
from a clone of its own at dev's tip, through a runner of its own (their sources in
``/opt/docker/scripts``, ruling plan#4317).  :func:`tools.update.scan.scanned` reads production's
image, scans it and judges it; this command says what it found and tells the plan through the
installed ``quill alert``, the local door's write of the teller :data:`TELLER` (the alert's
contract, plan#4280's comment 1572; its rules, the one home of them, the tracker's
``server/alerts.py``).  What it found goes nowhere public: the journal and the plan hold it
(ruling plan#3785).

**One fetch, first** (ruling plan#3970).  The command fetches ``dev`` and ``main`` once
(quill's ``fetch``) before the scan reads anything of git, so a clone that has not
fetched since the last release still reads the commit production's image was built from, its
Dockerfile and its lock (``scan._locks``), and main's deploy script (``scan.container``).  A
fetch that fails is a scan that could not run, told so, and no scan runs.

**One ``found`` alert for each component a CVE counts in** (:func:`found`; rulings plan#3787,
plan#4067, plan#4166, plan#4167): its place the component (:func:`where`), the same each day
whatever version is installed; its marks each CVE's id, and its lines each CVE's line
(:attr:`tools.update.scan.Counted.line`), so a CVE found in two packages built from one source,
``libc6`` and ``libc-bin`` say, is one thing told there, named once for each package with its
line, and its card lists it in each.  The scan's judge counts each match once
(:func:`tools.update.scan.judged`), and a line names every field of its match, so no mark and
line is sent twice, which the plan would refuse.  Its ``in_image`` is git's facts of the image:
each card whose ship marker the tree of the commit the image was built from holds (quill's
``markers_in``), read only when a CVE counts.  Every CVE found is sent
every day, and the plan decides what each does: files a card, goes on the card open for its
component, or files nothing because a card holds it (dropped or not, but for a card git says
shipped whose ship marker the image holds: its fix did not remove the CVE, ruling plan#3765).
The component with the most severe CVE is sent last, so the card it files is first in the High
group (the contract's order of a scan's requests).

**Its failure is one ``failed`` alert** (:func:`failed`; rulings plan#3788, plan#4319): a scan
refused (:class:`tools.update.scan.NotAScan`), unable to run
(:class:`tools.update.scan.ScanFailed`), or failed by git or the system, told at the place
:data:`FAILURE` under the one mark every failure a teller tells holds
(:data:`tools.update.teller.FAILED_MARK`), so a failure files nothing while the card an earlier
one filed is open.  What the scan said is quoted in a code block fenced past every run of
backticks in it (:func:`tools.update.teller.block`), which a refusal quoting what the image
wrote needs.

**Its output.**  The image's digest, the commit it was built from, how many matches count and
each one, then each ``quill alert``'s output, then, when anything was not clean, one line saying
what: the scan's own failure and each alert the plan did not take (:func:`_closed`).  The
unit hands the journal one stream, standard error a copy of standard output
(``StandardError=journal`` after ``StandardOutput=journal``), and Python holds what is written
to a standard output that is no terminal until its buffer fills, while it writes standard error
a line at a time; the installed ``quill`` runs ``python3 -I``, which ignores
``PYTHONUNBUFFERED``.  So this command flushes each thing it writes as it writes it
(:func:`_say`), and captures each run's output and writes it itself, standard error first (its
``resending:`` lines come before its answer): the log keeps the order written, and a failure is
its last line, which the unit's failure push shows.

Exit status: 0 the scan ran and every alert was taken; 1 the scan was refused, or an alert was
refused (``quill alert``'s 1); 2 the scan could not run, or an alert failed (``quill alert``'s
2, any other exit of it, or one that could not be run or finish): the worse winning.  SIGTERM
while the scan runs is an exit once each removal it owes has run (``scan._stopped``).  No
``--dry-run`` (ruling plan#4322): the plan decides what an alert files, so a run that sends
none cannot say.

What it reads of git, and how it says a failure, are quill's, through quill's one public door
(:mod:`tools.quill.door`), which loads the project's packages: its runner runs it from a venv
holding the lock's.  The scan itself imports the standard library alone (ruling plan#3825).

Usage, from the checkout's root, with the installed ``quill`` on the path::

    python -m tools.update.scan_alerts
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from tools.ci.arcs import REPO
from tools.ci.gitcmd import GitError
from tools.quill import door
from tools.update import scan
from tools.update.scan_seen import DEB
from tools.update.teller import FAILED_MARK, block, capped

#: The scan, as the writer of its alerts the plan records.
TELLER = "image-scan"
#: How the title of a card filed for a component begins, the component following it.
FOUND_TITLE = "Production image CVEs: "
#: Where the scan's failure is told: no component, each of which names a package
#: (:func:`where`).
FAILURE = "the image scan"
#: The title of the card a failure files.
FAILED_TITLE = "The daily scan of production's image failed"
#: What the refusal of a scan says before why.
REFUSED = "the scan of production's image was refused: "
#: ``quill alert`` as this command runs it: its inputs read from its standard input, a pipe
#: this command writes them to, so they are written to no file.
ALERT = ("quill", "alert", "--teller", TELLER, "--inputs-file", "/dev/stdin")
#: The longest one ``quill alert`` may take: the installed client waits up to 60 s for an
#: answer, and on an answer lost sends again for up to 60 s more, the last send waiting its own
#: 60 s (the tracker's ``client/door.py`` ``ANSWER_SECONDS`` and ``client/cli.py``
#: ``RESEND_FOR_SECONDS``, read 2026-12-13 at 2130683), so one still running after this has
#: hung.
ALERT_SECONDS = 300
#: The exit statuses, ``quill alert``'s and this command's alike: taken, refused, failed.
TAKEN, REFUSED_STATUS, FAILED_STATUS = 0, 1, 2


def where(item: scan.Counted, sources: Mapping[str, str]) -> str:
    """The component ``item`` was found in, as its alert names its place, never by a version:
    a Debian package by the source package ``sources``, the scan's
    (:attr:`tools.update.scan.Scanned.sources`), names it built from (``deb source package
    glibc``, rulings plan#4067, plan#4166), any other by Grype's type and the package's name
    (``python package requests``, ``binary package python``)."""
    if item.kind == DEB:
        return f"{DEB} source package {sources[item.package]}"
    return f"{item.kind} package {item.package}"


def found(done: scan.Scanned, when: str, in_image: Sequence[int]) -> list[dict[str, object]]:
    """One ``found`` alert for each component ``done`` counts a CVE in (the module says what
    each holds), found at ``when``, ``in_image`` the cards whose ship marker the image's commit
    holds: the component with the most severe CVE last, as ``done`` lists the most severe
    first."""
    components: dict[str, list[scan.Counted]] = {}
    for item in done.found:
        components.setdefault(where(item, done.sources), []).append(item)
    return [{"kind": "found", "place": place,
             "marks": [item.vulnerability for item in items],
             "lines": [item.line for item in items],
             "title": capped(FOUND_TITLE, place),
             "body": f"The daily scan of the image production is running found these CVEs in "
                     f"its {place}, at {when}, in the image `{done.image}`, built from "
                     f"`{done.revision}`: each has a fix rated HIGH or CRITICAL by some source, "
                     "or is known to be exploited (rulings plan#3720, plan#3819).",
             "in_image": list(in_image)}
            for place, items in reversed(components.items())]


def failed(said: str, when: str) -> dict[str, object]:
    """The ``failed`` alert of the scan's failure at ``when``, which said ``said``."""
    return {"kind": "failed", "place": FAILURE, "marks": [FAILED_MARK], "title": FAILED_TITLE,
            "body": f"The daily scan of the image production is running failed at {when}, so "
                    "no CVE in the image reaches the plan until it runs again. What it said:\n\n"
                    + block(said)}


def _say(text: str, stream: TextIO) -> None:
    """Write ``text`` on ``stream``, ending its line, and flush it, so what this command writes
    reaches the log in the order it is written."""
    if text:
        stream.write(text if text.endswith("\n") else text + "\n")
        stream.flush()


def alerted(inputs: Mapping[str, object]) -> int:
    """``inputs`` told to the plan by ``quill alert`` (:data:`ALERT`), what it said written
    here, standard error first: its exit status read as :data:`TAKEN`, :data:`REFUSED_STATUS`,
    or :data:`FAILED_STATUS` for any other, and for one that could not be run or did not finish
    within :data:`ALERT_SECONDS`, saying so."""
    try:
        done = subprocess.run(ALERT, input=json.dumps(inputs).encode("utf-8"),
                              capture_output=True, timeout=ALERT_SECONDS, check=False)
    except subprocess.TimeoutExpired as error:
        _said(error.stderr, error.stdout)
        _say(f"failed: quill alert did not finish within {ALERT_SECONDS} s", sys.stderr)
        return FAILED_STATUS
    except OSError as error:
        _say(f"failed: quill alert could not be run: {door.described(error)}", sys.stderr)
        return FAILED_STATUS
    _said(done.stderr, done.stdout)
    return done.returncode if done.returncode in (TAKEN, REFUSED_STATUS) else FAILED_STATUS


def _said(err: bytes | None, out: bytes | None) -> None:
    """What a run of ``quill alert`` wrote, ``err`` on standard error and ``out`` on standard
    output, written here in that order (:func:`alerted`)."""
    _say((err or b"").decode("utf-8", errors="replace"), sys.stderr)
    _say((out or b"").decode("utf-8", errors="replace"), sys.stdout)


def _closed(own: tuple[str, int] | None, alerts: Sequence[tuple[str, int]]) -> int:
    """The exit status, the worst of ``own``, what the scan's failure said and its status, and
    each of ``alerts``, an alert's place and its status; when it is not :data:`TAKEN`, one line
    saying each, the run's last."""
    untold = [(place, status) for place, status in alerts if status != TAKEN]
    worst = max([status for _, status in untold] + ([own[1]] if own else []), default=TAKEN)
    if worst != TAKEN:
        parts = [*([own[0]] if own else []),
                 *(f"the alert for {place} "
                   + ("was refused" if status == REFUSED_STATUS else "failed")
                   for place, status in untold)]
        _say(f"{'refused' if worst == REFUSED_STATUS else 'failed'}: {'; '.join(parts)}",
             sys.stderr)
    return worst


def _ended(said: str, status: int, when: str) -> int:
    """The scan's failure at ``when``, which said ``said``, told (:func:`failed`); the exit
    status, ``status`` or worse."""
    return _closed((said, status), [(FAILURE, alerted(failed(said, when)))])


def main(argv: Sequence[str] | None = None, root: Path = REPO,
         clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    """Fetch ``dev`` and ``main`` once into the checkout at ``root``, scan the image production
    is running from it, print what the scan found, and tell the plan each component it found a
    CVE in, or its failure, at the time ``clock`` reads at the start; exit as the module says."""
    argparse.ArgumentParser(prog="python -m tools.update.scan_alerts",
                            description="The daily scan of the image production is running, "
                                        "told to the plan tracker (ruling plan#4317).",
                            ).parse_args(argv)
    when = door.instant(clock())
    try:
        door.fetch(root)
        done = scan.scanned(root)
        in_image = sorted(door.markers_in(root, done.revision)[0]) if done.found else []
    except scan.NotAScan as error:
        return _ended(f"{REFUSED}{door.described(error)}", REFUSED_STATUS, when)
    except (scan.ScanFailed, GitError, OSError) as error:
        return _ended(door.described(error), FAILED_STATUS, when)
    _say("\n".join([f"scan: production's image {done.image}, built from {done.revision}",
                    "scan: CVEs with a fix rated HIGH or CRITICAL, or known exploited: "
                    f"{len(done.found)}", *(f"  {item.line}" for item in done.found)]),
         sys.stdout)
    return _closed(None, [(str(inputs["place"]), alerted(inputs))
                          for inputs in found(done, when, in_image)])


if __name__ == "__main__":
    sys.exit(main())
