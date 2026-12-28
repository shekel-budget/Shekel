"""What a deploy finds running before it starts anything: the previous version, which a failure
returns to, and the target itself when the pin names it already (task#6012, its Decision of
2026-12-22 on step#5223).

The pin does not say what production runs.  A refused rollback leaves it at the release that
failed, whose app is stopped, was created and never started, or never replaced the one before.
So the run looks at the app (``runs_healthy``) and says "nothing to do" only of a target that
runs healthy.  It adds a previous version that runs healthy and passes the signature check to
the record, whoever started it, so the automatic rollback is not lost to it.  And a refusal
says when the version it would return to was not running.
"""

from __future__ import annotations

from typing import NamedTuple

import pytest
from tests._empty import EMPTY_LIST

from ._helpers import (
    Command, Machine, Schema, _COMPOSE_FAILS, _HEALTHY, _MIGRATION_BEARING, _NEW, _NEW_SHORT,
    _NO_MIGRATIONS, _OLD, _OLD_SHORT, _UNHEALTHY, _UNSIGNED, _as_read, _image_id, _leave_unsigned,
    _refusal, _said, _verifies,
)
from .test_the_emergency_command import _alerts, _titles

#: An image no reference of the run names.
_ELSEWHERE = _image_id("registry.example/elsewhere@sha256:" + "e" * 64)

#: How a run may find the app when it does not run the version the pin names healthy.
_NOT_RUNNING = {
    "stopped": {"FAKE_FOUND_HEALTH": "unhealthy"},
    "created-and-never-started": {"FAKE_FOUND_HEALTH": "none"},
    "starting": {"FAKE_FOUND_HEALTH": "starting"},
    "no-container": {"FAKE_FOUND_IMAGE_ID": "", "FAKE_FOUND_HEALTH": "missing"},
    "another-version": {"FAKE_FOUND_IMAGE_ID": _ELSEWHERE},
}

#: Each of them, the stub's answers, as a test's ``found``.
_EACH_NOT_RUNNING = pytest.mark.parametrize(
    "found", list(_NOT_RUNNING.values()), ids=list(_NOT_RUNNING))

#: What the pre-flight says of a version the record does not hold.
_NOT_RECORDED = f"{_OLD_SHORT} is NOT in the record of checked versions"

#: What a refusal says of a version that was not running healthy.
_WAS_DOWN = f"{_OLD_SHORT} was NOT running healthy when this run started"


def _checked(stack) -> list[str]:
    """The references the stack's ``cosign`` was asked of, in order.

    Args:
        stack: The stack.

    Returns:
        One reference a call.
    """
    return [call[-1] for call in _verifies(stack.cosign_log)]


class TestAHealthyVersionTheRecordLacksIsAdded:
    """A release that came up after its own deploy had given up on it, started again by hand, or
    one the emergency command left: running healthy, and in no record."""

    @pytest.mark.parametrize("failure", [_UNHEALTHY, _COMPOSE_FAILS],
                             ids=["health-check", "compose"])
    def test_the_next_failure_is_rolled_back_to_it(self, stack, failure):
        """Checked after the target and added before the dump, so the release that then fails is
        rolled back to it by itself, and no command is printed to type."""
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), answers=failure)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert _checked(stack) == [_NEW, _OLD], _said(result, calls)
        assert stack.record == [_OLD], _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert "REFUSING" not in result.stdout, _said(result, calls)
        assert _NOT_RECORDED not in _as_read(result.stdout), _said(result, calls)

    def test_a_dry_run_checks_it_and_adds_nothing(self, stack):
        """It says it would be added, and that a failure would be met as any other."""
        result = stack.run(_NO_MIGRATIONS, command=Command(dry_run=True),
                           machine=Machine(recorded=[]))
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _checked(stack) == [_NEW, _OLD], _said(result, calls)
        assert f"dry-run: would add {_OLD} to the record of checked versions." in (
            _as_read(result.stdout)), _said(result, calls)
        assert _NOT_RECORDED not in _as_read(result.stdout), _said(result, calls)
        assert stack.record == EMPTY_LIST, _said(result, calls)

    def test_a_rollback_adds_the_version_it_leaves(self, stack):
        """``--rollback`` checks the version it leaves, never the one it returns to, which the
        record holds already."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           machine=Machine(recorded=[_OLD]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _checked(stack) == [_NEW], _said(result, calls)
        assert stack.record == [_OLD, _NEW], _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_a_record_that_cannot_be_written_does_not_count_it_in(self, stack):
        """A rollback warns of a record it cannot write and goes on.  The version it leaves is
        then not in the record, so the pre-flight says so and a failure is not rolled back."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        stack.record_file.write_text(f"{_OLD}\n", encoding="utf-8")
        stack.record_file.parent.chmod(0o500)
        try:
            result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                               machine=Machine(recorded=[_OLD]), answers=_UNHEALTHY)
        finally:
            stack.record_file.parent.chmod(0o700)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"WARN: could not add {_NEW}" in result.stdout, _said(result, calls)
        assert "is NOT in the record of checked versions" in _as_read(result.stdout), (
            _said(result, calls))
        assert "REFUSING to roll back." in result.stdout, _said(result, calls)
        assert stack.record == [_OLD], _said(result, calls)

    def test_the_emergency_command_checks_and_adds_nothing(self, stack):
        """It asks no record, so it settles nothing in it."""
        result = stack.run(_NO_MIGRATIONS, command=Command(script=stack.unchecked),
                           machine=Machine(recorded=[]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _checked(stack) == EMPTY_LIST, _said(result, calls)
        assert stack.record == EMPTY_LIST, _said(result, calls)


class TestAVersionThatDoesNotBelongInTheRecordStaysOut:
    """Both things the record says of a version are asked: that it ran healthy here, and that
    its signature passes the check."""

    def test_a_refused_signature_leaves_it_out_and_the_deploy_goes_on(self, stack):
        """cosign's words are printed, the pre-flight says a failure would not be rolled back,
        and the deploy itself is not refused for it."""
        _leave_unsigned(stack)
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), answers=_HEALTHY)
        calls = stack.invocations
        said = _as_read(result.stdout)
        assert result.returncode == 0, _said(result, calls)
        assert f"cosign did not verify it, and said: {_UNSIGNED}" in said, _said(result, calls)
        assert _NOT_RECORDED in said, _said(result, calls)
        assert stack.record == [_NEW], _said(result, calls)

    @_EACH_NOT_RUNNING
    def test_one_not_seen_running_healthy_is_not_checked_or_added(self, stack, found):
        """A version left at the pin by a run that failed passes the check as it did then, and
        did not run: a failure after it is still refused, never re-pinned to it."""
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]),
                           answers={**_UNHEALTHY, **found})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert _checked(stack) == [_NEW], _said(result, calls)
        assert stack.record == EMPTY_LIST, _said(result, calls)
        assert _NOT_RECORDED in _as_read(result.stdout), _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)


class _End(NamedTuple):
    """A failed deploy, and what makes it end where it does.

    Attributes:
        schema: The release's migrations.
        answers: The stub's answers beyond an app that is not healthy.
        recorded: The record of checked versions, as :class:`Machine` takes it.
        entry: The stack's attribute naming the command it is deployed by.
    """

    schema: Schema = _NO_MIGRATIONS
    answers: dict[str, str] | None = None
    recorded: list[str] | None = None
    entry: str = "script"

    def run(self, stack, settings: dict[str, str], found: dict[str, str]):
        """Deploy the release.

        Args:
            stack: The stack.
            settings: The run's settings.
            found: How the run finds the app, as the stub's answers.

        Returns:
            The completed run.
        """
        return stack.run(self.schema, command=Command(script=getattr(stack, self.entry)),
                         machine=Machine(recorded=self.recorded, settings=settings),
                         answers={**_UNHEALTHY, **(self.answers or {}), **found})


#: Each end of a failed deploy that names a way back to the previous version, or that its
#: rollback did not come up: what makes a run end there.
_EACH_END = pytest.mark.parametrize("ends", [
    _End(_MIGRATION_BEARING),
    _End(answers={"FAKE_STAMP_REREAD_RC": "1"}),
    _End(answers={"FAKE_MIGRATE_RUNNING": "true", "FAKE_MIGRATE_STOP_RC": "1"}),
    _End(answers={"FAKE_OLD_LAYOUT_RC": "1"}),
    _End(recorded=[]),
    _End(entry="unchecked"),
], ids=["the-restore", "the-stamp-unread", "the-migrate-container-not-stopped", "the-layout",
        "not-recorded", "the-rollback-unhealthy"])


class TestAWayBackToAVersionThatWasDownSaysSo:
    """Two releases fail one after the other: the second's way back leads to the first, which
    did not run, so its output and its alert say so, and where the way past it is."""

    @_EACH_END
    def test_the_output_and_the_alert_say_it_was_down(self, stack, ends):
        """The version was stopped when the run found it."""
        settings, log = _alerts(stack)
        result = ends.run(stack, settings, {"FAKE_FOUND_HEALTH": "unhealthy"})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        said = _as_read(result.stdout)
        assert said.count(_WAS_DOWN) == 1, _said(result, calls)
        assert "the way back is the one its own run printed, to the version before it: " \
            "journalctl -u shekel-deploy" in said, _said(result, calls)
        if ends.entry == "script":
            assert _WAS_DOWN in _as_read(_refusal(result.stdout)), _said(result, calls)
        assert _WAS_DOWN in log.read_text(encoding="utf-8"), _said(result, calls)

    @_EACH_END
    def test_neither_says_it_of_one_that_ran_healthy(self, stack, ends):
        """The control: production as a deploy usually finds it.  The release itself failed, which
        is asked first: a run that refused to start also exits 1, and sends no alert to read."""
        _leave_unsigned(stack)
        settings, log = _alerts(stack)
        result = ends.run(stack, settings, {})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert f"{_NEW_SHORT} did not report healthy within" in result.stdout, (
            _said(result, calls))
        assert "NOT running healthy" not in result.stdout, _said(result, calls)
        assert "NOT running healthy" not in log.read_text(encoding="utf-8"), (
            _said(result, calls))


class TestNothingToDoIsSaidOnlyOfATargetThatRuns:
    """The pin already the target's: a claim about what production runs, not about the pin."""

    @_EACH_NOT_RUNNING
    @pytest.mark.parametrize("entry", ["script", "unchecked"])
    def test_a_target_that_does_not_run_is_not_nothing_to_do(self, stack, entry, found):
        """In the record or not asked of it, as after a refused rollback: exit 1, alerting, with
        what was found and where the ways out were printed, and nothing started."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        settings, log = _alerts(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(script=getattr(stack, entry)),
                           machine=Machine(recorded=[_NEW], settings=settings), answers=found)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert "nothing to do" not in result.stdout, _said(result, calls)
        said = _as_read(result.stdout)
        found_so = (f"and its health is '{found['FAKE_FOUND_HEALTH']}'."
                    if "FAKE_FOUND_IMAGE_ID" not in found
                    else f"probe-app runs the image {found['FAKE_FOUND_IMAGE_ID'] or '(none'}")
        assert found_so in said, _said(result, calls)
        assert "journalctl -u shekel-deploy" in said, _said(result, calls)
        assert not [call for call in calls if call.startswith("compose")], _said(result, calls)
        assert _titles(log) == ["Shekel deploy did nothing, target NOT running"], (
            _said(result, calls))

    def test_the_migrate_container_is_not_asked_of(self, stack):
        """It exited once its deploy was done and may have been removed since, which says
        nothing of what runs: the app runs the target healthy, so there is nothing to do, and
        the record gains it."""
        stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(recorded=[]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert not [call for call in calls if call.startswith("inspect")
                    and call.endswith("probe-migrate")], _said(result, calls)
        assert stack.record == [_NEW], _said(result, calls)
