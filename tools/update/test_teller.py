"""What Shekel's tellers share (:mod:`tools.update.teller`): a title cut to the plan's cap, words
quoted in a code block nothing in them closes, and an alert told to the plan tracker's
``/ci/alert``, each of the door's answers read as taken or not.  The network is stood in for
``http.client``'s socket (:mod:`tools.ci.wire`) where the door's own client sends: nothing
reaches a network."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tools.ci.environment import NotSet
from tools.ci.plan_door import (ACCESS_ID, ACCESS_SECRET, ALERT, CLOUDFLARE, DOOR, HOST, Answer,
                                DoorError, posted)
from tools.ci.repo_root import REPO
from tools.ci.wire import Reply, wired
from tools.update.teller import TITLE_CAP, Untaken, block, capped, told

#: An alert's inputs, as the weekly update's alert tells one.
INPUTS = {"kind": "failed", "place": "the weekly update", "marks": ["failed"],
          "title": "The weekly update failed", "body": "A run failed."}


def _answer(status, payload):
    """The door's answer of ``status``, its body ``payload`` as JSON, or as it is when a
    string, as the client returns one."""
    body = payload if isinstance(payload, str) else json.dumps(payload)
    return lambda route, sent: Answer(route, status, body.encode(), 1, CLOUDFLARE)


# -- the title and the words ------------------------------------------------------------------

def test_a_title_that_fits_is_kept_whole_its_space_around_it_dropped():
    """A head and a title of the cap or fewer are the title, the space around the title
    dropped, as the plan drops it."""
    assert capped("Shekel PR 7: ", "  Bump pillow  ") == "Shekel PR 7: Bump pillow"
    exactly = "x" * (TITLE_CAP - len("Shekel PR 7: "))
    assert capped("Shekel PR 7: ", exactly) == "Shekel PR 7: " + exactly


def test_a_title_past_the_cap_is_cut_at_its_last_word_that_fits():
    """13 characters of head leave 84 for the title before three dots: ``alpha beta`` and
    each next ``gamma`` of 6 characters fit 12 times (10 + 72 = 82), the 13th's ``ga``
    does not, so it goes, its space with it: 13 + 82 + 3 = 98."""
    title = "alpha beta" + " gamma" * 20
    cut = capped("Shekel PR 7: ", title)
    assert cut == "Shekel PR 7: alpha beta" + " gamma" * 12 + "..."
    assert len(cut) == 98


def test_a_title_whose_first_word_does_not_fit_is_cut_inside_it():
    """No space in the 85 characters read: the word is cut at 84, three dots after: 100."""
    cut = capped("Shekel PR 7: ", "y" * 200)
    assert cut == "Shekel PR 7: " + "y" * 84 + "..."
    assert len(cut) == TITLE_CAP


def test_the_cap_is_the_plans():
    """The plan holds a title to 100 characters (the tracker's ``server/check.py``
    ``TITLE_CAP``, read 2026-12-13), refusing a longer one: the teller's copy is the same."""
    assert TITLE_CAP == 100


@pytest.mark.parametrize(("words", "fence"), [
    ("plain words", "```"),
    ("a `span` and ``two``", "```"),
    ("a fence ``` inside", "````"),
    ("five ````` of them", "``````"),
], ids=["none", "short runs", "a fence", "five"])
def test_a_block_is_fenced_past_every_run_of_backticks_in_its_words(words, fence):
    """Three backticks at least, and one more than the longest run in the words, so nothing in
    them closes the block."""
    assert block(words) == f"{fence}text\n{words}\n{fence}"


def test_a_block_drops_each_line_s_trailing_space():
    """Each line as it is but for its trailing space, each line break one newline."""
    assert block("one  \r\ntwo\t\nthree") == "```text\none\ntwo\nthree\n```"


# -- an alert told to the door ----------------------------------------------------------------

def test_an_alert_is_posted_to_the_alert_route_as_its_teller():
    """One request to the door's alert route, exactly ``{"teller", "inputs"}``; the answer's
    text returned."""
    sent = []

    def door(route, body):
        sent.append((route, body))
        return Answer(route, 200, b'{"answer": {"text": "filed plan#9"}}', 1, CLOUDFLARE)

    assert told("update", INPUTS, door) == "filed plan#9"
    assert sent == [(ALERT, {"teller": "update", "inputs": INPUTS})]


def test_the_door_s_own_client_sends_it(monkeypatch):
    """Through :func:`tools.ci.plan_door.posted` over a stood-in network: the alerts' key as
    the bearer, and the body the door reads."""
    monkeypatch.delenv(DOOR, raising=False)
    monkeypatch.setenv(ACCESS_ID, "the-client-id.access")
    monkeypatch.setenv(ACCESS_SECRET, "the-client-secret")
    monkeypatch.setenv(ALERT.key, "the-alerts-key")
    opened = []
    wire = wired(opened, Reply(200, json.dumps({"answer": {"text": "filed plan#9"}}),
                               "application/json"))
    assert told("image-build", INPUTS,
                lambda route, body: posted(route, body, wire, [].append)) == "filed plan#9"
    assert len(opened) == 1
    request = opened[0]
    assert (request.host, request.line) == (HOST, "POST /ci/alert HTTP/1.1")
    assert request.headers["Authorization"] == "Bearer the-alerts-key"
    assert json.loads(request.body) == {"teller": "image-build", "inputs": INPUTS}


@pytest.mark.parametrize(("status", "payload", "why"), [
    (409, {"refused": "a text past the plan's cap", "detail": {"cap": 65536}},
     "the plan refused it: a text past the plan's cap"),
    (409, {"detail": {}},
     "POST https://plan.saltyreformed.com/ci/alert -> 409 with a body that is not the door's "
     'refusal: {"detail": {}}'),
    (200, {"answer": {"lines": ["filed"]}},
     "POST https://plan.saltyreformed.com/ci/alert -> 200 with a body that is not the door's "
     'answer: {"answer": {"lines": ["filed"]}}'),
    (200, "<html>Access</html>",
     "POST https://plan.saltyreformed.com/ci/alert -> 200 with a body that is not the door's "
     "answer: <html>Access</html>"),
    (502, {"error": "the code host cannot be read"},
     'POST https://plan.saltyreformed.com/ci/alert -> 502: {"error": "the code host cannot be '
     'read"}'),
    (400, {"error": "a CI alert cannot take these inputs: marks must be a list"},
     'POST https://plan.saltyreformed.com/ci/alert -> 400: {"error": "a CI alert cannot take '
     'these inputs: marks must be a list"}'),
], ids=["refused", "a refusal saying no reason", "an answer with no text", "a page with a 200",
        "git unreadable", "inputs the door cannot take"])
def test_each_answer_but_the_door_s_200_is_untaken_saying_why(status, payload, why):
    """The plan's refusal says its reason; every other answer, the door's or one from in front
    of it, a 200 the door would not give among them, quotes its status and body."""
    with pytest.raises(Untaken) as raised:
        told("update", INPUTS, _answer(status, payload))
    assert str(raised.value) == why


@pytest.mark.parametrize("error", [
    NotSet("PLAN_ALERT_KEY is not set, so the plan tracker's ci door cannot be asked"),
    DoorError("POST https://plan.saltyreformed.com/ci/alert -> no answer: refused"),
], ids=["a secret unset", "no answer"])
def test_what_the_client_raises_is_untaken_saying_it(error):
    """A secret the client refuses before sending, or a door it cannot reach or read, is
    untaken, its message the client's."""
    def door(route, body):
        raise error

    with pytest.raises(Untaken) as raised:
        told("update", INPUTS, door)
    assert str(raised.value) == str(error)
    assert raised.value.__cause__ is error


def test_the_module_imports_with_no_package_installed():
    """The alert imports it under ``python3 -S`` (task#2481): the standard library and
    :mod:`tools.ci` alone."""
    done = subprocess.run([sys.executable, "-E", "-S", "-c", "import tools.update.teller"],
                          cwd=REPO, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
