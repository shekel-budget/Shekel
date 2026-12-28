"""Root's record of checked versions (step#5223, task#5298, ruling#5291): a version that passed
the signature check here and then ran healthy is added, and a rollback, by hand or automatic,
returns only to a version the record holds.  The emergency command adds nothing and consults
nothing.

A rollback checks no signature, since after a move the check refuses every image signed
before it: the record is what stands in its place, so a session tricked into a rollback can
run only a version this machine has checked, never any image its daemon holds.
"""

from __future__ import annotations

import pytest
from tests._empty import EMPTY_LIST

from ._helpers import (
    Command, Machine, _COMPOSE_FAILS, _HEALTHY, _NEW, _NO_MIGRATIONS, _OLD, _UNHEALTHY, _as_read,
    _image_id, _install_cosign, _leave_unsigned, _refusal, _said, _verifies,
)


#: A version the record held before each run here, which no run touches.
_EARLIER = f"registry.example/earlier-home/shekel@sha256:{'c' * 64}"


#: The emergency command's rollback to the previous version, as a refusal prints it to be typed.
_EMERGENCY_ROLLBACK = f"sudo shekel-deploy-unchecked --rollback {_OLD}"


class TestACheckedVersionThatRanHealthyIsAdded:
    """A deploy that checks adds its target once both containers run it healthy."""

    def test_a_healthy_deploy_adds_its_target_after_the_lines_before(self, stack):
        """The record keeps what it held, in order, and gains the target's whole reference."""
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[_EARLIER, _OLD]),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.record == [_EARLIER, _OLD, _NEW], _said(result, calls)
        assert f"added to the record of checked versions: {_NEW}" in result.stdout, (
            _said(result, calls))
        assert oct(stack.record_file.stat().st_mode & 0o777) == "0o644", _said(result, calls)

    def test_a_version_the_record_holds_is_not_added_twice(self, stack):
        """Deployed again, it stays one line."""
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[_NEW, _OLD]),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.record == [_NEW, _OLD], _said(result, calls)

    @pytest.mark.parametrize("failure", [
        {"answers": _UNHEALTHY},
        {"answers": _COMPOSE_FAILS},
        {"answers": {**_HEALTHY, "FAKE_CONTAINER_IMAGE_ID": _image_id(_EARLIER)}},
        {"answers": _HEALTHY, "command": Command(dry_run=True)},
    ], ids=["unhealthy", "compose", "another-image", "dry-run"])
    def test_a_run_that_did_not_end_healthy_adds_nothing(self, stack, failure):
        """A failed deploy, one whose containers run another image, and a dry run."""
        result = stack.run(_NO_MIGRATIONS, **failure)
        calls = stack.invocations
        assert stack.record == [_OLD], _said(result, calls)
        assert "added to the record" not in result.stdout, _said(result, calls)

    def test_the_emergency_command_adds_nothing(self, stack):
        """Its target was not checked, so a healthy deploy of it leaves the record as it was."""
        result = stack.run(_NO_MIGRATIONS, command=Command(script=stack.unchecked),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert stack.record == [_OLD], _said(result, calls)

    def test_a_record_folder_it_cannot_write_is_refused_before_anything(self, stack):
        """A deploy that would add to the record and could not: refused before docker."""
        stack.record_file.write_text(f"{_OLD}\n", encoding="utf-8")
        stack.record_file.parent.chmod(0o500)
        try:
            result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        finally:
            stack.record_file.parent.chmod(0o700)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert "the folder of the record of checked versions, is not writable" in _as_read(
            result.stderr), _said(result, calls)
        assert calls == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)


class TestTheVersionRunningIsAddedOnceChecked:
    """Production's version at the install: running at the pin and not yet in the record, a
    deploy whose target it is checks it and adds it, and reports nothing else to do."""

    def test_it_is_checked_then_added(self, stack):
        """One cosign call, of the pin; the record gains it; no dump, no rewrite."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert [call[-1] for call in _verifies(stack.cosign_log)] == [_NEW], (
            _said(result, calls))
        assert stack.record == [_NEW], _said(result, calls)
        assert "already at target; nothing to do." in result.stdout, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)

    @pytest.mark.parametrize("case, status", [
        ({"answers": {"FAKE_HEALTH": "none"}}, 1),
        ({"answers": {**_HEALTHY, "FAKE_CONTAINER_IMAGE_ID": _image_id(_EARLIER)}}, 1),
        ({"answers": _HEALTHY, "command": Command(dry_run=True)}, 0),
    ], ids=["no-health-check", "another-image", "dry-run"])
    def test_it_is_not_added_unless_seen_running_healthy(self, stack, case, status):
        """No health to pass or containers on another image, neither of which is the target
        running; or a dry run: not added."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), **case)
        calls = stack.invocations
        assert result.returncode == status, _said(result, calls)
        assert stack.record == EMPTY_LIST, _said(result, calls)

    def test_a_refused_signature_adds_nothing(self, stack):
        """The check refuses it: the run ends refused, and the record stays empty."""
        _install_cosign(stack, refusal="Error: no matching signatures")
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"cosign verify FAILED for {_NEW}" in result.stderr, _said(result, calls)
        assert stack.record == EMPTY_LIST, _said(result, calls)


class TestARollbackByHandTakesOnlyARecordedVersion:
    """``--rollback`` to an image the daemon holds and the record does not: refused before
    anything is touched, naming the emergency command, which takes it."""

    def test_a_held_image_the_record_does_not_hold_is_refused(self, stack):
        """No docker call past ``info``, no cosign call, no dump, the pin as it was."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           machine=Machine(recorded=[_NEW]), answers=_HEALTHY)
        calls = stack.invocations
        said = _as_read(result.stderr)
        assert result.returncode == 1, _said(result, calls)
        assert f"{_OLD} is not in the record of versions that passed the signature check" in (
            said), _said(result, calls)
        assert _EMERGENCY_ROLLBACK in said, _said(result, calls)
        assert calls == ["info"], _said(result, calls)
        assert _verifies(stack.cosign_log) == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)

    def test_a_reference_the_record_holds_only_inside_a_line_is_refused(self, stack):
        """A recorded line's tail is a whole reference at another address, which the daemon
        holds: refused, since the record is matched a whole line at a time."""
        tail = _OLD.split("/", 1)[1]
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=tail),
                           machine=Machine(recorded=[_NEW, _OLD], held=[_NEW, tail]),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"{tail} is not in the record of versions" in _as_read(result.stderr), (
            _said(result, calls))
        assert stack.pin == _NEW, _said(result, calls)

    def test_the_emergency_command_returns_to_it(self, stack):
        """The same image through the emergency command: no cosign call, back to it."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS,
                           command=Command(script=stack.unchecked, returning_to=_OLD),
                           machine=Machine(recorded=[_NEW]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _verifies(stack.cosign_log) == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.record == [_NEW], _said(result, calls)

    def test_a_recorded_version_is_returned_to_and_not_added_again(self, stack):
        """The control: in the record, the rollback runs, and the record is unchanged."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           machine=Machine(recorded=[_OLD, _NEW]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.record == [_OLD, _NEW], _said(result, calls)


class TestTheAutomaticRollbackTakesOnlyARecordedVersion:
    """A deploy whose previous pin the record does not hold says so in its pre-flight, and a
    failure is refused rather than re-pinned (step#5223).  The version is one CI never signed,
    so the pre-flight's own check of it does not add it."""

    def test_the_dry_run_says_a_failure_would_not_be_rolled_back(self, stack):
        """Before anything is written."""
        _leave_unsigned(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(dry_run=True),
                           machine=Machine(recorded=[]))
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert "is NOT in the record of checked versions" in _as_read(result.stdout), (
            _said(result, calls))
        assert "a failure is NOT rolled back by re-pinning it" in _as_read(result.stdout), (
            _said(result, calls))

    @pytest.mark.parametrize("failure", [_UNHEALTHY, _COMPOSE_FAILS],
                             ids=["health-check", "compose"])
    def test_a_failure_is_refused_naming_the_emergency_rollback(self, stack, failure):
        """The pin stays at the target, one ``up``, the failed app stopped, the logs saved,
        and the way back is the emergency command's rollback."""
        _leave_unsigned(stack)
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), answers=failure)
        calls = stack.invocations
        refusal = _as_read(_refusal(result.stdout + result.stderr))
        assert result.returncode == 1, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert len([call for call in calls if call.startswith("compose up")]) == 1, (
            _said(result, calls))
        assert "stop probe-app" in calls, _said(result, calls)
        assert "is not in the record of versions that passed the signature check" in (
            refusal), _said(result, calls)
        assert _EMERGENCY_ROLLBACK in refusal, _said(result, calls)
        assert sorted(stack.backup_dir.glob("*.failed-container.log")), _said(result, calls)

    def test_the_printed_rollback_returns_to_the_previous_image(self, stack):
        """The refused deploy's printed command, run as printed, goes back."""
        _leave_unsigned(stack)
        refused = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), answers=_UNHEALTHY)
        lines = [line.removeprefix("[shekel-deploy]").strip()
                 for line in refused.stdout.splitlines() if " --rollback " in line]
        assert lines == [_EMERGENCY_ROLLBACK], (
            _said(refused, stack.invocations))
        stack.log.write_text("", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS,
                           command=Command(script=stack.unchecked, returning_to=_OLD,
                                           args=["--rollback", _OLD]),
                           machine=Machine(recorded=[]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_the_emergency_command_re_pins_it(self, stack):
        """It consults no record: its failure re-pins the previous pin as the deploy's did."""
        result = stack.run(_NO_MIGRATIONS, command=Command(script=stack.unchecked),
                           machine=Machine(recorded=[]), answers=_UNHEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"rolling back to {_OLD} ..." in result.stdout, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
