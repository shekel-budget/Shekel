"""The ci door's client against a stand-in transport mounted on a real ``requests`` session, so
the request each test reads is the one ``requests`` would send: nothing reaches a network."""
from __future__ import annotations

import io
import json
from collections.abc import Callable

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from tools.quill._ci_door import (ACCESS_ID, ACCESS_SECRET, DOWN, KEY, QUOTED, TIMEOUT_SECONDS,
                                  URL, USER_AGENT, WAITS, DoorError, Merge, refusals)
from tools.quill._environment import NotSet
from tools.quill._git import Stamp

#: Each secret, with the value the tests hand it.
SECRETS = {ACCESS_ID: "the-client-id.access", ACCESS_SECRET: "the-client-secret",
           KEY: "the-trackers-key"}
#: A merge from card 4279's claim, its commits naming a task twice as a trailer may.
MERGE = Merge(head="card/4279", records=frozenset({4288, 4279}), door=frozenset(),
              tasks=frozenset({4290, 4289}), done=frozenset({4290, 12, 4289}),
              commits=(Stamp("a" * 40, ("c" * 40,), "start plan#4289", (4289,)),
                       Stamp("b" * 40, ("a" * 40,), "fix(quill): a bound", (4289, 4289))),
              shipped=frozenset({4279, 4288, 7}))
#: nginx's own page for a 502, as it answers while the door's container is gone.
NGINX_502 = ("<html>\r\n<head><title>502 Bad Gateway</title></head>\r\n<body>\r\n"
             "<center><h1>502 Bad Gateway</h1></center>\r\n<hr><center>nginx</center>\r\n"
             "</body>\r\n</html>\r\n")


def _answer(status: int, body: str = "", kind: str = "text/html",
            headers: dict[str, str] | None = None) -> requests.Response:
    """A response of ``status`` with ``body`` of the type ``kind``, as ``requests`` builds one
    from the wire."""
    response = requests.Response()
    response.status_code = status
    response.headers = CaseInsensitiveDict({"Content-Type": kind, **(headers or {})})
    response.raw = io.BytesIO(body.encode())
    response.encoding = "utf-8"
    return response


def _door(status: int, payload: object) -> requests.Response:
    """The door's own JSON answer of ``status``."""
    return _answer(status, json.dumps(payload), "application/json")


class _Transport:
    """A transport adapter as a session mounts one (``send`` and ``close``): answers each
    request with the next of ``answers`` (a response, or an exception it raises), and records
    each request it was sent with its keyword arguments."""

    def __init__(self, *answers: requests.Response | requests.RequestException) -> None:
        """Hold the answers to give, in order."""
        self.answers = list(answers)
        self.sent: list[tuple[requests.PreparedRequest, dict]] = []

    def send(self, request: requests.PreparedRequest, **kwargs) -> requests.Response:
        """Record ``request``; give the next answer, as sent to it."""
        self.sent.append((request, kwargs))
        answer = self.answers.pop(0)
        if isinstance(answer, requests.RequestException):
            raise answer
        answer.url, answer.request = request.url, request
        return answer

    def close(self) -> None:
        """Nothing to close."""


def _session(transport: _Transport) -> requests.Session:
    """A real session whose every request goes to ``transport``."""
    session = requests.Session()
    session.mount("https://", transport)
    session.mount("http://", transport)
    return session


@pytest.fixture(name="secrets")
def _secrets(monkeypatch):
    """Each secret set as CI hands it."""
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)


def _ask(*answers: requests.Response | requests.RequestException):
    """Ask the door over a transport giving ``answers``: what :func:`refusals` returns or
    raises, the transport, and each wait it slept."""
    transport, waited = _Transport(*answers), []
    try:
        outcome: object = refusals(MERGE, _session(transport), waited.append)
    except DoorError as error:
        outcome = error
    return outcome, transport, waited


@pytest.mark.usefixtures("secrets")
def test_the_request_posts_the_merge_with_the_three_secrets_and_its_name():
    """One POST to the door's URL: the service token's two headers, the tracker's landing key as a
    bearer and the client's own name in place of ``requests``' default, a JSON body of the
    door's seven members, each set of numbers in order and each commit's trailers in theirs,
    and the timeout."""
    outcome, transport, waited = _ask(_door(200, {"refusals": []}))
    assert outcome == [] and not waited and len(transport.sent) == 1
    request, kwargs = transport.sent[0]
    assert (request.method, request.url) == ("POST", URL)
    headers = request.headers
    assert headers["CF-Access-Client-Id"] == "the-client-id.access"
    assert headers["CF-Access-Client-Secret"] == "the-client-secret"
    assert headers["Authorization"] == "Bearer the-trackers-key"
    assert headers["User-Agent"] == USER_AGENT
    assert headers["Content-Type"] == "application/json"
    assert json.loads(request.body) == {
        "head": "card/4279", "records": [4279, 4288], "door": [], "tasks": [4289, 4290],
        "done": [12, 4289, 4290],
        "commits": [{"sha": "a" * 40, "subject": "start plan#4289", "tasks": [4289]},
                    {"sha": "b" * 40, "subject": "fix(quill): a bound", "tasks": [4289, 4289]}],
        "shipped": [7, 4279, 4288]}
    assert kwargs["timeout"] == TIMEOUT_SECONDS


@pytest.mark.usefixtures("secrets")
def test_a_branch_of_another_repository_is_sent_as_null():
    """``head`` None is JSON's null, as the door reads a branch of another repository."""
    transport = _Transport(_door(200, {"refusals": []}))
    merge = Merge(None, frozenset({5}), frozenset({5}), frozenset(), frozenset(), (),
                  frozenset({5}))
    refusals(merge, _session(transport), [].append)
    assert len(transport.sent) == 1
    request, _ = transport.sent[0]
    assert json.loads(request.body)["head"] is None


@pytest.mark.usefixtures("secrets")
def test_a_200_of_refusals_answers_its_sentences_in_the_doors_order():
    """The door's sentences, as it ordered them."""
    said = ["plan/ships/4288: the plan holds no plan#4288", "plan/tasks/4290: a first"]
    outcome, transport, waited = _ask(_door(200, {"refusals": said}))
    assert outcome == said and len(transport.sent) == 1 and not waited


#: Each answer that judged nothing, and is final at once: the door's JSON errors and the
#: answers from in front of the door the contract names.
FINAL: dict[str, Callable[[], requests.Response]] = {
    "Access's 401 page": lambda: _answer(401, "<!DOCTYPE html><html><head><title>Unauthorized "
                                              "| Cloudflare Access</title></head></html>"),
    "Cloudflare's 403 (its Browser Integrity Check)": lambda: _answer(403, "error code: 1010",
                                                                     "text/plain"),
    "nginx's 413 page": lambda: _answer(413, "<html><head><title>413 Request Entity Too "
                                             "Large</title>"),
    "the door's 400": lambda: _door(400, {"error": "a landing check's `door` holds 9, not in "
                                                   "`records`"}),
    "the door's 401": lambda: _door(401, {"error": "the ci door answers CI alone: this request "
                                                   "sends none"}),
    "the door's 404": lambda: _door(404, {"error": "no such route"}),
    "the door's 405": lambda: _door(405, {"error": "the method is not allowed"}),
    "the door's 413": lambda: _door(413, {"error": "the body is past the largest"}),
    "the door's 500": lambda: _door(500, {"error": "a fault in the server"}),
}


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("made", FINAL.values(), ids=FINAL.keys())
def test_an_answer_that_judged_nothing_raises_quoting_its_status_and_body_at_once(made):
    """Any answer but a 200 judged nothing: it raises quoting its status and its body's start,
    and is never asked again, since a wrong key or a malformed request never mends itself."""
    answer = made()
    body = answer.raw.getvalue().decode()
    outcome, transport, waited = _ask(answer)
    assert isinstance(outcome, DoorError)
    assert f"POST {URL} -> {answer.status_code}: {body}" == str(outcome)
    assert len(transport.sent) == 1 and not waited


#: Each 200 whose body is not exactly the door's refusals.
OTHER_200S: dict[str, Callable[[], requests.Response]] = {
    "a page": lambda: _answer(200, "<html><title>Sign in</title></html>"),
    "an empty body": lambda: _answer(200, "", "application/json"),
    "a list": lambda: _door(200, ["a refusal"]),
    "refusals as text": lambda: _door(200, {"refusals": "a refusal"}),
    "a refusal that is no text": lambda: _door(200, {"refusals": ["one", 2]}),
    "refusals null": lambda: _door(200, {"refusals": None}),
    "a member more": lambda: _door(200, {"refusals": [], "judged": True}),
    "no refusals": lambda: _door(200, {"error": "judged"}),
}


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("made", OTHER_200S.values(), ids=OTHER_200S.keys())
def test_a_200_of_another_shape_raises_quoting_it(made):
    """A 200 whose body is not exactly ``{"refusals": [text, ...]}`` is no judgement."""
    answer = made()
    body = answer.raw.getvalue().decode()
    outcome, transport, _ = _ask(answer)
    assert isinstance(outcome, DoorError)
    assert str(outcome) == f"POST {URL} -> 200 with a body that is not the door's refusals: {body}"
    assert len(transport.sent) == 1


@pytest.mark.usefixtures("secrets")
def test_a_redirect_is_not_followed():
    """A 3xx is an answer that judged nothing: the request is never sent on, with the
    tracker's landing key, to where it points."""
    outcome, transport, _ = _ask(_answer(307, "", headers={"Location": "https://elsewhere/"}))
    assert isinstance(outcome, DoorError) and str(outcome) == f"POST {URL} -> 307: "
    assert len(transport.sent) == 1


@pytest.mark.usefixtures("secrets")
def test_a_long_body_is_quoted_from_its_start():
    """An error quotes the first :data:`QUOTED` characters of a body, never more."""
    page = "<html>" + "x" * 2 * QUOTED
    outcome, _, _ = _ask(_answer(401, page))
    assert str(outcome) == f"POST {URL} -> 401: {page[:QUOTED]}"


#: Each answer that means the door is down for now (ruling plan#4287), asked again.
DOWN_ANSWERS: dict[str, Callable[[], requests.Response | requests.RequestException]] = {
    "nginx's 502": lambda: _answer(502, NGINX_502),
    "nginx's 504": lambda: _answer(504, "<html><head><title>504 Gateway Time-out</title>"),
    "the door's 503": lambda: _door(503, {"error": "the ci door judges nothing now: the plan "
                                                   "is at schema 12, past this door's 11"}),
    "a connection refused": lambda: requests.ConnectionError("Connection refused"),
    "a connect timeout": lambda: requests.ConnectTimeout("connect timed out"),
    "a read timeout": lambda: requests.ReadTimeout("read timed out (read timeout=30)"),
}


def test_the_answers_asked_again_are_the_rulings_three():
    """Ruling plan#4287 names 502, 503 and 504, and the waits 5, 10, 15 and 30 s."""
    assert DOWN == {502, 503, 504} and WAITS == (5, 10, 15, 30)


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("made", DOWN_ANSWERS.values(), ids=DOWN_ANSWERS.keys())
def test_a_door_down_for_now_is_asked_again_after_five_seconds(made):
    """One answer meaning down for now, then the door's refusals: asked twice, five seconds
    apart, the same request each time, and its sentences answered."""
    outcome, transport, waited = _ask(made(), _door(200, {"refusals": ["one"]}))
    assert outcome == ["one"] and len(transport.sent) == 2 and waited == [5]
    first, second = (request for request, _ in transport.sent)
    assert (first.url, first.body, first.headers) == (second.url, second.body, second.headers)


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("down", ["nginx's 502", "nginx's 504", "the door's 503"])
def test_a_door_down_each_time_raises_after_the_waits_quoting_its_last_answer(down):
    """Down for now each of five times: the waits 5, 10, 15 and 30 s, then the last answer
    raised, saying how many times it was asked and how long it waited in all."""
    answers = [DOWN_ANSWERS[down]() for _ in range(5)]
    status, body = answers[-1].status_code, answers[-1].raw.getvalue().decode()
    outcome, transport, waited = _ask(*answers)
    assert isinstance(outcome, DoorError)
    assert str(outcome) == (f"POST {URL} -> {status} after asking 5 times, waiting 60 s in all: "
                            f"{body}")
    assert len(transport.sent) == 5 and waited == [5, 10, 15, 30]


@pytest.mark.usefixtures("secrets")
def test_a_door_never_reached_raises_after_the_waits_naming_the_failure():
    """A connection that fails each time: the same waits, then a :class:`DoorError` naming
    the last failure, which it is raised from."""
    failures = [requests.ConnectionError(f"refused {each}") for each in range(5)]
    outcome, transport, waited = _ask(*failures)
    assert isinstance(outcome, DoorError) and outcome.__cause__ is failures[-1]
    assert str(outcome) == (f"POST {URL} -> no answer after asking 5 times, waiting 60 s in "
                            "all: refused 4")
    assert len(transport.sent) == 5 and waited == [5, 10, 15, 30]


@pytest.mark.usefixtures("secrets")
def test_a_final_answer_after_a_down_one_raises_at_once_saying_so():
    """Down, then a wrong key: the wrong key is final, raised after the one wait, saying the
    door was asked twice."""
    outcome, transport, waited = _ask(_answer(502, NGINX_502),
                                      _door(401, {"error": "not the tracker's key"}))
    assert isinstance(outcome, DoorError)
    assert str(outcome) == (f"POST {URL} -> 401 after asking 2 times, waiting 5 s in all: "
                            '{"error": "not the tracker\'s key"}')
    assert len(transport.sent) == 2 and waited == [5]


@pytest.mark.usefixtures("secrets")
def test_another_failure_of_the_request_raises_at_once():
    """A ``requests`` failure that is no connection failing or timing out (a body cut off in
    its chunks) is never asked again."""
    cut = requests.exceptions.ChunkedEncodingError("Connection broken: IncompleteRead")
    outcome, transport, waited = _ask(cut)
    assert isinstance(outcome, DoorError) and outcome.__cause__ is cut
    assert str(outcome) == f"POST {URL} -> no answer: Connection broken: IncompleteRead"
    assert len(transport.sent) == 1 and not waited


@pytest.mark.parametrize("missing", list(SECRETS))
@pytest.mark.parametrize("unset", [True, False], ids=["unset", "empty"])
def test_a_secret_unset_or_empty_raises_when_the_request_would_be_sent(
        monkeypatch, missing, unset):
    """Each secret unset or empty refuses as the request is about to be sent, naming it, and
    nothing is sent; a :class:`Merge` is made with none of them set."""
    for name in SECRETS:
        monkeypatch.delenv(name, raising=False)
    merge = Merge(None, frozenset(), frozenset(), frozenset(), frozenset(), (), frozenset())
    for name, value in SECRETS.items():
        if name != missing:
            monkeypatch.setenv(name, value)
        elif not unset:
            monkeypatch.setenv(name, "")
    transport = _Transport()
    with pytest.raises(NotSet, match=f"^{missing} is not set, so the plan tracker's ci door "
                                     "cannot be asked$"):
        refusals(merge, _session(transport), [].append)
    assert not transport.sent


#: Values of a secret no header carries as it is, each a value mistyped or pasted with more
#: than it holds: a newline and a space ``requests`` would refuse quoting the value, a tab, a
#: character Latin-1 holds and one it does not, which ``requests`` cannot encode at all.
MALFORMED = {"a trailing newline": "the-value\n", "a leading space": " the-value",
             "a tab inside": "the\tvalue", "an e acute": "the-value-\u00e9",
             "a euro sign": "the-value-\u20ac"}


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("name", list(SECRETS))
@pytest.mark.parametrize("value", MALFORMED.values(), ids=MALFORMED.keys())
def test_a_secret_no_header_carries_raises_naming_it_and_never_its_value(monkeypatch, name,
                                                                          value):
    """A secret holding anything but visible ASCII refuses before anything is sent, naming the
    secret and never its value, which the check would print to the run's log: the sentence is
    the same whatever the value."""
    monkeypatch.setenv(name, value)
    transport = _Transport()
    with pytest.raises(DoorError) as raised:
        refusals(MERGE, _session(transport), [].append)
    assert str(raised.value) == (
        f"{name} holds whitespace, a control or a non-ASCII character, which no value of it "
        "holds, so the plan tracker's ci door cannot be asked: set the secret again (its value "
        "is not shown)")
    assert not transport.sent


@pytest.mark.usefixtures("secrets")
def test_a_session_it_makes_is_closed_and_one_handed_in_is_not(monkeypatch):
    """Asked with no session, it makes one and closes it once answered; a session handed in is
    the caller's, left open."""
    closed = []
    handed = _session(_Transport(_door(200, {"refusals": []})))
    monkeypatch.setattr(handed, "close", lambda: closed.append("handed"))
    assert refusals(MERGE, handed, [].append) == [] and not closed
    made = _session(_Transport(_door(200, {"refusals": ["one"]})))
    monkeypatch.setattr(made, "close", lambda: closed.append("made"))
    monkeypatch.setattr(requests, "Session", lambda: made)
    assert refusals(MERGE, sleep=[].append) == ["one"] and closed == ["made"]
