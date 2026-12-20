"""The plan tracker's door client (:mod:`tools.ci.plan_door`) beyond what its landing route's
caller grades (``tools/quill/test__ci_door.py``): the alert route's own key, every connection
closed, and the way each machine says (``DOOR``; ruling plan#4982), through Cloudflare over TLS or
to the address told.  The network is stood in for ``http.client``'s socket (:mod:`tools.ci.wire`),
but for one test's own server on this machine's loopback: nothing reaches a network."""
from __future__ import annotations

import http.client
import http.server
import json
import ssl
import threading

import pytest

from tools.ci.arcs import REPO
from tools.ci.environment import NotSet
from tools.ci.plan_door import (ACCESS_ID, ACCESS_SECRET, ALERT, CLOUDFLARE, DOOR, HOST, LANDING,
                                USER_AGENT, WAITS, Answer, DoorError, posted)
from tools.ci.wire import Reply, Unanswered, Wire

#: An alert's request, as the weekly update's teller sends one (the tracker's comment 1572).
ALERT_BODY = {"teller": "update", "inputs": {"kind": "failed", "place": "the weekly update",
                                             "marks": ["failed"], "title": "The update failed",
                                             "body": "It failed."}}
#: An address a CI machine tells its jobs.
TOLD = "http://10.250.255.1:3129"


@pytest.fixture(name="secrets")
def _secrets(monkeypatch):
    """The service token's two secrets and the alerts' key set, and the landing key unset, on a
    machine told of no door of its own."""
    monkeypatch.delenv(DOOR, raising=False)
    monkeypatch.setenv(ACCESS_ID, "the-client-id.access")
    monkeypatch.setenv(ACCESS_SECRET, "the-client-secret")
    monkeypatch.setenv(ALERT.key, "the-alerts-key")
    monkeypatch.delenv(LANDING.key, raising=False)


def test_each_route_names_its_own_key():
    """The tracker refuses each of its keys at the other's route (its ``server/ci_key.py``), so
    the two routes hold two keys, each the secret its jobs are handed."""
    assert (LANDING.path, LANDING.key) == ("/ci/landing", "PLAN_CI_KEY")
    assert (ALERT.path, ALERT.key) == ("/ci/alert", "PLAN_ALERT_KEY")


@pytest.mark.usefixtures("secrets")
def test_an_alert_carries_the_alerts_key_and_never_needs_the_landing_key():
    """An alert is posted to ``/ci/alert`` with the alerts' key as its bearer, the service
    token's two headers and the client's own name, its body the teller's JSON; the landing
    key, unset here, is never read."""
    wire = Wire(Reply(200, json.dumps({"answer": {"text": "filed plan#9"}}), "application/json"))
    answer = posted(ALERT, ALERT_BODY, wire, [].append)
    assert answer == Answer(ALERT, 200, b'{"answer": {"text": "filed plan#9"}}', 1, CLOUDFLARE)
    assert answer.json() == {"answer": {"text": "filed plan#9"}}
    assert len(wire.opened) == 1
    request = wire.opened[0]
    assert (request.host, request.line) == (HOST, "POST /ci/alert HTTP/1.1")
    assert request.headers["Authorization"] == "Bearer the-alerts-key"
    assert request.headers["CF-Access-Client-Id"] == "the-client-id.access"
    assert request.headers["CF-Access-Client-Secret"] == "the-client-secret"
    assert request.headers.get_all("User-Agent") == [USER_AGENT]
    assert json.loads(request.body) == ALERT_BODY


@pytest.mark.usefixtures("secrets")
def test_an_alert_without_its_key_is_never_sent(monkeypatch):
    """The alerts' key unset refuses by its name, the landing key set beside it changing
    nothing: nothing is sent."""
    monkeypatch.delenv(ALERT.key)
    monkeypatch.setenv(LANDING.key, "the-landing-key")
    wire = Wire()
    with pytest.raises(NotSet, match="^PLAN_ALERT_KEY is not set, so the plan tracker's ci "
                                     "door cannot be asked$"):
        posted(ALERT, ALERT_BODY, wire, [].append)
    assert not wire.opened


@pytest.mark.usefixtures("secrets")
def test_a_final_answer_is_returned_whatever_its_status_for_its_caller_to_read():
    """The door's 409 for an alert it refuses is the caller's to read: returned, never raised,
    and its error, when the caller raises one, quotes it."""
    refused = json.dumps({"refused": "title", "detail": "the title is past 100 characters"})
    answer = posted(ALERT, ALERT_BODY, Wire(Reply(409, refused, "application/json")),
                    [].append)
    assert (answer.status, answer.json(), answer.times) == (409, json.loads(refused), 1)
    assert str(answer.error()) == f"POST https://{HOST}/ci/alert -> 409: {refused}"


@pytest.mark.usefixtures("secrets")
def test_an_answer_that_is_no_json_reads_as_none():
    """A page, or a body in no encoding JSON allows, is no JSON."""
    for body in (b"<html><title>Sign in</title></html>", b"\xff\xfe\xfa"):
        assert Answer(ALERT, 200, body, 1, CLOUDFLARE).json() is None


@pytest.mark.usefixtures("secrets")
def test_each_connection_opened_is_closed_answered_or_not():
    """A connection refused, one whose answer never came, a down answer, a body cut short and
    a final answer: each connection the client opened is closed."""
    wire = Wire(ConnectionRefusedError(111, "Connection refused"),
                Unanswered(TimeoutError("timed out")), Reply(502, "down"),
                Reply(200, "{}", "application/json"))
    posted(ALERT, ALERT_BODY, wire, [].append)
    cut = Wire(Reply(200, "{", "application/json", {"Content-Length": "10"}))
    with pytest.raises(DoorError):
        posted(ALERT, ALERT_BODY, cut, [].append)
    opened = wire.opened + cut.opened
    assert len(opened) == 5 and all(each.closed for each in opened)


@pytest.mark.usefixtures("secrets")
def test_a_machine_told_of_no_door_asks_cloudflare_over_tls(monkeypatch):
    """With ``DOOR`` unset and no test's stand-in, each connection is ``http.client``'s TLS one to
    :data:`HOST`, which verifies the host's certificate and its name."""
    opened = []

    def refused(connection):
        """Keep the connection, and refuse it: nothing is reached."""
        opened.append(connection)
        raise ConnectionRefusedError(111, "Connection refused")

    monkeypatch.setattr(http.client.HTTPSConnection, "connect", refused)
    with pytest.raises(DoorError, match=f"^POST https://{HOST}/ci/alert -> no answer after "):
        posted(ALERT, ALERT_BODY, sleep=[].append)
    assert [each.host for each in opened] == [HOST] * (len(WAITS) + 1)
    # Pylint: protected-access -- the context http.client makes by default is no public attribute.
    context = opened[0]._context  # pylint: disable=protected-access
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


@pytest.mark.parametrize("access", [True, False], ids=["access set", "access unset"])
@pytest.mark.usefixtures("secrets")
def test_a_machine_told_of_the_door_asks_there_with_the_route_s_key_alone(monkeypatch, access):
    """Told the door's address, the request goes there with the route's key, and neither half of
    the service token is read or sent: the same request whether or not the two are set."""
    monkeypatch.setenv(DOOR, TOLD)
    if not access:
        monkeypatch.delenv(ACCESS_ID)
        monkeypatch.delenv(ACCESS_SECRET)
    wire = Wire(Reply(200, "{}", "application/json"))
    posted(ALERT, ALERT_BODY, wire, [].append)
    assert len(wire.opened) == 1
    request = wire.opened[0]
    assert (request.host, request.line) == ("10.250.255.1:3129", "POST /ci/alert HTTP/1.1")
    assert dict(request.headers) == {
        "Host": "10.250.255.1:3129", "Accept-Encoding": "identity",
        "Content-Length": str(len(request.body)), "Authorization": "Bearer the-alerts-key",
        "User-Agent": USER_AGENT, "Content-Type": "application/json"}
    assert json.loads(request.body) == ALERT_BODY


class _Door(http.server.BaseHTTPRequestHandler):
    """A door on this machine's loopback, answering each request with its path."""

    def do_POST(self):  # pylint: disable=invalid-name
        """Answer 200 with the path asked.

        Pylint: invalid-name -- ``http.server`` calls a handler's method by this name."""
        self.rfile.read(int(self.headers["Content-Length"]))
        said = json.dumps({"asked": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(said)))
        self.end_headers()
        self.wfile.write(said)

    def log_message(self, *_args):
        """Say nothing of a request."""


@pytest.mark.usefixtures("secrets")
def test_the_address_told_is_asked_over_plain_http(monkeypatch):
    """With no stand-in, the client opens its own connection to the address told: a server that
    speaks HTTP and no TLS, on a port of this machine's loopback, answers it."""
    with http.server.HTTPServer(("127.0.0.1", 0), _Door) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setenv(DOOR, f"http://127.0.0.1:{server.server_port}")
        try:
            answer = posted(ALERT, ALERT_BODY, sleep=[].append)
        finally:
            server.shutdown()
    assert (answer.status, answer.json(), answer.times) == (200, {"asked": "/ci/alert"}, 1)


@pytest.mark.usefixtures("secrets")
def test_a_door_told_of_without_the_route_s_key_is_never_asked(monkeypatch):
    """Told the door's address, the route's key unset refuses by its name, as it does through
    Cloudflare: nothing is sent there."""
    monkeypatch.setenv(DOOR, TOLD)
    monkeypatch.delenv(ALERT.key)
    wire = Wire()
    with pytest.raises(NotSet, match="^PLAN_ALERT_KEY is not set, so the plan tracker's ci "
                                     "door cannot be asked$"):
        posted(ALERT, ALERT_BODY, wire, [].append)
    assert not wire.opened


@pytest.mark.usefixtures("secrets")
def test_a_door_told_of_and_down_for_now_is_asked_again_there(monkeypatch):
    """Told the door's address, a 502 is asked again there after the first wait, and the answer
    that follows is returned, with the times it was asked."""
    monkeypatch.setenv(DOOR, TOLD)
    waited = []
    wire = Wire(Reply(502, "down"), Reply(200, "{}", "application/json"))
    answer = posted(ALERT, ALERT_BODY, wire, waited.append)
    assert [each.host for each in wire.opened] == ["10.250.255.1:3129"] * 2
    assert (answer.status, answer.times, answer.way.origin) == (200, 2, TOLD)
    assert waited == [WAITS[0]]


@pytest.mark.usefixtures("secrets")
def test_a_door_told_of_and_down_is_never_asked_through_cloudflare(monkeypatch):
    """The door told of refuses every connection: each time it is asked again there, never at
    :data:`HOST`, and the error names the address asked."""
    monkeypatch.setenv(DOOR, TOLD)
    wire = Wire(*[ConnectionRefusedError(111, "Connection refused")] * (len(WAITS) + 1))
    with pytest.raises(DoorError) as raised:
        posted(ALERT, ALERT_BODY, wire, [].append)
    assert [each.host for each in wire.opened] == ["10.250.255.1:3129"] * (len(WAITS) + 1)
    assert str(raised.value) == (f"POST {TOLD}/ci/alert -> no answer after asking 5 times, "
                                 "waiting 60 s in all: [Errno 111] Connection refused")


@pytest.mark.usefixtures("secrets")
def test_an_error_names_the_address_told(monkeypatch):
    """An answer its caller cannot read, and one the client cannot, each name the address."""
    monkeypatch.setenv(DOOR, TOLD)
    answer = posted(ALERT, ALERT_BODY, Wire(Reply(401, "no")), [].append)
    assert str(answer.error()) == f"POST {TOLD}/ci/alert -> 401: no"
    cut = Wire(Reply(200, "{", "application/json", {"Content-Length": "10"}))
    with pytest.raises(DoorError, match=f"^POST {TOLD}/ci/alert -> no answer: IncompleteRead"):
        posted(ALERT, ALERT_BODY, cut, [].append)


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("told", [
    "", "10.250.255.1:3129", "https://10.250.255.1:3129", "HTTP://10.250.255.1:3129",
    "http://10.250.255.1", "http://10.250.255.1:", "http://10.250.255.1:0",
    "http://10.250.255.1:65536", "http://10.250.255.1:3129/", "http://10.250.255.1:3129/ci/alert",
    "http://10.250.255.256:3129", "http://10.250.255:3129", "http://010.250.255.1:3129",
    "http://key@10.250.255.1:3129", "http://door.example:3129", "http://[::1]:3129",
    " http://10.250.255.1:3129", "http://10.250.255.1:3129\n"])
def test_anything_but_an_address_is_refused_by_the_variable_s_name(monkeypatch, told):
    """Set to anything but ``http://``, an IPv4 address and a port, and set to nothing, the
    variable is refused by its name: nothing is sent, there or through Cloudflare."""
    monkeypatch.setenv(DOOR, told)
    wire = Wire()
    with pytest.raises(DoorError) as raised:
        posted(ALERT, ALERT_BODY, wire, [].append)
    assert str(raised.value) == (
        f"SHEKEL_CI_PLAN_DOOR is {told!r}, not http://, an IPv4 address and a port, so the plan "
        "tracker's ci door cannot be asked")
    assert not wire.opened


def test_the_machine_s_boot_tells_its_jobs_the_door_by_the_name_read_here():
    """``forge/ci-runner/init.sh`` writes the door's address into each job's environment under
    :data:`DOOR`, the name the client reads (CLAUDE.md, rule 14): were one side renamed alone, a
    job on CI's own machines would find no address and go through Cloudflare, which it cannot
    reach."""
    boot = (REPO / "forge" / "ci-runner" / "init.sh").read_text(encoding="utf-8")
    assert f'"{DOOR}=${{plan_door}}"' in boot
