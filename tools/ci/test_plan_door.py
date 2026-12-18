"""The plan tracker's door client (:mod:`tools.ci.plan_door`) beyond what its landing route's
caller grades (``tools/quill/test__ci_door.py``): the alert route's own key, every connection
closed, and TLS by default.  The network is stood in for ``http.client``'s socket
(:mod:`tools.ci.wire`): nothing reaches a network."""
from __future__ import annotations

import http.client
import inspect
import json
import ssl

import pytest

from tools.ci.environment import NotSet
from tools.ci.plan_door import (ACCESS_ID, ACCESS_SECRET, ALERT, HOST, LANDING, USER_AGENT,
                                Answer, DoorError, posted)
from tools.ci.wire import Reply, Unanswered, Wire

#: An alert's request, as the weekly update's teller sends one (the tracker's comment 1572).
ALERT_BODY = {"teller": "update", "inputs": {"kind": "failed", "place": "the weekly update",
                                             "marks": ["failed"], "title": "The update failed",
                                             "body": "It failed."}}


@pytest.fixture(name="secrets")
def _secrets(monkeypatch):
    """The service token's two secrets and the alerts' key set, and the landing key unset."""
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
    assert answer == Answer(ALERT, 200, b'{"answer": {"text": "filed plan#9"}}', 1)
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
        assert Answer(ALERT, 200, body, 1).json() is None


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


def test_a_request_goes_over_tls_by_default():
    """Unless a test stands the network in, each connection is ``http.client``'s TLS one,
    which verifies the host's certificate and its name (made here, never connected)."""
    assert inspect.signature(posted).parameters["connect"].default is (
        http.client.HTTPSConnection)
    # Pylint: protected-access -- the context http.client makes by default is no public attribute.
    context = http.client.HTTPSConnection(HOST)._context  # pylint: disable=protected-access
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
