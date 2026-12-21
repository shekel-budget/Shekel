"""The reading of Renovate's log (``renovate_run.py``), over records in the shape release 45.44.5
wrote them on 2026-12-20, run on a throwaway Gitea by ``update.sh`` as its unit runs it.
"""

import json
import select
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().with_name("renovate_run.py")
#: A pin that was looked up, and one that could not be, as the run's report holds each.
FOUND = {"depName": "postgres", "currentValue": "18-alpine", "warnings": []}
LOST = {"depName": "none", "currentValue": "1.0.0", "warnings": [{
    "topic": "none", "message": "Failed to look up docker package none: no-result"}]}
#: A pin Renovate left out before looking it up, which has no list of warnings.
SKIPPED = {"depName": "base", "skipReason": "disabled"}


def _record(msg: str, level: int = 30, **more: object) -> dict[str, object]:
    """One record of Renovate's log."""
    return {"name": "renovate", "hostname": "5c567d088581", "pid": 21, "level": level,
            "logContext": "b1cca230", "repository": "josh/lab", **more, "msg": msg,
            "time": "2026-12-21T04:23:40.002Z", "v": 0}


def _finished(result: str = "done") -> dict[str, object]:
    """The record that says how the repository's run ended."""
    return _record("Repository finished", cloned=True, durationMs=10084, result=result,
                   status="onboarded", enabled=True, onboarded=True, exitCode=0)


def _report(*pins: dict[str, object], **updates: str) -> dict[str, object]:
    """The run's report: ``pins`` in one file, and each of ``updates``, a branch's last word, with
    how it ended."""
    return _record("Printing report", report={"problems": [], "repositories": {"josh/lab": {
        "problems": [],
        "branches": [{"branchName": f"renovate/{name}", "prNo": None, "result": result}
                     for name, result in updates.items()],
        "packageFiles": {"docker-compose": [{"packageFile": "docker-compose.yml",
                                             "deps": list(pins)}]}}}})


def _read(*lines: dict[str, object] | str) -> subprocess.CompletedProcess[str]:
    """The program run over ``lines``, each a record or a line as it is, with no package of this
    environment's, as ``update.sh`` runs it."""
    log = "".join(f"{line if isinstance(line, str) else json.dumps(line)}\n" for line in lines)
    return subprocess.run([sys.executable, "-S", SCRIPT], input=log, capture_output=True,
                          text=True, check=False, timeout=30)


def test_a_run_that_did_its_work_passes() -> None:
    """It finished, looked up each pin it did not leave out, and no update ended in an error: one
    opened, one there already, one closed before, one left for the other's commit it holds.  Its
    one warning, of GitHub's limit, fails nothing."""
    done = _read(_record("Rate limit exceeded for api.github.com", level=40), _finished(),
                 _report(FOUND, SKIPPED, a="pr-created", b="done", c="already-existed",
                         d="pr-edited"))
    assert (done.returncode, done.stderr) == (0, "")


@pytest.mark.parametrize("result", ["external-host-error", "forbidden", "bad-credentials",
                                    "unknown-error"])
def test_a_run_that_stopped_fails(result: str) -> None:
    """Whatever stopped it, though it named no pin that failed."""
    done = _read(_finished(result), _report())
    assert done.returncode == 1
    assert done.stderr == ("renovate: failed: the repository's run did not end 'done': "
                           f"{result}\n")


def test_a_pin_that_could_not_be_looked_up_fails_a_run_that_ended_done() -> None:
    """As on a week with no pull request, when no line of the log warns of it: the report alone
    holds it."""
    done = _read(_finished(), _report(FOUND, LOST))
    assert done.returncode == 1
    assert done.stderr == ("renovate: failed: a pin in docker-compose.yml could not be looked up: "
                           "Failed to look up docker package none: no-result\n")


def test_an_update_gitea_refused_fails_a_run_that_ended_done() -> None:
    """Each is named, and the others are not."""
    done = _read(_finished(), _report(FOUND, a="error", b="pr-created", c="error"))
    assert done.returncode == 1
    assert done.stderr == "".join(
        f"renovate: failed: the update on renovate/{name} could not be pushed or opened\n"
        for name in "ac")


@pytest.mark.parametrize(("log", "why"), [
    ([], "the repository's run did not end 'done': its log does not say it ended"),
    ([_report(FOUND)], "the repository's run did not end 'done': its log does not say it ended"),
    ([_finished()], "its log holds 0 reports, not one"),
    ([_finished(), _report()], "it found no pin to look up"),
], ids=["an empty log", "no end", "no report", "no pin"])
def test_a_log_that_does_not_say_the_work_was_done_fails(
        log: list[dict[str, object]], why: str) -> None:
    """A run that says nothing of its work did none, for all this can tell."""
    done = _read(*log)
    assert (done.returncode, done.stderr) == (1, f"renovate: failed: {why}\n")


def test_what_it_prints_can_be_read() -> None:
    """Each record by its level and message, with what else it says of the run; the report's own
    line without what it holds; a line that is no record as it is."""
    done = _read("node: a line of its own", "12", _record("Repository started"),
                 _record("Branch created", branch="renovate/a", commitSha="0cd0ffa4"),
                 _record("Error updating branch", level=40, err={"message": "refusé"}),
                 _report(FOUND))
    assert done.stdout.splitlines() == [
        "node: a line of its own", "12", "INFO: Repository started",
        'INFO: Branch created {"branch": "renovate/a", "commitSha": "0cd0ffa4"}',
        'WARN: Error updating branch {"err": {"message": "refusé"}}', "INFO: Printing report"]


def test_each_line_is_printed_as_it_comes() -> None:
    """So what a run cut off by its time limit had said is in the journal."""
    with subprocess.Popen([sys.executable, "-S", SCRIPT], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
        process.stdin.write(json.dumps(_record("Repository started")) + "\n")
        process.stdin.flush()
        printed, _, _ = select.select([process.stdout], [], [], 5)
        process.stdin.close()
        assert printed, "nothing was printed while its input was still open"
        assert process.stdout.readline() == "INFO: Repository started\n"


def test_the_container_writes_what_this_reads() -> None:
    """Without the two settings Renovate writes its log for a person and no report, and every run
    would fail here."""
    compose = SCRIPT.with_name("docker-compose.yml").read_text(encoding="utf-8")
    assert "\n      LOG_FORMAT: json\n" in compose
    assert "\n      RENOVATE_REPORT_TYPE: logging\n" in compose
