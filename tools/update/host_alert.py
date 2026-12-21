"""A failed run of the weekly update on this computer, told to the plan tracker (plan#4379; rulings
plan#4318, plan#4319): what :mod:`tools.update.alert` tells of GitHub's workflow, told of each unit
the update runs here (``forge/updates/``).  Each unit's ``OnFailure=`` starts this command in a
unit of its own, as josh, since the plan's local door admits josh alone, through the installed
``quill alert`` (:mod:`tools.update.host_teller`).  The refresh's account, which runs package code
and holds nothing, tells nothing itself.

**Its own place**, :data:`PLACE`, never GitHub's.  Two tellers that name one place share its cards,
so while both run, until the switch-over (plan#4383) deletes GitHub's, the card a failure of one
filed would hold the other's failure and file nothing for it.  There is one place for every unit,
as GitHub's workflow has one for every job, and one mark, :data:`tools.update.teller.FAILED_MARK`
(ruling plan#4319): a failure while the card an earlier one filed is open files nothing.

**What it says** is what systemd hands a unit that ``OnFailure=`` starts as an instance for one
unit (the ``MONITOR_`` variables, systemd.exec(5), since version 251): the unit that failed, its
result, how its process ended where one ran, and the command that prints that run's log, as
GitHub's alert links its run.  systemd starts it too for a unit that never started, one it
requires having failed, and hands it that unit's last run as this one's; so no unit of the update
requires another (``forge/updates/shekel-update-prepare.service``).

**It installs nothing** (plan#2481): the standard library alone, run by ``python3 -S``, so a
failed install cannot stop the one command that reports it.

**It needs nothing a run makes** (ruling plan#5159): ``forge/updates/install.sh`` installs this
module and each file it loads, its ``ALERT``, so a file it comes to load is added there.

Usage, in a unit ``OnFailure=<unit>@%n.service`` starts, in the folder that holds ``tools/``, with
the installed ``quill`` on the path::

    python3 -S -m tools.update.host_alert

It prints the plan's answer, as :func:`tools.update.alert.reported` says.  Exit status: 0 the
plan took it (it filed a card, or the card open for the failure holds it already); 1 the plan
took nothing, saying why; 2 systemd named no run that failed.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from functools import partial

from tools.update import host_teller
from tools.update.alert import reported
from tools.update.teller import UPDATE, failure

#: Where every failure of the update on this computer is told, as no other teller names a place.
PLACE = "the weekly update on this computer"
#: The title of the card a failure files.
TITLE = "The weekly update on this computer failed"
#: What systemd names the unit that failed, the run's id, and the unit's result: set for each
#: unit ``OnFailure=`` starts as an instance for one unit.
_UNIT, _INVOCATION, _RESULT = "MONITOR_UNIT", "MONITOR_INVOCATION_ID", "MONITOR_SERVICE_RESULT"
#: How the unit's process ended, and its status or signal: unset where no process of it ran.
_CODE, _STATUS = "MONITOR_EXIT_CODE", "MONITOR_EXIT_STATUS"


def inputs(handed: Mapping[str, str]) -> dict[str, object]:
    """The ``failed`` alert telling the failure ``handed``, the ``MONITOR_`` variables systemd
    set, names.  Its text is Markdown closing all it opens."""
    ended = (f", its process {handed[_CODE]} with status {handed[_STATUS]}"
             if handed.get(_CODE) else "")
    return failure(PLACE, TITLE,
                   f"A run of {PLACE} failed: `{handed[_UNIT]}` ended with the result "
                   f"`{handed[_RESULT]}`{ended}.\n\nIts log: "
                   f"`journalctl -o cat _SYSTEMD_INVOCATION_ID={handed[_INVOCATION]}`")


def main(argv: Sequence[str] | None = None, environment: Mapping[str, str] = os.environ,
         tell: Callable[[Mapping[str, object]], str] = partial(host_teller.told, UPDATE)) -> int:
    """Tell the plan by ``tell`` of the failure ``environment`` names, printing its answer; exit
    as the module says."""
    argparse.ArgumentParser(prog="python3 -S -m tools.update.host_alert",
                            description="A failed run of the weekly update on this computer, "
                                        "told to the plan tracker (ruling plan#4318)."
                            ).parse_args(argv)
    if unset := [name for name in (_UNIT, _INVOCATION, _RESULT) if not environment.get(name)]:
        print(f"update alert: nothing was told: systemd set no {', '.join(unset)}, which it sets "
              "only in a unit OnFailure= starts for one unit that ran", file=sys.stderr)
        return 2
    return reported(lambda: tell(inputs(environment)))


if __name__ == "__main__":
    sys.exit(main())
