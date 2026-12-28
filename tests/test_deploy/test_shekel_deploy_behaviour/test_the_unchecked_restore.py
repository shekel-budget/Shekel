"""The way back to a version root's record does not hold, once a failed release has committed its
migrations (step#5223, its Decision of 2026-12-22): ``shekel-restore-unchecked.sh``, the restore
consulting no record.

The emergency command leaves such a version running, one CI never signed here, and a failed
deploy that was not rolled back leaves one at the pin.  The version cannot run on the database a
later release migrated, so no rollback returns to it, and ``shekel-restore`` returns only to a
version the record holds.  Each refusal here is therefore run as it is printed: the command it
names must return production to the version before, whichever command met the failure.
"""

from __future__ import annotations

import os
import shlex

import pytest

from tests._empty import EMPTY_LIST
from tests._repo_root import REPO_ROOT

from ._helpers import (
    Command, Machine, _COMPOSE_FAILS, _HEALTHY, _MIGRATION_BEARING, _NEW, _NEW_SHORT,
    _NO_MIGRATIONS, _OLD, _OLD_DIGEST, _UNHEALTHY, _as_read, _leave_unsigned, _refusal, _said,
    _verifies,
)
from .test_the_emergency_command import _alerts, _titles
from .test_the_restore import (
    _AFTER_THE_FAILURE, _changed_nothing, _dump, _restore,
)

#: The unchecked restore as it is typed in production.
_UNCHECKED_RESTORE = "sudo shekel-restore-unchecked"

#: The two commands a release may fail under, by the stack's attribute naming each one's entry.
_EITHER_DEPLOY = pytest.mark.parametrize(
    "entry", ["script", "unchecked"], ids=["the-deploy", "the-emergency-command"])


def _printed(result, command: str) -> list[str]:
    """The one line of *result*'s output that is *command*, as it is typed.

    Args:
        result: A completed run.
        command: The command, its ``sudo`` first.

    Returns:
        The line's words, the command's own among them.
    """
    lines = [line.removeprefix("[shekel-deploy]").strip()
             for line in (result.stdout + result.stderr).splitlines()]
    named = [line for line in lines if line.startswith(f"{command} ")]
    assert len(named) == 1, f"{named}\n{result.stdout}\n{result.stderr}"
    return shlex.split(named[0])


class TestTheRefusalPastAMigrationNamesACommandThatRuns:
    """The version before is not in the record, and the release that failed committed its
    migrations: the way back is the unchecked restore, from either deploy."""

    @_EITHER_DEPLOY
    @pytest.mark.parametrize("failure", [_UNHEALTHY, _COMPOSE_FAILS],
                             ids=["health-check", "compose"])
    def test_the_printed_restore_returns_to_the_version_before(self, stack, entry, failure):
        """Run as printed, with the dump the deploy took: back on it, the record as it was."""
        _leave_unsigned(stack)
        failed = stack.run(_MIGRATION_BEARING, command=Command(script=getattr(stack, entry)),
                           machine=Machine(recorded=[]), answers=failure)
        assert failed.returncode == 1, _said(failed, stack.invocations)
        assert stack.pin == _NEW, _said(failed, stack.invocations)
        assert " --rollback " not in _refusal(failed.stdout), _said(failed, stack.invocations)
        *_, version, dump = _printed(failed, _UNCHECKED_RESTORE)
        assert (version, dump) == (_OLD, str(stack.dumps[0])), _said(failed, stack.invocations)
        result = stack.run(_AFTER_THE_FAILURE,
                           command=Command(script=stack.restore_unchecked, returning_to=version,
                                           args=[version, dump]), machine=Machine(recorded=[]),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert "restored PGDMP-FAKE|0001|payload|ENDOFARCHIVE" in calls, _said(result, calls)
        assert stack.record == EMPTY_LIST, _said(result, calls)

    @_EITHER_DEPLOY
    def test_the_alert_names_the_same_command(self, stack, entry):
        """The alert reaches the operator first, away from the terminal."""
        _leave_unsigned(stack)
        settings, log = _alerts(stack)
        failed = stack.run(_MIGRATION_BEARING, command=Command(script=getattr(stack, entry)),
                           machine=Machine(recorded=[], settings=settings), answers=_UNHEALTHY)
        assert f"{_UNCHECKED_RESTORE} {_OLD} '{stack.dumps[0]}'" in log.read_text(
            encoding="utf-8"), _said(failed, stack.invocations)

    def test_the_version_the_record_holds_gets_the_restore_that_asks_it(self, stack):
        """The control: recorded, the deploy's refusal names ``shekel-restore``."""
        failed = stack.run(_MIGRATION_BEARING, answers=_UNHEALTHY)
        assert _printed(failed, "sudo shekel-restore")[2] == _OLD, (
            _said(failed, stack.invocations))
        assert _UNCHECKED_RESTORE not in failed.stdout, _said(failed, stack.invocations)


class TestAStampNotReadAtTheFailure:
    """The stamp cannot be read, or is not final, so the refusal names a rollback, whose
    pre-flight asks it; from an unrecorded version that is the emergency command's, which names
    the unchecked restore when the version cannot run on the database."""

    @pytest.mark.parametrize("failure", [
        {"FAKE_STAMP_REREAD_RC": "1"},
        {"FAKE_MIGRATE_RUNNING": "true", "FAKE_MIGRATE_STOP_RC": "1"},
    ], ids=["the-stamp-unread", "the-migrate-container-not-stopped"])
    def test_the_printed_commands_lead_back(self, stack, failure):
        """The deploy names the emergency rollback; that refuses, naming the restore."""
        _leave_unsigned(stack)
        failed = stack.run(_MIGRATION_BEARING, machine=Machine(recorded=[]),
                           answers={**_UNHEALTHY, **failure})
        assert failed.returncode == 1, _said(failed, stack.invocations)
        assert _printed(failed, "sudo shekel-deploy-unchecked") == [
            "sudo", "shekel-deploy-unchecked", "--rollback", _OLD], (
                _said(failed, stack.invocations))
        refused = stack.run(_AFTER_THE_FAILURE,
                            command=Command(script=stack.unchecked, returning_to=_OLD),
                            machine=Machine(recorded=[]))
        assert refused.returncode == 1, _said(refused, stack.invocations)
        assert _printed(refused, _UNCHECKED_RESTORE)[2] == _OLD, (
            _said(refused, stack.invocations))
        assert stack.pin == _NEW, _said(refused, stack.invocations)


class TestThePreFlightThatRefusesTheStampNamesTheRestore:
    """A target that cannot resolve the stamp: the restore that takes it, by the record."""

    @pytest.mark.parametrize("entry, recorded, command", [
        ("script", [_NEW, _OLD], "sudo shekel-restore"),
        ("unchecked", [_NEW], _UNCHECKED_RESTORE),
        ("unchecked", [_NEW, _OLD], _UNCHECKED_RESTORE),
    ], ids=["the-deploy", "the-emergency-command", "the-emergency-command-asks-no-record"])
    def test_a_rollback(self, stack, entry, recorded, command):
        """The command, the target and the folder of dumps, with nothing changed."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_AFTER_THE_FAILURE,
                           command=Command(script=getattr(stack, entry), returning_to=_OLD),
                           machine=Machine(recorded=recorded))
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert _printed(result, command)[2:] == [_OLD, f"{stack.backup_dir}/<dump>"], (
            _said(result, calls))
        assert stack.pin == _NEW, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)

    def test_an_older_digest_the_record_does_not_hold(self, stack):
        """A plain deploy of it: checked, but never seen running here, so not in the record."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_AFTER_THE_FAILURE, command=Command(target=_OLD_DIGEST),
                           machine=Machine(recorded=[_NEW]))
        assert result.returncode == 1, _said(result, stack.invocations)
        assert _printed(result, _UNCHECKED_RESTORE)[2].endswith(f"@{_OLD_DIGEST}"), (
            _said(result, stack.invocations))


class TestTheUncheckedRestore:
    """The restore, every step but the record's, and it says so."""

    def test_it_says_so_first_and_in_its_alert(self, stack):
        """Its first line and its alert's title say UNCHECKED; no cosign call; the record is
        left as it was."""
        settings, log = _alerts(stack)
        result = _restore(stack, _dump(stack), script=stack.restore_unchecked,
                          machine=Machine(recorded=[_NEW], settings=settings))
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert result.stdout.startswith(
            "[shekel-deploy] UNCHECKED: shekel-restore-unchecked.sh, the emergency restore, "), (
                _said(result, calls))
        assert _titles(log) == ["Shekel restored UNCHECKED"], _said(result, calls)
        assert _verifies(stack.cosign_log) == EMPTY_LIST, _said(result, calls)
        assert stack.record == [_NEW], _said(result, calls)

    @pytest.mark.parametrize("where, given, why", [
        (lambda stack: _dump(stack, folder=stack.root / "elsewhere"), {}, "is not in"),
        (lambda stack: _dump(stack, whole=False), {}, "does not decode end to end"),
        (lambda stack: _dump(stack, stamp="0003"), {}, "cannot resolve the revision"),
        (_dump, {"machine": Machine(held=[_NEW], recorded=[_NEW])}, f"holds no image {_OLD}"),
        (_dump, {"answers": {"FAKE_NEW_LAYOUT_RC": "1"}},
         "cannot run under the compose files in place"),
    ], ids=["another-folder", "cut-short", "the-stamp", "not-held", "the-layout"])
    def test_it_keeps_every_other_refusal(self, stack, where, given, why):
        """What the restore asks beside the record, it asks too, before anything is changed."""
        result = _restore(stack, where(stack), script=stack.restore_unchecked,
                          **{"machine": Machine(recorded=[_NEW]), **given})
        _changed_nothing(stack, result)
        assert why in _as_read(result.stderr), _said(result, stack.invocations)

    def test_the_restore_s_refusal_of_an_unrecorded_version_names_it(self, stack):
        """``shekel-restore`` still refuses, and names this command with what it was given."""
        dump = _dump(stack)
        result = _restore(stack, dump, machine=Machine(recorded=[_NEW]))
        _changed_nothing(stack, result)
        assert _printed(result, _UNCHECKED_RESTORE)[2:] == [_OLD, str(dump)], (
            _said(result, stack.invocations))


def test_a_failure_that_migrated_nothing_still_gets_the_rollback(stack):
    """The version before runs on the database as it stands, so nothing is restored: the
    emergency command's rollback, and no restore named."""
    _leave_unsigned(stack)
    failed = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), answers=_UNHEALTHY)
    assert _printed(failed, "sudo shekel-deploy-unchecked")[2:] == ["--rollback", _OLD], (
        _said(failed, stack.invocations))
    assert "shekel-restore" not in failed.stdout, _said(failed, stack.invocations)
    assert _NEW_SHORT in failed.stdout, _said(failed, stack.invocations)


def test_the_repository_holds_the_entry_as_a_link_to_the_deploy():
    """``deploy/shekel-restore-unchecked.sh`` is a relative link to ``shekel-deploy.sh``."""
    entry = REPO_ROOT / "deploy" / "shekel-restore-unchecked.sh"
    assert entry.is_symlink(), f"{entry} is not a link"
    assert os.readlink(entry) == "shekel-deploy.sh", os.readlink(entry)
