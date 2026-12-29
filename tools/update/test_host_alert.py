"""A failed run of a service on this computer, the weekly update or the workflow audit, told to
the plan tracker (:mod:`tools.update.host_alert`, ruling#4318, ruling#4319): one ``failed`` alert
at a place of the service's own, under the one fixed mark, naming what systemd handed the unit
``OnFailure=`` started, sent from a module that imports the standard library alone (task#2481).
``quill alert`` is stood in for by what :func:`tools.update.host_teller.told` returns or raises
(:mod:`tools.update.stand_in_plan`); how that runs ``quill`` is graded in
``test_host_teller.py``."""
from __future__ import annotations

import json
import subprocess
import sys
from functools import partial

import pytest

from tools.ci.repo_root import REPO
from tools.update import alert, host_alert
from tools.update.stand_in_plan import quill_alert
from tools.update.teller import UPDATE, WORKFLOW_AUDIT, Untaken

#: What systemd hands a unit ``OnFailure=`` started for one that exited 1 (systemd.exec(5)'s
#: example, its unit's name ours).
_FAILED = {
    "MONITOR_SERVICE_RESULT": "exit-code",
    "MONITOR_EXIT_CODE": "exited",
    "MONITOR_EXIT_STATUS": "1",
    "MONITOR_INVOCATION_ID": "cc8fdc149b2b4ca698d4f259f4054236",
    "MONITOR_UNIT": "shekel-update-refresh.service",
}
#: What the plan's answer says, as the stand-in gives it.
_FILED = "filed finding#5101 for 1 thing told at the weekly update on this computer"


#: ``quill alert`` as :func:`tools.update.host_teller.told` returns its answer: each teller and
#: alert kept, answered :data:`_FILED`, or the refusal it is given raised.
_quill = partial(quill_alert, _FILED)


def test_a_failure_is_told_at_its_own_place_under_the_one_mark():
    """Not GitHub's place, whose cards it would otherwise share (ruling#4319); its text the
    unit, its result, how its process ended and the command that prints the run's log."""
    assert host_alert.inputs(UPDATE, _FAILED) == {
        "kind": "failed", "place": "the weekly update on this computer", "marks": ["failed"],
        "title": "The weekly update on this computer failed",
        "body": "A run of the weekly update on this computer failed: "
                "`shekel-update-refresh.service` ended with the result `exit-code`, its process "
                "exited with status 1.\n\n"
                "Its log: `journalctl -o cat _SYSTEMD_INVOCATION_ID="
                "cc8fdc149b2b4ca698d4f259f4054236`"}


def test_each_service_is_told_at_a_place_no_other_teller_names():
    """The workflow audit's failure has its place and title, and no two places of this command's
    or of GitHub's workflows' alert are one (ruling#4319)."""
    told = host_alert.inputs(WORKFLOW_AUDIT, {**_FAILED,
                                              "MONITOR_UNIT": "shekel-workflow-audit.service"})
    assert (told["place"], told["title"]) == ("the workflow audit on this computer",
                                              "The workflow audit on this computer failed")
    assert told["body"].startswith("A run of the workflow audit on this computer failed: "
                                   "`shekel-workflow-audit.service` ended with the result ")
    places = [place for place, _ in [*host_alert.FAILURES.values(), *alert.FAILURES.values()]]
    assert len(places) == len(set(places))


def test_a_unit_whose_process_never_ran_is_told_without_one():
    """systemd sets no exit code where no process of the unit ran: the result alone."""
    handed = {name: value for name, value in _FAILED.items()
              if name not in {"MONITOR_EXIT_CODE", "MONITOR_EXIT_STATUS"}}
    body = host_alert.inputs(UPDATE, {**handed, "MONITOR_SERVICE_RESULT": "resources"})["body"]
    assert "ended with the result `resources`.\n\n" in body
    assert "process" not in body


def test_main_tells_the_plan_and_prints_its_answer(capsys):
    """One alert, what :func:`host_alert.inputs` makes of what systemd set, as the teller the
    command line names; exit 0."""
    sent = []
    quill = _quill(sent)
    assert host_alert.main([WORKFLOW_AUDIT], _FAILED, quill) == 0
    assert sent == [(WORKFLOW_AUDIT, host_alert.inputs(WORKFLOW_AUDIT, _FAILED))]
    assert capsys.readouterr() == (f"update alert: {_FILED}\n", "")


def test_main_tells_through_the_installed_quill_as_the_named_teller(tmp_path, monkeypatch,
                                                                      capsys):
    """Its own way to the plan: ``quill alert``, first on the path, under the teller name the
    command line gives, handed the alert on its standard input."""
    quill = tmp_path / "quill"
    quill.write_text(f'#!/bin/sh\necho "$@" > {tmp_path}/args\ncat > {tmp_path}/inputs\n'
                     f'echo "{_FILED}"\n', encoding="utf-8")
    quill.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert host_alert.main([UPDATE], _FAILED) == 0
    assert (tmp_path / "args").read_text() == f"alert --teller {UPDATE} --inputs-file /dev/stdin\n"
    assert json.loads((tmp_path / "inputs").read_text()) == host_alert.inputs(UPDATE, _FAILED)
    assert capsys.readouterr() == (f"update alert: {_FILED}\n", "")


def test_an_alert_the_plan_took_nothing_of_exits_1_saying_why(capsys):
    """The plan's refusal, or a ``quill alert`` that could not run, quoted."""
    quill = _quill([], Untaken("quill alert exited 1: refused: its title"))
    assert host_alert.main([UPDATE], _FAILED, quill) == 1
    assert capsys.readouterr() == (
        "", "update alert: nothing was told: quill alert exited 1: refused: its title\n")


@pytest.mark.parametrize("unset", ["MONITOR_UNIT", "MONITOR_INVOCATION_ID",
                                   "MONITOR_SERVICE_RESULT"])
def test_with_no_failed_unit_named_nothing_is_told_and_it_exits_2(unset, capsys):
    """Run by hand, from a unit started for more than one, or for a unit that never started and
    never ran before, systemd names no run that failed."""
    sent = []
    quill = _quill(sent)
    handed = {name: value for name, value in _FAILED.items() if name != unset}
    assert host_alert.main([UPDATE], handed, quill) == 2
    assert not sent
    assert capsys.readouterr().err == (
        f"update alert: nothing was told: systemd set no {unset}, which it sets only in a unit "
        "OnFailure= starts for one unit that ran\n")


def test_the_module_runs_with_no_package_installed():
    """Run as its unit runs it, by an interpreter given no installed package (``-S``; ``-E`` so
    no variable of this run's puts one back), the module imports and answers: a failed install
    cannot also stop the alert (task#2481)."""
    done = subprocess.run([sys.executable, "-E", "-S", "-m", host_alert.__name__, "--help"],
                          cwd=REPO, capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout.startswith("usage: python3 -S -m tools.update.host_alert ")


def test_a_teller_it_tells_no_failure_of_is_refused(capsys):
    """Only a service of :data:`host_alert.FAILURES`: a unit naming another tells nothing, so no
    failure is told at a place no test holds apart from the others."""
    sent = []
    quill = _quill(sent)
    with pytest.raises(SystemExit) as ended:
        host_alert.main(["image-scan"], _FAILED, quill)
    assert ended.value.code == 2
    assert not sent
    assert "invalid choice: 'image-scan'" in capsys.readouterr().err
