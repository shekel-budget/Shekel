"""Decide the ``lint-and-test`` check: green only when every job the run owes passed.

The ``dev`` and ``main`` rulesets require a status named ``lint-and-test``.  It is the job of
``ci.yml`` that NEEDS the graders and answers for them: ``ci.yml`` hands it the ``needs`` context
as JSON on stdin, and this module prints the verdict and exits non-zero on red.

**Why it cannot simply be a job that depends on the others.**  GitHub skips a
job whose dependency failed, and a SKIPPED required check counts as PASSING.
A ``lint-and-test`` that merely listed the graders in ``needs`` would therefore
be skipped -- green -- exactly when a shard failed: a gate that measures
nothing on the one day it matters.  So the job runs ``if: always()`` and every
result is judged here, in the direction that fails closed:

* A job the run owes must have succeeded, and one it does not must have been
  skipped.  Which is which is the ``owed`` job's answer, read by
  :data:`tools.ci.owed.SKIPS` (step#7592).  An answer that is none of its three, or one its
  event may not have (:data:`tools.ci.owed.ONLY_ON`), is red, and leaves out nothing.  A
  combined matrix result is ``failure`` when any leg failed (measured on the runner
  2026-09-22, run cited in ``test_ci_verdict.py``).
* A job this module does not name, or a named job absent from ``needs``, is
  red: a verdict that does not know what it is grading has not graded it.

Usage from ``ci.yml``, at the repository root::

    printf '%s' "${NEEDS}" | python -m tools.ci.ci_verdict "${EVENT_NAME}"

with ``NEEDS: ${{ toJSON(needs) }}``.
"""
from __future__ import annotations

import json
import sys

from tools.ci import owed

#: The jobs ``lint-and-test`` answers for: what the run owes (step#7592); the landing check,
#: which judges which change may write a ship marker (step X-cx's M2); the tools packages'
#: lint and tests; the tax-law check, which refuses EVERY pull request from
#: December 1 until next year's tax law is in the app (plan step
#: salary:X-at-4, ruling salary:R-SAL74); lint; the tests' own lint, which
#: refuses a fault a change adds (step#2000); the test shards; the release rehearsal
#: kit's cluster tests; and the app image, built and checked before a merge
#: (task#2366), folded in here so the rulesets' required checks need no new entry.
GRADERS = ("owed", "landing", "tools", "tax-law", "lint", "tests-lint", "test", "rehearsal",
           "image")


def verdict(needs: dict, event: str) -> list[str]:
    """Judge the ``needs`` context; return why the check is red (empty: green).

    Args:
        needs: The parsed ``toJSON(needs)`` of the aggregate job -- job id to
            ``{"result": ..., "outputs": {...}}``.
        event: The name of the event the run is of.

    Returns:
        One sentence per defect, in job order; an empty list means green.
    """
    reasons = [f"{job}: a job this verdict does not know how to grade"
               for job in sorted(set(needs) - set(GRADERS))]
    answer = needs.get("owed", {}).get("outputs", {}).get("suite")
    known = answer in owed.SKIPS and owed.ONLY_ON.get(answer, event) == event
    if not known:
        reasons.append(f"owed: {answer!r} is no answer for {event!r}, so every job is owed")
    skips = owed.SKIPS[answer] if known else frozenset()
    for job in GRADERS:
        if job not in needs:
            reasons.append(f"{job}: absent from needs, so it was never graded")
            continue
        result, must = needs[job].get("result"), "skipped" if job in skips else "success"
        if result != must:
            reasons.append(f"{job}: {result!r}, where it must be {must!r}")
    return reasons


def main() -> int:
    """Read ``needs`` as JSON on stdin and the event's name from the command line, print the
    verdict, exit 1 when red."""
    needs = json.load(sys.stdin)
    _, event = sys.argv
    for job in sorted(needs):
        print(f"{job}: {needs[job].get('result')}")
    reasons = verdict(needs, event)
    for reason in reasons:
        print(f"RED -- {reason}")
    print("lint-and-test: " + ("RED" if reasons else "GREEN"))
    return 1 if reasons else 0


if __name__ == "__main__":
    sys.exit(main())
