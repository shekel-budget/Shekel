"""The daily workflow audit's command (:mod:`tools.update.workflow_audit`; ruling#5134,
ruling#5504): how it runs zizmor, what it reads of zizmor's answer, what it tells the plan through
``quill alert`` and how it exits.

zizmor's online checks ask GitHub, which no test reaches: the command's runs here go to a stand-in
zizmor in the checkout's venv (:class:`_Zizmor`), which keeps the arguments and environment it was
run with and answers as its test says, with findings shaped as zizmor 1.32.0's JSON (its v1
format).  Two things are graded against zizmor itself, the lock's: that shape, by a run offline on
a check that points at a ``uses:`` as the online checks do
(:func:`test_what_zizmor_writes_is_read`), and that the token the command hands it turns the online
checks on (:func:`test_the_locks_zizmor_runs_its_online_checks_with_the_token_handed`).  The plan
is stood in for by what :func:`tools.update.host_teller.told` returns or raises
(:mod:`tools.update.stand_in_plan`).  Every advisory here is invented."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from functools import partial

import pytest

from tools.ci import scratch
from tools.ci.repo_root import REPO
from tools.update import workflow_audit
from tools.update.stand_in_plan import quill_alert
from tools.update.teller import WORKFLOW_AUDIT, Untaken

#: When the stand-in audit runs, and as the alerts say it.
_AT = datetime(2026, 12, 22, 14, 0, tzinfo=UTC)
_WHEN = "2026-12-22T14:00:00Z"
#: The token the stand-in credential holds.
_TOKEN = "github_pat_" + "0" * 82
#: Two pinned actions, as the workflow below names them.
_CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1"
_BUILD = "docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc"
#: A workflow naming them, the build's version comment wrong; and a composite action naming the
#: checkout.
_WORKFLOW = f"""name: build
on: push
permissions: {{}}
jobs:
  build:
    name: build
    runs-on: ubuntu-26.04
    steps:
      - uses: {_CHECKOUT}  # v7.0.1
        with:
          persist-credentials: false
      - name: push
        uses: {_BUILD}  # v6.9.0
"""
_ACTION = f"""name: fetch
description: fetch
runs:
  using: composite
  steps:
    - uses: {_CHECKOUT}  # v7.0.1
"""
_WORKFLOW_PATH = ".github/workflows/build.yml"
_ACTION_PATH = ".github/actions/fetch/action.yml"
#: What the stand-in plan says when it took an alert.
_FILED = "filed step#5601 for 1 thing told there"


def _route(*steps):
    """zizmor's route of ``steps``, each a key's name or a list's index."""
    return {"route": [{"Index": step} if isinstance(step, int) else {"Key": step}
                      for step in steps]}


def _finding(ident, severity, where, ignored=False):
    """A finding as zizmor 1.32.0 writes it in JSON v1: its check ``ident`` at ``severity``, its
    one primary place ``where``, in a file at a route (:func:`_route`), saying an annotation,
    starting on a line (from 0) and spanning a feature; beside it the hidden place of its step,
    as the five online checks add one."""
    path, route, annotation, row, feature = where
    def place(kind, where, said, text):
        return {"symbolic": {"key": {"Local": {"verbatim_path": path}}, "annotation": said,
                             "route": where, "feature_kind": "Normal", "kind": kind},
                "concrete": {"location": {"start_point": {"row": row, "column": 14},
                                          "end_point": {"row": row, "column": 60},
                                          "offset_span": {"start": 0, "end": 1}},
                             "feature": text, "comments": []}}
    step = _route(*[next(iter(step.values())) for step in route["route"][:-1]])
    return {"ident": ident, "desc": f"what {ident} finds",
            "url": f"https://docs.zizmor.sh/#{ident}",
            "determinations": {"confidence": "High", "severity": severity, "persona": "Regular"},
            "locations": [place("Hidden", step, "this step", "uses: ..."),
                          place("Primary", route, annotation, feature)],
            "ignored": ignored, "fixes": []}


#: The checkout in the workflow, a commit no tag of its repository names.
_IMPOSTOR = _finding("impostor-commit", "High", (
    _WORKFLOW_PATH, _route("jobs", "build", "steps", 0, "uses"),
    "uses a commit that doesn't belong to the specified org/repo", 8, _CHECKOUT))
#: The same checkout in the composite action.
_IMPOSTOR_IN_ACTION = _finding("impostor-commit", "High", (
    _ACTION_PATH, _route("runs", "steps", 0, "uses"),
    "uses a commit that doesn't belong to the specified org/repo", 5, _CHECKOUT))
#: The build's version comment, which names another commit: zizmor points at the comment's
#: version, not at the ``uses:``.
_MISMATCH = _finding("ref-version-mismatch", "Medium", (
    _WORKFLOW_PATH, _route("jobs", "build", "steps", 1, "uses"),
    "tag points to commit 263435318d21", 12, "v6.9.0"))
#: Two advisories of the build's action.
_ADVISORY = _finding("known-vulnerable-actions", "Medium", (
    _WORKFLOW_PATH, _route("jobs", "build", "steps", 1, "uses"), "GHSA-aaaa-bbbb-cccc", 12,
    _BUILD))
_ADVISORY_TOO = _finding("known-vulnerable-actions", "High", (
    _WORKFLOW_PATH, _route("jobs", "build", "steps", 1, "uses"), "GHSA-dddd-eeee-ffff", 12,
    _BUILD))

#: The stand-in zizmor: it keeps its arguments and environment in ``ran.json`` beside it,
#: writes ``said.json``'s text on standard output and ``err.txt``'s on standard error, and
#: exits ``status``'s number.  The environment is the one it was started with, as the kernel
#: keeps it: Python adds ``LC_CTYPE`` to its own where it is handed no locale (PEP 538).
_ZIZMOR = '''#!{python}
import json, os, sys
from pathlib import Path
here = Path(__file__).parent
handed = Path("/proc/self/environ").read_bytes().decode().split("\\0")
(here / "ran.json").write_text(json.dumps({{
    "args": sys.argv[1:], "cwd": os.getcwd(),
    "env": dict(pair.split("=", 1) for pair in handed if pair)}}))
sys.stdout.write((here / "said.json").read_text())
sys.stderr.write((here / "err.txt").read_text())
sys.exit(int((here / "status").read_text()))
'''


class _Zizmor:
    """The stand-in zizmor in the checkout ``root``'s venv."""

    def __init__(self, root):
        """Write the script, answering no finding."""
        self.folder = root / ".venv" / "bin"
        self.folder.mkdir(parents=True)
        script = self.folder / "zizmor"
        script.write_text(_ZIZMOR.format(python=sys.executable), encoding="utf-8")
        script.chmod(0o755)
        self.answer([])

    def answer(self, found, status=0, err=""):
        """Answer the next run with the findings ``found``, standard error ``err``, exiting
        ``status``."""
        (self.folder / "said.json").write_text(json.dumps(found), encoding="utf-8")
        (self.folder / "err.txt").write_text(err, encoding="utf-8")
        (self.folder / "status").write_text(str(status), encoding="utf-8")

    def ran(self):
        """The last run's arguments, environment and folder; None if it never ran."""
        path = self.folder / "ran.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


#: ``quill alert`` as :func:`tools.update.host_teller.told` returns its answer: each teller and
#: alert kept, answered :data:`_FILED`, or the refusal it is given raised where it says.
_plan = partial(quill_alert, _FILED)


@pytest.fixture(name="checkout")
def _checkout(tmp_path):
    """A checkout at a commit holding the workflow, the composite action and the ship markers
    of step#4411 and finding#4412, with the stand-in zizmor; its root, the commit and the
    stand-in."""
    root = scratch.repository(tmp_path)
    revision = scratch.commit_files(root, scratch.commit(root, "base"), "audited", {
        _WORKFLOW_PATH: _WORKFLOW, _ACTION_PATH: _ACTION,
        "plan/ships/4411": "claimed 2026-12-20T10:00:00Z\n",
        "plan/ships/4412": "claimed 2026-12-20T11:00:00Z\n"})
    return root, revision, _Zizmor(root)


@pytest.fixture(name="handed")
def _handed(tmp_path):
    """What systemd hands the unit: the credential's folder holding the token, the cache's
    folder, the path, and an offline switch zizmor must never see."""
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    (credentials / "github").write_text(_TOKEN + "\n", encoding="utf-8")
    (tmp_path / "cache").mkdir()
    return {"CREDENTIALS_DIRECTORY": str(credentials), "CACHE_DIRECTORY": str(tmp_path / "cache"),
            "PATH": "/usr/bin:/bin", "ZIZMOR_OFFLINE": "true", "GH_TOKEN": "someone-else"}


def _main(root, handed, plan):
    """The command, run on ``root`` as its unit runs it, telling ``plan``."""
    return workflow_audit.main([], root, handed, plan, lambda: _AT)


def test_zizmor_runs_online_on_the_tree_with_the_token_alone(checkout, handed, capsys):
    """The lock's zizmor in the checkout's venv, over ``.github/``, JSON, every exit 0 but its
    failure's, its cache the unit's; its environment the token and nothing more, so the
    run's offline switch and another token never reach it."""
    root, revision, zizmor = checkout
    sent = []
    plan = _plan(sent)
    assert _main(root, handed, plan) == 0
    ran = zizmor.ran()
    assert ran["args"] == ["--format", "json", "--no-progress", "--no-exit-codes",
                           "--cache-dir", handed["CACHE_DIRECTORY"], ".github/"]
    assert ran["cwd"] == str(root)
    assert ran["env"] == {"ZIZMOR_GITHUB_TOKEN": _TOKEN}
    assert not sent
    assert capsys.readouterr() == (f"workflow audit: .github/ at {revision}: 0 found\n", "")


@pytest.mark.parametrize("token", [None, "", " \n"])
def test_with_no_token_zizmor_never_runs(checkout, handed, token, capsys):
    """Handed no token, zizmor would skip the online checks and pass, so nothing runs: exit 1,
    saying why."""
    root, _, zizmor = checkout
    credential = handed["CREDENTIALS_DIRECTORY"] + "/github"
    if token is None:
        del handed["CREDENTIALS_DIRECTORY"]
        why = "CREDENTIALS_DIRECTORY is not set"
    else:
        with open(credential, "w", encoding="utf-8") as held:
            held.write(token)
        why = f"{credential} holds no token"
    assert _main(root, handed, _plan([])) == 1
    assert zizmor.ran() is None
    assert capsys.readouterr() == ("", f"workflow audit: nothing was told: {why}\n")


def test_a_failure_of_zizmors_tells_nothing_and_exits_1(checkout, handed, capsys):
    """What zizmor said is written through, then why nothing was told, last."""
    root, _, zizmor = checkout
    zizmor.answer([], status=1, err="Error: HTTP status client error (401 Unauthorized)\n")
    sent = []
    plan = _plan(sent)
    assert _main(root, handed, plan) == 1
    assert not sent
    assert capsys.readouterr() == (
        "", "Error: HTTP status client error (401 Unauthorized)\n"
            "workflow audit: nothing was told: zizmor exited 1, as it says above\n")


def test_each_check_is_one_alert_the_most_severe_first(checkout, handed, capsys):
    """One ``found`` alert for each check, at its place; each mark the ``uses:`` its finding is
    about, read from the file even where zizmor points at the version comment; each advisory a
    mark of its own; one line for each place found; ``in_image`` the audited commit's ship
    markers.  The check with the most severe finding first (step#5781's Decision 17): the two whose
    worst is High, by name, then ref-version-mismatch, whose worst is Medium."""
    root, revision, zizmor = checkout
    zizmor.answer([_IMPOSTOR, _MISMATCH, _ADVISORY, _IMPOSTOR_IN_ACTION, _ADVISORY_TOO])
    sent = []
    plan = _plan(sent)
    assert _main(root, handed, plan) == 0
    body = ("The daily workflow audit on this computer found these at 2026-12-22T14:00:00Z by "
            "zizmor's online check `{0}`, in `.github/` at `dev`'s commit `" + revision
            + "`: what {0} finds (https://docs.zizmor.sh/#{0}).")
    assert sent == [
        (WORKFLOW_AUDIT, {
            "kind": "found", "place": "zizmor impostor-commit", "marks": [_CHECKOUT, _CHECKOUT],
            "lines": [f"{_WORKFLOW_PATH}:9: {_CHECKOUT}: uses a commit that doesn't belong to "
                      "the specified org/repo",
                      f"{_ACTION_PATH}:6: {_CHECKOUT}: uses a commit that doesn't belong to the "
                      "specified org/repo"],
            "title": "Workflow audit: impostor-commit",
            "body": body.format("impostor-commit"), "in_image": [4411, 4412]}),
        (WORKFLOW_AUDIT, {
            "kind": "found", "place": "zizmor known-vulnerable-actions",
            "marks": [f"{_BUILD} GHSA-aaaa-bbbb-cccc", f"{_BUILD} GHSA-dddd-eeee-ffff"],
            "lines": [f"{_WORKFLOW_PATH}:13: {_BUILD}: GHSA-aaaa-bbbb-cccc",
                      f"{_WORKFLOW_PATH}:13: {_BUILD}: GHSA-dddd-eeee-ffff"],
            "title": "Workflow audit: known-vulnerable-actions",
            "body": body.format("known-vulnerable-actions"), "in_image": [4411, 4412]}),
        (WORKFLOW_AUDIT, {
            "kind": "found", "place": "zizmor ref-version-mismatch", "marks": [_BUILD],
            "lines": [f"{_WORKFLOW_PATH}:13: {_BUILD}: tag points to commit 263435318d21"],
            "title": "Workflow audit: ref-version-mismatch",
            "body": body.format("ref-version-mismatch"), "in_image": [4411, 4412]})]
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"workflow audit: .github/ at {revision}: 5 found"
    assert out[1] == f"  impostor-commit: {_WORKFLOW_PATH}:9: {_CHECKOUT}: uses a commit that " \
                     "doesn't belong to the specified org/repo"
    assert out[6:] == [f"workflow audit: zizmor {check}: {_FILED}" for check in (
        "impostor-commit", "known-vulnerable-actions", "ref-version-mismatch")]


def test_a_mark_and_line_found_twice_is_told_once(checkout, handed):
    """The plan refuses a mark with the same line twice, so a repeat of zizmor's is one."""
    root, _, zizmor = checkout
    zizmor.answer([_IMPOSTOR, _IMPOSTOR])
    sent = []
    plan = _plan(sent)
    assert _main(root, handed, plan) == 0
    assert [(alert["marks"], len(alert["lines"])) for _, alert in sent] == [([_CHECKOUT], 1)]


def test_an_ignored_finding_is_not_told(checkout, handed):
    """One the repository's own comments ignore, as the required check ignores it."""
    root, _, zizmor = checkout
    ignored = _finding("impostor-commit", "High", (
        _WORKFLOW_PATH, _route("jobs", "build", "steps", 0, "uses"), "ignored", 8, _CHECKOUT),
        ignored=True)
    zizmor.answer([ignored])
    sent = []
    plan = _plan(sent)
    assert _main(root, handed, plan) == 0
    assert not sent


@pytest.mark.parametrize(("route", "why"), [
    (_route("jobs", "build", "steps", 0), "which is no uses:"),
    (_route("jobs", "test", "steps", 0, "uses"), "holds nothing at zizmor's"),
    (_route("jobs", "build", "steps", 0, "with", "uses"), "holds nothing at zizmor's"),
])
def test_a_finding_that_names_no_uses_fails_the_run(checkout, handed, route, why, capsys):
    """A check of another kind, or a route the file does not hold, is never dropped unsaid:
    nothing is told, and it exits 1."""
    root, _, zizmor = checkout
    zizmor.answer([_IMPOSTOR, _finding("new-check", "High", (_WORKFLOW_PATH, route, "new", 8,
                                                             "x"))])
    sent = []
    plan = _plan(sent)
    assert _main(root, handed, plan) == 1
    assert not sent
    err = capsys.readouterr().err
    assert err.startswith("workflow audit: nothing was told: ") and why in err


@pytest.mark.parametrize("said", ["not json", '{"ident": "x"}', '[{"ident": "x"}]',
                                  json.dumps([{**_IMPOSTOR, "determinations": {
                                      "severity": "Unknown"}}])])
def test_an_answer_it_cannot_read_fails_the_run(checkout, handed, said, capsys):
    """zizmor's JSON in another shape tells nothing: exit 1, saying so."""
    root, _, zizmor = checkout
    (zizmor.folder / "said.json").write_text(said, encoding="utf-8")
    sent = []
    plan = _plan(sent)
    assert _main(root, handed, plan) == 1
    assert not sent
    assert capsys.readouterr().err.startswith("workflow audit: nothing was told: zizmor answered ")


def test_an_alert_the_plan_took_nothing_of_leaves_the_others_told(checkout, handed, capsys):
    """Each alert is told; one refused is said, and named again last; exit 1."""
    root, _, zizmor = checkout
    zizmor.answer([_IMPOSTOR, _MISMATCH])
    sent = []
    plan = _plan(sent, Untaken("quill alert exited 1: refused: its title"),
                 ["zizmor impostor-commit"])
    assert _main(root, handed, plan) == 1
    assert [alert["place"] for _, alert in sent] == ["zizmor impostor-commit",
                                                     "zizmor ref-version-mismatch"]
    assert capsys.readouterr().err == (
        "workflow audit: zizmor impostor-commit: nothing was told: quill alert exited 1: "
        "refused: its title\n"
        "workflow audit: failed: the plan took nothing for zizmor impostor-commit\n")


def test_what_zizmor_writes_is_read(tmp_path):
    """zizmor itself, the lock's, offline, on a check that points at a ``uses:`` as the online
    ones do (``unpinned-uses``): each finding read as the module says, its mark the ``uses:``
    and its line where it is, so the stand-in's shape is zizmor's own."""
    root = tmp_path / "code"
    (root / ".github" / "workflows").mkdir(parents=True)
    unpinned = _WORKFLOW.replace(_CHECKOUT, "actions/checkout@v7")
    (root / _WORKFLOW_PATH).write_text(unpinned.replace(_BUILD, "docker/build-push-action@v6"),
                                       encoding="utf-8")
    done = subprocess.run([str(REPO / workflow_audit.ZIZMOR), "--offline", "--format", "json",
                           "--no-progress", "--no-exit-codes", "--no-config",
                           workflow_audit.AUDITED], cwd=root, capture_output=True, text=True,
                          check=True, env={})
    found = workflow_audit.findings(done.stdout, root)
    assert [(item.check, item.mark, item.line.split(": ")[0]) for item in found] == [
        ("unpinned-uses", "actions/checkout@v7", f"{_WORKFLOW_PATH}:9"),
        ("unpinned-uses", "docker/build-push-action@v6", f"{_WORKFLOW_PATH}:13")]


#: zizmor's checks that ask GitHub, as :mod:`tools.update.workflow_audit` names them.
_ONLINE = {"impostor-commit", "known-vulnerable-actions", "ref-confusion", "ref-version-mismatch",
           "stale-action-refs"}
#: A workflow with no ``uses:``, on which no check has anything to ask GitHub.
_ASKS_NOTHING = """name: build
on: push
permissions: {}
jobs:
  build:
    name: build
    runs-on: ubuntu-26.04
    steps:
      - run: make
"""


def _scheduled(root, before, capsys):
    """Each check the lock's zizmor schedules when :func:`workflow_audit.audit` runs it at
    ``root``, as its debug lines name them.  The script in the venv there hands zizmor what the
    audit handed it, with ``-v`` added, once the shell has run ``before``."""
    script = root / workflow_audit.ZIZMOR
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(f'#!/bin/sh\n{before}\nexec "{REPO / workflow_audit.ZIZMOR}" -v "$@"\n',
                      encoding="utf-8")
    script.chmod(0o755)
    workflow_audit.audit(root, _TOKEN, str(root / "cache"))
    return set(re.findall(r" scheduling (\S+) on ", capsys.readouterr().err))


def test_the_locks_zizmor_runs_its_online_checks_with_the_token_handed(tmp_path, capsys):
    """zizmor itself, the lock's, run by the audit's own call: it schedules the five online checks,
    and the same call without the token's variable schedules every check but those five.  So a
    zizmor that stops reading the variable, which would skip the five and exit 0, fails here on
    the lock change that brings it, and so does one whose online checks are other than the five
    (finding#5560).  Nothing here asks GitHub: the token is invented, and the workflow names no
    ``uses:``."""
    path = tmp_path / _WORKFLOW_PATH
    path.parent.mkdir(parents=True)
    path.write_text(_ASKS_NOTHING, encoding="utf-8")
    handed = _scheduled(tmp_path, "", capsys)
    without = _scheduled(tmp_path, "unset ZIZMOR_GITHUB_TOKEN", capsys)
    assert without
    assert handed == without | _ONLINE
    assert not without & _ONLINE


def test_the_module_answers_its_usage():
    """It imports and answers as its unit's runner runs it."""
    done = subprocess.run([sys.executable, "-m", workflow_audit.__name__, "--help"], cwd=REPO,
                          capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("usage: python -m tools.update.workflow_audit ")
