"""The card reader's read of the plan (:func:`tools.release._cards.read`, ruling plan#4303):
the inputs it sends the plan server's ``release-cards`` read, the installed client run as the
command line runs it (:func:`tools.release._cards.ask`, against a stand-in ``quill`` on PATH,
never the real one), and the answer it refuses to judge by (:func:`tools.release._cards.
answered`).  Since plan#4309 the reader no longer checks the plan's links: the plan reads every
card in one statement and holds a step under a step alone, so the two checks that refused a
torn read and a step hung under a card that is no step went with the GitHub tracker, and with
them their tests.  Over throwaway repositories under tmp_path.  No network, no docker, never a
real checkout."""
from __future__ import annotations

import json
import os
import shutil

import pytest

from tools.release import _cards, release
from tools.release._model import ReleaseError
from tools.release._plan import CLEAN, Readers
from tools.release.conftest import (
    FakePlan,
    after_cutover,
    fresh,
    judge,
    pull_request,
    ship,
    undo,
)

#: The plan's answer for #40, a step that moves money and is under no step.
_FORTY = {"cards": [{"card": 40, "kind": "step", "money": True, "line": [40]}], "groups": [],
          "never_ships": []}


# -- what the read is sent -------------------------------------------------------------------

def test_the_read_names_every_card_an_offered_cut_names_and_what_production_holds_after(repo):
    """The read names the cards the window of every cut the release can offer names, #40
    shipped at the first cut and undone at the cut among them, and sends as shipped what the
    merge of base and cut holds, #41 and #42, never the cut's markers alone: #70, a hotfix
    on main the cut lacks, is held after the release."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(70), files={"hotfix.py": "1"})
    first = pull_request(repo, cutover, ship(40))
    second = pull_request(repo, first, ship(41))
    cut = pull_request(repo, second, undo(40), ship(42))
    planned = FakePlan()
    for number in (40, 41, 42, 70):
        planned.add(number)
    judge(repo, base, cut, planned)
    assert planned.asked == [{"cards": [40, 41, 42], "shipped": [41, 42, 70]}]


def test_a_release_naming_no_card_still_reads_the_plan_once(repo):
    """A release whose window changes no marker asks the plan of no card: one read, one way,
    whatever it carries."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover)
    planned = FakePlan()
    assert judge(repo, base, cut, planned).verdict.status == CLEAN
    assert planned.asked == [{"cards": [], "shipped": []}]


# -- the installed client, as the command line runs it ----------------------------------------

@pytest.fixture(name="stand_in")
def _stand_in(tmp_path, monkeypatch):
    """A maker of a ``quill`` first on PATH that keeps its arguments and its standard input,
    writes ``out`` and ``err`` and exits ``status``: the maker answers its folder."""
    folder = tmp_path / "bin"

    def make(out: str = "", err: str = "", status: int = 0):
        folder.mkdir()
        (folder / "out").write_text(out, encoding="utf-8")
        (folder / "err").write_text(err, encoding="utf-8")
        script = folder / "quill"
        script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{folder}/args"\n'
                          f'cat > "{folder}/inputs"\ncat "{folder}/out"\n'
                          f'cat "{folder}/err" >&2\nexit {status}\n', encoding="utf-8")
        script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
        return folder
    return make


def _plan(repo, base, cut, capsys):
    """``release plan`` over ``<base>..<cut>``, reading the plan by the installed client:
    its exit status and what it wrote on standard error."""
    status = release.main(["plan", "--base", base, "--cut", cut], root=repo.root,
                          readers=Readers(cards=_cards.ask, journal=fresh))
    return status, capsys.readouterr().err


def test_the_command_line_runs_the_installed_quill_and_judges_by_its_answer(
        repo, stand_in, capsys):
    """The client is run as ``quill release-cards --inputs-file /dev/stdin``, the inputs on
    its standard input as JSON, and the release is judged by what it prints: #40 moves money,
    so the report says so."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(40))
    folder = stand_in(out=json.dumps(_FORTY))
    assert _plan(repo, base, cut, capsys) == (CLEAN, "")
    assert (folder / "args").read_text().split("\n")[:3] == [
        "release-cards", "--inputs-file", "/dev/stdin"]
    assert json.loads((folder / "inputs").read_text()) == {"cards": [40], "shipped": [40]}


@pytest.mark.parametrize(("status", "said"), [
    (1, "refused: the read's inputs are not a release's"),
    (2, "failed: the plan server does not\nlisten on its socket"),
    (5, ""),
])
def test_a_read_the_client_refuses_or_fails_judges_nothing(repo, stand_in, capsys, status,
                                                          said):
    """A refusal (1), a failure (2) or any other exit judges nothing (exit 2), never a pass:
    the line says how the client exited and what it said, on one line."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(40))
    stand_in(out=json.dumps(_FORTY), err=said, status=status)
    told = " ".join(said.split()) or "it wrote nothing on standard error"
    assert _plan(repo, base, cut, capsys) == (
        2, f"release plan: nothing was judged: quill release-cards exited {status}: {told}\n")


def test_a_client_that_cannot_be_run_judges_nothing(repo, tmp_path, monkeypatch, capsys):
    """No ``quill`` on PATH, which holds git alone: ``release plan`` judges nothing (exit 2),
    its line naming the client it could not run, never a pass."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(40))
    only_git = tmp_path / "only-git"
    only_git.mkdir()
    (only_git / "git").symlink_to(shutil.which("git"))
    monkeypatch.setenv("PATH", str(only_git))
    assert _plan(repo, base, cut, capsys) == (
        2, "release plan: nothing was judged: [Errno 2] No such file or directory: 'quill'\n")


# -- an answer not the read's ----------------------------------------------------------------

def _with(**changed):
    """:data:`_FORTY`'s card entry with ``changed``, as the whole answer."""
    return json.dumps({**_FORTY, "cards": [{**_FORTY["cards"][0], **changed}]})


@pytest.mark.parametrize(("answer", "why"), [
    ("not json", "the plan's answer is no JSON"),
    (json.dumps([]), "the document in the plan's answer is not the read's"),
    (json.dumps({"cards": [], "groups": []}), "the document in the plan's answer"),
    (json.dumps({**_FORTY, "dropped": []}), "the document in the plan's answer"),
    (json.dumps({**_FORTY, "cards": {}}),
     "the plan's answer holds its cards or its groups as no list"),
    (_with(card="40"), "a card in the plan's answer is not the read's"),
    (_with(card=True), "a card in the plan's answer is not the read's"),
    (_with(money="no"), "a card in the plan's answer is not the read's"),
    (_with(line=None), "a card in the plan's answer is not the read's"),
    (_with(kind=None), "a card in the plan's answer is not the read's"),
    (_with(line=[40, "41"]), "plan#40's line in the plan's answer is no list of card numbers"),
    (_with(extra=1), "a card in the plan's answer is not the read's"),
    (_with(card=41), "the plan answered for plan#41, and the release names plan#40"),
    (json.dumps({**_FORTY, "cards": _FORTY["cards"] * 2}),
     "the plan answered for plan#40, plan#40, and the release names plan#40"),
    (json.dumps({**_FORTY, "groups": [{"card": 50, "steps": [51]}]}),
     "a group in the plan's answer is not the read's"),
    (json.dumps({**_FORTY, "groups": [{"card": "50", "steps": [], "leaves": []}]}),
     "a group in the plan's answer names no card number"),
    (json.dumps({**_FORTY, "groups": [{"card": 50, "steps": [51], "leaves": 51}]}),
     "a group's leaves in the plan's answer is no list of card numbers"),
    (json.dumps({**_FORTY, "never_ships": [True]}),
     "never_ships in the plan's answer is no list of card numbers"),
])
def test_an_answer_not_the_reads_judges_nothing(repo, answer, why):
    """A document not of the read's shape, or answering for other cards than the release
    names, is refused whole: misread, it would judge a release by facts the plan never
    stated (a money flag read as text, a step's line read as null beside its flag).  What an
    answer of that shape says is the plan's word, checked against no kind (ruling plan#4347)."""
    base, cutover = after_cutover(repo)
    cut = pull_request(repo, cutover, ship(40))
    with pytest.raises(ReleaseError) as refused:
        _cards.read(repo.root, base, cut, lambda _inputs: answer)
    assert str(refused.value).startswith(why)


def test_the_answer_a_test_s_plan_gives_is_one_the_reader_takes(repo):
    """The fake every test reads (``conftest.FakePlan``) answers a document the reader takes
    whole: a group, a finding's line from its owner, a ruling with no line, a card the plan
    does not hold, and what will never ship."""
    _, cutover = after_cutover(repo)
    base = pull_request(repo, cutover, ship(51))
    cut = pull_request(repo, base, ship(55), ship(58), ship(99), undo(51))
    planned = FakePlan()
    planned.add(50, group=True)
    planned.add(51, under=50, money=True)
    planned.add(52, under=50)
    planned.add(55, "finding", under=51)
    planned.add(58, "ruling", under=51)
    planned.never.add(51)
    known = _cards.read(repo.root, base, cut, planned)
    assert known == _cards.Cards(
        money={51: True, 55: False}, lines={51: (51, 50), 55: (55, 51, 50)},
        groups={50: (51, 52)}, leaves={50: frozenset({51, 52})}, dropped=frozenset({51}),
        kinds={51: "step", 55: "finding", 58: "ruling", 99: None})
