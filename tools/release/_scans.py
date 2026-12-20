"""Whether the daily image scan still runs (plan#2444; rulings plan#3792, plan#4027, plan#4028):
a release is refused while the scan's newest run failed or finished more than two days ago, or
none is on record, so a timer that stopped quietly surfaces at the next release.  A failed run
pushes an alert and files a card of its own (rulings plan#3969, plan#3788); a run that never
happens does neither, and a release is what notices it.

**The record is systemd's** (ruling plan#4027): the scan's unit (:data:`SCAN`) runs on this host,
from ``shekel-image-scan.timer``, and leaves nothing on GitHub (ruling plan#3785), while a clean
scan files nothing in the tracker, so what records every run is the journal, read as
:mod:`tools.release._journal` reads a unit a timer starts.

**What counts.**  The scan's command (``tools/update/scan_alerts.py``) exits 0 on a clean scan
and on a red one whose every alert the plan took, and its unit is ``Type=oneshot``, as the unit's
source says beside it, so a run ``done`` is a scan that ran.
"""
from __future__ import annotations

from datetime import timedelta

from tools.release._journal import Scheduled

#: The scan as a release reads it: its unit, as its source in ``/opt/docker/scripts`` names it
#: (ruling plan#3963); the timer that runs it daily (ruling plan#3820); and how long ago its
#: newest run may have ended, the scan's day and a day of slack (ruling plan#4028), as ruling
#: plan#3792's 8 days were a week and a day.
SCAN = Scheduled("image scan", "shekel-image-scan.service", "shekel-image-scan.timer",
                 timedelta(days=2))
