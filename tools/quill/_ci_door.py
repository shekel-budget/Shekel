"""The landing check's half of the plan tracker's ``/ci/landing`` door, which judges rule 7 of CI's
landing check (:mod:`tools.quill.landing`) from the tracker's own rules (the tracker's step 9.1,
card plan#4279; the door's contract, that card's comment 1566).

The door's contract has one home, the docstring of the tracker's ``server/ci_door.py``: what
a request's body holds, and what each answer means.  This module sends it git's facts of one
merge (:class:`Merge`) and reads its answer (:func:`refusals`):

- **The request**: :class:`Merge`'s members as the JSON body of a ``POST`` to the door's
  route :data:`tools.ci.plan_door.LANDING`, sent as the door's client sends every request
  (:mod:`tools.ci.plan_door`, ruling plan#4321): its secrets, each read only when the request
  is sent, its own name, a bounded wait, no redirect followed, and asked again while the door
  is down for now, about a minute (ruling plan#4287).  The tracker's landing key is the
  route's, the one of its two keys its ``/ci/landing`` alone admits.
- **The answer**: a 200 whose body is exactly ``{"refusals": [text, ...]}`` gives rule 7's
  sentences, in the door's order.  Any other answer judged nothing, and raises
  :class:`tools.ci.plan_door.DoorError` quoting its status and the start of its body
  (:meth:`tools.ci.plan_door.Answer.error`): the door's own JSON error (a 400 is CI's defect,
  a 401 a wrong key, a 503 a plan it cannot judge over now) or an answer from in front of the
  door (Access's 401 page, cloudflared's 403, nginx's 502), a down one still down once the
  client stops asking.

Its tests stand the network in for the client's connection (``test__ci_door.py``, through
:mod:`tools.ci.wire`): nothing here is sent anywhere by a test.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from tools.ci.plan_door import LANDING, Answer, Route, posted
from tools.quill._git import Stamp


@dataclass(frozen=True)
class Merge:
    """git's facts of the merge a pull request lands, as the door judges rule 7 over them
    (the tracker's ``server.landing.Merge``): ``head``, the pull request's head branch, None
    for one of another repository; ``records``, the cards it records; ``door``, those it
    records by rule 6, from no claim of their own; ``tasks``, the tasks whose done files it
    writes; ``done``, every task whose done file it holds; ``commits``, the claim's commits held
    to naming a task, oldest first, sent only from a claim recording its own card; and
    ``shipped``, every card whose marker AFTER holds once it settles."""

    head: str | None
    records: frozenset[int]
    door: frozenset[int]
    tasks: frozenset[int]
    done: frozenset[int]
    commits: tuple[Stamp, ...]
    shipped: frozenset[int]


def _body(merge: Merge) -> dict[str, object]:
    """``merge`` as the door reads a request's body: each set of numbers a list in order, and
    each commit its ``sha``, ``subject`` and ``tasks``, those in its trailers' order."""
    return {
        "head": merge.head,
        "records": sorted(merge.records),
        "door": sorted(merge.door),
        "tasks": sorted(merge.tasks),
        "done": sorted(merge.done),
        "commits": [{"sha": stamp.sha, "subject": stamp.subject, "tasks": list(stamp.tasks)}
                    for stamp in merge.commits],
        "shipped": sorted(merge.shipped),
    }


def refusals(merge: Merge, send: Callable[[Route, object], Answer] = posted) -> list[str]:
    """Rule 7's sentences over ``merge``, as the door answers them, none when the merge
    breaks no rule; sent by ``send`` (the module docstring).

    Raises:
        tools.ci.environment.NotSet, tools.ci.plan_door.DoorError: as ``send`` raises them
            (:func:`tools.ci.plan_door.posted`), so nothing was judged.
        tools.ci.plan_door.DoorError: when the door's answer is anything but a 200 whose body
            is exactly ``{"refusals": [text, ...]}``.
    """
    answer = send(LANDING, _body(merge))
    if answer.status != 200:
        raise answer.error()
    said = answer.json()
    sentences = said["refusals"] if isinstance(said, dict) and said.keys() == {
        "refusals"} else None
    if not isinstance(sentences, list) or not all(isinstance(each, str) for each in sentences):
        raise answer.error(" with a body that is not the door's refusals")
    return sentences
