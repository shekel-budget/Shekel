"""What Shekel's tellers send the plan tracker's ``alert`` command (card step#4280; the contract,
its comment 1572; the command's rules, the one home of them, the tracker's ``server/alerts.py``):
a thing a session must take up, filed as a card once, or put on the card open for where it was
told, the plan deciding which.

- **The weekly update's workflows** send through the tracker's ``/ci/alert`` (:func:`told`), by
  the door's client (:mod:`tools.ci.plan_door`, ruling#4321): the daily queue
  (:mod:`tools.update.queue`) and the alert of a failed run (:mod:`tools.update.alert`), each
  under its teller's name, the writer the plan records (:data:`UPDATE`, :data:`IMAGE_BUILD`).
- **A tool on this computer** sends through the installed ``quill alert``
  (:mod:`tools.update.host_teller`): the scheduled checks' alert among them, as the teller of
  each check (:data:`CALENDAR_SWEEP`, :data:`TAX_LAW`), and the daily workflow audit
  (:data:`WORKFLOW_AUDIT`).
- **Each teller's words** are Markdown the plan shows as they are, its own lines after them, so
  a teller closes every construct it opens: what it quotes from elsewhere goes in a code block
  fenced past every run of backticks it holds (:func:`block`).  A card's title is cut to what
  the plan takes (:func:`capped`).

Standard library alone, and :mod:`tools.ci`'s, so the alert, which runs with no installed
package (``python3 -S``, task#2481), imports it.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping

from tools.ci.environment import NotSet
from tools.ci.plan_door import ALERT, Answer, DoorError, Route, posted

#: The teller of the weekly dependency update (``.github/workflows/updates.yml``): its daily
#: queue's and its alert's writer.
UPDATE = "update"
#: The teller of the weekly image build (``.github/workflows/docker-publish.yml``): its
#: alert's writer.
IMAGE_BUILD = "image-build"
#: The tellers of the weekly calendar sweep and the tax-law watch
#: (``.github/workflows/calendar-sweep.yml``, ``tax-law.yml``), whose failed scheduled runs on
#: the Gitea on this computer :mod:`tools.update.scheduled_alert` tells (ruling#5416).
CALENDAR_SWEEP = "calendar-sweep"
TAX_LAW = "tax-law"
#: The teller of the daily workflow audit on this computer (:mod:`tools.update.workflow_audit`,
#: ruling#5134): what zizmor's online checks find, and its failure
#: (:mod:`tools.update.host_alert`).
WORKFLOW_AUDIT = "workflow-audit"
#: The most characters a card's title holds: the plan's cap (the tracker's
#: ``server/check.py``, ``TITLE_CAP``, R-BAL180), which refuses a longer title rather than
#: cutting it, so each teller cuts its own (:func:`capped`).
TITLE_CAP = 100
#: What marks a title cut short.
_CUT = "..."
#: The one mark of every failure a teller tells (ruling#4319), so a failure while the card
#: an earlier one filed is open files nothing: the update's and the image build's
#: (:mod:`tools.update.alert`), the update's on this computer (:mod:`tools.update.host_alert`)
#: and the image scan's (:mod:`tools.update.scan_alerts`), each by :func:`failure`.
FAILED_MARK = "failed"


class Untaken(RuntimeError):
    """The plan took nothing of what a teller told: it refused it, the door answered nothing
    the teller reads, or the door could not be asked (:func:`told`); its message says which."""


def failure(place: str, title: str, body: str) -> dict[str, object]:
    """The ``failed`` alert of a teller's failure told at ``place``, under its one mark
    :data:`FAILED_MARK` (ruling#4319): the card it files titled ``title``, its text
    ``body``."""
    return {"kind": "failed", "place": place, "marks": [FAILED_MARK], "title": title,
            "body": body}


def capped(head: str, title: str) -> str:
    """A card's title: ``head``, then ``title``, at most :data:`TITLE_CAP` characters: one
    longer is cut at the last word of ``title`` that fits, or inside its first word where none
    does, three dots marking the cut."""
    if len(whole := head + title.strip()) <= TITLE_CAP:
        return whole
    room = TITLE_CAP - len(head) - len(_CUT)
    fits = title.strip()[:room + 1]
    kept = fits.rsplit(" ", 1)[0] if " " in fits else fits[:room]
    return head + kept.rstrip() + _CUT


def block(words: str) -> str:
    """``words`` as a code block, which the plan shows as they are: fenced by more backticks
    than any run of them in ``words``, three at least, so nothing in them closes it, each
    line's trailing space dropped."""
    words = "\n".join(line.rstrip() for line in words.splitlines())
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall("`+", words)), default=0))
    return f"{fence}text\n{words}\n{fence}"


def _taken(answer: Answer) -> str:
    """The text of ``answer``, the door's 200 to an alert, ``{"answer": {"text": ...}}``: what
    the plan did with it.

    Raises:
        Untaken: when its body is not that.
    """
    said = answer.json()
    done = said.get("answer") if isinstance(said, dict) else None
    text = done.get("text") if isinstance(done, dict) else None
    if not isinstance(text, str):
        raise Untaken(str(answer.error(" with a body that is not the door's answer")))
    return text


def _refused(answer: Answer) -> Untaken:
    """Why the plan refused what was told, as ``answer``, the door's 409 to an alert,
    ``{"refused": ..., "detail": ...}``, says it; an answer saying no reason is read as one the
    teller cannot read."""
    said = answer.json()
    why = said.get("refused") if isinstance(said, dict) else None
    if not isinstance(why, str):
        return Untaken(str(answer.error(" with a body that is not the door's refusal")))
    return Untaken(f"the plan refused it: {why}")


def told(teller: str, inputs: Mapping[str, object],
         send: Callable[[Route, object], Answer] = posted) -> str:
    """``inputs``, the ``alert`` command's (the contract), told to the plan as ``teller``,
    posted to the door's :data:`tools.ci.plan_door.ALERT` by ``send``: the text of the plan's
    answer, saying the card it filed, the card it put what was told on, or the cards that hold
    it already.  The door's client asks again while the door is down for now, which is safe:
    a request sent again takes nothing a run of it took (the contract).

    Raises:
        Untaken: when a secret the request carries is unset or holds what no header can, so
            nothing was sent; when the door could not be reached or its answer read; when the
            plan refused it (a 409); and for any other answer, the door's error or one from in
            front of the door, quoting its status and the start of its body.
    """
    try:
        answer = send(ALERT, {"teller": teller, "inputs": dict(inputs)})
    except (NotSet, DoorError) as error:
        raise Untaken(str(error)) from error
    if answer.status == 200:
        return _taken(answer)
    if answer.status == 409:
        raise _refused(answer)
    raise Untaken(str(answer.error()))
