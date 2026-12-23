"""A failed run of the weekly update or the weekly image build, told to the plan tracker
(ruling#2466, ruling#3724, ruling#4318, ruling#4319): one ``failed`` alert to its ``/ci/alert``
door (:func:`tools.update.teller.told`), which files a card that goes after every Urgent step and
before every goal, its text the run's link and each job's result, or files nothing while the card
an earlier failure filed is open.  Each workflow has an ``alert`` job of its own:
``.github/workflows/updates.yml``'s, run when the refresh, the publish, the queue or the
release-due job failed, as the teller :data:`tools.update.teller.UPDATE`; and
``.github/workflows/docker-publish.yml``'s, run when a scheduled rebuild's build failed, as
:data:`tools.update.teller.IMAGE_BUILD` (ruling#3724).  The calendar sweep and the tax-law
watch have no such job: a failed scheduled run of either on the Gitea on this computer is told
from this computer, through the installed ``quill alert``, by :mod:`tools.update.scheduled_alert`,
which takes its inputs from :func:`inputs` here (ruling#5416).

**The card is the failure's one record** (ruling#4318): no GitHub issue is opened beside
it, so what reaches the developer is the card, ahead of every goal's work, as a pull request
waiting for a card reaches him (ruling#3622).

**One fixed mark for each teller** (ruling#4319, ruling#3788's rule for every teller): each
failure a teller tells is the one thing :data:`tools.update.teller.FAILED_MARK` at its place
(:data:`FAILURES`), so a failure while the card an earlier one filed is open files nothing and
puts nothing on it, and the next failure once that card is done with (shipped or dropped) files a
card of its own.  So a card holds the run and results of the failure that filed it alone.

**It installs nothing** (task#2481).  Each ``alert`` job runs this module on the runner's own
Python with the standard library alone (``python3 -S``, which puts no installed package on the
path), and the door's client is the standard library's (:mod:`tools.ci.plan_door`).  The other
jobs each install the lock, a pull of uv from ghcr.io and downloads of its Python and the
packages, or build the image, so a failure there would otherwise stop the one job that reports
it.  The ubuntu-26.04 image holds Python 3.14.4 (runner-images ``ubuntu26/20261026.180``'s
list, read 2026-11-01).  Each job holds the workflow's own token, reading the code alone, and
the three secrets the door takes: Cloudflare Access's service token, and the tracker's alerts'
key, a secret of the ``update`` environment the job names, which GitHub hands only to a job of
a run on ``main`` (ruling#2472).  It runs no package code.

Usage, where ``<teller>`` is one of :data:`FAILURES` and ``<result>`` each job's as GitHub
gives it (``success``, ``failure``, ``cancelled`` or ``skipped``)::

    PLAN_CI_ACCESS_ID=<id> PLAN_CI_ACCESS_SECRET=<secret> PLAN_ALERT_KEY=<key> \\
        python3 -S -m tools.update.alert <teller> <run-url> <job>=<result> ...

It prints the plan's answer.  Exit status: 0 the plan took it (it filed a card, or the card
open for the failure holds it already); 1 the plan refused it, the door answered nothing the
alert reads or could not be asked, or a secret is unset, saying which.
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence

from tools.ci.plan_door import Answer, Route, posted
from tools.update.teller import (CALENDAR_SWEEP, IMAGE_BUILD, TAX_LAW, UPDATE, Untaken, failure,
                                 told)

#: Each teller's place, as no other teller names one, and the title of the card a failure
#: there files: the two workflows' here, and the two scheduled checks' that
#: :mod:`tools.update.scheduled_alert` tells from this computer (ruling#5416).
FAILURES = {
    UPDATE: ("the weekly update", "The weekly update failed"),
    IMAGE_BUILD: ("the weekly image build", "The weekly image build failed"),
    CALENDAR_SWEEP: ("the calendar sweep", "The calendar sweep failed"),
    TAX_LAW: ("the tax-law watch", "The tax-law watch failed"),
}


def inputs(teller: str, run: str, results: Sequence[tuple[str, str]]) -> dict[str, object]:
    """The ``failed`` alert telling that ``teller``'s run at ``run`` failed, each of
    ``results`` a job's name and result: the ``alert`` command's inputs (step#4280's comment
    1572).  Its text is Markdown closing all it opens: the run's link, and a list of the jobs,
    each name and result GitHub's own."""
    place, title = FAILURES[teller]
    jobs = "\n".join(f"- {job}: {result}" for job, result in results)
    return failure(place, title,
                   f"A run of {place} failed: <{run}>\n\nEach job's result:\n\n{jobs}")


def _result(text: str) -> tuple[str, str]:
    """``<job>=<result>`` as a job's name and its result."""
    job, equals, result = text.partition("=")
    if not (job and equals and result):
        raise argparse.ArgumentTypeError(f"{text!r} is no <job>=<result>")
    return job, result


def reported(telling: Callable[[], str]) -> int:
    """What ``telling``, which tells the plan of a failure, did, printed: the plan's answer, and
    0; or why the plan took nothing (:class:`tools.update.teller.Untaken`), and 1.  This command
    reports so, and so does :mod:`tools.update.host_alert`."""
    try:
        said = telling()
    except Untaken as error:
        print(f"update alert: nothing was told: {error}", file=sys.stderr)
        return 1
    print(f"update alert: {said}")
    return 0


def main(argv: Sequence[str] | None = None,
         send: Callable[[Route, object], Answer] = posted) -> int:
    """Tell the plan the failure the command line names, posted to the door by ``send``,
    printing its answer; exit as the module says."""
    parser = argparse.ArgumentParser(prog="python3 -S -m tools.update.alert",
                                     description="A failed run of the weekly update or the "
                                                 "weekly image build, told to the plan tracker "
                                                 "(ruling#2466, ruling#4318).")
    parser.add_argument("teller", choices=FAILURES, help="the workflow whose run failed")
    parser.add_argument("run", help="the failed run's page")
    parser.add_argument("results", nargs="+", type=_result, metavar="<job>=<result>",
                        help="each job's result")
    args = parser.parse_args(argv)
    return reported(lambda: told(args.teller, inputs(args.teller, args.run, args.results), send))


if __name__ == "__main__":
    sys.exit(main())
