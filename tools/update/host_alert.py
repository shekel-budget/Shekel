"""A failed run of a service on this computer, told to the plan tracker (step#4379; ruling#4318,
ruling#4319): what :mod:`tools.update.alert` tells of GitHub's workflow, told of each unit the
weekly update runs here (``forge/updates/``), and of the daily workflow audit's
(``forge/scheduled-checks/``, :mod:`tools.update.workflow_audit`).  Each unit's ``OnFailure=``
starts this command in a unit of its own, naming the teller of the service whose unit failed
(:data:`FAILURES`), as josh, since the plan's local door admits josh alone, through the installed
``quill alert`` (:mod:`tools.update.host_teller`).  The refresh's account, which runs package code
and holds nothing, tells nothing itself.

**Each service's own place** (:data:`FAILURES`), never GitHub's.  Two tellers that name one place
share its cards, so while both run, until the switch-over (step#4383) deletes GitHub's, the card a
failure of one filed would hold the other's failure and file nothing for it.  There is one place
for every unit of a service, as GitHub's workflow has one for every job, and one mark,
:data:`tools.update.teller.FAILED_MARK` (ruling#4319): a failure while the card an earlier one
filed is open files nothing.

**What it says** is what systemd hands a unit that ``OnFailure=`` starts as an instance for one
unit (the ``MONITOR_`` variables, systemd.exec(5), since version 251): the unit that failed, its
result, how its process ended where one ran, and the command that prints that run's log, as
GitHub's alert links its run.  systemd starts it too for a unit that never started, one it
requires having failed, and hands it that unit's last run as this one's; so no unit of the update
requires another (``forge/updates/shekel-update-prepare.service``).

**It installs nothing** (task#2481): the standard library alone, run by ``python3 -S``, so a
failed install cannot stop the one command that reports it.

**It needs nothing a run makes** (ruling#5159): each service's ``install.sh`` installs this
module and each file it loads (``forge/updates/``'s ``ALERT``, ``forge/scheduled-checks/``'s
``PROGRAM``), so a file it comes to load is added to both.

Usage, in a unit ``OnFailure=<unit>@%n.service`` starts, in the folder that holds ``tools/``, with
the installed ``quill`` on the path, ``<teller>`` the service's, one of :data:`FAILURES`::

    python3 -S -m tools.update.host_alert <teller>

It prints the plan's answer, as :func:`tools.update.alert.reported` says.  Exit status: 0 the
plan took it (it filed a card, or the card open for the failure holds it already); 1 the plan
took nothing, saying why; 2 systemd named no run that failed.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping, Sequence

from tools.update import host_teller
from tools.update.alert import reported
from tools.update.teller import UPDATE, WORKFLOW_AUDIT, failure

#: Each service on this computer whose failure this command tells, by its teller: where every
#: failure of it is told, as no other teller names a place, and the title of the card one files.
FAILURES = {
    UPDATE: ("the weekly update on this computer", "The weekly update on this computer failed"),
    WORKFLOW_AUDIT: ("the workflow audit on this computer",
                     "The workflow audit on this computer failed"),
}
#: What systemd names the unit that failed, the run's id, and the unit's result: set for each
#: unit ``OnFailure=`` starts as an instance for one unit.
_UNIT, _INVOCATION, _RESULT = "MONITOR_UNIT", "MONITOR_INVOCATION_ID", "MONITOR_SERVICE_RESULT"
#: How the unit's process ended, and its status or signal: unset where no process of it ran.
_CODE, _STATUS = "MONITOR_EXIT_CODE", "MONITOR_EXIT_STATUS"


def inputs(teller: str, handed: Mapping[str, str]) -> dict[str, object]:
    """The ``failed`` alert telling the failure of ``teller``'s service ``handed``, the
    ``MONITOR_`` variables systemd set, names.  Its text is Markdown closing all it opens."""
    place, title = FAILURES[teller]
    ended = (f", its process {handed[_CODE]} with status {handed[_STATUS]}"
             if handed.get(_CODE) else "")
    return failure(place, title,
                   f"A run of {place} failed: `{handed[_UNIT]}` ended with the result "
                   f"`{handed[_RESULT]}`{ended}.\n\nIts log: "
                   f"`journalctl -o cat _SYSTEMD_INVOCATION_ID={handed[_INVOCATION]}`")


def main(argv: Sequence[str] | None = None, environment: Mapping[str, str] = os.environ,
         tell: Callable[[str, Mapping[str, object]], str] = host_teller.told) -> int:
    """Tell the plan by ``tell``, as the teller the command line names, of the failure
    ``environment`` names, printing its answer; exit as the module says."""
    parser = argparse.ArgumentParser(prog="python3 -S -m tools.update.host_alert",
                                     description="A failed run of a service on this computer, "
                                                 "told to the plan tracker (ruling#4318).")
    parser.add_argument("teller", choices=FAILURES, help="the service whose unit failed")
    teller = parser.parse_args(argv).teller
    if unset := [name for name in (_UNIT, _INVOCATION, _RESULT) if not environment.get(name)]:
        print(f"update alert: nothing was told: systemd set no {', '.join(unset)}, which it sets "
              "only in a unit OnFailure= starts for one unit that ran", file=sys.stderr)
        return 2
    return reported(lambda: tell(teller, inputs(teller, environment)))


if __name__ == "__main__":
    sys.exit(main())
