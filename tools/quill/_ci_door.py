"""The client of the plan tracker's ``/ci/landing`` door, which judges rule 7 of CI's landing
check (:mod:`tools.quill.landing`) from the tracker's own rules (the tracker's step 9.1, card
plan#4279; the door's contract, that card's comment 1566).

The door's contract has one home, the docstring of the tracker's ``server/ci_door.py``: what
a request's body holds, and what each answer means.  This module sends it git's facts of one
merge (:class:`Merge`) and reads its answer (:func:`refusals`):

- **The request**: ``POST`` :data:`URL`, with :class:`Merge`'s members as its JSON body,
  through ``requests``.  It carries three headers made of the run's secrets, each read only
  when the request is sent (:func:`_headers`): Cloudflare Access's service token
  (:data:`ACCESS_ID`, :data:`ACCESS_SECRET`) and the tracker's landing key as a bearer
  (:data:`KEY`), the one of its two keys its ``/ci/landing`` alone admits.
  A secret holding anything but visible ASCII is refused by its name, never sent: a header
  cannot carry it as it is, and ``requests``' own refusal quotes the value.  It names itself
  :data:`USER_AGENT` rather than by a library's default name, since Cloudflare refuses a
  client by its name before Access (the standard library's, the contract).  It waits at most
  :data:`TIMEOUT_SECONDS` to connect and for each next part of an answer, and follows no
  redirect: ``requests`` would send the service token's secret on to wherever one points,
  dropping only ``Authorization`` for another host, and keeping that too for the same one.
- **The answer**: a 200 whose body is exactly ``{"refusals": [text, ...]}`` gives rule 7's
  sentences, in the door's order.  Any other answer judged nothing, and raises
  :class:`DoorError` quoting its status and the start of its body: the door's own JSON error
  (a 400 is CI's defect, a 401 a wrong key, a 503 a plan it cannot judge over now) or an
  answer from in front of the door (Access's 401 page, cloudflared's 403, nginx's 502).
- **Down for now** (ruling plan#4287): an answer of 502, 503 or 504 (:data:`DOWN`), or a
  connection that fails or times out, is asked again after each of :data:`WAITS` in turn,
  about a minute in all, and then raised.  The status alone decides: nginx's 502 or 504 and
  the door's 503 are the ruling's, and a server in front of nginx says the same by them.
  Asking again is safe, since the door only reads, so it judges the same merge the same way.
  Every other answer is final at once: a wrong key or a malformed request never mends itself.
  The minute covers a move of the tracker's code (the door gone for a few seconds, and
  nginx's resolver keeping its absence up to 30 s more), not a start that must fill the
  server's mirror: that run still raises, and the person reruns it.

Its tests stand a transport in for the network (``test__ci_door.py``): nothing here is sent
anywhere by a test.
"""
from __future__ import annotations

import re
import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass

import requests

from tools.quill._environment import variable
from tools.quill._exits import described
from tools.quill._git import Stamp

#: The door's one route for rule 7 (the tracker's ``server/ci_door.py``, ``LANDING_PATH``), at
#: the host Cloudflare serves the plan at.
URL = "https://plan.saltyreformed.com/ci/landing"
#: The secret holding the Client ID of Cloudflare Access's service token ``shekel-ci``, sent as
#: ``CF-Access-Client-Id``.
ACCESS_ID = "PLAN_CI_ACCESS_ID"
#: The secret holding that service token's Client Secret, sent as ``CF-Access-Client-Secret``.
ACCESS_SECRET = "PLAN_CI_ACCESS_SECRET"
#: The secret holding the tracker's landing key, sent as ``Authorization: Bearer <key>``: the
#: key its ``/ci/landing`` admits, never its alert key, which its ``/ci/alert`` alone admits
#: (the tracker's ``server/ci_key.py``, Q119 2A).
KEY = "PLAN_CI_KEY"
#: The name every request gives itself, in place of ``requests``' own (the module docstring).
USER_AGENT = "shekel-landing-check"
#: How long a request waits to connect, and then for each next part of the answer
#: (``requests``' timeout): it bounds a request that hangs, never one whose answer trickles in,
#: nor the lookup of the host's address.  Five requests that each hang, and the waits between
#: them, come to 210 s, inside the landing job's ``timeout-minutes`` of 5 (``ci.yml``); a run
#: past that is cancelled, which CI's verdict reads as red, without this module's message.
TIMEOUT_SECONDS = 30
#: The answers that mean the door is down for now (ruling plan#4287), asked again.
DOWN = frozenset({502, 503, 504})
#: The waits, in seconds, before each time the door is asked again, 60 s in all (ruling
#: plan#4287); once they are spent, a down answer is raised.
WAITS = (5, 10, 15, 30)
#: How much of an answer's body an error quotes, as quill quotes GitHub's
#: (``_github._refusal``): the door's JSON error whole, and a page's title.
QUOTED = 500
#: A secret's value a header carries as it is: visible ASCII, one character or more.  Every
#: value the three take is so (Cloudflare's service token, and the tracker's landing key, made by
#: ``secrets.token_urlsafe``); whitespace, a control or a non-ASCII character is a value
#: mistyped or pasted with more than it holds.
_SENDABLE = re.compile(r"[!-~]+")
#: What a refusal of a secret says cannot be done without it.
_CANNOT = "the plan tracker's ci door cannot be asked"


class DoorError(RuntimeError):
    """The door judged nothing: it answered anything but its refusals, could not be reached,
    or a secret its request carries holds what no header can (the module docstring)."""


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


def _secret(name: str) -> str:
    """The value of the secret ``name``, read now.

    Raises:
        _environment.NotSet: when it is unset or empty.
        DoorError: when it holds anything but visible ASCII (:data:`_SENDABLE`), naming the
            secret and never its value, which a log would show.
    """
    value = variable(name, _CANNOT)
    if not _SENDABLE.fullmatch(value):
        raise DoorError(f"{name} holds whitespace, a control or a non-ASCII character, which no "
                        f"value of it holds, so {_CANNOT}: set the secret again (its value is "
                        "not shown)")
    return value


def _headers() -> dict[str, str]:
    """The headers every request carries: the service token's two, the tracker's landing key and
    :data:`USER_AGENT`, each secret read now (:func:`_secret`).

    Raises:
        _environment.NotSet, DoorError: as :func:`_secret` raises them, for any of the three.
    """
    return {
        "CF-Access-Client-Id": _secret(ACCESS_ID),
        "CF-Access-Client-Secret": _secret(ACCESS_SECRET),
        "Authorization": f"Bearer {_secret(KEY)}",
        "User-Agent": USER_AGENT,
    }


def _asked(times: int) -> str:
    """What an error says of how many times the door was asked, when more than once, and how
    long it waited between them in all (the time the requests took aside)."""
    if times == 1:
        return ""
    return f" after asking {times} times, waiting {sum(WAITS[:times - 1])} s in all"


def _answered(response: requests.Response, times: int) -> list[str]:
    """Rule 7's sentences in ``response``, the door's answer to the ``times``-th request.

    Raises:
        DoorError: when it is anything but a 200 whose body is exactly
            ``{"refusals": [text, ...]}``.
    """
    status = response.status_code
    if status != 200:
        raise DoorError(f"POST {URL} -> {status}{_asked(times)}: {response.text[:QUOTED]}")
    try:
        answer = response.json()
    except requests.JSONDecodeError:
        answer = None
    sentences = answer["refusals"] if isinstance(answer, dict) and answer.keys() == {
        "refusals"} else None
    if not isinstance(sentences, list) or not all(isinstance(each, str) for each in sentences):
        raise DoorError(f"POST {URL} -> 200{_asked(times)} with a body that is not the door's "
                        f"refusals: {response.text[:QUOTED]}")
    return sentences


def refusals(merge: Merge, session: requests.Session | None = None,
             sleep: Callable[[float], None] = time.sleep) -> list[str]:
    """Rule 7's sentences over ``merge``, as the door answers them, none when the merge
    breaks no rule; asked through ``session`` (a new one when None, closed once answered),
    and asked again after each of :data:`WAITS` while it answers down for now, waiting with
    ``sleep`` (the module docstring).

    Raises:
        _environment.NotSet: when a secret the request carries is unset or empty: read as
            the request is about to be sent, so nothing is sent.
        DoorError: when such a secret holds what no header can (:func:`_secret`), so nothing
            is sent; or when the door judged nothing (:func:`_answered`), was down for now
            each time it was asked, or could not be asked (a ``requests`` failure other than a
            connection that fails or times out, raised at once).
    """
    headers, body = _headers(), _body(merge)
    with requests.Session() if session is None else nullcontext(session) as asking:
        waits, times = iter(WAITS), 0
        while True:
            times += 1
            try:
                response = asking.request("POST", URL, headers=headers, json=body,
                                          timeout=TIMEOUT_SECONDS, allow_redirects=False)
            except (requests.ConnectionError, requests.Timeout) as error:
                if (wait := next(waits, None)) is None:
                    raise DoorError(f"POST {URL} -> no answer{_asked(times)}: "
                                    f"{described(error)}") from error
            except requests.RequestException as error:
                raise DoorError(f"POST {URL} -> no answer: {described(error)}") from error
            else:
                if response.status_code not in DOWN or (wait := next(waits, None)) is None:
                    return _answered(response, times)
            sleep(wait)
