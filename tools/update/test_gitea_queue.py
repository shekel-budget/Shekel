"""The daily update queue on Gitea (:mod:`tools.update.gitea_queue`, step#4379): what Gitea answers
read into the decisions every host shares, whose order :mod:`test_queue` grades on GitHub.

Gitea's API is faked (:class:`_Forge`), answering as its source does (read 2026-12-20 at 28.4.0
and on ``main``): a listing's page past its last empty, the timeline's ``null``, and the merge
queue refusing a head that moved with a 409, and with a 405 one Gitea has not tried to merge, which
it does once that one is read alone and never for a listing.  Git is real: ``origin`` holds each
pull request's head at ``refs/pull/N/head``, as Gitea does, and no trial merge."""
from __future__ import annotations

import pytest
import requests
import yaml

from tools.ci.arcs import REPO
from tools.ci.scratch import commit, commit_files, elsewhere, land, repository, run, with_origin
from tools.update import gitea_queue, host_teller
from tools.update.app import mark
from tools.update.gitea import Gitea, GiteaError, opened
from tools.update.gitea_access import Credential, credential
from tools.update.gitea_queue import RENOVATE
from tools.update.judge import REREAD_SECONDS, REREADS
from tools.update.teller import Untaken

_ADDRESS = "http://127.0.0.1:3000"
_API = f"{_ADDRESS}/api/v1/repos/owner/shekel"
#: The account the queue runs as.
_UPDATES = "shekel-updates"
_COMPOSE = "docker-compose.yml"
#: A commit no repository holds: judging one fails the pull request.
_NOWHERE = "f" * 40
#: More reads than a run makes of a pull request: Gitea never finds that it merges.
_NEVER = REREADS + 2


def _image(version, digest="a"):
    """A compose file running postgres at ``version``."""
    return f"services:\n  db:\n    image: postgres:{version}-alpine@sha256:{digest * 64}\n"


class _Response:
    """The slice of ``requests.Response`` the client reads."""

    def __init__(self, status, body):
        """One answer; a ``body`` that is text is no JSON."""
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        """The body."""
        if isinstance(self._body, str):
            raise requests.JSONDecodeError("no JSON", self._body, 0)
        return self._body


class _Forge:
    """Gitea's API over ``pulls``, as a ``requests`` session, ``page`` entries at a time whatever
    is asked for.  What else it ``held``: ``statuses`` by commit and ``timelines`` by number; the
    numbers ``waiting`` in the merge queue; ``untried``, by number, how many reads of a pull
    request alone find it not tried yet; and ``refuse``, a status to answer a path with.  Each
    write is kept in ``writes`` and each path read in ``reads``."""

    def __init__(self, pulls, page=50, **held):
        """Hold what Gitea answers."""
        self.pulls, self.page = pulls, page
        self.held = {"statuses": {}, "timelines": {}, "waiting": (), "untried": {},
                     "refuse": {}} | held
        self.writes, self.reads = [], []

    def request(self, method, url, **sent):
        """Answer one request as Gitea would."""
        assert sent["headers"]["Authorization"] == "token secret"
        assert sent["allow_redirects"] is False
        path = url.removeprefix(_API)
        if (method, path) in self.held["refuse"]:
            return _Response(self.held["refuse"][method, path], {"message": "refused"})
        if method == "POST":
            return self._queued(path, sent["json"])
        self.reads.append(path)
        if path.startswith("/pulls/"):
            return self._one(path)
        query = sent["params"]
        start = (query["page"] - 1) * self.page
        if path == "/pulls":
            assert (query["state"], query["sort"]) == ("open", "oldest")
            return _Response(200, [self._shown(pull)
                                   for pull in self.pulls[start:start + self.page]])
        if path.endswith("/timeline"):
            events = self.held["timelines"].get(int(path.split("/")[2]), [])
            return _Response(200, events[start:start + self.page] or None)
        commit_id = path.split("/")[2]
        checks = self.held["statuses"].get(commit_id, [_status("success")])
        return _Response(200, {"state": "pending", "statuses": checks[start:start + self.page]
                               or None})

    def _shown(self, pull):
        """``pull``, and whether Gitea has found that it merges."""
        return pull | {"mergeable": not self.held["untried"].get(pull["number"])}

    def _one(self, path):
        """A pull request's entry in the merge queue; or itself read alone, which brings Gitea's
        try of it one read nearer."""
        number = int(path.split("/")[2])
        if path == f"/pulls/{number}/merge-queue":
            queued = number in self.held["waiting"]
            return _Response(*((200, {"position": 1}) if queued
                               else (404, {"message": "not found"})))
        assert path == f"/pulls/{number}"
        shown = self._shown(next(pull for pull in self.pulls if pull["number"] == number))
        if self.held["untried"].get(number):
            self.held["untried"][number] -= 1
        return _Response(200, shown)

    def _queued(self, path, body):
        """Take a pull request into the merge queue, only at its head and once it is tried."""
        number = int(path.split("/")[2])
        assert path == f"/pulls/{number}/merge-queue"
        self.writes.append((number, body))
        if self.held["untried"].get(number):
            return _Response(405, {"message": "Please try again later"})
        head = next(pull["head"]["sha"] for pull in self.pulls if pull["number"] == number)
        if body != {"head_commit_id": head}:
            return _Response(409, {"message": "head out of date"})
        return _Response(201, {"position": 1})


def _status(state):
    """One check's latest status."""
    return {"context": "CI / test (pull_request)", "status": state}


def _event(kind, body=""):
    """One entry of a timeline."""
    return {"type": kind, "body": body}


def _pull(number, head, /, **fields):
    """A pull request as Gitea lists it: Renovate's, from the repository's own branch into
    ``dev``, but for ``fields``."""
    return {"number": number, "html_url": f"{_ADDRESS}/owner/shekel/pulls/{number}",
            "title": f"chore(deps): postgres ({number})", "draft": False,
            "user": {"login": RENOVATE}, "base": {"ref": "dev", "repo_id": 1},
            "head": {"label": f"renovate/{number}", "ref": f"renovate/{number}", "sha": head,
                     "repo_id": 1}} | fields


class _World:
    """The clone the queue judges in, what it told the plan, and each wait it made."""

    def __init__(self, work, base):
        """Hold the clone and ``dev``'s first commit."""
        self.work, self.base, self.told, self.slept = work, base, [], []

    def head(self, number, files, on=None):
        """Pull request ``number``'s head writing ``files`` in a commit on ``on`` (``dev``'s first
        where None), pushed to ``origin`` from another clone as Gitea holds it."""
        other = elsewhere(self.work)
        head = commit_files(other, on or self.base, f"pull {number}", files)
        run(other, "push", "--quiet", "--force", "origin", f"{head}:refs/pull/{number}/head")
        return head

    def queue(self, forge):
        """The queue's run over ``forge``: its exit status."""
        return gitea_queue.run(Gitea(_ADDRESS, "owner/shekel", "secret", session=forge),
                               _UPDATES, self.work, self.slept.append)


@pytest.fixture(name="world")
def _world(tmp_path, monkeypatch):
    """``dev`` holding postgres 18.1 in each compose file the cases move, and ``app/x.py``."""
    work = repository(tmp_path, "work")
    base = commit_files(work, commit(work, "start"), "dev", {
        _COMPOSE: _image("18.1"), "forge/updates/docker-compose.yml": _image("18.1"),
        "forge/gitea/docker-compose.yml": _image("18.1"), "app/x.py": "a\n"})
    with_origin(work, base)
    world = _World(work, base)

    def told(teller, inputs):
        """Keep what is told, as the teller ``update``."""
        assert teller == "update"
        world.told.append(inputs)
        return "filed plan#9"

    monkeypatch.setattr(host_teller, "told", told)
    return world


def test_a_version_only_update_is_queued_at_the_head_judged(world, capsys):
    """Its checks passed and it moves a version alone: the merge queue is asked for it at the head
    Gitea named, and nothing is told."""
    head = world.head(7, {_COMPOSE: _image("18.2", "b")})
    forge = _Forge([_pull(7, head)])
    assert world.queue(forge) == 0
    assert forge.writes == [(7, {"head_commit_id": head})]
    assert (world.told, world.slept) == ([], [])
    assert capsys.readouterr().out.splitlines() == [
        f"#7 (renovate/7): queued at {head[:12]}",
        "update queue: 1 of 1 open pull requests are by shekel-renovate or shekel-updates; "
        "0 failed"]


def test_an_update_is_judged_on_dev_as_it_is_now(world):
    """``dev`` moved on after the branch was cut: what moved there is none of the update's
    change."""
    head = world.head(7, {_COMPOSE: _image("18.2", "b")})
    land(world.work, "dev", {"app/x.py": "b\n"})
    forge = _Forge([_pull(7, head)])
    assert world.queue(forge) == 0
    assert forge.writes == [(7, {"head_commit_id": head})]


def test_a_new_major_is_told_at_a_place_that_names_gitea(world):
    """It waits for a card.  Its place is no place GitHub's queue ever told of, whose numbers
    Gitea's repeat."""
    head = world.head(7, {_COMPOSE: _image("19.0", "b")})
    forge = _Forge([_pull(7, head)])
    assert world.queue(forge) == 0
    assert not forge.writes
    (told,) = world.told
    assert (told["kind"], told["place"], told["marks"]) == (
        "told", "Gitea's owner/shekel PR 7", [mark("card postgres 19")])
    assert told["title"] == "Shekel PR 7: chore(deps): postgres (7)"
    assert f"of Gitea's owner/shekel, <{_ADDRESS}/owner/shekel/pulls/7>" in told["body"]
    assert "docker-compose.yml moves postgres from 18.1 to 19.0" in told["body"]


@pytest.mark.parametrize(("path", "lands"), [
    ("forge/updates/docker-compose.yml", True), ("forge/gitea/docker-compose.yml", False)])
def test_of_the_forges_own_pins_renovates_alone_lands_by_itself(world, path, lands):
    """Renovate's image runs from ``dev``'s tip; the rest of the forge is installed by hand."""
    head = world.head(7, {path: _image("18.2", "b")})
    forge = _Forge([_pull(7, head)])
    assert world.queue(forge) == 0
    assert bool(forge.writes) is lands
    assert [told["marks"] for told in world.told] == (
        [] if lands else [[mark(f"card {path} pins no version")]])


@pytest.mark.parametrize("pull", [
    {"user": {"login": "josh"}}, {"user": {"login": "shekel-session"}},
    {"head": {"label": "x", "ref": "x", "sha": _NOWHERE, "repo_id": 2}},
    {"head": {"label": "x", "ref": "x", "sha": _NOWHERE, "repo_id": -1}},
], ids=["josh's", "a session's", "a fork's", "a deleted fork's"])
def test_only_the_two_accounts_updates_are_read(world, capsys, pull):
    """Anyone else's is counted and nothing more is read of it."""
    forge = _Forge([_pull(7, _NOWHERE, **pull)])
    assert world.queue(forge) == 0
    assert forge.reads == ["/pulls", "/pulls"]
    assert "0 of 1 open pull requests" in capsys.readouterr().out


def test_an_update_of_the_monday_refresh_is_queued_as_renovates_is(world):
    """The account the queue runs as publishes the Monday refresh; here past a listing's first
    page, which Gitea cut to one entry."""
    head = world.head(8, {_COMPOSE: _image("18.2", "b")})
    forge = _Forge([_pull(7, _NOWHERE, user={"login": "josh"}),
                    _pull(8, head, user={"login": _UPDATES})], page=1)
    assert world.queue(forge) == 0
    assert forge.writes == [(8, {"head_commit_id": head})]


@pytest.mark.parametrize(("states", "does"), [
    (["success", "skipped"], "queued"), (["success", "failure"], "told"),
    (["error"], "told"), (["success", "warning"], "told"), (["success", "pending"], "left"),
    (["running"], "left"), ([], "left"),
], ids=str)
def test_every_check_at_the_head_is_read_and_combined_as_gitea_does(world, capsys, states, does):
    """One status to a page, so the last decides: Gitea's own ``state`` covers one page alone, and
    here always says pending."""
    head = world.head(7, {_COMPOSE: _image("18.2", "b")})
    forge = _Forge([_pull(7, head)], page=1, statuses={head: [_status(one) for one in states]})
    assert world.queue(forge) == 0
    assert bool(forge.writes) is (does == "queued")
    assert [told["marks"] for told in world.told] == (
        [[mark(f"red {head}")]] if does == "told" else [])
    said = "not reported" if not states else "pending"
    assert (f"its checks at {head[:12]} are {said}" in capsys.readouterr().out) is (
        does == "left")


_PUSHED = _event("pull_push", '{"is_force_push":true}')
_TAKEN_OUT = _event("removed_from_merge_queue", "checks_failed")


@pytest.mark.parametrize(("timeline", "at_head"), [
    ([_PUSHED, _TAKEN_OUT, _event("comment", "why?")], True),
    ([_TAKEN_OUT, _PUSHED], False),
    ([_PUSHED, _event("removed_from_merge_queue", "head_changed")], False),
    ([_TAKEN_OUT, _PUSHED, _TAKEN_OUT], True),
    ([_event("added_to_merge_queue")], False),
], ids=["removed", "pushed since", "removed for a push", "removed again", "never removed"])
def test_a_removal_counts_until_a_push_follows_it(world, timeline, at_head):
    """Gitea names no commit in a removal, so the pushes beside it say which head it was of; read
    one entry to a page."""
    head = world.head(7, {_COMPOSE: _image("18.2", "b")})
    forge = _Forge([_pull(7, head)], page=1, timelines={7: timeline})
    assert world.queue(forge) == 0
    assert bool(forge.writes) is not at_head
    assert [told["marks"] for told in world.told] == (
        [[mark(f"removed {head}")]] if at_head else [])
    if at_head:
        assert (f"Gitea removed this pull request from the merge queue at {head[:12]} "
                "(checks_failed). The daily update queue leaves it until its commit changes "
                "(the next Monday's update, if dev or the update itself has moved by then; "
                "Renovate leaves a branch that holds another's commit); the merge button on its "
                "page puts it back by hand (ruling#2468).") in world.told[0]["body"]


@pytest.mark.parametrize(("fields", "said", "reads"), [
    ({"draft": True}, "left: a draft", 0),
    ({"base": {"ref": "main", "repo_id": 1}}, "left: it merges into main, not dev", 0),
    ({}, "left: in the merge queue already", 5),
], ids=["a draft", "into main", "queued already"])
def test_one_the_queue_cannot_take_is_left_unjudged(world, capsys, fields, said, reads):
    """Nothing is fetched (its head is a commit no repository holds) or written."""
    forge = _Forge([_pull(7, _NOWHERE, **fields)], waiting=(7,))
    assert world.queue(forge) == 0
    assert (forge.writes, world.told) == ([], [])
    assert len([path for path in forge.reads if path != "/pulls"]) == reads
    assert f"#7 (renovate/7): {said}\n" in capsys.readouterr().out


def test_one_that_conflicts_with_dev_is_left(world, capsys):
    """``dev`` moved the same line since.  Gitea never finds that it merges, and nothing waits for
    that."""
    head = world.head(7, {_COMPOSE: _image("18.2", "b")})
    land(world.work, "dev", {_COMPOSE: _image("18.3", "c")})
    forge = _Forge([_pull(7, head)], untried={7: _NEVER})
    assert world.queue(forge) == 0
    assert (forge.writes, world.told, world.slept) == ([], [], [])
    assert "left: it conflicts with dev\n" in capsys.readouterr().out


def test_one_gitea_has_not_tried_to_merge_is_queued_once_it_has(world, capsys):
    """#7, untouched for a week, which Gitea tries only once it is read alone: queued after two
    waits, at the head judged and never before, and after #8, which waited for none."""
    first = world.head(7, {_COMPOSE: _image("18.2", "b")})
    second = world.head(8, {_COMPOSE: _image("18.3", "c")})
    forge = _Forge([_pull(7, first), _pull(8, second)], untried={7: 2})
    assert world.queue(forge) == 0
    assert forge.writes == [(8, {"head_commit_id": second}), (7, {"head_commit_id": first})]
    assert world.slept == [REREAD_SECONDS] * 2
    assert capsys.readouterr().out.splitlines()[:2] == [
        f"#8 (renovate/8): queued at {second[:12]}", f"#7 (renovate/7): queued at {first[:12]}"]


def test_those_gitea_never_finds_to_merge_are_left_after_one_wait(world, capsys):
    """Two, waited for together: left until tomorrow, and neither asked to be queued."""
    forge = _Forge([_pull(number, world.head(number, {_COMPOSE: _image("18.2", "b")}))
                    for number in (7, 8)], untried={7: _NEVER, 8: _NEVER})
    assert world.queue(forge) == 0
    assert (forge.writes, world.told) == ([], [])
    assert world.slept == [REREAD_SECONDS] * REREADS
    out = capsys.readouterr().out
    for number in (7, 8):
        assert (f"#{number} (renovate/{number}): left: Gitea had not found that it merges after "
                f"{REREADS} reads {REREAD_SECONDS} s apart\n") in out


@pytest.mark.parametrize(("version", "state", "marked"), [
    ("19.0", "success", "card postgres 19"), ("18.2", "failure", "red {head}"),
    ("18.2", "pending", None),
], ids=["a new major", "red", "still checked"])
def test_one_not_ready_to_queue_never_waits_for_gitea(world, version, state, marked):
    """What is told of it needs no try of Gitea's, so it is told though Gitea never tries it."""
    head = world.head(7, {_COMPOSE: _image(version, "b")})
    forge = _Forge([_pull(7, head)], untried={7: _NEVER}, statuses={head: [_status(state)]})
    assert world.queue(forge) == 0
    assert (forge.writes, world.slept) == ([], [])
    assert [told["marks"] for told in world.told] == (
        [[mark(marked.format(head=head))]] if marked else [])


#: Where the Monday update's prepared major moves postgres across its major, beside the week's
#: move of it in :data:`_COMPOSE`.
_MAJOR = "forge/updates/docker-compose.yml"
#: The line of a pull request whose major there ``dev`` holds already (ruling#5556).
_IN_DEV = ("left: what it was opened for is in dev already: its own change waits for a card "
           f"({_MAJOR} moves postgres from 18.1 to 19.0, a new major version), its merge onto "
           "dev for none; nothing is told, and it is left until it is closed (the Monday "
           "update deletes a branch of its own)\n")


@pytest.mark.parametrize("state", ["failure", "success"])
def test_a_prepared_major_dev_holds_already_is_left_untold_and_never_queued(world, capsys,
                                                                            state):
    """PR 16's sequence (step#4793) here: the Monday update's major on top of the week's move,
    one commit on ``dev``; a session then took the major into ``dev`` in a commit of its own.
    Gitea's own merge onto ``dev`` now moves the week's version alone, but its own change, from
    its merge base with ``dev``, still crosses the major: left, told nothing and never queued,
    its checks failed or passed."""
    head = world.head(16, {_COMPOSE: _image("18.2", "b"), _MAJOR: _image("19.0", "c")})
    land(world.work, "dev", {_MAJOR: _image("19.0", "c")})
    forge = _Forge([_pull(16, head, user={"login": _UPDATES})],
                   statuses={head: [_status(state)]})
    assert world.queue(forge) == 0
    assert (forge.writes, world.told) == ([], [])
    assert f"#16 (renovate/16): {_IN_DEV}" in capsys.readouterr().out


def test_a_branch_holding_another_s_commit_is_judged_from_its_merge_base(world, capsys):
    """A second commit on the prepared major's branch moves the week's pin once more: judged
    from its head's parent, that commit alone moves a version and its red checks would be
    told; from its merge base with ``dev`` it is left, told nothing."""
    first = world.head(16, {_COMPOSE: _image("18.2", "b"), _MAJOR: _image("19.0", "c")})
    head = world.head(16, {_COMPOSE: _image("18.3", "d")}, on=first)
    land(world.work, "dev", {_MAJOR: _image("19.0", "c")})
    forge = _Forge([_pull(16, head, user={"login": _UPDATES})],
                   statuses={head: [_status("failure")]})
    assert world.queue(forge) == 0
    assert (forge.writes, world.told) == ([], [])
    assert f"#16 (renovate/16): {_IN_DEV}" in capsys.readouterr().out


def test_a_head_that_moves_while_it_is_read_is_left(world, capsys):
    """Its checks were read at the head listed, so the head fetched is not the one to judge."""
    head = world.head(7, {_COMPOSE: _image("18.2", "b")})
    forge = _Forge([_pull(7, _NOWHERE)])
    assert world.queue(forge) == 0
    assert (forge.writes, world.told) == ([], [])
    assert (f"left: its head moved to {head[:12]} from {_NOWHERE[:12]} while it was read"
            in capsys.readouterr().out)


@pytest.mark.parametrize(("method", "path", "status"), [
    ("POST", "/pulls/7/merge-queue", 409), ("POST", "/pulls/7/merge-queue", 404),
    ("GET", "/pulls/7/merge-queue", 500), ("GET", "/issues/7/timeline", 403),
    ("GET", "/pulls/7", 500),
], ids=["the head moved", "no merge queue, as 28.4.0", "its entry unread", "its timeline unread",
        "itself unread"])
def test_one_gitea_refuses_fails_alone(world, capsys, method, path, status):
    """#7's line says why, #8 is still queued, and the run fails."""
    first = world.head(7, {_COMPOSE: _image("18.2", "b")})
    second = world.head(8, {_COMPOSE: _image("18.3", "c")})
    forge = _Forge([_pull(7, first), _pull(8, second)], refuse={(method, path): status})
    assert world.queue(forge) == 1
    assert forge.writes == [(8, {"head_commit_id": second})]
    out, err = capsys.readouterr()
    assert f"#7 (renovate/7): failed: {method} {_API}{path} -> {status}: " in err
    assert out.endswith("1 failed\n")


def test_one_the_plan_takes_nothing_of_fails_the_run(world, capsys, monkeypatch):
    """The plan's refusal is its line."""

    def refused(teller, inputs):
        """Take nothing."""
        raise Untaken("quill alert exited 1: refused")

    monkeypatch.setattr(host_teller, "told", refused)
    forge = _Forge([_pull(7, world.head(7, {_COMPOSE: _image("19.0", "b")}))])
    assert world.queue(forge) == 1
    assert "#7 (renovate/7): failed: quill alert exited 1: refused\n" in capsys.readouterr().err


def test_a_listing_gitea_refuses_fails_the_run_reading_nothing(world, capsys):
    """A token Gitea no longer knows, say."""
    assert world.queue(_Forge([], refuse={("GET", "/pulls"): 401})) == 1
    assert capsys.readouterr().err.startswith("update queue: nothing was read: GET ")


# -- the client --------------------------------------------------------------------------------

@pytest.mark.parametrize(("status", "body", "said"), [
    (302, {}, "-> 302"), (200, "<html>", "-> 200 with a body that is not JSON: '<html>'")])
def test_an_answer_that_is_no_success_holding_json_is_an_error(status, body, said):
    """A redirect, which Gitea answers for a repository renamed, among them."""

    class _Answers:
        """One answer to every request."""

        def request(self, *_args, **_sent):
            """It."""
            return _Response(status, body)

    with pytest.raises(GiteaError) as caught:
        Gitea(_ADDRESS, "owner/shekel", "secret", session=_Answers()).ask("GET", "/pulls")
    assert said in str(caught.value)
    assert caught.value.status == status


def test_gitea_unreachable_is_an_error_with_no_status():
    """Stopped for its nightly backup, say."""

    class _Down:
        """No answer to any request."""

        def request(self, *_args, **_sent):
            """None."""
            raise requests.ConnectionError("refused")

    with pytest.raises(GiteaError, match="no answer: refused") as caught:
        Gitea(_ADDRESS, "owner/shekel", "secret", session=_Down()).ask("GET", "/pulls")
    assert caught.value.status is None


# -- how it starts -----------------------------------------------------------------------------

def test_it_runs_as_the_account_its_credential_names(monkeypatch, tmp_path):
    """Over the repository its address names, in the clone it is run from."""
    (tmp_path / "gitea").write_text("username=shekel-updates\npassword=a=b\n", encoding="utf-8")
    monkeypatch.setenv(gitea_queue.CREDENTIALS_VARIABLE, str(tmp_path))
    ran = []
    monkeypatch.setattr(gitea_queue, "run", lambda *given: ran.append(given) or 0)
    assert gitea_queue.main([f"{_ADDRESS}/owner/shekel.git"], root=tmp_path) == 0
    assert len(ran) == 1
    gitea, account, root = ran[0]
    assert (gitea.repository, account, root) == ("owner/shekel", _UPDATES, tmp_path)
    assert credential(str(tmp_path)) == Credential(_UPDATES, "a=b")


@pytest.mark.parametrize("held", [None, "", "username=shekel-updates\n", "password=secret\n"])
def test_without_a_whole_credential_it_reads_nothing(monkeypatch, tmp_path, capsys, held):
    """Missing, or half of one; and what it says holds no token."""
    if held is not None:
        (tmp_path / "gitea").write_text(held, encoding="utf-8")
    monkeypatch.setenv(gitea_queue.CREDENTIALS_VARIABLE, str(tmp_path))
    assert gitea_queue.main([f"{_ADDRESS}/owner/shekel.git"], root=tmp_path) == 1
    err = capsys.readouterr().err
    assert err.startswith("update queue: no credential, so nothing was read: ")
    assert "secret" not in err


def test_the_api_is_asked_at_the_address_git_fetches_from(monkeypatch):
    """Its scheme, host and port, and the repository without ``.git``."""
    asked = []

    class _Asked:
        """Keep each address asked."""

        def request(self, _method, url, **_sent):
            """Answer an empty page."""
            asked.append(url)
            return _Response(200, [])

    monkeypatch.setattr(requests, "Session", _Asked)
    gitea = opened(f"{_ADDRESS}/owner/shekel.git", Credential(_UPDATES, "secret"))
    assert not gitea.listed("/pulls")
    assert asked == [f"{_API}/pulls"]


def test_renovates_account_is_the_one_its_settings_commit_as():
    """One name in two files, read by two programs."""
    settings = yaml.safe_load((REPO / "forge/updates/renovate.yaml").read_text(encoding="utf-8"))
    assert settings["gitAuthor"].endswith(f"<{RENOVATE}@forge.invalid>")
