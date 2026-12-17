"""The daily image scan's command (:mod:`tools.update.scan_alerts`; rulings plan#4317, plan#4319,
plan#4322): what it tells the plan through ``quill alert`` for what the scan found and for its
failure, the order it tells it in, what it prints and how it exits; its one fetch of ``dev`` and
``main`` before it reads anything of git (ruling plan#3970), and the cards whose ship marker the
image's commit holds (``in_image``), git read as git runs it in a throwaway repository.

The scan itself is :func:`tools.update.scan.scanned`'s, tested in ``test_scan.py``, and stood in
for here.  ``quill`` is a stand-in on the path for every test (the ``quill`` fixture), a script
keeping the arguments it was run with and the inputs it read, and answering as its test says:
no test reaches the plan.  What the plan does with an alert, files a card, puts it on the open
one or holds it already, is the tracker's (``server/alerts.py``) and tested there.  Every CVE
here is invented (ruling plan#3841)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime

import pytest

from tools.ci import gitcmd, scratch
from tools.ci.arcs import REPO
from tools.ci.gitcmd import DEV, MAIN, tracking
from tools.quill import door
from tools.update import scan, scan_alerts
from tools.update.teller import TITLE_CAP

#: When the stand-in scan runs, and as the alerts say it.
_AT = datetime(2026, 11, 17, 11, 0, tzinfo=UTC)
_WHEN = "2026-11-17T11:00:00Z"
#: The scanned image's digest and the commit it was built from.
_IMAGE = "sha256:" + "4f19" * 16
_REVISION = "0123456789abcdef" * 2 + "01234567"
#: Where the interpreter's CVEs were found, and the title of the card they would file.
_PYTHON = "binary package python"
_PYTHON_TITLE = "Production image CVEs: binary package python"
#: Where the CVEs of the packages built from the source package libexample were found.
_LIBEXAMPLE = "deb source package libexample"
#: What the stand-in ``quill`` says when the plan took an alert.
_TAKEN = "filed plan#4401 for 1 thing told there (ruling plan#3787)\n"


def _python(number, rating="high"):
    """An invented CVE in the interpreter, ``CVE-2026-1999<number>``, fixed in 3.1.5."""
    return scan.Counted(f"CVE-2026-1999{number}", "binary", "python", "3.1.4", ("3.1.5",),
                        scan.RATINGS.index(rating), False)


def _debian(number, package, rating="high"):
    """An invented CVE, ``CVE-2026-1999<number>``, in the Debian package ``package`` at 1.0-1
    (its source :data:`_SOURCES`'s), fixed in 1.0-2."""
    return scan.Counted(f"CVE-2026-1999{number}", "deb", package, "1.0-1", ("1.0-2",),
                        scan.RATINGS.index(rating), False)


#: Seven CVEs in the interpreter, as the judge orders them: one CRITICAL, then six HIGH.
_SEVEN = (_python(101, "critical"), *(_python(number) for number in range(102, 108)))
#: Each Debian package the stand-in image holds, by name, to the source package its dpkg
#: records it built from (:attr:`scan.Scanned.sources`, ruling plan#4166).
_SOURCES = {"libexample-bin": "libexample", "libexample-dev": "libexample",
            "libexample1": "libexample", "libother2": "other"}

#: The stand-in ``quill``: it keeps each run's arguments and the inputs it read from the file
#: ``--inputs-file`` names, as a line of ``sent.jsonl`` beside it, then answers as the
#: ``answers.json`` beside it says for that run (the last for every run past them): an exit
#: status, what it writes on standard output and on standard error, and the seconds it waits
#: first.
_QUILL = '''#!{python}
import json, sys, time
from pathlib import Path
here = Path(__file__).parent
args = sys.argv[1:]
inputs = json.loads(Path(args[args.index("--inputs-file") + 1]).read_text(encoding="utf-8"))
with (here / "sent.jsonl").open("a", encoding="utf-8") as log:
    log.write(json.dumps({{"args": args, "inputs": inputs}}) + "\\n")
runs = len((here / "sent.jsonl").read_text(encoding="utf-8").splitlines())
answers = json.loads((here / "answers.json").read_text(encoding="utf-8"))
status, out, err, wait = answers[min(runs, len(answers)) - 1]
time.sleep(wait)
sys.stdout.write(out)
sys.stderr.write(err)
sys.exit(status)
'''


class _Quill:
    """The stand-in ``quill`` in ``folder``, first on the path."""

    def __init__(self, folder):
        """Write the script, answering every run as taken."""
        self.folder = folder
        script = folder / "quill"
        script.write_text(_QUILL.format(python=sys.executable), encoding="utf-8")
        script.chmod(0o755)
        self.answer((0, _TAKEN, ""))

    def answer(self, *answers):
        """Answer each run as ``answers`` says in turn, each an exit status, what it writes
        on standard output and on standard error, and the seconds it waits first (none when
        left out)."""
        (self.folder / "answers.json").write_text(
            json.dumps([[*answer, 0][:4] for answer in answers]), encoding="utf-8")

    def sent(self):
        """Each run's arguments and the inputs it read, in order."""
        log = self.folder / "sent.jsonl"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    def inputs(self):
        """The inputs of each run, in order, each run's arguments checked to be the
        command's."""
        sent = self.sent()
        assert all(run["args"] == list(scan_alerts.ALERT[1:]) for run in sent)
        return [run["inputs"] for run in sent]


@pytest.fixture(name="quill", autouse=True)
def _quill(tmp_path, monkeypatch):
    """The stand-in ``quill`` (:class:`_Quill`), first on the path for every test, so no test
    runs the installed one."""
    folder = tmp_path / "bin"
    folder.mkdir()
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return _Quill(folder)


def _done(*found, revision=_REVISION):
    """The stand-in scan's answer: production's image, the commit ``revision``, ``found``, and
    the image's Debian sources."""
    return scan.Scanned(_IMAGE, revision, found, _SOURCES)


def _stood_in(monkeypatch, outcome, root):
    """The scan stood in for, run from the checkout at ``root``, answering ``outcome``, raising
    it, or, where it is a function of the checkout, answering what it answers."""
    def scanned(checkout):
        """The stand-in scan."""
        assert checkout == root
        if isinstance(outcome, Exception):
            raise outcome
        return outcome(checkout) if callable(outcome) else outcome

    monkeypatch.setattr(scan, "scanned", scanned)


def _ran(monkeypatch, outcome, in_image=frozenset(), argv=()):
    """The command run from this checkout, its scan stood in for (:func:`_stood_in`), and git
    stood in too: the fetch, which fetches nothing, and the cards whose ship marker the image's
    commit holds, ``in_image``; its exit status.  The tests of the fetch and of ``in_image``
    read a throwaway repository's git as git runs it."""
    def fetch(root):
        """This checkout's fetch, which fetches nothing."""
        assert root == REPO

    def markers_in(root, tree):
        """The cards whose ship marker the image's commit holds."""
        assert (root, tree) == (REPO, _REVISION)
        return frozenset(in_image), ()

    monkeypatch.setattr(door, "fetch", fetch)
    monkeypatch.setattr(door, "markers_in", markers_in)
    _stood_in(monkeypatch, outcome, REPO)
    return scan_alerts.main(list(argv), REPO, clock=lambda: _AT)


def _found_body(place, revision=_REVISION):
    """The words of a ``found`` alert for ``place``, spelled here apart from the command, so a
    test pins them."""
    return (f"The daily scan of the image production is running found these CVEs in its {place}, "
            f"at {_WHEN}, in the image `{_IMAGE}`, built from `{revision}`: each has a fix rated "
            "HIGH or CRITICAL by some source, or is known to be exploited (rulings plan#3720, "
            "plan#3819).")


def _failed_inputs(said, fence="```"):
    """The ``failed`` alert of a failure that said ``said``, quoted in a code block fenced by
    ``fence``."""
    return {"kind": "failed", "place": "the image scan", "marks": ["failed"],
            "title": "The daily scan of production's image failed",
            "body": f"The daily scan of the image production is running failed at {_WHEN}, so no "
                    "CVE in the image reaches the plan until it runs again. What it said:\n\n"
                    f"{fence}text\n{said}\n{fence}"}


# -- what the scan found ----------------------------------------------------------------------

def test_seven_cves_in_the_interpreter_are_one_found_alert(quill, monkeypatch, capsys):
    """Seven CVEs in the interpreter: the scan's lines printed, then one ``found`` alert for the
    interpreter, as the image-scan teller, marking each CVE with its line, in the judge's order,
    the cards whose ship marker the image's commit holds as ``in_image``, lowest first; then
    what ``quill`` said, exit 0."""
    assert _ran(monkeypatch, _done(*_SEVEN), in_image={12, 5}) == 0
    assert capsys.readouterr() == (
        f"scan: production's image {_IMAGE}, built from {_REVISION}\n"
        "scan: CVEs with a fix rated HIGH or CRITICAL, or known exploited: 7\n"
        "  CVE-2026-1999101, rated critical: binary python 3.1.4, fixed in 3.1.5\n"
        + "".join(f"  CVE-2026-1999{number}, rated high: binary python 3.1.4, fixed in 3.1.5\n"
                  for number in range(102, 108))
        + _TAKEN, "")
    assert [run["args"] for run in quill.sent()] == [
        ["alert", "--teller", "image-scan", "--inputs-file", "/dev/stdin"]]
    assert quill.inputs() == [{
        "kind": "found", "place": _PYTHON,
        "marks": [f"CVE-2026-1999{number}" for number in range(101, 108)],
        "lines": ["CVE-2026-1999101, rated critical: binary python 3.1.4, fixed in 3.1.5",
                  *(f"CVE-2026-1999{number}, rated high: binary python 3.1.4, fixed in 3.1.5"
                    for number in range(102, 108))],
        "title": _PYTHON_TITLE, "body": _found_body(_PYTHON), "in_image": [5, 12]}]


def test_each_component_is_an_alert_the_most_severe_sent_last(quill, monkeypatch, capsys):
    """CVEs in the interpreter, one CRITICAL, and a Debian package's, known exploited at
    MEDIUM: one alert for each component, the Debian package's first and the interpreter's,
    holding the most severe, last, so the card it files is first in the High group; each holds
    its own CVEs alone, and each ``quill`` answer is printed."""
    deb = scan.Counted("CVE-2026-1999201", "deb", "libexample1", "1.0-1", (),
                       scan.RATINGS.index("medium"), True)
    quill.answer((0, "filed plan#4401\n", ""), (0, "filed plan#4402\n", ""))
    assert _ran(monkeypatch, _done(*_SEVEN, deb)) == 0
    assert capsys.readouterr().out.endswith("filed plan#4401\nfiled plan#4402\n")
    sent = quill.inputs()
    assert [inputs["place"] for inputs in sent] == [_LIBEXAMPLE, _PYTHON]
    assert sent[0]["marks"] == ["CVE-2026-1999201"]
    assert sent[0]["lines"] == [
        "CVE-2026-1999201, rated medium, known exploited: deb libexample1 1.0-1, no fix known"]
    assert sent[0]["title"] == "Production image CVEs: " + _LIBEXAMPLE
    assert sent[1]["marks"] == [item.vulnerability for item in _SEVEN]


def test_a_cve_in_two_packages_of_one_source_is_marked_once_for_each(quill, monkeypatch):
    """One CVE found in two Debian packages built from one source package, as one glibc fix is
    found in ``libc6`` and ``libc-bin``: one alert for that source package, the CVE marked once
    for each package with that package's line, so its card lists it in each; a package of
    another source is an alert of its own (rulings plan#4067, plan#4167)."""
    found = (_debian(301, "libexample-bin"), _debian(301, "libexample1"),
             _debian(302, "libother2"))
    assert _ran(monkeypatch, _done(*found)) == 0
    other, libexample = quill.inputs()
    assert (other["place"], other["marks"]) == ("deb source package other", ["CVE-2026-1999302"])
    assert libexample["place"] == _LIBEXAMPLE
    assert libexample["marks"] == ["CVE-2026-1999301", "CVE-2026-1999301"]
    assert libexample["lines"] == [
        "CVE-2026-1999301, rated high: deb libexample-bin 1.0-1, fixed in 1.0-2",
        "CVE-2026-1999301, rated high: deb libexample1 1.0-1, fixed in 1.0-2"]


def test_a_long_components_title_is_cut_to_the_plans_cap(quill, monkeypatch):
    """A component whose name would make a title past the plan's cap: the title is cut within
    it at the last word that fits (:func:`tools.update.teller.capped`), which for a package's
    name, holding no space, is before it; the place, which the card's words name, is kept
    whole."""
    package = "a" * 70 + "-b"
    item = scan.Counted("CVE-2026-1999401", "python", package, "1.0", ("1.1",),
                        scan.RATINGS.index("high"), False)
    assert len(f"Production image CVEs: python package {package}") > TITLE_CAP
    assert _ran(monkeypatch, _done(item)) == 0
    (inputs,) = quill.inputs()
    assert inputs["place"] == f"python package {package}"
    assert inputs["title"] == "Production image CVEs: python package..."
    assert f"in its python package {package}, at" in inputs["body"]


def test_a_clean_scan_tells_nothing_and_reads_no_ship_marker(quill, monkeypatch, capsys):
    """A scan in which no match counts says so, exit 0, runs no ``quill`` and reads nothing of
    which cards the image's commit holds."""
    def markers_in(_root, _tree):
        """A read that fails the test: a clean scan names no card."""
        raise AssertionError("a clean scan read the image's ship markers")

    monkeypatch.setattr(door, "fetch", lambda root: None)
    monkeypatch.setattr(door, "markers_in", markers_in)
    _stood_in(monkeypatch, _done(), REPO)
    assert scan_alerts.main([], REPO, clock=lambda: _AT) == 0
    assert capsys.readouterr() == (
        f"scan: production's image {_IMAGE}, built from {_REVISION}\n"
        "scan: CVEs with a fix rated HIGH or CRITICAL, or known exploited: 0\n", "")
    assert not quill.sent()


def test_there_is_no_dry_run(quill, monkeypatch, capsys):
    """``--dry-run`` is refused as any argument is, and nothing runs (ruling plan#4322): the
    plan decides what an alert files, so a run sending none cannot say."""
    def scanned(_root):
        """A scan that fails the test: none runs on a refused command line."""
        raise AssertionError("the scan ran")

    monkeypatch.setattr(scan, "scanned", scanned)
    with pytest.raises(SystemExit) as raised:
        scan_alerts.main(["--dry-run"], REPO)
    assert raised.value.code == 2
    assert "unrecognized arguments: --dry-run" in capsys.readouterr().err
    assert not quill.sent()


# -- what the plan answers --------------------------------------------------------------------

@pytest.mark.parametrize(("answers", "ending"), [
    ([(1, "", "refused: the alert for deb source package other takes nothing\n"),
      (0, _TAKEN, "")],
     (1, "refused: the alert for deb source package other was refused\n")),
    ([(2, "", "failed: no plan server is listening\n"), (0, _TAKEN, "")],
     (2, "failed: the alert for deb source package other failed\n")),
    ([(3, "", "Traceback (most recent call last):\n")],
     (2, "failed: the alert for deb source package other failed; the alert for "
         f"{_LIBEXAMPLE} failed\n")),
    ([(1, "", "refused: no\n"), (2, "", "failed: no\n")],
     (2, "failed: the alert for deb source package other was refused; the alert for "
         f"{_LIBEXAMPLE} failed\n")),
], ids=["one refused", "one failed", "another exit", "the worse winning"])
def test_an_alert_not_taken_is_said_last_and_exits_as_the_worse(answers, ending, quill,
                                                                monkeypatch, capsys):
    """``quill alert`` refusing an alert (its 1), failing it (its 2) or exiting any other way
    (read as failed): every alert is still sent, what ``quill`` said is printed, and the run's
    last line names each alert not taken, its exit the worse of theirs (``ending``: the exit
    and that line)."""
    quill.answer(*answers)
    found = (_debian(301, "libexample1"), _debian(302, "libother2"))
    status, last = ending
    assert _ran(monkeypatch, _done(*found)) == status
    err = capsys.readouterr().err
    assert err.endswith(last)
    assert answers[0][2] in err
    assert len(quill.sent()) == 2


def test_quill_not_found_fails_the_alert(quill, monkeypatch, capsys):
    """No ``quill`` on the path: the alert could not be run, said so, exit 2."""
    monkeypatch.setenv("PATH", str(quill.folder / "empty"))
    assert _ran(monkeypatch, _done(_SEVEN[0])) == 2
    assert capsys.readouterr().err == (
        "failed: quill alert could not be run: [Errno 2] No such file or directory: 'quill'\n"
        f"failed: the alert for {_PYTHON} failed\n")


def test_a_quill_that_hangs_is_stopped_at_its_limit(quill, monkeypatch, capsys):
    """``quill alert`` running past :data:`scan_alerts.ALERT_SECONDS`: stopped, what it wrote
    so far printed, and the alert failed."""
    monkeypatch.setattr(scan_alerts, "ALERT_SECONDS", 1)
    quill.answer((0, _TAKEN, "", 30))
    assert _ran(monkeypatch, _done(_SEVEN[0])) == 2
    assert capsys.readouterr().err == ("failed: quill alert did not finish within 1 s\n"
                                       f"failed: the alert for {_PYTHON} failed\n")


# -- the scan's failure -----------------------------------------------------------------------

@pytest.mark.parametrize(("raised", "ending"), [
    (scan.NotAScan("it is no JSON: Expecting value"),
     (1, "refused: the scan of production's image was refused: it is no JSON: Expecting "
         "value\n")),
    (scan.ScanFailed("docker save on unix:///var/run/docker.sock exited 1: no space"),
     (2, "failed: docker save on unix:///var/run/docker.sock exited 1: no space\n")),
    (OSError("[Errno 28] No space left on device"),
     (2, "failed: [Errno 28] No space left on device\n")),
], ids=["refused", "could not run", "the system failing"])
def test_a_failure_is_one_failed_alert_and_the_last_line(raised, ending, quill, monkeypatch,
                                                         capsys):
    """A scan refused exits 1, one unable to run 2, each printing no count, sending one
    ``failed`` alert quoting what it said in a code block, then printing ``quill``'s answer and,
    last, what the scan said (``ending``: the exit and that line; ruling plan#3788)."""
    status, last = ending
    assert _ran(monkeypatch, raised) == status
    assert capsys.readouterr() == (_TAKEN, last)
    assert quill.inputs() == [_failed_inputs(last.split(": ", 1)[1].rstrip("\n"))]


def test_every_failure_is_told_under_one_place_and_mark(quill, monkeypatch, capsys):
    """Two failures saying different things: each alert is told at the one place under the one
    mark, so a failure while the card an earlier one filed is open files nothing (ruling
    plan#4319)."""
    assert _ran(monkeypatch, scan.ScanFailed("docker save exited 1: no space")) == 2
    assert _ran(monkeypatch, scan.ScanFailed("docker inspect exited 1: no such")) == 2
    capsys.readouterr()
    first, second = quill.inputs()
    assert (first["place"], first["marks"]) == (second["place"], second["marks"]) == (
        "the image scan", ["failed"])
    assert first["body"] != second["body"]


def test_what_a_refusal_quotes_is_fenced_past_its_backticks(quill, monkeypatch, capsys):
    """A refusal quoting what the image wrote, backticks and a mention among it: the alert
    quotes it in a code block fenced by more backticks than any run in it, so nothing in it
    closes the block and the words the plan adds below it stay outside it."""
    value = "python ```@SaltyReformed"
    raised = scan.NotAScan(f"match 0's artifact's name is {value!r}, which cannot be listed")
    assert _ran(monkeypatch, raised) == 1
    capsys.readouterr()
    said = f"the scan of production's image was refused: {raised}"
    assert quill.inputs() == [_failed_inputs(said, fence="````")]


def test_a_failed_alert_of_a_failure_says_both_last(quill, monkeypatch, capsys):
    """The plan failing the alert of a refused scan: exit 2, the worse, and the last line says
    both what the scan said and that its alert failed, so neither is lost."""
    quill.answer((2, "", "failed: no plan server is listening\n"))
    assert _ran(monkeypatch, scan.NotAScan("it is no JSON")) == 2
    assert capsys.readouterr() == (
        "", "failed: no plan server is listening\n"
            "failed: the scan of production's image was refused: it is no JSON; the alert for "
            "the image scan failed\n")


# -- the order of the log ---------------------------------------------------------------------

#: A run of the command in a process of its own, its scan and git stood in for, from the
#: checkout ``sys.argv[1]`` names, the scan's outcome ``sys.argv[2]``: ``found``, two
#: components; or ``failed``.
_RUN = '''
import sys
from datetime import UTC, datetime
from pathlib import Path
from tools.quill import door
from tools.update import scan, scan_alerts
cve = lambda number, package: scan.Counted(f"CVE-2026-1999{number}", "deb", package, "1.0-1",
                                           ("1.0-2",), scan.RATINGS.index("high"), False)
def scanned(root):
    if sys.argv[2] == "failed":
        raise scan.ScanFailed("docker save exited 1: no space")
    return scan.Scanned("sha256:" + "4f19" * 16, "0" * 40,
                        (cve(301, "libexample1"), cve(302, "libother2")),
                        {"libexample1": "libexample", "libother2": "other"})
door.fetch = lambda root: None
door.markers_in = lambda root, tree: (frozenset(), ())
scan.scanned = scanned
sys.exit(scan_alerts.main([], Path(sys.argv[1]),
                          clock=lambda: datetime(2026, 11, 17, 11, 0, tzinfo=UTC)))
'''


@pytest.mark.parametrize(("outcome", "answers", "log"), [
    ("found", [(2, "", "resending: the answer was lost\nfailed: no answer came\n"),
               (0, "put 1 thing told at deb source package libexample on plan#7\n",
                "resending: the answer was lost\n")],
     ["scan: production's image sha256:" + "4f19" * 16 + ", built from " + "0" * 40,
      "scan: CVEs with a fix rated HIGH or CRITICAL, or known exploited: 2",
      "  CVE-2026-1999301, rated high: deb libexample1 1.0-1, fixed in 1.0-2",
      "  CVE-2026-1999302, rated high: deb libother2 1.0-1, fixed in 1.0-2",
      "resending: the answer was lost", "failed: no answer came",
      "resending: the answer was lost",
      "put 1 thing told at deb source package libexample on plan#7",
      "failed: the alert for deb source package other failed"]),
    ("failed", [(0, _TAKEN, "")],
     [_TAKEN.rstrip("\n"), "failed: docker save exited 1: no space"]),
], ids=["found", "failed"])
def test_the_log_keeps_the_order_written_and_ends_with_the_failure(outcome, answers, log, quill,
                                                                   tmp_path):
    """Run as its unit runs it, its standard output and standard error one stream that is no
    terminal, as the journal reads them: the scan's lines, each ``quill alert``'s output, its
    ``resending:`` lines before its answer, and the line saying what was not clean, each where
    it was written, so the failure is the log's last line, exit 2."""
    quill.answer(*answers)
    done = subprocess.run([sys.executable, "-c", _RUN, str(tmp_path), outcome], cwd=REPO,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          check=False)
    assert (done.returncode, done.stdout.splitlines()) == (2, log)


def test_the_module_runs_as_its_runner_runs_it():
    """Run as a module, as its runner runs it, it loads and answers."""
    done = subprocess.run([sys.executable, "-m", scan_alerts.__name__, "--help"], cwd=REPO,
                          capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("usage: python -m tools.update.scan_alerts ")


# -- git ------------------------------------------------------------------------------------

@pytest.fixture(name="code")
def _code(tmp_path):
    """A throwaway repository with a bare ``origin`` beside it holding ``dev`` and ``main`` at
    its one commit (:func:`tools.ci.scratch.with_origin`)."""
    root = scratch.repository(tmp_path)
    scratch.with_origin(root, scratch.commit(root, "base"))
    return root


def _landed(code, branch, files):
    """A commit on ``origin``'s ``branch`` writing ``files``, pushed there from another clone
    (:func:`tools.ci.scratch.elsewhere`), so ``code`` sees it only through a fetch of its own;
    its sha."""
    other = scratch.elsewhere(code)
    base = scratch.run(other, "rev-parse", tracking(DEV if branch == "dev" else MAIN))
    sha = scratch.commit_files(other, base, branch, files)
    scratch.run(other, "push", "--quiet", "origin", f"{sha}:refs/heads/{branch}")
    return sha


def _shipped(*cards):
    """The ship marker of each of ``cards``, by its path, with its line, as a claim writes it."""
    return {f"{door.MARKERS}/{card}": "claimed 2026-11-01T12:00:00Z\n" for card in cards}


def _census(monkeypatch):
    """Each git command started from here on, as its arguments, in order: every one is a
    ``subprocess.run`` of ``git`` (:func:`tools.ci.gitcmd.run`), which this records, then
    runs."""
    started = []
    real = subprocess.run

    def run(command, *args, check=False, **kwargs):
        """Record a git command, then run it as asked."""
        if command[:1] == ["git"]:
            started.append(tuple(command))
        return real(command, *args, check=check, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    return started


def _fetched_once_first(started):
    """Whether ``started`` (:func:`_census`) holds one fetch alone, its first command."""
    fetches = [command for command in started if "fetch" in command]
    return len(fetches) == 1 and started[0] == fetches[0]


def test_in_image_is_the_ship_markers_of_the_images_commit(code, quill, monkeypatch, capsys):
    """Production's image built from a release on ``origin``'s ``main`` holding the ship
    markers of plan#5 and plan#12, and an entry under ``plan/ships`` that is no card's, and
    ``dev`` holding plan#5's and plan#31's but not plan#12's: ``in_image`` is the image's
    commit's cards, 5 and 12, whatever ``dev`` says shipped, which is the plan's to read; the
    run fetched first, once."""
    image = _landed(code, "main", {**_shipped(5, 12), f"{door.MARKERS}/README": "notes\n"})
    _landed(code, "dev", _shipped(5, 31))
    _stood_in(monkeypatch, _done(*_SEVEN, revision=image), code)
    started = _census(monkeypatch)
    assert scan_alerts.main([], code, clock=lambda: _AT) == 0
    capsys.readouterr()
    assert _fetched_once_first(started)
    (inputs,) = quill.inputs()
    assert inputs["in_image"] == [5, 12]
    assert inputs["body"] == _found_body(_PYTHON, image)


def test_a_checkout_lacking_the_images_commit_fetches_it_before_the_scan(code, quill,
                                                                        monkeypatch, capsys):
    """Production's image built from a commit a release landed on ``origin``'s ``main`` since
    this checkout last fetched: the run fetches ``dev`` and ``main`` once, before any other git
    command, so the scan reads that commit's Dockerfile and lock, and what it found is told,
    never the scan's failure (ruling plan#3970)."""
    files = {name: f"{name}, as the release holds it\n"
             for name in (scan.DOCKERFILE, *scan.LOCK_FILES)}
    image = _landed(code, "main", files)
    assert gitcmd.run(code, "cat-file", "-e", image).returncode != 0
    read = {}

    def scanned(checkout):
        """The stand-in scan, reading what the scan reads of git: the image's commit's files."""
        read.update({name: gitcmd.git(checkout, "cat-file", "blob", f"{image}:{name}")
                     for name in files})
        return _done(*_SEVEN, revision=image)

    _stood_in(monkeypatch, scanned, code)
    started = _census(monkeypatch)
    assert scan_alerts.main([], code, clock=lambda: _AT) == 0
    assert _fetched_once_first(started)
    assert read == files
    assert capsys.readouterr().out.endswith(_TAKEN)
    assert [inputs["kind"] for inputs in quill.inputs()] == ["found"]


def test_a_clean_scan_fetches_once_before_any_other_git(code, quill, monkeypatch, capsys):
    """A scan in which no match counts fetches ``dev`` and ``main`` too, once, before any other
    git command (ruling plan#3970): ``origin``'s ``dev`` moved, and this checkout's follows
    it."""
    moved = _landed(code, "dev", _shipped(5))
    _stood_in(monkeypatch, _done(), code)
    started = _census(monkeypatch)
    assert scan_alerts.main([], code, clock=lambda: _AT) == 0
    assert _fetched_once_first(started)
    assert scratch.run(code, "rev-parse", tracking(DEV)) == moved
    assert capsys.readouterr().out.endswith(
        "scan: CVEs with a fix rated HIGH or CRITICAL, or known exploited: 0\n")
    assert not quill.sent()


def test_a_fetch_that_fails_is_the_scans_failure_and_runs_no_scan(code, quill, monkeypatch,
                                                                  capsys):
    """The fetch of ``dev`` and ``main`` failing: no scan runs, and the failure is told quoting
    git's words, then said last, exit 2 (rulings plan#3788, plan#3970)."""
    def scanned(_checkout):
        """A scan that fails the test: none runs once its fetch failed."""
        raise AssertionError("the scan ran though its fetch failed")

    scratch.run(code, "remote", "set-url", "origin", str(code.parent / "gone.git"))
    _stood_in(monkeypatch, scanned, code)
    assert scan_alerts.main([], code, clock=lambda: _AT) == 2
    out, err = capsys.readouterr()
    assert out == _TAKEN
    assert err.startswith("failed: git fetch --quiet origin +refs/heads/dev:")
    (inputs,) = quill.inputs()
    assert inputs == _failed_inputs(err.removeprefix("failed: ").rstrip("\n"))


def test_git_failing_to_read_the_images_commit_is_the_scans_failure(code, quill, monkeypatch,
                                                                    capsys):
    """The scan finding CVEs in an image built from a commit neither this checkout nor
    ``origin`` holds, so git cannot say which cards' ship markers it holds: exit 2, the failure
    told quoting git's words and said last, and no CVE told, as the plan could judge none."""
    _stood_in(monkeypatch, _done(*_SEVEN), code)
    assert scan_alerts.main([], code, clock=lambda: _AT) == 2
    out, err = capsys.readouterr()
    assert out == _TAKEN
    assert err.startswith(f"failed: git ls-tree -r -z {_REVISION} -- plan/ships: ")
    (inputs,) = quill.inputs()
    assert inputs == _failed_inputs(err.removeprefix("failed: ").rstrip("\n"))
