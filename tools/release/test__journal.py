"""A unit a timer starts, as a release reads its runs from this host's journal
(:mod:`tools.release._journal`): the journal's answer read as data, a record not as PID 1 writes
it refused whole; the read PID 1's own records of the unit's start jobs; and a run that never
started, a unit it requires having failed, read as failed with no invocation of its own."""
from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from tools.release import _journal
from tools.release._journal import DONE, LINES, Ran, Scheduled, command, read
from tools.release._model import ReleaseError
from tools.release.conftest import answering, never_started, unit_ended

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)
#: A unit no other test reads, whose window is a day.
NIGHTLY = Scheduled("nightly job", "nightly.service", "nightly.timer", timedelta(days=1))


def _ago(**delta) -> datetime:
    """The instant ``delta`` before :data:`NOW`."""
    return NOW - timedelta(**delta)


@pytest.mark.parametrize("line", ["not json", "[1, 2]", '"a string"'])
def test_a_line_that_is_no_json_record_is_refused(line):
    """journalctl writes one JSON object a line; anything else is no answer to read."""
    with pytest.raises(ReleaseError, match="no JSON record"):
        read(NIGHTLY, NOW, lambda unit: line + "\n")


@pytest.mark.parametrize(("field", "value"), [
    ("__REALTIME_TIMESTAMP", None), ("__REALTIME_TIMESTAMP", "-5"),
    ("__REALTIME_TIMESTAMP", ["1", "2"]), ("JOB_RESULT", "Done"), ("JOB_RESULT", ""),
    ("JOB_RESULT", [104, 105]), ("INVOCATION_ID", None), ("INVOCATION_ID", "ab"),
    ("INVOCATION_ID", "`@someone`" + "0" * 22),
])
def test_a_run_s_record_not_as_pid_1_writes_it_is_refused_whole(field, value):
    """A field missing, repeated (journalctl writes a list), binary (a list of bytes) or not
    of its shape: the release is judged on nothing rather than on a guess, and nothing it
    held is printed into a refusal unchecked."""
    record = unit_ended(NIGHTLY.unit, _ago(hours=1))
    if value is None:
        del record[field]
    else:
        record[field] = value
    with pytest.raises(ReleaseError, match=f"holds {field} as "):
        read(NIGHTLY, NOW, answering(unit_ended(NIGHTLY.unit, _ago(days=1), invocation=2),
                                     record))


@pytest.mark.parametrize("value", ["", None])
def test_a_done_run_naming_no_invocation_is_refused_whole(value):
    """PID 1 names every run that started, and only a run that started is done: a done run's
    end with its invocation id empty or missing is no record PID 1 writes."""
    record = unit_ended(NIGHTLY.unit, _ago(hours=1))
    if value is None:
        del record["INVOCATION_ID"]
    else:
        record["INVOCATION_ID"] = value
    with pytest.raises(ReleaseError, match="holds INVOCATION_ID as "):
        read(NIGHTLY, NOW, answering(record))


def test_a_run_that_never_started_is_failed_and_its_refusal_names_pid_1_s_lines_up_to_it():
    """A unit it requires failed an hour and 7 microseconds ago: PID 1's two ends of its start
    job, each dependency and naming no invocation, are a failed run with none, and the
    refusal shows PID 1's lines up to the whole second after, where the unit that failed is."""
    at = _ago(hours=1) + timedelta(microseconds=7)
    judged = read(NIGHTLY, NOW, answering(*never_started(NIGHTLY.unit, at)))
    assert judged.newest == Ran(at, "dependency", None)
    assert judged.refusals == (
        "the newest nightly job, ended 2026-11-13 11:00 UTC, dependency before it started: "
        f"`journalctl _PID=1 --until=@1794567601 --lines={LINES}` names the unit it needs that "
        "failed, and once that is fixed `sudo systemctl start nightly.service` starts one",)


def test_a_run_that_never_started_on_a_whole_second_shows_lines_up_to_that_second():
    """Ended on a whole second, the lines shown end at that second, not the one after."""
    judged = read(NIGHTLY, NOW, answering(*never_started(NIGHTLY.unit, _ago(hours=1))))
    assert "--until=@1794567600 " in judged.refusals[0]


def test_a_run_that_never_started_refuses_though_the_run_before_it_was_done():
    """Last night's run was done; tonight's never started: the newest is judged, and fails."""
    judged = read(NIGHTLY, NOW, answering(unit_ended(NIGHTLY.unit, _ago(days=1)),
                                          *never_started(NIGHTLY.unit, _ago(hours=1))))
    assert (judged.newest.result, len(judged.refusals)) == ("dependency", 1)


def test_a_run_done_is_read_with_its_invocation():
    """A run that started and exited 0 names its invocation, and refuses nothing."""
    judged = read(NIGHTLY, NOW, answering(unit_ended(NIGHTLY.unit, _ago(hours=1),
                                                     invocation=9)))
    assert judged.newest == Ran(_ago(hours=1), DONE, f"{9:032x}") and not judged.refusals


def test_only_the_unit_asked_for_is_read():
    """The journal is asked for the scheduled unit's runs alone."""
    asked = []
    read(NIGHTLY, NOW, lambda unit: asked.append(unit) or "")
    assert asked == [NIGHTLY.unit]


def test_the_read_names_pid_1_the_unit_and_its_start_jobs_as_json():
    """The matches that make a record PID 1's own, of this unit's runs: ``_PID`` is the field
    journald adds itself, so no other process's line passes for a run."""
    read_ = command(NIGHTLY.unit)
    assert read_[0] == "journalctl"
    assert {"--output=json", "--no-pager", "_PID=1", f"UNIT={NIGHTLY.unit}",
            "JOB_TYPE=start"} == set(read_[1:])


def test_the_journal_is_journalctl_s_answer_to_the_read(monkeypatch):
    """The command line's reader runs :func:`command` and fails on journalctl's failure."""
    seen = {}

    def ran(argv, **options):
        seen.update(argv=argv, **options)
        return subprocess.CompletedProcess(argv, 0, stdout="answer\n", stderr="")

    monkeypatch.setattr(_journal.subprocess, "run", ran)
    assert _journal.journal(NIGHTLY.unit) == "answer\n"
    assert seen == {"argv": command(NIGHTLY.unit), "capture_output": True, "text": True,
                    "check": True}
