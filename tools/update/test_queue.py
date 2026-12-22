"""The daily update queue (:mod:`tools.update.queue`, ruling#2449): each bot's pull request
put in the merge queue only when its trial merge moves pinned versions alone, at the head judged;
and each that cannot be told to the plan tracker, a ``told`` alert for each thing it waits on
(ruling#2450, ruling#2467, ruling#2468, ruling#4320; task#4324).

GitHub's API is faked (:class:`_GitHub`) over recorded pull requests, answering as GitHub did
when read on 2026-10-31 (#626, #628) and 2026-11-01: a bot named by its slug, a trial merge
``UNKNOWN`` until made, and the last of a pull request's queue removals as its timeline holds
it, naming the merge queue's trial merge, whose second parent is the head tested (#589, #592,
read 2026-11-01); and a compare naming the two commits' merge base in ``merge_base_commit``
(#91, read 2026-12-21).  The plan tracker's door is faked (:class:`_Plan`) as the door's client
would return its answers; what the client sends is graded in ``tools/ci/test_plan_door.py``
and what is told's sending in ``test_teller.py``.  Git is real: each pull request's head and
trial merge are made in a second clone and pushed to a bare ``origin`` as
``refs/pull/N/merge``, as GitHub serves them, so the queue fetches each by its sha into a
checkout that held neither.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest

from tools.ci import gitcmd
from tools.ci.environment import NotSet
from tools.ci.plan_door import ALERT, CLOUDFLARE, Answer, DoorError, posted
from tools.ci.scratch import ISOLATED, commit, commit_files, elsewhere, land, repository
from tools.ci.scratch import run, with_origin
from tools.quill.door import LOCK, GitHub
from tools.update import queue
from tools.update.judge import REREAD_SECONDS, REREADS
from tools.update.queue import DEPENDABOT

#: A slug the tests' update App goes by, as GraphQL names its bot and as the queue is handed it
#: from the mint of its token (:data:`tools.update.app.SLUG_VARIABLE`, ruling#4394).
_APP = "shekel-updates"
#: The repository the queue reads.
_REPOSITORY = "owner/shekel"
#: GitHub's GraphQL endpoint.
_GRAPHQL = "https://api.github.com/graphql"
#: A commit no repository holds: a fetch of it fails, so a test that reaches git with one fails.
_NOWHERE = "f" * 40
#: A read again that GitHub refuses, where a fake's ``rereads`` holds it.
_REFUSED = {"refused": "Could not resolve to a PullRequest with the number of 7."}


def _package(name, version):
    """A lock's entry for package ``name`` at ``version``, its one file on PyPI named for its
    release."""
    return (f'\n[[package]]\nname = "{name}"\nversion = "{version}"\n'
            'source = { registry = "https://pypi.org/simple" }\n'
            'sdist = { url = "https://files.pythonhosted.org/packages/'
            f'{name}-{version}.tar.gz", hash = "sha256:{"0" * 64}" }}\n')


#: A lock's first lines, before its packages.
_HEADER = 'version = 1\nrevision = 3\nrequires-python = ">=3.14"\n'


def _lock(version):
    """A lock holding pillow at ``version``."""
    return _HEADER + _package("pillow", version)


def _input(query, variables):
    """What the mutation ``query`` binds in its ``input``, each field to its value: a variable
    read from ``variables``, so a field the mutation does not bind is absent, whatever
    variables it sends beside it."""
    bound = re.search(r"\(input: \{([^}]*)\}\)", query)[1]
    return {field: variables[value.removeprefix("$")]
            for field, value in (pair.split(": ") for pair in bound.split(", "))}


class _Response:
    """The slice of ``requests.Response`` quill's client reads."""

    def __init__(self, status_code, body):
        """One answer: its status and JSON body."""
        self.status_code = status_code
        self.content = json.dumps(body).encode()
        self.text = self.content.decode()
        self.headers = {}
        self._body = body

    def json(self):
        """The body."""
        return self._body


class _Compare:
    """GitHub's compare of two commits by their full ids, as :class:`_GitHub` answers it: their
    merge base as git finds it in ``origin``, the repository the run fetches from, which
    :func:`_run` names, or a 404 where the head is one of ``refused``; each pair compared kept
    in ``asked``."""

    def __init__(self):
        """Hold no origin yet, nothing refused and nothing asked."""
        self.origin = None
        self.refused = set()
        self.asked = []

    def __call__(self, url):
        """The compare ``url`` names: the merge base, as GitHub's answer holds it."""
        compare, _, pair = url.rpartition("/")
        assert compare == f"https://api.github.com/repos/{_REPOSITORY}/compare"
        onto, head = pair.split("...")
        assert all(re.fullmatch("[0-9a-f]{40}", commit) for commit in (onto, head))
        self.asked.append((onto, head))
        if head in self.refused:
            return _Response(404, {"message": "Not Found"})
        return _Response(200, {"merge_base_commit": {
            "sha": run(self.origin, "merge-base", onto, head)}})


class _GitHub:
    """GitHub's API as the queue uses it, over recorded pull requests (each a node as
    GraphQL answers :data:`queue._FIELDS`): the open ones ``page`` at a time, each one read
    again from ``rereads`` (by number, its later states in turn, :data:`_REFUSED` refused as
    GitHub refuses a read), each write in ``writes``, a retarget or an enqueue, one on a
    number in ``refuse`` refused as GitHub refuses one, and each ``compare`` of two commits
    (:class:`_Compare`).  It answers no other request, so a queue writing a comment, or reading
    any, fails the test."""

    def __init__(self, pulls, *, page=100, rereads=None, refuse=(), listing=200):
        """Hold the pull requests, their later states, and what GitHub refuses."""
        self.pulls = pulls
        self.page = page
        self.rereads = {number: list(states) for number, states in (rereads or {}).items()}
        self.refuse = set(refuse)
        self.listing = listing
        self.writes = []
        self.compare = _Compare()

    def request(self, method, url, **kwargs):
        """Answer one request as GitHub would."""
        body = kwargs["json"]
        if method == "GET":
            return self.compare(url)
        if method == "PATCH":
            self.writes.append(("PATCH", url, body))
            return _Response(200, {"number": int(url.rsplit("/", 1)[1])})
        assert (method, url) == ("POST", _GRAPHQL)
        return self._graphql(body["query"], body["variables"])

    def _graphql(self, query, variables):
        """Answer one GraphQL ``query`` as GitHub would."""
        assert "comments(" not in query
        if "enqueuePullRequest" in query:
            fields = _input(query, variables)
            self.writes.append(("enqueue", fields["pullRequestId"], fields.get("expectedHeadOid")))
            if int(fields["pullRequestId"].removeprefix("PR_")) in self.refuse:
                return _Response(200, {"errors": [{"message": "Pull request is not mergeable"}]})
            return _Response(200, {"data": {"enqueuePullRequest": {
                "mergeQueueEntry": {"position": 1}}}})
        if "pullRequests(" in query:
            if self.listing != 200:
                return _Response(self.listing, {"message": "Bad credentials"})
            start = int(variables["after"] or 0)
            end = start + self.page
            return _Response(200, {"data": {"repository": {"pullRequests": {
                "nodes": self.pulls[start:end],
                "pageInfo": {"hasNextPage": end < len(self.pulls), "endCursor": str(end)}}}}})
        return self._reread(variables["number"])

    def _reread(self, number):
        """Pull request ``number`` read again: its next state, or refused at :data:`_REFUSED`."""
        state = self.rereads[number].pop(0)
        if state is _REFUSED:
            return _Response(200, {"errors": [{"message": state["refused"]}]})
        return _Response(200, {"data": {"repository": {"pullRequest": state}}})


#: What the plan's answer says, as the faked door gives it: the queue prints it whole.
_TAKEN = "filed step#4400 for 1 thing told at owner/shekel PR 7 (ruling#3619)"


class _Plan:
    """The plan tracker's door as the door's client returns its answers
    (:func:`tools.ci.plan_door.posted`'s place): each request kept in ``sent``, its route and
    its body, and answered with ``status`` and the JSON ``payload``, a 200 saying
    :data:`_TAKEN` unless a test gives another; or ``raises`` raised, as the client raises
    what it cannot send or read."""

    def __init__(self, status=200, payload=None, raises=None):
        """Hold the answer to give each request."""
        self.status, self.raises = status, raises
        self.payload = {"answer": {"text": _TAKEN}} if payload is None else payload
        self.sent = []

    def __call__(self, route, body):
        """Keep the request; answer it."""
        self.sent.append((route, body))
        if self.raises is not None:
            raise self.raises
        return Answer(route, self.status, json.dumps(self.payload).encode(), 1, CLOUDFLARE)

    def told(self):
        """The inputs of each alert sent, in order, each checked as sent to the alert route
        as the teller ``update``."""
        assert all(route == ALERT and set(body) == {"teller", "inputs"}
                   and body["teller"] == "update" for route, body in self.sent)
        return [body["inputs"] for _, body in self.sent]


def _by(login, kind="Bot"):
    """The author GraphQL names: an actor of ``kind`` called ``login``."""
    return {"__typename": kind, "login": login}


def _checks(state, at):
    """The pull request's last commit ``at``, with every check's state ``state`` (None when
    none is reported)."""
    return {"nodes": [{"commit": {"oid": at,
                                  "statusCheckRollup": {"state": state} if state else None}}]}


#: A pull request's timeline holding no removal from the merge queue.
_NEVER_REMOVED = {"nodes": []}


def _removal(reason, tested, merge=True):
    """A pull request's last removal from the merge queue, as its timeline holds it: GitHub's
    ``reason``, and the merge queue's trial merge of the head ``tested`` onto ``dev``, as
    GitHub names it (none where not ``merge``)."""
    made = {"parents": {"nodes": [{"oid": "d" * 40}, {"oid": tested}]}} if merge else None
    return {"nodes": [{"__typename": "RemovedFromMergeQueueEvent", "reason": reason,
                       "beforeCommit": made}]}


def _node(number, head, merge, **fields):
    """A pull request as GraphQL answers :data:`queue._FIELDS`: Dependabot's into ``dev``, its
    head ``head``, its trial merge ``merge`` (None while not made), every check at its head
    passed and no removal from the merge queue in its timeline, but for each of ``fields``, by
    GraphQL's name."""
    return {
        "number": number, "id": f"PR_{number}",
        "url": f"https://github.com/owner/shekel/pull/{number}",
        "title": f"Bump pillow ({number})", "headRefName": f"update/{number}",
        "isDraft": False, "isCrossRepository": False, "isInMergeQueue": False,
        "baseRefName": "dev", "headRefOid": head,
        "mergeable": "MERGEABLE" if merge else "UNKNOWN", "author": _by(DEPENDABOT),
        "potentialMergeCommit": {"oid": merge} if merge else None,
        "commits": _checks("SUCCESS", head),
        "timelineItems": _NEVER_REMOVED,
    } | fields


def _marked(told):
    """The mark naming ``told`` in an alert of the queue's, its SHA-256 digest in hex, spelled
    here as well as in :func:`tools.update.app.mark`: the plan holds a mark for good, so a
    change to its form must fail a test, never silently tell each thing again."""
    return hashlib.sha256(told.encode()).hexdigest()


def _said(number, words, title=None):
    """The text of an alert telling ``words`` of pull request ``number`` (titled as
    :func:`_node` titles it, or ``title``), spelled out here so a change to what the developer
    reads fails this file."""
    return (f"The daily update queue tells this of pull request {number} of owner/shekel, "
            f"<https://github.com/owner/shekel/pull/{number}>, titled:\n\n"
            f"```text\n{title or f'Bump pillow ({number})'}\n```\n\n{words}")


def _alert(number, marks, words):
    """The inputs of the one alert telling ``words`` of pull request ``number`` with each of
    ``marks``, the things it tells."""
    return {"kind": "told", "place": f"owner/shekel PR {number}",
            "marks": [_marked(thing) for thing in marks],
            "title": f"Shekel PR {number}: Bump pillow ({number})",
            "body": _said(number, words)}


@pytest.fixture(name="world")
def _world(tmp_path):
    """The checkout the queue runs in, ``dev`` holding the lock at pillow 12.3.0 beside
    ``app/x.py``, and a bare ``origin``; with :meth:`_World.pull` to push a pull request's
    head and trial merge there from another clone."""
    work = repository(tmp_path, "work")
    base = commit_files(work, commit(work, "start"), "dev",
                        {LOCK: _lock("12.3.0"), "app/x.py": "a\n"})
    with_origin(work, base)
    return _World(work, base)


class _World:
    """The queue's checkout, ``dev``'s commit, and a clone that makes pull requests."""

    def __init__(self, work, base):
        """Hold the checkout and ``dev``'s commit; the other clone is made on first use."""
        self.work = work
        self.base = base

    @property
    def origin(self):
        """The bare repository the checkout fetches from."""
        return Path(run(self.work, "remote", "get-url", "origin"))

    def pull(self, number, files, *, on=None, onto=None):
        """Pull request ``number`` writing ``files`` in a commit on ``on`` (``dev``'s first
        where None): its head, and its trial merge onto ``onto`` (``on`` where None) as git
        merges them, made in another clone and pushed to ``origin`` as GitHub serves them,
        never fetched here."""
        other = elsewhere(self.work)
        on = on or self.base
        head = commit_files(other, on, f"pull {number}", files)
        tree = run(other, "merge-tree", "--write-tree", "--no-messages", onto or on, head)
        merge = run(other, "commit-tree", tree, "-p", onto or on, "-p", head, "-m", "Merge")
        run(other, "push", "--quiet", "origin", f"+{head}:refs/pull/{number}/head",
            f"+{merge}:refs/pull/{number}/merge")
        assert gitcmd.run(self.work, "cat-file", "-e", merge).returncode != 0
        return head, merge


def _run(world, fake, sleep=None, plan=None):
    """The queue over ``fake``, which answers each compare from ``world``'s origin, in
    ``world``'s checkout, telling ``plan`` (a :class:`_Plan` of its own where none is given);
    its exit status and the sleeps."""
    slept = []
    fake.compare.origin = world.origin
    status = queue.run(queue.Queue(GitHub("token", session=fake), _REPOSITORY, _APP,
                                   world.work, sleep or slept.append, plan or _Plan()))
    return status, slept


def test_a_version_only_pull_request_whose_checks_passed_is_queued_at_the_head_judged(
        world, capsys):
    """A minor move of the lock, every check passed: fetched by its trial merge's sha into a
    checkout that held neither, judged, and enqueued only at the head GitHub named."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    fake = _GitHub([_node(7, head, merge)])
    assert _run(world, fake) == (0, [])
    assert fake.writes == [("enqueue", "PR_7", head)]
    assert f"#7 (update/7): queued at {head[:12]}" in capsys.readouterr().out


@pytest.mark.parametrize(("files", "why"), [
    ({LOCK: _lock("13.0.0")}, "uv.lock moves pillow from 12.3.0 to 13.0.0, a new major version"),
    ({"app/x.py": "b\n"}, "app/x.py pins no version"),
], ids=["a new major", "a file that pins nothing"])
def test_a_change_that_does_more_than_move_versions_is_left_saying_why(world, capsys, files,
                                                                      why):
    """A trial merge the landing check's walk finds a reason in is never enqueued, green or
    not: the plan is told it waits for a card, nothing is written on GitHub, and its line
    names the walk's reason and the plan's answer."""
    head, merge = world.pull(7, files)
    fake, plan = _GitHub([_node(7, head, merge)]), _Plan()
    assert _run(world, fake, plan=plan) == (0, [])
    assert not fake.writes
    (told,) = plan.told()
    assert told["body"].startswith(_said(7, f"This pull request waits for a card: {why}. "))
    assert (f"#7 (update/7): left: it does more than move pinned versions: {why}; told the "
            f"plan: {_TAKEN}\n") in capsys.readouterr().out


@pytest.mark.parametrize(("checks", "checked", "said"), [
    ("PENDING", None, "PENDING"), ("EXPECTED", None, "EXPECTED"),
    (None, None, "not reported"), ("SUCCESS", "a" * 40, "not reported"),
    ("FAILURE", "a" * 40, "not reported"),
], ids=["running", "a required check not yet reported", "none reported",
        "passed at another commit", "failed at another commit"])
def test_a_version_only_change_whose_checks_have_not_all_passed_at_its_head_is_left(
        world, capsys, checks, checked, said):
    """Version-only but not green at the head judged, and not red there either: left for the
    next day's run, its checks' state said, nothing told; a read at any commit but its head
    is no read at it."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    fake = _GitHub([_node(7, head, merge, commits=_checks(checks, checked or head))])
    assert _run(world, fake) == (0, [])
    assert not fake.writes
    assert (f"left: it moves pinned versions alone, but its checks at {head[:12]} are {said}"
            in capsys.readouterr().out)


def test_a_full_clone_the_queue_judges_in_stays_whole(world):
    """Fetched into a full clone with no depth: the clone is never made shallow, so a walk
    from the trial merge still reaches the first commit (merge, head, ``dev``, start)."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    fake = _GitHub([_node(7, head, merge)])
    assert _run(world, fake) == (0, [])
    assert fake.writes == [("enqueue", "PR_7", head)]
    assert run(world.work, "rev-parse", "--is-shallow-repository") == "false"
    assert run(world.work, "rev-list", "--count", merge) == "4"


def test_a_shallow_checkout_takes_the_trial_merge_its_two_parents_and_the_merge_base_alone(
        world, tmp_path):
    """As the workflow's checkout, at depth 1 on ``main`` while ``dev`` has moved on four
    times, the pull request made on the second of them: the trial merge comes with its two
    parents, and the head's merge base GitHub's compare names comes alone, never the commit of
    ``dev`` before it, which the checkout did not hold either, nor the one between, and the
    checkout stays shallow."""
    moved = [land(world.work, "dev", {"app/x.py": f"{step}\n"}) for step in "bcde"]
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")}, on=moved[1], onto=moved[3])
    checkout = tmp_path / "checkout"
    run(tmp_path, "clone", "--quiet", "--no-checkout", "--depth=1", "--branch=main",
        f"file://{world.origin}", str(checkout))
    for setting in ISOLATED[1::2]:
        run(checkout, "config", *setting.split("=", 1))
    fake = _GitHub([_node(7, head, merge)])
    fake.compare.origin = world.origin
    assert queue.run(queue.Queue(GitHub("token", session=fake), _REPOSITORY, _APP, checkout,
                                 lambda seconds: None, _Plan())) == 0
    assert fake.writes == [("enqueue", "PR_7", head)]
    assert fake.compare.asked == [(moved[3], head)]
    assert run(checkout, "rev-parse", "--is-shallow-repository") == "true"
    assert run(checkout, "rev-list", "--count", merge) == "3"
    held = {commit: gitcmd.run(checkout, "cat-file", "-e", commit).returncode == 0
            for commit in moved}
    assert held == {moved[0]: False, moved[1]: True, moved[2]: False, moved[3]: True}


def test_a_security_update_into_main_is_retargeted_to_dev_and_judged_on_a_later_run(
        world, capsys):
    """Into ``main``: its base moved to ``dev``, nothing fetched or judged (its trial merge is
    ``main``'s, a commit no repository holds here) and nothing enqueued."""
    fake = _GitHub([_node(9, _NOWHERE, _NOWHERE, baseRefName="main")])
    assert _run(world, fake) == (0, [])
    assert fake.writes == [("PATCH", "https://api.github.com/repos/owner/shekel/pulls/9",
                            {"base": "dev"})]
    assert "#9 (update/9): retargeted from main to dev" in capsys.readouterr().out


def test_only_pull_requests_of_this_repository_by_dependabot_or_the_app_are_read(world, capsys):
    """Over a listing read two to a page: the App's pull request is queued as Dependabot's
    would be, and a person's, another bot's, a fork's and a deleted account's are never
    judged (each names a commit no repository holds, so a fetch of it fails the run)."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    fake = _GitHub([
        _node(3, _NOWHERE, _NOWHERE, author=_by("SaltyReformed", "User")),
        _node(4, _NOWHERE, _NOWHERE, author=_by("renovate")),
        _node(5, _NOWHERE, _NOWHERE, isCrossRepository=True),
        _node(6, _NOWHERE, _NOWHERE, author=None),
        _node(7, head, merge, author=_by(_APP)),
    ], page=2)
    assert _run(world, fake) == (0, [])
    assert fake.writes == [("enqueue", "PR_7", head)]
    assert capsys.readouterr().out.splitlines() == [
        f"#7 (update/7): queued at {head[:12]}",
        "update queue: 1 of 5 open pull requests are by dependabot or shekel-updates; "
        "0 failed"]


def test_a_trial_merge_github_is_still_making_is_read_again_until_made(world):
    """``UNKNOWN`` is GitHub making the trial merge: read again after a wait, until made."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    making = _node(7, head, None)
    fake = _GitHub([making], rereads={7: [making, _node(7, head, merge)]})
    assert _run(world, fake) == (0, [REREAD_SECONDS, REREAD_SECONDS])
    assert fake.writes == [("enqueue", "PR_7", head)]


def test_a_trial_merge_never_made_is_left_after_the_rereads(world, capsys):
    """One still ``UNKNOWN`` after :data:`REREADS` reads again is left, nothing judged."""
    making = _node(7, _NOWHERE, None)
    fake = _GitHub([making], rereads={7: [making] * REREADS})
    assert _run(world, fake) == (0, [REREAD_SECONDS] * REREADS)
    assert not fake.writes
    assert (f"left: GitHub had made no trial merge of it after {REREADS} reads "
            f"{REREAD_SECONDS} s apart") in capsys.readouterr().out


def test_every_unmade_trial_merge_is_waited_for_together_a_minute_at_most(world, capsys):
    """Three pull requests whose trial merges GitHub never makes: each read again in every
    round, and the run waits :data:`REREADS` times in all, not that many for each
    (ruling#2764); each left, nothing written."""
    making = [_node(number, _NOWHERE, None) for number in (7, 8, 9)]
    fake = _GitHub(making, rereads={pull["number"]: [pull] * REREADS for pull in making})
    assert _run(world, fake) == (0, [REREAD_SECONDS] * REREADS)
    assert fake.rereads == {7: [], 8: [], 9: []}
    assert not fake.writes
    out = capsys.readouterr().out
    for number in (7, 8, 9):
        assert (f"#{number} (update/{number}): left: GitHub had made no trial merge of it "
                f"after {REREADS} reads {REREAD_SECONDS} s apart\n") in out


def test_each_trial_merge_made_during_the_rounds_is_judged_once_they_end(world, capsys):
    """#7 is made on the first round, #8 on the third and #9 never: each is read no more once
    made, the rounds go on while #9 is unmade, and #7 and #8 are queued at their heads once
    they end, after #6, whose trial merge was made when listed, so it waited for none."""
    heads = {number: world.pull(number, {LOCK: _lock("12.4.1")}) for number in (6, 7, 8)}
    nodes = {number: _node(number, *heads[number]) for number in heads}
    unmade = {number: _node(number, heads[number][0], None) for number in (7, 8)}
    never = _node(9, _NOWHERE, None)
    fake = _GitHub([nodes[6], unmade[7], unmade[8], never], rereads={
        7: [nodes[7]], 8: [unmade[8], unmade[8], nodes[8]], 9: [never] * REREADS})
    asleep = [("sleep", REREAD_SECONDS)] * REREADS
    assert _run(world, fake, lambda seconds: fake.writes.append(("sleep", seconds))) == (0, [])
    assert fake.rereads == {7: [], 8: [], 9: []}
    enqueued = {number: ("enqueue", f"PR_{number}", heads[number][0]) for number in heads}
    assert fake.writes == [enqueued[6], *asleep, enqueued[7], enqueued[8]]
    assert [line.partition(":")[0] for line in capsys.readouterr().out.splitlines()] == [
        "#6 (update/6)", "#7 (update/7)", "#8 (update/8)", "#9 (update/9)", "update queue"]


def test_a_read_github_refuses_during_the_rounds_fails_that_pull_request_alone(world, capsys):
    """GitHub refuses #7's read on the first round: #7 is read no more, its line says so and
    the run fails, and #8, made on that round, is still queued, with no second round."""
    head, merge = world.pull(8, {LOCK: _lock("12.4.1")})
    fake = _GitHub([_node(7, _NOWHERE, None), _node(8, head, None)],
                   rereads={7: [_REFUSED], 8: [_node(8, head, merge)]})
    assert _run(world, fake) == (1, [REREAD_SECONDS])
    assert fake.writes == [("enqueue", "PR_8", head)]
    out, err = capsys.readouterr()
    assert "#7 (update/7): failed: graphql:" in err
    assert "Could not resolve to a PullRequest" in err
    assert f"#8 (update/8): queued at {head[:12]}" in out
    assert out.endswith("1 failed\n")


def test_a_write_refused_for_one_made_during_the_rounds_fails_it_alone(world, capsys):
    """#7 and #8, each made on the first round: GitHub refuses #7's enqueue, so its line says
    so and the run fails, and #8 is still queued after it."""
    first, first_merge = world.pull(7, {LOCK: _lock("12.4.1")})
    second, second_merge = world.pull(8, {LOCK: _lock("12.3.1")})
    fake = _GitHub([_node(7, first, None), _node(8, second, None)], refuse={7}, rereads={
        7: [_node(7, first, first_merge)], 8: [_node(8, second, second_merge)]})
    assert _run(world, fake) == (1, [REREAD_SECONDS])
    assert fake.writes == [("enqueue", "PR_7", first), ("enqueue", "PR_8", second)]
    out, err = capsys.readouterr()
    assert "#7 (update/7): failed: graphql:" in err
    assert "Pull request is not mergeable" in err
    assert f"#8 (update/8): queued at {second[:12]}" in out
    assert out.endswith("1 failed\n")


@pytest.mark.parametrize(("node", "said"), [
    (_node(7, _NOWHERE, _NOWHERE, isDraft=True), "left: a draft"),
    (_node(7, _NOWHERE, _NOWHERE, isInMergeQueue=True), "left: in the merge queue already"),
    (_node(7, _NOWHERE, None, mergeable="CONFLICTING"), "left: it conflicts with dev"),
    (_node(7, _NOWHERE, _NOWHERE, baseRefName="release"),
     "left: it merges into release, neither dev nor main"),
], ids=["a draft", "queued already", "a conflict", "another base"])
def test_a_pull_request_the_queue_cannot_take_is_left_unjudged(world, capsys, node, said):
    """Nothing is fetched (each names a commit no repository holds) or written."""
    fake = _GitHub([node])
    assert _run(world, fake) == (0, [])
    assert not fake.writes
    assert f"#7 (update/7): {said}\n" in capsys.readouterr().out


def test_a_trial_merge_that_is_not_of_the_head_github_named_is_left(world, capsys):
    """GitHub names one head, its trial merge merges another: no merge of the head judged,
    so nothing is judged of it and no one is told it waits for a card."""
    _, merge = world.pull(7, {LOCK: _lock("13.0.0")})
    fake = _GitHub([_node(7, "a" * 40, merge)])
    assert _run(world, fake) == (0, [])
    assert not fake.writes
    assert (f"#7 (update/7): left: its trial merge {merge[:12]} is not a merge of its head "
            "aaaaaaaaaaaa\n") in capsys.readouterr().out


def test_a_refused_write_fails_the_run_once_every_other_pull_request_is_tried(world, capsys):
    """GitHub refuses #7's enqueue: its line says so, #8 is still queued, and the run fails."""
    first, first_merge = world.pull(7, {LOCK: _lock("12.4.1")})
    second, second_merge = world.pull(8, {LOCK: _lock("12.3.1")})
    fake = _GitHub([_node(7, first, first_merge), _node(8, second, second_merge)], refuse={7})
    assert _run(world, fake) == (1, [])
    assert fake.writes == [("enqueue", "PR_7", first), ("enqueue", "PR_8", second)]
    out, err = capsys.readouterr()
    assert "#7 (update/7): failed: graphql:" in err
    assert "Pull request is not mergeable" in err
    assert f"#8 (update/8): queued at {second[:12]}" in out


def test_a_compare_github_refuses_fails_that_pull_request_alone(world, capsys):
    """#7's trial merge moves pinned versions alone, but GitHub refuses the compare its own
    change is read from: #7's line says why and the run fails, nothing told or queued of it, and
    #8 is still queued."""
    first, first_merge = world.pull(7, {LOCK: _lock("12.4.1")})
    second, second_merge = world.pull(8, {LOCK: _lock("12.3.1")})
    fake, plan = _GitHub([_node(7, first, first_merge), _node(8, second, second_merge)]), _Plan()
    fake.compare.refused.add(first)
    assert _run(world, fake, plan=plan) == (1, [])
    assert (fake.writes, plan.sent) == ([("enqueue", "PR_8", second)], [])
    out, err = capsys.readouterr()
    assert (f"#7 (update/7): failed: GET https://api.github.com/repos/{_REPOSITORY}/compare/"
            f"{world.base}...{first} -> 404: ") in err
    assert f"#8 (update/8): queued at {second[:12]}" in out
    assert out.endswith("1 failed\n")


def test_a_listing_github_refuses_fails_the_run_reading_nothing(world, capsys):
    """The open pull requests cannot be read: the run fails, naming the read."""
    fake = _GitHub([], listing=401)
    assert _run(world, fake) == (1, [])
    err = capsys.readouterr().err
    assert err.startswith("update queue: nothing was read: ")
    assert "while reading the open pull requests of owner/shekel, page 1" in err


@pytest.mark.parametrize(("variables", "named"), [
    ({queue.TOKEN_VARIABLE: "", queue.SLUG_VARIABLE: None, queue.REPOSITORY_VARIABLE: None},
     "UPDATE_TOKEN, UPDATE_APP_SLUG, GITHUB_REPOSITORY"),
    ({queue.SLUG_VARIABLE: ""}, "UPDATE_APP_SLUG"),
], ids=["each", "the App's slug alone"])
def test_the_queue_starts_only_with_each_of_its_variables(monkeypatch, capsys, world, variables,
                                                          named):
    """An unset or empty variable (None here unsets it) stops the run before any read, naming
    each one: the App's slug among them, which the workflow hands the queue from the mint of its
    token, so a step handed none, or a mint that named none, fails the run before it reads
    anything, which the workflow's alert reports, rather than judging none of the App's pull
    requests in silence (ruling#4394)."""
    for name, value in {queue.TOKEN_VARIABLE: "token", queue.SLUG_VARIABLE: _APP,
                        queue.REPOSITORY_VARIABLE: _REPOSITORY, **variables}.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    seen = []
    monkeypatch.setattr(queue, "run", lambda ran: seen.append(ran) or 0)
    assert queue.main([], root=world.work) == 1
    assert not seen
    assert capsys.readouterr().err == f"update queue: {named} unset, so nothing was read\n"


def test_the_queue_runs_as_the_app(monkeypatch, world):
    """With its variables set, the queue runs over the repository they name as the App whose
    slug the mint of its token named, whatever the App is called (ruling#4394), judging
    its pull requests beside Dependabot's and telling the plan through the door's client."""
    monkeypatch.setenv(queue.TOKEN_VARIABLE, "token")
    monkeypatch.setenv(queue.SLUG_VARIABLE, "budget-updates")
    monkeypatch.setenv(queue.REPOSITORY_VARIABLE, _REPOSITORY)
    seen = []
    monkeypatch.setattr(queue, "run", lambda ran: seen.append(ran) or 0)
    assert queue.main([], root=world.work) == 0
    assert len(seen) == 1
    ran = seen[0]
    assert (ran.repository, ran.app, ran.root, ran.send) == (_REPOSITORY, "budget-updates",
                                                              world.work, posted)


# -- what is told on each pull request (ruling#2450, ruling#2467, ruling#2468, ruling#3622) --

@pytest.mark.parametrize("checks", ["FAILURE", "ERROR"])
def test_a_red_version_only_change_is_left_and_told_for_its_head_on_each_run(world, capsys,
                                                                             checks):
    """Version-only, a check failed or errored at its head: left, and told to the plan as one
    ``told`` alert for that head, its place the pull request named with its repository
    (ruling#4320), its mark the digest of what it tells, its title the pull request's;
    the next day's run at that head tells the same again, which the plan takes once (the
    contract), and a new head, red too, is told afresh, its own mark."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    fake, plan = _GitHub([_node(7, head, merge, commits=_checks(checks, head))]), _Plan()
    words = (f"This pull request moves pinned versions alone, but its checks at {{}} are "
             f"{checks}. The daily update queue puts it in the merge queue once every check at "
             f"that commit passes, and judges it afresh at a new one (ruling#2351).")
    assert _run(world, fake, plan=plan) == (0, [])
    assert plan.told() == [_alert(7, [f"red {head}"], words.format(head[:12]))]
    assert _run(world, fake, plan=plan) == (0, [])
    later, later_merge = world.pull(17, {LOCK: _lock("12.4.2")})
    fake.pulls = [_node(7, later, later_merge, commits=_checks(checks, later))]
    assert _run(world, fake, plan=plan) == (0, [])
    assert plan.told() == [_alert(7, [f"red {head}"], words.format(head[:12]))] * 2 + [
        _alert(7, [f"red {later}"], words.format(later[:12]))]
    assert not fake.writes
    out = capsys.readouterr().out
    left = f"left: it moves pinned versions alone, but its checks at {{}} are {checks}; "
    assert out.count(left.format(head[:12]) + f"told the plan: {_TAKEN}\n") == 2
    assert out.count(left.format(later[:12]) + f"told the plan: {_TAKEN}\n") == 1


def test_a_red_change_that_turns_green_at_its_head_is_queued_with_nothing_more_told(world):
    """A re-run passes at the head told of: the next day's run queues it there, and tells the
    plan nothing."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    fake, plan = _GitHub([_node(7, head, merge, commits=_checks("FAILURE", head))]), _Plan()
    _run(world, fake, plan=plan)
    fake.pulls = [_node(7, head, merge)]
    assert _run(world, fake, plan=plan) == (0, [])
    assert fake.writes == [("enqueue", "PR_7", head)]
    assert len(plan.sent) == 1


def test_a_pull_request_removed_from_the_merge_queue_at_its_head_waits_for_a_new_one(
        world, capsys):
    """GitHub removed it from the queue after testing the head it has now: left with no trial
    merge read (each names a commit no repository holds) though its own checks passed, and
    told for that head on each run, GitHub's reason said, nothing written on GitHub."""
    fake, plan = _GitHub([_node(7, _NOWHERE, _NOWHERE,
                                timelineItems=_removal("failed_checks", _NOWHERE))]), _Plan()
    assert _run(world, fake, plan=plan) == (0, [])
    assert _run(world, fake, plan=plan) == (0, [])
    assert plan.told() == [_alert(7, [f"removed {_NOWHERE}"], (
        "GitHub removed this pull request from the merge queue at ffffffffffff "
        "(failed_checks). The daily update queue leaves it until its commit changes (a "
        "Dependabot rebase, or the next Monday's update); `gh pr merge 7 --merge` puts it back "
        "by hand (ruling#2468)."))] * 2
    assert not fake.writes
    left = ("#7 (update/7): left: GitHub removed it from the merge queue at ffffffffffff "
            f"(failed_checks), so it waits for a new commit; told the plan: {_TAKEN}\n")
    assert capsys.readouterr().out.count(left) == 2


@pytest.mark.parametrize("removal", [_removal("failed_checks", "e" * 40),
                                     _removal("failed_checks", "e" * 40, merge=False)],
                         ids=["it tested another head", "it names no merge"])
def test_a_pull_request_whose_removal_tested_another_head_is_judged_again(world, removal):
    """A removal that tested an older head, as one a push causes does (the publish moving a
    queued ``update/lock``, whichever of the two GitHub records first), or names no merge, is
    no removal at the head it has now: judged, and queued when it moves pinned versions alone
    and its checks passed, nothing told."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    fake = _GitHub([_node(7, head, merge, timelineItems=removal)])
    assert _run(world, fake) == (0, [])
    assert fake.writes == [("enqueue", "PR_7", head)]


def test_a_change_waiting_for_a_card_is_marked_for_each_major_it_enters(world):
    """A new major is marked by the major alone, so the plan takes it once: told again with
    the same mark when the branch is made again at a new head moving the same major further,
    and with a new mark when a later major arrives on the same pull request, each alert naming
    every reason."""
    fake, plan = _GitHub([]), _Plan()
    for number, version in ((7, "13.0.0"), (17, "13.1.0"), (27, "14.0.0")):
        head, merge = world.pull(number, {LOCK: _lock(version)})
        fake.pulls = [_node(7, head, merge)]
        assert _run(world, fake, plan=plan) == (0, [])
    assert [told["marks"] for told in plan.told()] == [
        [_marked("card pillow 13")], [_marked("card pillow 13")], [_marked("card pillow 14")]]
    assert plan.told()[2] == _alert(7, ["card pillow 14"], (
        "This pull request waits for a card: uv.lock moves pillow from 12.3.0 to 14.0.0, a new "
        "major version. A session reads the changelog, claims a card and takes its change; "
        "until then the daily update queue leaves it (ruling#2351, ruling#2450)."))
    assert not fake.writes


# -- a pull request whose change dev holds already (ruling#5556) ------------------------------

def _held(pillow, zeta, rumdl):
    """A lock holding pillow, zeta and rumdl at the versions given."""
    return (_HEADER + _package("pillow", pillow) + _package("zeta", zeta)
            + _package("rumdl", rumdl))


def _taken(world):
    """``dev`` as a session leaves it once it takes a major the Monday update prepared: the
    commit the update read, holding pillow 12.3.0, zeta 1.0.0 and rumdl 0.2.0; then zeta 2.0.0
    in a commit of the session's own.  Both."""
    monday = land(world.work, "dev", {LOCK: _held("12.3.0", "1.0.0", "0.2.0")})
    return monday, land(world.work, "dev", {LOCK: _held("12.3.0", "2.0.0", "0.2.0")})


#: The line of a pull request whose zeta major ``dev`` holds already.
_IN_DEV = ("left: what it was opened for is in dev already: its own change waits for a card "
           "(uv.lock moves zeta from 1.0.0 to 2.0.0, a new major version), its merge onto dev "
           "for none; nothing is told, and it is left until it is closed (the Monday update "
           "deletes a branch of its own)\n")


@pytest.mark.parametrize("checks", ["FAILURE", "SUCCESS"])
def test_a_prepared_major_dev_holds_already_is_left_untold_and_never_queued(world, capsys,
                                                                            checks):
    """PR 16's sequence (step#4793): the Monday update made zeta's major on top of the week's
    lock, one commit on the ``dev`` commit it read; a session then took the major into ``dev``
    in a commit of its own.  Its trial merge now moves the week's pinned versions alone, as
    ``update/lock``'s does, but its own change still crosses zeta's major: left, told nothing
    and never queued, whether its head's checks failed, as the landing check refuses the major
    there, or passed."""
    monday, taken = _taken(world)
    head, merge = world.pull(16, {LOCK: _held("12.4.1", "2.0.0", "0.2.0")}, on=monday,
                             onto=taken)
    fake, plan = _GitHub([_node(16, head, merge, author=_by(_APP),
                                 commits=_checks(checks, head))]), _Plan()
    assert _run(world, fake, plan=plan) == (0, [])
    assert (fake.writes, plan.sent) == ([], [])
    assert fake.compare.asked == [(taken, head)]
    assert f"#16 (update/16): {_IN_DEV}" in capsys.readouterr().out


def test_a_branch_holding_another_s_commit_is_judged_from_the_commit_it_was_made_on(world,
                                                                                   capsys):
    """Someone pushed a second commit onto the prepared major's branch, moving pillow once
    more within its major, before the session took the major: its head's parent would judge
    that commit alone, a version moved, and tell its red checks; its own change is judged from
    its merge base with ``dev``, the commit the Monday update made it on, so it is left, told
    nothing."""
    monday, taken = _taken(world)
    first, _ = world.pull(16, {LOCK: _held("12.4.1", "2.0.0", "0.2.0")}, on=monday)
    head, merge = world.pull(16, {LOCK: _held("12.4.2", "2.0.0", "0.2.0")}, on=first,
                             onto=taken)
    fake, plan = _GitHub([_node(16, head, merge, author=_by(_APP),
                                 commits=_checks("FAILURE", head))]), _Plan()
    assert _run(world, fake, plan=plan) == (0, [])
    assert (fake.writes, plan.sent) == ([], [])
    assert f"#16 (update/16): {_IN_DEV}" in capsys.readouterr().out


def test_beside_it_the_week_s_lock_and_a_major_dev_lacks_are_judged_as_before(world, capsys):
    """On the same ``dev``: the week's ``update/lock``, whose own change moves pinned versions
    alone too, is queued at its head; rumdl's prepared major, whose trial merge still crosses
    its major, waits for a card and is told so."""
    monday, taken = _taken(world)
    week, week_merge = world.pull(14, {LOCK: _held("12.4.1", "1.0.0", "0.2.0")}, on=monday,
                                  onto=taken)
    rumdl, rumdl_merge = world.pull(19, {LOCK: _held("12.4.1", "1.0.0", "0.3.0")}, on=monday,
                                    onto=taken)
    fake, plan = _GitHub([_node(14, week, week_merge, author=_by(_APP)),
                          _node(19, rumdl, rumdl_merge, author=_by(_APP))]), _Plan()
    assert _run(world, fake, plan=plan) == (0, [])
    assert fake.writes == [("enqueue", "PR_14", week)]
    assert fake.compare.asked == [(taken, week)]
    assert [told["marks"] for told in plan.told()] == [[_marked("card rumdl 0.3")]]
    out = capsys.readouterr().out
    assert f"#14 (update/14): queued at {week[:12]}\n" in out
    assert ("#19 (update/19): left: it does more than move pinned versions: uv.lock moves rumdl "
            "from 0.2.0 to 0.3.0, a new major version; told the plan: ") in out


#: A package the lock did not hold, which a lock change adds.
_OLEFILE = _package("olefile", "0.47")


def test_a_major_beside_a_package_added_is_told_once_for_each_major(world):
    """The lock adds olefile and moves pillow to 13; made again, it moves pillow to 14 and
    still adds olefile: the second major is told, though the refusal beside it is the same,
    since each major is a thing it waits on beside the refusal (ruling#2450,
    ruling#2467)."""
    fake, plan = _GitHub([]), _Plan()
    for number, version in ((7, "13.0.0"), (17, "14.0.0")):
        head, merge = world.pull(number, {LOCK: _lock(version) + _OLEFILE})
        fake.pulls = [_node(7, head, merge)]
        assert _run(world, fake, plan=plan) == (0, [])
    added = "uv.lock adds olefile, a package of no version before"
    first, later = plan.told()
    assert first["marks"] == [_marked("card pillow 13"), _marked(f"card {added}")]
    assert later == _alert(7, ["card pillow 14", f"card {added}"], (
        f"This pull request waits for a card: {added}; uv.lock moves pillow from 12.3.0 to "
        "14.0.0, a new major version. A session reads the changelog, claims a card and takes "
        "its change; until then the daily update queue leaves it (ruling#2351, "
        "ruling#2450)."))


def test_a_long_title_is_cut_to_the_plan_s_cap_and_quoted_whole_in_a_fence_past_it(world):
    """The card's title is the pull request's cut to the plan's cap at a word, marked: 13
    characters of ``Shekel PR 7: ``, then 82 of the title, its first five words and four
    ``with many words``, the partial ``wi`` of the next dropped, then the three dots, 98 in
    all; its text quotes the title whole, in a code block fenced past the run of three
    backticks in it, so nothing in it closes the block."""
    head, merge = world.pull(7, {LOCK: _lock("12.4.1")})
    title = "Bump the ``` group" + " with many words" * 8
    fake, plan = _GitHub([_node(7, head, merge, title=title,
                                commits=_checks("FAILURE", head))]), _Plan()
    assert _run(world, fake, plan=plan) == (0, [])
    (told,) = plan.told()
    assert told["title"] == ("Shekel PR 7: Bump the ``` group with many words with many words "
                             "with many words with many words...")
    assert len(told["title"]) == 98
    assert f"titled:\n\n````text\n{title}\n````\n\nThis pull request moves " in told["body"]


@pytest.mark.parametrize(("plan", "why"), [
    (_Plan(409, {"refused": "its title is a short name of at most 100 characters; it is 101",
                 "detail": {}}),
     "the plan refused it: its title is a short name of at most 100 characters; it is 101"),
    (_Plan(503, {"error": "the ci door files nothing now: the plan cannot be opened"}),
     "POST https://plan.saltyreformed.com/ci/alert -> 503: {\"error\": \"the ci door files "
     "nothing now: the plan cannot be opened\"}"),
    (_Plan(raises=NotSet("PLAN_ALERT_KEY is not set, so the plan tracker's ci door cannot be "
                         "asked")),
     "PLAN_ALERT_KEY is not set, so the plan tracker's ci door cannot be asked"),
    (_Plan(raises=DoorError("POST https://plan.saltyreformed.com/ci/alert -> no answer after "
                            "asking 5 times, waiting 60 s in all: timed out")),
     "POST https://plan.saltyreformed.com/ci/alert -> no answer after asking 5 times, waiting "
     "60 s in all: timed out"),
], ids=["refused", "down", "a secret unset", "no answer"])
def test_a_pull_request_the_plan_took_nothing_of_fails_alone(world, capsys, plan, why):
    """The plan takes nothing told of #7, refusing it, down, or never asked: #7's line says
    why, #8 is still queued, and the run fails, which the workflow's alert reports."""
    first, first_merge = world.pull(7, {LOCK: _lock("13.0.0")})
    second, second_merge = world.pull(8, {LOCK: _lock("12.3.1")})
    fake = _GitHub([_node(7, first, first_merge), _node(8, second, second_merge)])
    assert _run(world, fake, plan=plan) == (1, [])
    assert fake.writes == [("enqueue", "PR_8", second)]
    assert len(plan.sent) == 1
    out, err = capsys.readouterr()
    assert f"#7 (update/7): failed: {why}\n" in err
    assert f"#8 (update/8): queued at {second[:12]}" in out
    assert out.endswith("1 failed\n")
