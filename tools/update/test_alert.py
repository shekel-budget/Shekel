"""A failed run of the weekly update or the weekly image build, told to the plan tracker
(:mod:`tools.update.alert`, ruling#2466, ruling#4318, ruling#4319): one ``failed`` alert, one
fixed mark for each teller, linking the run and naming each job's result, sent from a module
that imports the standard library alone (task#2481).  The door is faked as the door's client
returns its answers; what the client sends is graded in ``tools/ci/test_plan_door.py``, and
how a teller reads each answer in ``test_teller.py``."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tools.ci.arcs import REPO
from tools.ci.plan_door import ALERT, CLOUDFLARE, DOOR, Answer
from tools.update import alert

_RUN = "https://github.com/owner/shekel/actions/runs/7"
#: What the plan's answer says, as the faked door gives it.
_FILED = "filed task#4401 for 1 thing told at the weekly update (ruling#3788)"


class _Door:
    """The door as the client returns its answers: each request kept in ``sent``, answered
    with ``status`` and the JSON ``payload``."""

    def __init__(self, status=200, payload=None):
        """Hold the answer to give."""
        self.status = status
        self.payload = {"answer": {"text": _FILED}} if payload is None else payload
        self.sent = []

    def __call__(self, route, body):
        """Keep the request; answer it."""
        self.sent.append((route, body))
        return Answer(route, self.status, json.dumps(self.payload).encode(), 1, CLOUDFLARE)


@pytest.mark.parametrize(("teller", "place", "title"), [
    ("update", "the weekly update", "The weekly update failed"),
    ("image-build", "the weekly image build", "The weekly image build failed"),
    ("calendar-sweep", "the calendar sweep", "The calendar sweep failed"),
    ("tax-law", "the tax-law watch", "The tax-law watch failed"),
])
def test_each_teller_tells_its_one_failure_at_its_own_place(teller, place, title):
    """A ``failed`` alert at the teller's place, each failure its one fixed mark
    (ruling#4319), titled for the place, its text the run's link and each job's result."""
    assert alert.inputs(teller, _RUN, [("refresh", "success"), ("publish", "failure")]) == {
        "kind": "failed", "place": place, "marks": ["failed"], "title": title,
        "body": f"A run of {place} failed: <{_RUN}>\n\nEach job's result:\n\n"
                "- refresh: success\n- publish: failure"}


def test_no_two_tellers_share_a_place():
    """Two tellers naming one place would share its cards, so one's failure would file nothing
    while the other's card is open (ruling#4319)."""
    places = [place for place, _ in alert.FAILURES.values()]
    assert len(set(places)) == len(places)


def test_main_tells_the_plan_as_the_teller_it_names_and_prints_its_answer(capsys):
    """One request to the door's alert route, the teller the command line names as its
    writer, the inputs :func:`alert.inputs` makes; the plan's answer printed; exit 0."""
    door = _Door()
    assert alert.main(["image-build", _RUN, "tax-law=success", "build-and-push=failure"],
                      door) == 0
    assert door.sent == [(ALERT, {"teller": "image-build", "inputs": alert.inputs(
        "image-build", _RUN, [("tax-law", "success"), ("build-and-push", "failure")])})]
    assert capsys.readouterr() == (f"update alert: {_FILED}\n", "")


@pytest.mark.parametrize(("door", "why"), [
    (_Door(409, {"refused": "its title is a short name", "detail": {}}),
     "the plan refused it: its title is a short name"),
    (_Door(401, {"error": "a ci door request carries no key it admits"}),
     'POST https://plan.saltyreformed.com/ci/alert -> 401: {"error": "a ci door request '
     'carries no key it admits"}'),
], ids=["refused", "a wrong key"])
def test_an_alert_the_plan_took_nothing_of_exits_1_saying_why(capsys, door, why):
    """A refusal, or any answer but the door's 200, is a failed job, its reason the plan's or
    the door's."""
    assert alert.main(["update", _RUN, "queue=failure"], door) == 1
    assert capsys.readouterr() == ("", f"update alert: nothing was told: {why}\n")


def test_main_with_a_secret_unset_sends_nothing_and_exits_1(monkeypatch, capsys):
    """Sent by the door's own client, with the alerts' key unset: nothing reaches a network,
    the job fails, and its line names the secret."""
    monkeypatch.delenv(DOOR, raising=False)
    monkeypatch.setenv("PLAN_CI_ACCESS_ID", "the-client-id.access")
    monkeypatch.setenv("PLAN_CI_ACCESS_SECRET", "the-client-secret")
    monkeypatch.delenv(ALERT.key, raising=False)
    assert alert.main(["update", _RUN, "refresh=failure"]) == 1
    assert capsys.readouterr() == ("", "update alert: nothing was told: PLAN_ALERT_KEY is not "
                                       "set, so the plan tracker's ci door cannot be asked\n")


def test_the_module_runs_with_no_package_installed():
    """Run as its job runs it, by an interpreter given no installed package (``-S``; ``-E``
    so no variable of this run's puts one back), the module imports and answers: a failed
    install of the lock cannot also stop the alert (task#2481)."""
    done = subprocess.run([sys.executable, "-E", "-S", "-m", alert.__name__, "--help"],
                          cwd=REPO, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("usage: python3 -S -m tools.update.alert ")


@pytest.mark.parametrize(("given", "said"), [
    (["build", _RUN, "refresh=failure"], "argument teller: invalid choice: 'build'"),
    (["update", _RUN, "refresh"], "'refresh' is no <job>=<result>"),
    (["update", _RUN, "=failure"], "'=failure' is no <job>=<result>"),
    (["update", _RUN, "refresh="], "'refresh=' is no <job>=<result>"),
], ids=["no teller of the alert's", "no result", "no job", "an empty result"])
def test_a_teller_or_result_the_alert_does_not_take_is_refused(given, said, capsys):
    """The teller is one of :data:`alert.FAILURES`, and each result ``<job>=<result>``, both
    named; nothing is sent."""
    door = _Door()
    with pytest.raises(SystemExit) as raised:
        alert.main(given, door)
    assert raised.value.code == 2
    assert not door.sent
    assert said in capsys.readouterr().err
