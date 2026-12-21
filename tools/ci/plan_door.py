"""The client of the plan tracker's ``/ci/`` door (the tracker's ``server/ci_door.py``): the ONE
home of its HTTP rules (ruling#4321).  CI's landing check asks its ``/ci/landing``
(:mod:`tools.quill._ci_door`), and the weekly update's tellers its ``/ci/alert``.  Standard
library alone (``http.client``), so a job that installs nothing (``python3 -S``, task#2481)
sends through it as the landing check does.

- **The way** (:class:`Way`; ruling#4982): the machine says where the door is, and the
  client never guesses the forge.  A job on one of CI's own machines is told the door's address
  there in :data:`DOOR` (``forge/ci-runner/init.sh``), and the request goes to it over plain
  HTTP.  It stays on that computer because the machine's sealed network reaches that address
  alone (``forge/ci-runner/README.md``, "The sealed network"): the client itself takes any IPv4
  address it is told.  With :data:`DOOR` unset, as on GitHub's runners, it
  goes to :data:`HOST` through Cloudflare (:data:`CLOUDFLARE`), over TLS
  (``http.client.HTTPSConnection``, which verifies the host's certificate).  Anything in
  :data:`DOOR` but an address is refused, an empty value too, and neither way stands in for the
  other: a door told of and down is down.  An error names the address asked.
- **The request**: ``POST`` of a JSON body to a :class:`Route` of the door.  It carries headers
  made of secrets, each read only when the request is about to be sent (:func:`_secret`): the
  route's own key as a bearer (:attr:`Route.key`) and, through Cloudflare alone, Access's
  service token (:data:`ACCESS_ID`, :data:`ACCESS_SECRET`), which the other way never reads.
  The tracker keeps one key for each route and refuses it at the other's (its
  ``server/ci_key.py``), so a route names its key and no caller pairs them.  A secret holding
  anything but visible ASCII is refused by its name, never sent: a header cannot carry it as it
  is, and ``http.client``'s own refusal quotes the value.  It names itself :data:`USER_AGENT`:
  Cloudflare refuses a client by the standard library's ``urllib`` name before Access and lets
  an explicit one through (the contract, step#4279's comment 1566; measured with this name on
  2026-12-13, ``http.client`` from the developer's host, without secrets: Access's 401 page,
  where ``urllib``'s name met ``403 error code: 1010``), and ``http.client`` sends no name of
  its own.  It waits at most :data:`TIMEOUT_SECONDS` to connect to each of the host's addresses
  and for each next part of an answer, and follows no redirect: ``http.client`` follows none,
  so a 3xx is an answer like any other, and the service token's secret is never sent on to
  wherever one points.
- **The answer** (:class:`Answer`): the last answer's status and body, whatever they are, and
  how many times the door was asked.  What it means is the route's caller's to read;
  :meth:`Answer.error` is how a caller says it cannot read one.
- **Down for now** (ruling#4287): an answer of 502, 503 or 504 (:data:`DOWN`), or a
  connection that fails or times out (an ``OSError``), is asked again after each of
  :data:`WAITS` in turn, about a minute in all; then the down answer is returned, or the
  failure raised.  The status alone decides: nginx's 502 or 504 and the door's 503 are the
  ruling's, and a server in front of nginx says the same by them.  Asking again is safe on
  both routes: ``/ci/landing`` only reads, so it judges the same merge the same way, and
  ``/ci/alert`` takes nothing a run of the same request took (step#4280's comment 1572).
  Every other answer is final at once: a wrong key or a malformed request never mends itself;
  so is an answer ``http.client`` cannot read (an ``HTTPException`` that is no ``OSError``, a
  body cut short among them), raised.  The minute covers a move of the tracker's code: its
  doors overlap, so there is always one to ask, but one the move has not reached answers 503
  from the plan's migration until the new one answers.  It covers a move that replaces the
  nginx CI's machines ask through too, which refuses them for as long as its stop and start
  take: about 11 s when measured (2026-12-21, step#4997), the stop's grace and then docker's
  remove and start, which nothing bounds.  That stop is held to 10 s because this client asks
  for a minute (ruling#5230; the tracker's ``hooks/post_receive.py``, ``FRONT_STOP_SECONDS``),
  so a change to :data:`WAITS` is weighed against it.  A door down for longer ends the run down,
  and the person reruns it.

Its tests stand the network in for ``http.client``'s socket (:mod:`tools.ci.wire`), but for one
test's own server on this machine's loopback: nothing reaches a network.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import AddressValueError, IPv4Address

from tools.ci.environment import variable

#: The variable telling a job on one of CI's own machines where the door is there,
#: ``http://ADDRESS:PORT``: the machine's boot sets it (``forge/ci-runner/init.sh``), from its one
#: home, ``forge/ci-runner/network.sh``.
DOOR = "SHEKEL_CI_PLAN_DOOR"
#: The host Cloudflare serves the plan at.
HOST = "plan.saltyreformed.com"
#: The secret holding the Client ID of Cloudflare Access's service token ``shekel-ci``, sent as
#: ``CF-Access-Client-Id``.
ACCESS_ID = "PLAN_CI_ACCESS_ID"
#: The secret holding that service token's Client Secret, sent as ``CF-Access-Client-Secret``.
ACCESS_SECRET = "PLAN_CI_ACCESS_SECRET"
#: The name every request gives itself (the module docstring).
USER_AGENT = "shekel-ci-door-client"
#: How long a request waits to connect (to each address the host's name gives, in turn), and
#: then for each next part of the answer (the socket's timeout): it bounds a request that
#: hangs, never one whose answer trickles in, nor the lookup of the host's address.  Five
#: requests whose answers each hang, and the waits between them, come to 210 s, which a job
#: sending through this client allows: the landing job's ``timeout-minutes`` is 5 (``ci.yml``),
#: and a run past it is cancelled, which CI's verdict reads as red, without the caller's
#: message.
TIMEOUT_SECONDS = 30
#: The answers that mean the door is down for now (ruling#4287), asked again.
DOWN = frozenset({502, 503, 504})
#: The waits, in seconds, before each time the door is asked again, 60 s in all
#: (ruling#4287); once they are spent, a down answer is returned and a failure raised.
WAITS = (5, 10, 15, 30)
#: How much of an answer's body an error quotes, as quill quotes GitHub's
#: (``_github._refusal``): the door's JSON error whole, and a page's title.
QUOTED = 500
#: A secret's value a header carries as it is: visible ASCII, one character or more.  Every
#: value the secrets take is so (Cloudflare's service token, and the tracker's keys, made by
#: ``secrets.token_urlsafe``); whitespace, a control or a non-ASCII character is a value
#: mistyped or pasted with more than it holds.
_SENDABLE = re.compile(r"[!-~]+")
#: What :data:`DOOR` may hold, its parts held to what each can be by :func:`_is_address`.
_ADDRESS = re.compile(r"http://(?P<host>[0-9.]+):(?P<port>[0-9]{1,5})")
#: What a refusal of a variable says cannot be done without it.
_CANNOT = "the plan tracker's ci door cannot be asked"


class DoorError(RuntimeError):
    """The door answered nothing its caller reads: it could not be reached, its answer could not
    be read, :data:`DOOR` holds no address, or a secret its request carries holds what no header
    can (the module docstring); or, raised by a caller (:meth:`Answer.error`), it answered what
    that caller cannot read."""


@dataclass(frozen=True)
class Route:
    """A route of the door: its ``path``, and ``key``, the secret holding the tracker's key that
    admits it, which the tracker refuses at any other route."""

    path: str
    key: str


#: Rule 7 of CI's landing check (:mod:`tools.quill._ci_door`), with the tracker's landing key.
LANDING = Route("/ci/landing", "PLAN_CI_KEY")
#: What the weekly update's workflows tell, with the tracker's alerts' key (task#4324).
ALERT = Route("/ci/alert", "PLAN_ALERT_KEY")


@dataclass(frozen=True)
class Way:
    """A way to the door: the ``origin`` it is asked at, a scheme and a host with a port where it
    names one (``https://HOST`` through Cloudflare, ``http://ADDRESS:PORT`` at an address told),
    ``connect``, which opens a connection to that origin's host, and ``access``, each header that
    what stands in front of the door there asks for, with the secret holding its value."""

    origin: str
    connect: Callable[..., http.client.HTTPConnection]
    access: tuple[tuple[str, str], ...] = ()

    @property
    def host(self) -> str:
        """The origin's host, and its port when it names one, as ``http.client`` takes them."""
        return self.origin.partition("://")[2]

    def url(self, route: Route) -> str:
        """Where ``route`` is asked, as an error names it."""
        return f"{self.origin}{route.path}"


#: The way through Cloudflare, whose Access admits the service token alone.
CLOUDFLARE = Way(f"https://{HOST}", http.client.HTTPSConnection,
                 (("CF-Access-Client-Id", ACCESS_ID), ("CF-Access-Client-Secret", ACCESS_SECRET)))


def _is_address(value: str) -> bool:
    """Whether ``value`` is ``http://``, an IPv4 address and a port, and nothing else."""
    parts = _ADDRESS.fullmatch(value)
    if parts is None:
        return False
    try:
        IPv4Address(parts["host"])
    except AddressValueError:
        return False
    return 0 < int(parts["port"]) < 65536


def _way() -> Way:
    """The way this machine says (the module docstring), :data:`DOOR` read now.

    Raises:
        DoorError: when :data:`DOOR` is set to anything but ``http://``, an IPv4 address and a
            port.
    """
    told = os.environ.get(DOOR)
    if told is None:
        return CLOUDFLARE
    if not _is_address(told):
        raise DoorError(f"{DOOR} is {told!r}, not http://, an IPv4 address and a port, so "
                        f"{_CANNOT}")
    return Way(told, http.client.HTTPConnection)


def _asked(times: int) -> str:
    """What an error says of how many times the door was asked, when more than once, and how
    long it waited between them in all (the time the requests took aside)."""
    if times == 1:
        return ""
    return f" after asking {times} times, waiting {sum(WAITS[:times - 1])} s in all"


@dataclass(frozen=True)
class Answer:
    """The door's last answer at ``route``: its ``status``, its ``body`` as sent, how many
    ``times`` the door was asked for it, and the ``way`` it was asked, which an error names."""

    route: Route
    status: int
    body: bytes
    times: int
    way: Way

    def json(self) -> object:
        """The body as JSON; None for a body that is not JSON (in UTF-8, -16 or -32), or is
        JSON's null."""
        try:
            return json.loads(self.body)
        except ValueError:  # JSONDecodeError, and UnicodeDecodeError, are ValueErrors
            return None

    def error(self, why: str = "") -> DoorError:
        """The error saying this answer is not one its caller reads, ``why`` after its status:
        the request, the status, how many times the door was asked, and the start of the body
        (:data:`QUOTED` characters of it)."""
        quoted = self.body.decode("utf-8", "replace")[:QUOTED]
        return DoorError(f"POST {self.way.url(self.route)} -> {self.status}"
                         f"{_asked(self.times)}{why}: {quoted}")


def _secret(name: str) -> str:
    """The value of the secret ``name``, read now.

    Raises:
        tools.ci.environment.NotSet: when it is unset or empty.
        DoorError: when it holds anything but visible ASCII (:data:`_SENDABLE`), naming the
            secret and never its value, which a log would show.
    """
    value = variable(name, _CANNOT)
    if not _SENDABLE.fullmatch(value):
        raise DoorError(f"{name} holds whitespace, a control or a non-ASCII character, which no "
                        f"value of it holds, so {_CANNOT}: set the secret again (its value is "
                        "not shown)")
    return value


def _headers(way: Way, route: Route) -> dict[str, str]:
    """The headers a request to ``route`` by ``way`` carries: the way's own, the route's key,
    :data:`USER_AGENT` and the body's type, each secret read now (:func:`_secret`).

    Raises:
        tools.ci.environment.NotSet, DoorError: as :func:`_secret` raises them, for any of the
            secrets.
    """
    return {
        **{header: _secret(name) for header, name in way.access},
        "Authorization": f"Bearer {_secret(route.key)}",
        "User-Agent": USER_AGENT,
        "Content-Type": "application/json",
    }


def _sent(connection: http.client.HTTPConnection, route: Route,
          headers: dict[str, str], body: bytes) -> tuple[int, bytes]:
    """One request of ``body`` to ``route`` over ``connection``, a new one: the answer's status
    and body.  The connection is closed whatever happens.

    Raises:
        OSError: when the connection fails or times out.
        http.client.HTTPException: when the answer cannot be read.
    """
    try:
        connection.request("POST", route.path, body=body, headers=headers)
        answer = connection.getresponse()
        return answer.status, answer.read()
    finally:
        connection.close()


def posted(route: Route, body: object,
           connect: Callable[..., http.client.HTTPConnection] | None = None,
           sleep: Callable[[float], None] = time.sleep) -> Answer:
    """``body`` posted to ``route`` as JSON by the way this machine says (:func:`_way`), each
    time over a new connection, which the way opens, or ``connect`` in its stead, and asked
    again after each of :data:`WAITS` while the door is down for now, waiting with ``sleep``:
    its last answer (the module docstring).

    Raises:
        tools.ci.environment.NotSet: when a secret the request carries is unset or empty: read
            as the request is about to be sent, so nothing is sent.
        DoorError: when :data:`DOOR` holds no address (:func:`_way`) or such a secret holds
            what no header can (:func:`_secret`), so nothing is sent; when the connection
            failed or timed out each time it was asked; or when an answer could not be read,
            raised at once.
    """
    way = _way()
    headers, data = _headers(way, route), json.dumps(body).encode()
    opens = way.connect if connect is None else connect
    waits, times = iter(WAITS), 0
    while True:
        times += 1
        try:
            status, answered = _sent(opens(way.host, timeout=TIMEOUT_SECONDS), route, headers,
                                     data)
        except OSError as error:
            if (wait := next(waits, None)) is None:
                raise DoorError(f"POST {way.url(route)} -> no answer{_asked(times)}: "
                                f"{error}") from error
        except http.client.HTTPException as error:
            raise DoorError(f"POST {way.url(route)} -> no answer{_asked(times)}: "
                            f"{error}") from error
        else:
            if status not in DOWN or (wait := next(waits, None)) is None:
                return Answer(route, status, answered, times, way)
        sleep(wait)
