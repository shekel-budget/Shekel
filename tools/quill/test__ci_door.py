"""The ci door's client against the network stood in for ``http.client``'s socket
(:mod:`tools.ci.wire`), so the request each test reads is the one ``http.client`` would send:
nothing reaches a network."""
from __future__ import annotations

import http.client
import inspect
import json
import socket
from collections.abc import Callable

import pytest

from tools.ci.environment import NotSet
from tools.ci.plan_door import (ACCESS_ID, ACCESS_SECRET, CLOUDFLARE, DOOR, DOWN, HOST, LANDING,
                                QUOTED, TIMEOUT_SECONDS, USER_AGENT, WAITS, Answer, DoorError,
                                Route, posted)
from tools.ci.wire import Reply, Unanswered, wired
from tools.quill._ci_door import Merge, refusals
from tools.quill._git import Stamp

#: The landing route's place through Cloudflare, the way each test here asks (``DOOR`` unset; the
#: other way is graded in ``tools/ci/test_plan_door.py``), as each error names it.
URL = CLOUDFLARE.url(LANDING)
#: The secret holding the tracker's landing key.
KEY = LANDING.key
#: Each secret, with the value the tests hand it.
SECRETS = {ACCESS_ID: "the-client-id.access", ACCESS_SECRET: "the-client-secret",
           KEY: "the-trackers-key"}
#: A merge from card 4279's claim, its commits naming a task twice as a trailer may.
MERGE = Merge(head="card/4279", records=frozenset({4288, 4279}), door=frozenset(),
              tasks=frozenset({4290, 4289}), done=frozenset({4290, 12, 4289}),
              commits=(Stamp("a" * 40, ("c" * 40,), "start task#4289", (4289,)),
                       Stamp("b" * 40, ("a" * 40,), "fix(quill): a bound", (4289, 4289))),
              shipped=frozenset({4279, 4288, 7}))
#: nginx's own page for a 502, as it answers while the door's container is gone.
NGINX_502 = ("<html>\r\n<head><title>502 Bad Gateway</title></head>\r\n<body>\r\n"
             "<center><h1>502 Bad Gateway</h1></center>\r\n<hr><center>nginx</center>\r\n"
             "</body>\r\n</html>\r\n")


def _door(status: int, payload: object) -> Reply:
    """The door's own JSON answer of ``status``."""
    return Reply(status, json.dumps(payload), "application/json")


def _sender(wire: Callable[..., http.client.HTTPConnection], waited: list[float]
            ) -> Callable[[Route, object], Answer]:
    """The client's send over ``wire``, each wait kept in ``waited``."""
    return lambda route, body: posted(route, body, wire, waited.append)


@pytest.fixture(name="secrets")
def _secrets(monkeypatch):
    """Each secret set as CI hands it, to a machine told of no door of its own."""
    monkeypatch.delenv(DOOR, raising=False)
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)


def _ask(*answers: Reply | Unanswered | OSError):
    """Ask the door over a wire giving ``answers``: what :func:`refusals` returns or raises,
    each connection it opened, and each wait it slept."""
    opened, waited = [], []
    try:
        outcome: object = refusals(MERGE, _sender(wired(opened, *answers), waited))
    except DoorError as error:
        outcome = error
    return outcome, opened, waited


@pytest.mark.usefixtures("secrets")
def test_the_request_posts_the_merge_with_the_three_secrets_and_its_name():
    """One POST to the door's URL: the service token's two headers, the tracker's landing key as a
    bearer and the client's own name, the only one sent, a JSON body of the door's seven
    members, each set of numbers in order and each commit's trailers in theirs, and the
    timeout."""
    outcome, opened, waited = _ask(_door(200, {"refusals": []}))
    assert outcome == [] and not waited and len(opened) == 1
    request = opened[0]
    assert (request.host, request.line) == (HOST, "POST /ci/landing HTTP/1.1")
    assert URL == f"https://{HOST}/ci/landing"
    headers = request.headers
    assert headers["Host"] == HOST
    assert headers["CF-Access-Client-Id"] == "the-client-id.access"
    assert headers["CF-Access-Client-Secret"] == "the-client-secret"
    assert headers["Authorization"] == "Bearer the-trackers-key"
    assert headers.get_all("User-Agent") == [USER_AGENT]
    assert headers["Content-Type"] == "application/json"
    assert json.loads(request.body) == {
        "head": "card/4279", "records": [4279, 4288], "door": [], "tasks": [4289, 4290],
        "done": [12, 4289, 4290],
        "commits": [{"sha": "a" * 40, "subject": "start task#4289", "tasks": [4289]},
                    {"sha": "b" * 40, "subject": "fix(quill): a bound", "tasks": [4289, 4289]}],
        "shipped": [7, 4279, 4288]}
    assert request.timeout == TIMEOUT_SECONDS


@pytest.mark.usefixtures("secrets")
def test_a_branch_of_another_repository_is_sent_as_null():
    """``head`` None is JSON's null, as the door reads a branch of another repository."""
    opened = []
    wire = wired(opened, _door(200, {"refusals": []}))
    merge = Merge(None, frozenset({5}), frozenset({5}), frozenset(), frozenset(), (),
                  frozenset({5}))
    refusals(merge, _sender(wire, []))
    assert len(opened) == 1
    assert json.loads(opened[0].body)["head"] is None


@pytest.mark.usefixtures("secrets")
def test_a_200_of_refusals_answers_its_sentences_in_the_doors_order():
    """The door's sentences, as it ordered them."""
    said = ["plan/ships/4288: the plan holds no ruling#4288", "plan/tasks/4290: a first"]
    outcome, opened, waited = _ask(_door(200, {"refusals": said}))
    assert outcome == said and len(opened) == 1 and not waited


#: Each answer that judged nothing, and is final at once: the door's JSON errors and the
#: answers from in front of the door the contract names.
FINAL: dict[str, Reply] = {
    "Access's 401 page": Reply(401, "<!DOCTYPE html><html><head><title>Unauthorized | "
                                    "Cloudflare Access</title></head></html>"),
    "Cloudflare's 403 (its Browser Integrity Check)": Reply(403, "error code: 1010",
                                                            "text/plain"),
    "nginx's 413 page": Reply(413, "<html><head><title>413 Request Entity Too Large</title>"),
    "the door's 400": _door(400, {"error": "a landing check's `door` holds 9, not in "
                                           "`records`"}),
    "the door's 401": _door(401, {"error": "the ci door answers CI alone: this request sends "
                                           "none"}),
    "the door's 404": _door(404, {"error": "no such route"}),
    "the door's 405": _door(405, {"error": "the method is not allowed"}),
    "the door's 413": _door(413, {"error": "the body is past the largest"}),
    "the door's 500": _door(500, {"error": "a fault in the server"}),
}


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("answer", FINAL.values(), ids=FINAL.keys())
def test_an_answer_that_judged_nothing_raises_quoting_its_status_and_body_at_once(answer):
    """Any answer but a 200 judged nothing: it raises quoting its status and its body's start,
    and is never asked again, since a wrong key or a malformed request never mends itself."""
    outcome, opened, waited = _ask(answer)
    assert isinstance(outcome, DoorError)
    assert f"POST {URL} -> {answer.status}: {answer.body}" == str(outcome)
    assert len(opened) == 1 and not waited


#: Each 200 whose body is not exactly the door's refusals.
OTHER_200S: dict[str, Reply] = {
    "a page": Reply(200, "<html><title>Sign in</title></html>"),
    "an empty body": Reply(200, "", "application/json"),
    "a list": _door(200, ["a refusal"]),
    "refusals as text": _door(200, {"refusals": "a refusal"}),
    "a refusal that is no text": _door(200, {"refusals": ["one", 2]}),
    "refusals null": _door(200, {"refusals": None}),
    "a member more": _door(200, {"refusals": [], "judged": True}),
    "no refusals": _door(200, {"error": "judged"}),
}


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("answer", OTHER_200S.values(), ids=OTHER_200S.keys())
def test_a_200_of_another_shape_raises_quoting_it(answer):
    """A 200 whose body is not exactly ``{"refusals": [text, ...]}`` is no judgement."""
    outcome, opened, _ = _ask(answer)
    assert isinstance(outcome, DoorError)
    assert str(outcome) == (f"POST {URL} -> 200 with a body that is not the door's refusals: "
                            f"{answer.body}")
    assert len(opened) == 1


@pytest.mark.usefixtures("secrets")
def test_a_redirect_is_not_followed():
    """A 3xx is an answer that judged nothing: the request is never sent on, with the
    tracker's landing key, to where it points."""
    outcome, opened, _ = _ask(Reply(307, "", fields={"Location": "https://elsewhere/"}))
    assert isinstance(outcome, DoorError) and str(outcome) == f"POST {URL} -> 307: "
    assert len(opened) == 1


@pytest.mark.usefixtures("secrets")
def test_a_long_body_is_quoted_from_its_start():
    """An error quotes the first :data:`QUOTED` characters of a body, never more."""
    page = "<html>" + "x" * 2 * QUOTED
    outcome, _, _ = _ask(Reply(401, page))
    assert str(outcome) == f"POST {URL} -> 401: {page[:QUOTED]}"


#: Each answer that means the door is down for now (ruling#4287), asked again.
DOWN_ANSWERS: dict[str, Callable[[], Reply | Unanswered | OSError]] = {
    "nginx's 502": lambda: Reply(502, NGINX_502),
    "nginx's 504": lambda: Reply(504, "<html><head><title>504 Gateway Time-out</title>"),
    "the door's 503": lambda: _door(503, {"error": "the ci door judges nothing now: the plan "
                                                   "is at schema 12, past this door's 11"}),
    "a connection refused": lambda: ConnectionRefusedError(111, "Connection refused"),
    "a connect timeout": lambda: TimeoutError("timed out"),
    "a read timeout": lambda: Unanswered(TimeoutError("timed out")),
    "the host's name not found": lambda: socket.gaierror(-2, "Name or service not known"),
    "a connection reset": lambda: Unanswered(ConnectionResetError(104, "Connection reset by "
                                                                       "peer")),
}


def test_the_answers_asked_again_are_the_rulings_three():
    """ruling#4287 names 502, 503 and 504, and the waits 5, 10, 15 and 30 s.  The CI front's
    stop is held to 10 s because the waits last a minute (ruling#5230; the tracker's
    ``hooks/post_receive.py``, ``FRONT_STOP_SECONDS``, whose tests copy these waits), so a change
    here is weighed against it."""
    assert DOWN == {502, 503, 504} and WAITS == (5, 10, 15, 30)


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("made", DOWN_ANSWERS.values(), ids=DOWN_ANSWERS.keys())
def test_a_door_down_for_now_is_asked_again_after_five_seconds(made):
    """One answer meaning down for now, then the door's refusals: asked twice, five seconds
    apart, the same request each time, and its sentences answered."""
    outcome, opened, waited = _ask(made(), _door(200, {"refusals": ["one"]}))
    assert outcome == ["one"] and len(opened) == 2 and waited == [5]
    sent = {bytes(each.data) for each in opened if each.data}
    assert len(sent) == 1  # one request, sent again unchanged where the first was sent at all


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("down", ["nginx's 502", "nginx's 504", "the door's 503"])
def test_a_door_down_each_time_raises_after_the_waits_quoting_its_last_answer(down):
    """Down for now each of five times: the waits 5, 10, 15 and 30 s, then the last answer
    raised, saying how many times it was asked and how long it waited in all."""
    answers = [DOWN_ANSWERS[down]() for _ in range(5)]
    status, body = answers[-1].status, answers[-1].body
    outcome, opened, waited = _ask(*answers)
    assert isinstance(outcome, DoorError)
    assert str(outcome) == (f"POST {URL} -> {status} after asking 5 times, waiting 60 s in all: "
                            f"{body}")
    assert len(opened) == 5 and waited == [5, 10, 15, 30]


@pytest.mark.usefixtures("secrets")
def test_a_door_never_reached_raises_after_the_waits_naming_the_failure():
    """A connection that fails each time: the same waits, then a :class:`DoorError` naming
    the last failure, which it is raised from."""
    failures = [ConnectionRefusedError(f"refused {each}") for each in range(5)]
    outcome, opened, waited = _ask(*failures)
    assert isinstance(outcome, DoorError) and outcome.__cause__ is failures[-1]
    assert str(outcome) == (f"POST {URL} -> no answer after asking 5 times, waiting 60 s in "
                            "all: refused 4")
    assert len(opened) == 5 and waited == [5, 10, 15, 30]


@pytest.mark.usefixtures("secrets")
def test_a_final_answer_after_a_down_one_raises_at_once_saying_so():
    """Down, then a wrong key: the wrong key is final, raised after the one wait, saying the
    door was asked twice."""
    outcome, opened, waited = _ask(Reply(502, NGINX_502),
                                   _door(401, {"error": "not the tracker's key"}))
    assert isinstance(outcome, DoorError)
    assert str(outcome) == (f"POST {URL} -> 401 after asking 2 times, waiting 5 s in all: "
                            '{"error": "not the tracker\'s key"}')
    assert len(opened) == 2 and waited == [5]


@pytest.mark.usefixtures("secrets")
def test_another_failure_of_the_request_raises_at_once():
    """A failure of the request that is no connection failing or timing out (a body cut off
    before the length it named) is never asked again."""
    outcome, opened, waited = _ask(Reply(200, "{", "application/json",
                                         {"Content-Length": "10"}))
    assert isinstance(outcome, DoorError)
    assert isinstance(outcome.__cause__, http.client.IncompleteRead)
    assert str(outcome) == (f"POST {URL} -> no answer: IncompleteRead(1 bytes read, 9 more "
                            "expected)")
    assert len(opened) == 1 and not waited


@pytest.mark.parametrize("missing", list(SECRETS))
@pytest.mark.parametrize("unset", [True, False], ids=["unset", "empty"])
def test_a_secret_unset_or_empty_raises_when_the_request_would_be_sent(
        monkeypatch, missing, unset):
    """Each secret unset or empty refuses as the request is about to be sent, naming it, and
    nothing is sent; a :class:`Merge` is made with none of them set."""
    for name in (*SECRETS, DOOR):
        monkeypatch.delenv(name, raising=False)
    merge = Merge(None, frozenset(), frozenset(), frozenset(), frozenset(), (), frozenset())
    for name, value in SECRETS.items():
        if name != missing:
            monkeypatch.setenv(name, value)
        elif not unset:
            monkeypatch.setenv(name, "")
    opened = []
    wire = wired(opened)
    with pytest.raises(NotSet, match=f"^{missing} is not set, so the plan tracker's ci door "
                                     "cannot be asked$"):
        refusals(merge, _sender(wire, []))
    assert not opened


#: Values of a secret no header carries as it is, each a value mistyped or pasted with more
#: than it holds: a newline and a space ``http.client`` would refuse quoting the value, a tab,
#: a character Latin-1 holds and one it does not, which ``http.client`` cannot encode at all.
MALFORMED = {"a trailing newline": "the-value\n", "a leading space": " the-value",
             "a tab inside": "the\tvalue", "an e acute": "the-value-é",
             "a euro sign": "the-value-€"}


@pytest.mark.usefixtures("secrets")
@pytest.mark.parametrize("name", list(SECRETS))
@pytest.mark.parametrize("value", MALFORMED.values(), ids=MALFORMED.keys())
def test_a_secret_no_header_carries_raises_naming_it_and_never_its_value(monkeypatch, name,
                                                                          value):
    """A secret holding anything but visible ASCII refuses before anything is sent, naming the
    secret and never its value, which the check would print to the run's log: the sentence is
    the same whatever the value."""
    monkeypatch.setenv(name, value)
    opened = []
    wire = wired(opened)
    with pytest.raises(DoorError) as raised:
        refusals(MERGE, _sender(wire, []))
    assert str(raised.value) == (
        f"{name} holds whitespace, a control or a non-ASCII character, which no value of it "
        "holds, so the plan tracker's ci door cannot be asked: set the secret again (its value "
        "is not shown)")
    assert not opened


def test_the_door_is_asked_through_the_client_by_default():
    """Unless a test stands a sender in, the request is the door's client's
    (:func:`tools.ci.plan_door.posted`)."""
    assert inspect.signature(refusals).parameters["send"].default is posted
