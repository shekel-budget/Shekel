"""The Monday update's publish on this computer's Gitea (:mod:`tools.update.gitea_publish`): each
change one commit on the ``dev`` commit the refresh read, made in the clone and pushed with a
lease, its pull request opened or refreshed through the API, each branch whose change is gone
deleted, and a release Josh closed left closed.

The clone is real, with a bare ``origin`` beside it standing in for Gitea's repository; Gitea's
API is faked (:class:`_Forge`) over the pull requests it holds, reading their branches from that
``origin`` as Gitea would.
"""
from __future__ import annotations

import pytest

from tools.ci.scratch import commit, commit_files, elsewhere, repository, run, with_origin
from tools.quill.door import LOCK
from tools.update import folder, gitea_publish
from tools.update.folder import WEEK, Change
from tools.update.gitea import Gitea
from tools.update.gitea_access import CREDENTIALS_VARIABLE
from tools.update.gitea_publish import DEVELOPER
from tools.update.pyproject import PYPROJECT

_ADDRESS = "http://127.0.0.1:3000"
_API = f"{_ADDRESS}/api/v1/repos/owner/shekel"
#: The account the publish runs as.
_ACCOUNT = "shekel-updates"
#: ``dev``'s files when the refresh read it.
_DEV = {LOCK: "version = 1\n", PYPROJECT: '[project]\nname = "shekel"\n', "app/x.py": "a\n"}
_WEEK = Change(WEEK, {LOCK: "version = 1\n# the week\n"},
               "chore(deps): the Monday lock refresh moves 2 packages", "The week's moves.\n")


class _Response:
    """The slice of ``requests.Response`` the client reads."""

    def __init__(self, status, body):
        """One answer."""
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        """The body."""
        return self._body


class _Forge:
    """Gitea's API over ``pulls`` (each as Gitea lists one) and ``timelines`` by number, as a
    ``requests`` session, two entries a page whatever is asked for.  A pull request opened must
    name a branch ``origin`` (beside ``work``) holds, as Gitea refuses one that names none.
    ``before_listing``, where given, runs before the first listing of pull requests is
    answered, as another writer might, and a write ``refuse`` says yes to (given its method and
    body) is answered 422.  Each write is kept in ``writes``."""

    def __init__(self, work, pulls=(), timelines=None, before_listing=None,
                 refuse=lambda method, body: False):
        """Hold what Gitea answers."""
        self.work, self.pulls = work, list(pulls)
        self.timelines = timelines or {}
        self.before_listing, self.refuse = before_listing, refuse
        self.writes = []

    def request(self, method, url, **sent):
        """Answer one request as Gitea would."""
        assert sent["headers"]["Authorization"] == "token secret"
        path = url.removeprefix(_API)
        if method != "GET":
            self.writes.append((method, path, sent["json"]))
            if self.refuse(method, sent["json"]):
                return _Response(422, {"message": "refused"})
            return self._written(method, path, sent["json"])
        query = sent["params"]
        start = (query["page"] - 1) * 2
        if path.endswith("/timeline"):
            events = self.timelines.get(int(path.split("/")[2]), [])
            return _Response(200, events[start:start + 2] or None)
        assert path == "/pulls"
        assert query["base_branch"] == "dev"
        if self.before_listing is not None:
            self.before_listing()
            self.before_listing = None
        listed = [pull for pull in self.pulls if pull["state"] == query["state"]]
        return _Response(200, listed[start:start + 2])

    def _written(self, method, path, body):
        """Open a pull request, or edit one."""
        if method == "POST":
            assert path == "/pulls" and body["base"] == "dev"
            if not run(self.work, "ls-remote", "origin", f"refs/heads/{body['head']}"):
                return _Response(404, {"message": "branch does not exist"})
            number = 100 + len(self.pulls)
            self.pulls.append(_pull(number, body["head"], title=body["title"], body=body["body"]))
            return _Response(201, {"number": number})
        assert method == "PATCH"
        number = int(path.removeprefix("/pulls/"))
        pull = next(pull for pull in self.pulls if pull["number"] == number)
        pull |= {"title": body["title"], "body": body["body"]}
        return _Response(201, {"number": number})


def _pull(number, branch, /, **fields):
    """A pull request into ``dev`` from ``branch`` of the repository's own, open, as Gitea lists
    one, but for ``fields``."""
    return {"number": number, "state": "open", "merged": False, "title": "", "body": "",
            "base": {"ref": "dev", "repo_id": 1},
            "head": {"label": branch, "ref": branch, "repo_id": 1}} | fields


def _close(by):
    """A timeline's close, by the account ``by``."""
    return {"type": "close", "body": "", "user": {"login": by}}


def _pyee(version, *, locked=True):
    """pyee prepared alone at ``version``: its requirement moved to it, and its lock where uv
    locked it."""
    files = {PYPROJECT: f'[project]\nname = "shekel"\ndependencies = ["pyee>={version},<15"]\n'}
    if locked:
        files[LOCK] = f'[[package]]\nname = "pyee"\nversion = "{version}"\n'
    return Change(folder.alone("pyee"), files, f"chore(deps): pyee from 13.0.1 to {version}, "
                  "waiting for a card", f"pyee {version} needs a card.\n")


class _World:
    """The publish's clone, ``dev``'s commit the refresh read, and a folder for each run."""

    def __init__(self, work, base, tmp_path):
        """Hold the clone and the commit."""
        self.work, self.base, self.tmp_path, self.runs = work, base, tmp_path, 0

    def publish(self, forge, *changes, base=None):
        """A run publishing ``changes`` from ``base`` (``dev``'s commit, unless given): its exit
        status."""
        self.runs += 1
        out = self.tmp_path / f"out-{self.runs}"
        folder.write_summary(out, "The report.\n")
        for change in changes:
            folder.write(out, change)
        return gitea_publish.run(Gitea(_ADDRESS, "owner/shekel", "secret", session=forge),
                                 _ACCOUNT, self.work, out, base or self.base)

    def branch(self, name):
        """The commit ``origin``'s branch ``name`` holds; None where it holds none."""
        listed = run(self.work, "ls-remote", "origin", f"refs/heads/{name}")
        return listed.split()[0] if listed else None

    def branches(self):
        """Every branch ``origin`` holds under ``update/``."""
        listed = run(self.work, "ls-remote", "origin", "refs/heads/update/*").splitlines()
        return sorted(line.split()[1].removeprefix("refs/heads/") for line in listed)

    def files(self, commit_id):
        """The files of :data:`_DEV`'s names ``commit_id`` holds, each fetched into the clone."""
        run(self.work, "fetch", "--quiet", "origin", f"+{commit_id}:refs/test/held")
        names = run(self.work, "ls-tree", "--name-only", commit_id).splitlines()
        return {name: run(self.work, "show", f"{commit_id}:{name}") + "\n"
                for name in names if name in (LOCK, PYPROJECT)}

    def push(self, ref, files, onto=None):
        """A commit of ``files`` on ``onto`` (``dev``'s commit, unless given) pushed to ``ref`` of
        ``origin`` from another clone, as another writer would: its id."""
        other = elsewhere(self.work)
        made = commit_files(other, onto or self.base, "pushed", files)
        run(other, "push", "--quiet", "--force", "origin", f"{made}:{ref}")
        return made


@pytest.fixture(name="world")
def _world(tmp_path):
    """A clone of a repository whose ``dev`` holds :data:`_DEV`."""
    work = repository(tmp_path, "work")
    base = commit_files(work, commit(work, "start"), "dev", _DEV)
    with_origin(work, base)
    return _World(work, base, tmp_path)


def test_each_change_is_one_commit_on_devs_commit_pushed_and_its_pull_request_opened(world,
                                                                                    capsys):
    """Two changes: each its branch's one commit, ``dev``'s commit its one parent, holding its
    files over ``dev``'s and made by the account; each pull request opened from its branch."""
    forge = _Forge(world.work)
    assert world.publish(forge, _WEEK, _pyee("14.0.0")) == 0
    assert world.branches() == ["update/lock", "update/major/pyee"]
    for change in (_WEEK, _pyee("14.0.0")):
        made = world.branch(change.branch)
        assert run(world.work, "log", "-1", "--format=%P|%an <%ae>|%cn <%ce>|%B", made) == (
            f"{world.base}|{_ACCOUNT} <{_ACCOUNT}@forge.invalid>|"
            f"{_ACCOUNT} <{_ACCOUNT}@forge.invalid>|{change.title}")
        assert world.files(made) == {**{name: _DEV[name] for name in (LOCK, PYPROJECT)},
                                     **change.files}
        assert run(world.work, "show", f"{made}:app/x.py") == "a"
    assert [(pull["head"]["label"], pull["title"], pull["body"]) for pull in forge.pulls] == [
        (change.branch, change.title, change.body) for change in (_WEEK, _pyee("14.0.0"))]
    out = capsys.readouterr().out
    assert f"update/lock: made at {world.branch('update/lock')[:12]}; pull request #100 " \
           "opened" in out
    assert "update publish: 2 changes from " f"{world.base[:12]}; 0 failed" in out


def test_publishing_again_leaves_each_branch_and_refreshes_its_pull_request(world, capsys):
    """The same change on the same commit: no push, so no CI run starts; its text refreshed."""
    forge = _Forge(world.work)
    assert world.publish(forge, _WEEK) == 0
    held = world.branch("update/lock")
    retitled = Change(WEEK, _WEEK.files, "chore(deps): retitled", "New text.\n")
    assert world.publish(forge, retitled) == 0
    assert world.branch("update/lock") == held
    assert [(pull["title"], pull["body"]) for pull in forge.pulls] == [
        ("chore(deps): retitled", "New text.\n")]
    assert f"update/lock: left at {held[:12]}, holding this change on " in \
        capsys.readouterr().out


def test_a_branch_on_an_older_commit_moves_and_a_gone_one_is_deleted(world, capsys):
    """``update/lock`` holds last week's change on an older commit, and ``update/major/rumdl`` a
    change the folder no longer names: the first moves onto ``dev``'s commit, its pull request
    refreshed; the second is deleted."""
    older = world.push("refs/heads/dev", {"app/x.py": "older\n"})
    newer = world.push("refs/heads/dev", {"app/x.py": "newer\n"}, onto=older)
    last = world.push("refs/heads/update/lock", {LOCK: "version = 1\n# last week\n"}, onto=older)
    world.push("refs/heads/update/major/rumdl", {LOCK: "version = 1\n# rumdl\n"}, onto=older)
    forge = _Forge(world.work, [_pull(7, "update/lock"), _pull(8, "update/major/rumdl")])
    assert world.publish(forge, _WEEK, base=newer) == 0
    moved = world.branch("update/lock")
    assert run(world.work, "log", "-1", "--format=%P", moved) == newer
    assert world.branches() == ["update/lock"]
    assert forge.pulls[0]["title"] == _WEEK.title
    out = capsys.readouterr().out
    assert f"update/lock: moved from {last[:12]} to {moved[:12]}; pull request #7 " \
           "refreshed" in out
    assert "update/major/rumdl: deleted, its change gone, which closes its pull request" in out


def test_a_branch_another_writer_moved_after_it_was_read_is_not_pushed_over(world, capsys):
    """Between the publish's read of ``update/lock`` and its push, another writer moves it: the
    lease refuses the push, that branch's line says so, the next change is still published, and
    the run fails."""
    world.push("refs/heads/update/lock", {LOCK: "version = 1\n# last week\n"})
    theirs = []
    forge = _Forge(world.work, before_listing=lambda: theirs.append(
        world.push("refs/heads/update/lock", {LOCK: "version = 1\n# theirs\n"})))
    forge.pulls.append(_pull(7, "update/lock"))
    assert world.publish(forge, _WEEK, _pyee("14.0.0")) == 1
    assert world.branch("update/lock") == theirs[0]
    assert world.branch("update/major/pyee") is not None
    out, err = capsys.readouterr()
    assert "update/lock: failed: " in err
    assert "stale info" in err
    assert "update/major/pyee: made at " in out
    assert "; 1 failed" in out


def test_a_gone_branch_another_writer_moved_is_not_deleted(world, capsys):
    """``update/major/rumdl``'s change is gone, but another writer moves it after it was read:
    the lease refuses its delete, and the run fails."""
    world.push("refs/heads/update/major/rumdl", {LOCK: "version = 1\n# rumdl\n"})
    theirs = []
    forge = _Forge(world.work, before_listing=lambda: theirs.append(
        world.push("refs/heads/update/major/rumdl", {LOCK: "version = 1\n# theirs\n"})))
    assert world.publish(forge, _WEEK) == 1
    assert world.branch("update/major/rumdl") == theirs[0]
    assert "update/major/rumdl: failed: " in capsys.readouterr().err


@pytest.mark.parametrize(("base", "said"), [
    ("main", "'main' is no full commit id"),
    ("e" * 40, f"{'e' * 12} is not dev's, nor in its history (no commit of that id comes with "
               "dev)"),
], ids=["no commit id", "no such commit"])
def test_a_commit_that_is_not_devs_publishes_nothing(world, capsys, base, said):
    """The commit the refresh read must be ``dev``'s or in its history: else no push and no
    write, and a branch whose change is gone stays."""
    world.push("refs/heads/update/major/rumdl", {LOCK: "version = 1\n# rumdl\n"})
    forge = _Forge(world.work)
    assert world.publish(forge, _WEEK, base=base) == 1
    assert world.branches() == ["update/major/rumdl"]
    assert not forge.writes
    assert said in capsys.readouterr().err


def test_a_commit_off_devs_history_publishes_nothing(world, capsys):
    """A commit the clone holds from an earlier fetch that ``dev`` does not reach: refused,
    naming ``dev``'s tip."""
    off = world.push("refs/heads/elsewhere", {"app/x.py": "off\n"})
    run(world.work, "fetch", "--quiet", "origin", "refs/heads/elsewhere")
    forge = _Forge(world.work)
    assert world.publish(forge, _WEEK, base=off) == 1
    assert world.branches() == []
    assert (f"{off[:12]} is not dev's, nor in its history (dev at {world.base[:12]} does not "
            "reach it)") in capsys.readouterr().err


def test_a_folder_outside_its_layout_publishes_nothing_and_asks_nothing(world, capsys):
    """The folder is refused before Gitea or git is asked anything."""

    class _Untouched:  # pylint: disable=too-few-public-methods
        """A session no request may reach.

        Pylint: too-few-public-methods (1/2) -- **one because a session is one method**.
        """

        def request(self, method, url, **_sent):
            """Fail the test."""
            raise AssertionError(f"{method} {url}")

    out = world.tmp_path / "bad"
    out.mkdir()
    assert gitea_publish.run(Gitea(_ADDRESS, "owner/shekel", "secret", session=_Untouched()),
                             _ACCOUNT, world.work, out, world.base) == 1
    assert "nothing was published: " in capsys.readouterr().err
    assert not run(world.work, "for-each-ref", "refs/remotes/origin/update")


def _closed(world, number, change, **fields):
    """Pull request ``number`` from ``change``'s branch, closed at a head holding ``change``'s
    files, as Gitea lists it, but for ``fields``."""
    world.push(f"refs/pull/{number}/head", change.files)
    return _pull(number, change.branch, state="closed") | fields


def test_a_release_josh_closed_is_not_opened_again(world, capsys):
    """Josh closed pyee 14.0.0's pull request: the same release is not committed or opened."""
    forge = _Forge(world.work, [_closed(world, 5, _pyee("14.0.0"))],
                   {5: [_close("shekel-updates"), {"type": "reopen", "user": None},
                        _close(DEVELOPER)]})
    assert world.publish(forge, _pyee("14.0.0")) == 0
    assert world.branches() == []
    assert not forge.writes
    assert ("update/major/pyee: left, as its pull request #5, closed by josh at pyee 14.0.0; "
            "its next release is published") in capsys.readouterr().out


@pytest.mark.parametrize("closed", [
    pytest.param({"state": "closed", "timeline": [_close("shekel-updates")]}, id="closed by "
                 "another"),
    pytest.param({"state": "closed", "merged": True, "timeline": [_close(DEVELOPER)]},
                 id="merged"),
    pytest.param({"state": "closed", "head": {"label": "update/major/pyee", "repo_id": 2},
                  "timeline": [_close(DEVELOPER)]}, id="from a fork"),
    pytest.param({"state": "closed", "timeline": [_close(DEVELOPER)], "version": "14.0.1"},
                 id="another release"),
])
def test_any_other_closed_pull_request_publishes_the_change(world, closed):
    """A close by any other account, a merge, a fork's, or Josh's close of another release: the
    change is published as before."""
    version = closed.pop("version", "14.0.0")
    timeline = closed.pop("timeline")
    forge = _Forge(world.work, [_closed(world, 5, _pyee(version)) | closed], {5: timeline})
    assert world.publish(forge, _pyee("14.0.0")) == 0
    assert world.files(world.branch("update/major/pyee"))[PYPROJECT] == \
        _pyee("14.0.0").files[PYPROJECT]
    assert [pull["head"]["label"] for pull in forge.pulls if pull["state"] == "open"] == [
        "update/major/pyee"]


def test_a_closed_head_that_deleted_the_lock_still_proposes_its_requirement(world):
    """Josh closed a head that moved the requirement to 14.0.0 and deleted the lock: the
    deletion is read as nothing, its requirement as the release, so 14.0.0 stays closed."""
    world.push("refs/pull/5/head", {PYPROJECT: _pyee("14.0.0").files[PYPROJECT], LOCK: None})
    forge = _Forge(world.work, [_pull(5, "update/major/pyee", state="closed")],
                   {5: [_close(DEVELOPER)]})
    assert world.publish(forge, _pyee("14.0.0", locked=False)) == 0
    assert world.branches() == []


def test_a_closed_head_holding_no_text_holds_nothing_back(world):
    """A head someone pushed whose lock is no UTF-8: it proposes no release, so the change is
    published rather than any release stopped on it."""
    other = elsewhere(world.work)
    run(other, "checkout", "--quiet", "--detach", world.base)
    (other / LOCK).write_bytes(b"\xff\xfe")
    run(other, "add", LOCK)
    run(other, "commit", "--quiet", "-m", "no text")
    run(other, "push", "--quiet", "origin", "HEAD:refs/pull/5/head")
    forge = _Forge(world.work, [_pull(5, "update/major/pyee", state="closed")],
                   {5: [_close(DEVELOPER)]})
    assert world.publish(forge, _pyee("14.0.0")) == 0
    assert world.branches() == ["update/major/pyee"]


def test_the_closed_are_read_page_by_page_to_an_empty_one(world):
    """Five closed pull requests at two a page: Josh's close of 14.0.0, the oldest, is listed
    last, on the third page."""
    pulls = [_closed(world, number, _pyee("14.0.1")) for number in range(6, 10)] + [
        _closed(world, 5, _pyee("14.0.0"))]
    forge = _Forge(world.work, pulls, {number: [_close(DEVELOPER)] for number in range(5, 10)})
    assert world.publish(forge, _pyee("14.0.0")) == 0
    assert world.branches() == []


def test_without_a_whole_credential_nothing_is_published(world, monkeypatch, capsys):
    """The credential's folder holds no ``gitea``: the run stops before any read."""
    monkeypatch.setenv(CREDENTIALS_VARIABLE, str(world.tmp_path))
    assert gitea_publish.main([f"{_ADDRESS}/owner/shekel.git", str(world.tmp_path),
                               world.base], root=world.work) == 1
    assert capsys.readouterr().err.startswith(
        "update publish: no credential, so nothing was published: ")


def test_a_refused_pull_request_fails_its_branch_alone(world, capsys):
    """Gitea refuses the week's pull request: its line says so and the run fails, pyee still
    published."""
    forge = _Forge(world.work, refuse=lambda method, body: method == "POST"
                   and body["head"] == "update/lock")
    assert world.publish(forge, _WEEK, _pyee("14.0.0")) == 1
    out, err = capsys.readouterr()
    assert "update/lock: failed: " in err
    assert "-> 422: " in err
    assert "update/major/pyee: made at " in out
    assert [pull["head"]["label"] for pull in forge.pulls] == ["update/major/pyee"]
