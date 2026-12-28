"""A deploy stopped once its pin is written is met as any failed release is (step#5603's Decisions
of 2026-12-23, ``meet_failure`` in ``deploy/_shekel_deploy_run.sh``): from just before the pin's
write until the app is seen healthy, whatever ends the run, the script's exit trap stops what the
release left running, reads the stamp, and re-pins the previous version or refuses, and alerts.

Each stop is a signal to the run and to every program it started, as stopping its unit is, at a
call the stub ``docker`` holds open for it: while the release's ``up`` makes the database's
container again, while its migrate container runs, or while its health is waited for.  Each is made
of a deploy that moves the database to another PostgreSQL major too.
"""

from __future__ import annotations

import subprocess

import pytest

from ._helpers import (
    Command, Machine, Schema, _HEALTHY, _MIGRATION_BEARING, _NEW, _NEW_SHORT, _NO_MIGRATIONS, _OLD,
    _OLD_SHORT, _as_read, _image_id, _refusal, _said, _stopped_while_it_stalls,
)
from .test_the_emergency_command import _alerts, _titles
from .test_the_major_move import (
    _TO_19, _app_stopped, _clusters, _is_as_it_was, _says_the_files_stay, _server,
)

#: A deploy that leaves the database on its major, and one that moves it: what the files pin, and
#: the major the server runs once that is done.
_EITHER_DEPLOY = pytest.mark.parametrize("files, major", [({}, "18"), (_TO_19, "19")],
                                         ids=["same-major", "moves-the-database"])

#: The database's container is down, to be made again; nothing else has been started, so the app's
#: is the previous version's.
_WITH_NO_DATABASE = {
    "FAKE_UP_STALLS": "database", "FAKE_CONTAINER_IMAGE_ID": _image_id(_OLD)}

#: The release's migrate container runs its deploy.
_WHILE_IT_MIGRATES = {"FAKE_UP_STALLS": "migrating", "FAKE_MIGRATE_RUNNING": "true"}

#: The release's app has started and has not reported healthy.
_WHILE_IT_IS_WAITED_FOR = {"FAKE_HEALTH_STALLS": "1"}

#: What the run says of a stop, as its reason.
_STOPPED = f"this run stopped (exit 143) before {_NEW_SHORT} was seen healthy."

#: The re-pin's ``up``, the second of the app's: a call that takes a second.
_DURING_THE_RE_PIN = {"FAKE_PAUSES": "compose up -d --pull never app", "FAKE_PAUSES_ON": "2"}


def _stopped(stack, schema: Schema, answers: dict[str, str],
             **run) -> subprocess.CompletedProcess:
    """A deploy stopped where *answers* stalls it, of a release the machine can run healthy.

    Args:
        stack: The stack.
        schema: The release's migrations.
        answers: The stubs' answers: where it stalls, and the major the files pin.
        **run: The rest, as :func:`_stopped_while_it_stalls` takes it.

    Returns:
        The run, ended.
    """
    return _stopped_while_it_stalls(stack, schema, answers={**_HEALTHY, **answers}, **run)


def _ups(stack) -> list[str]:
    """Each ``docker compose up`` of the app.

    Args:
        stack: The stack.

    Returns:
        The calls, in order.
    """
    return [call for call in stack.invocations
            if call.startswith("compose up") and call.endswith(" app")]


def _is_rolled_back(stack, result, alerts, *, major: str,
                    ended: tuple[int, str] = (143, _STOPPED)) -> None:
    """The previous version runs healthy at the pin, on the database's *major*, and the output and
    the one alert say why.

    Args:
        stack: The stack.
        result: The run.
        alerts: The log of its alerts.
        major: The major the server is to run.
        ended: The status the run ends with, and the reason given.
    """
    status, why = ended
    said = _said(result, stack.invocations)
    assert result.returncode == status, said
    assert stack.pin == _OLD, said
    assert _clusters(stack) == [major] and _server(stack) == [major, "running"], said
    assert not _app_stopped(stack), said
    assert len(_ups(stack)) == 2, said
    assert f"rollback healthy. Failed target: {_NEW}" in result.stdout, said
    assert _titles(alerts) == ["Shekel deploy FAILED, rolled back"], said
    assert f"{why} Reverted to {_OLD_SHORT}." in alerts.read_text(encoding="utf-8"), said
    if major == "19":
        _says_the_files_stay(result, said)


class TestAStoppedReleaseIsRolledBack:
    """The previous version can run on the database as the stop left it."""

    @_EITHER_DEPLOY
    @pytest.mark.parametrize("stop", [
        _WITH_NO_DATABASE, _WHILE_IT_MIGRATES, _WHILE_IT_IS_WAITED_FOR,
    ], ids=["with-no-database", "while-it-migrates", "while-it-is-waited-for"])
    def test_the_previous_version_runs_again(self, stack, stop, files, major):
        """And the run ends with the stop's own status."""
        settings, alerts = _alerts(stack)
        result = _stopped(stack, _NO_MIGRATIONS, {**stop, **files},
                          machine=Machine(settings=settings))
        _is_rolled_back(stack, result, alerts, major=major)

    def test_a_deploy_still_migrating_is_stopped_before_the_stamp_is_read(self, stack):
        """The stop ends the ``up`` alone: docker goes on with the container it had started."""
        result = _stopped(stack, _NO_MIGRATIONS, _WHILE_IT_MIGRATES)
        calls = stack.invocations
        said = _said(result, calls)
        last_read = max(at for at, call in enumerate(calls) if "alembic_version" in call)
        assert "stop probe-migrate" in calls[:last_read], said

    def test_the_database_is_started_only_where_it_is_down(self, stack):
        """Alone, before its stamp is read, and never when it answers."""
        only = "compose up -d --pull never db"
        _stopped(stack, _NO_MIGRATIONS, _WHILE_IT_IS_WAITED_FOR)
        assert only not in stack.invocations, stack.invocations
        stack.log.write_text("", encoding="utf-8")
        result = _stopped(stack, _NO_MIGRATIONS, _WITH_NO_DATABASE)
        calls = stack.invocations
        said = _said(result, calls)
        last_read = max(at for at, call in enumerate(calls) if "alembic_version" in call)
        assert only in calls[:last_read], said

    def test_a_move_at_the_version_already_at_the_pin(self, stack):
        """The files alone went back a major: the target is the previous version too."""
        settings, alerts = _alerts(stack)
        result = _stopped_while_it_stalls(stack, _NO_MIGRATIONS,
                                          command=Command(returning_to=_OLD),
                                          machine=Machine(settings=settings),
                                          answers={**_HEALTHY, "FAKE_PINNED_MAJOR": "18",
                                                   "FAKE_SERVER_MAJOR": "19",
                                                   "FAKE_HEALTH_STALLS": "1"})
        said = _said(result, stack.invocations)
        assert result.returncode == 143 and stack.pin == _OLD, said
        assert _server(stack) == ["18", "running"] and not _app_stopped(stack), said
        assert _titles(alerts) == ["Shekel deploy FAILED, rolled back"], said


class TestAStoppedReleaseThatCannotGoBackIsRefused:
    """As any failed release that cannot: the pin stays, and the ways out are named."""

    @_EITHER_DEPLOY
    @pytest.mark.parametrize("stop", [_WHILE_IT_MIGRATES, _WHILE_IT_IS_WAITED_FOR],
                             ids=["while-it-migrates", "while-it-is-waited-for"])
    def test_its_migrations_had_committed(self, stack, stop, files, major):
        """The failed app is stopped, and to start it again is the first way out."""
        settings, alerts = _alerts(stack)
        result = _stopped(stack, _MIGRATION_BEARING, {**stop, **files},
                          machine=Machine(settings=settings))
        said = _said(result, stack.invocations)
        assert result.returncode == 143 and stack.pin == _NEW, said
        assert _server(stack) == [major, "running"] and _app_stopped(stack), said
        assert len(_ups(stack)) == 1, said
        refusal = _as_read(_refusal(result.stdout))
        start_again = f"cd {stack.shekel_dir} && sudo docker compose up -d app"
        assert refusal.startswith(_STOPPED), said
        assert "If this run was only stopped, or the log shows a failure" in refusal, said
        assert f"sudo shekel-restore {_OLD} '{stack.dumps[0]}'" in refusal, said
        assert _titles(alerts) == ["Shekel deploy FAILED, rollback REFUSED"], said
        alert = alerts.read_text(encoding="utf-8")
        assert f"{_STOPPED} {_OLD_SHORT} cannot resolve the schema" in alert, said
        assert f"If this run was only stopped, or the log shows a transient failure, start it " \
               f"again (nothing lost): {start_again}." in alert, said
        if major == "19":
            _says_the_files_stay(result, said)

    def test_the_database_does_not_start(self, stack):
        """Its stamp cannot be read, so nothing is claimed of it."""
        settings, alerts = _alerts(stack)
        result = _stopped(stack, _NO_MIGRATIONS,
                          {**_WITH_NO_DATABASE, "FAKE_FAILS": "compose up -d --pull never db"},
                          machine=Machine(settings=settings))
        said = _said(result, stack.invocations)
        assert result.returncode == 143 and stack.pin == _NEW, said
        assert "WARN: the database did not start (above)." in result.stdout, said
        assert "The stamp could not be re-read" in _refusal(result.stdout), said
        assert _titles(alerts) == ["Shekel deploy FAILED, rollback REFUSED"], said


def _at_the_pins_write(stack, *, before: str = "", after: str = "") -> None:
    """Have the stack's own copy of the script run a line just before its pin's write, or just
    after it.

    Args:
        stack: The stack.
        before: The line before.
        after: The line after.
    """
    script = stack.tree / "deploy" / "_shekel_deploy_run.sh"
    text = script.read_text(encoding="utf-8")
    write = '    write_env_pin "$new_ref"\n'
    assert text.count(write) == 1
    script.write_text(text.replace(write, f"    {before or ':'}\n{write}    {after or ':'}\n"),
                      encoding="utf-8")


class TestTheRunEndsAtThePinsWrite:
    """The pin says which side of its write a run ended on, so no moment is met by neither the
    move's undoing nor the release's."""

    @_EITHER_DEPLOY
    @pytest.mark.parametrize("ends, status", [("kill -TERM $$", 143), ("false", 1)],
                             ids=["stopped", "an-error"])
    def test_just_after_it_is_a_failed_release(self, stack, ends, status, files, major):
        """An error no step of the run expects is met as a stop is."""
        settings, alerts = _alerts(stack)
        _at_the_pins_write(stack, after=ends)
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings),
                           answers={**_HEALTHY, "FAKE_CONTAINER_IMAGE_ID": _image_id(_OLD),
                                    **files})
        said = _said(result, stack.invocations)
        assert result.returncode == status and stack.pin == _OLD, said
        assert _server(stack) == [major, "running"] and not _app_stopped(stack), said
        assert _titles(alerts) == ["Shekel deploy FAILED, rolled back"], said
        assert f"this run stopped (exit {status}) before {_NEW_SHORT} was seen healthy." in (
            alerts.read_text(encoding="utf-8")), said

    def test_just_before_it_a_move_is_undone(self, stack):
        """The database is on 19 and nothing of the release has started: the app is, on 19."""
        settings, alerts = _alerts(stack)
        _at_the_pins_write(stack, before="kill -TERM $$")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings),
                           answers={**_HEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 143 and stack.pin == _OLD, said
        assert _server(stack) == ["19", "running"] and not _app_stopped(stack), said
        assert _titles(alerts) == ["Shekel deploy FAILED, nothing lost"], said

    def test_just_before_it_nothing_is_to_be_undone(self, stack):
        """No move, and the app as it was: nothing is stopped or started."""
        _at_the_pins_write(stack, before="kill -TERM $$")
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        said = _said(result, stack.invocations)
        assert result.returncode == 143 and stack.pin == _OLD, said
        assert not [call for call in stack.invocations
                    if call.startswith(("stop", "restart", "compose"))], said


class TestAWayBackIsNotCutOff:
    """A signal that comes while production is being brought back changes nothing."""

    def test_a_second_signal_during_a_stopped_releases(self, stack):
        """It comes during the re-pin's ``up``."""
        settings, alerts = _alerts(stack)
        result = _stopped(stack, _NO_MIGRATIONS, {**_WHILE_IT_IS_WAITED_FOR, **_DURING_THE_RE_PIN},
                          at=("stalled", "paused"), machine=Machine(settings=settings))
        _is_rolled_back(stack, result, alerts, major="18")

    def test_a_second_signal_during_a_moves(self, stack):
        """It comes as the app is started again."""
        settings, alerts = _alerts(stack)
        result = _stopped_while_it_stalls(stack, _NO_MIGRATIONS, at=("stalled", "paused"),
                                          machine=Machine(settings=settings),
                                          answers={**_HEALTHY, **_TO_19, "FAKE_LOAD_STALLS": "1",
                                                   "FAKE_PAUSES": "restart -t 60 probe-app"})
        _is_as_it_was(stack, result, alerts, status=143)

    def test_the_first_signal_while_the_run_meets_a_failure_of_its_own(self, stack):
        """The failure is still the reason, and its status the run's."""
        settings, alerts = _alerts(stack)
        result = _stopped_while_it_stalls(stack, _NO_MIGRATIONS, at=("paused",),
                                          machine=Machine(settings=settings),
                                          answers={**_HEALTHY, "FAKE_COMPOSE_RC": "1",
                                                   **_DURING_THE_RE_PIN})
        _is_rolled_back(stack, result, alerts, major="18",
                        ended=(1, f"docker compose up rejected {_NEW_SHORT}."))


def test_a_pin_that_cannot_be_put_back_is_alerted(stack):
    """The release fails and its pin stays: said and alerted as a rollback that did not come up,
    never a run that ends without a word."""
    settings, alerts = _alerts(stack)
    _at_the_pins_write(stack, after=f"chmod 0555 '{stack.shekel_dir}'")
    try:
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings),
                           answers={**_HEALTHY, "FAKE_COMPOSE_RC": "1"})
    finally:
        stack.shekel_dir.chmod(0o755)
    said = _said(result, stack.invocations)
    assert result.returncode == 1 and stack.pin == _NEW, said
    assert "failed to rewrite SHEKEL_IMAGE" in result.stderr, said
    assert "rollback container also unhealthy" in result.stderr, said
    assert _titles(alerts) == ["Shekel deploy FAILED, rollback UNHEALTHY"], said
