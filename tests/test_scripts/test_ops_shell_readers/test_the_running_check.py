""""Is this container running?" has one home, and the restore's wait for the app asks it there."""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

import pytest

from tests.test_scripts._shell import function_text, run_bash

from ._helpers import (
    _CONTAINER_LIB,
    _BACKUP_LIB,
    _RESTORE,
    _fake_docker,
    _AppContainer,
    _restore_stub,
    _RESTORE_CONFIG,
)


class TestTheRunningCheckHasOneHome:
    """Ruling R-BAL254: ``container_running`` answers for every caller."""

    @pytest.mark.parametrize(
        ("answer", "status", "expected"),
        [
            ("true\n", 0, 0),
            ("false\n", 0, 1),
            ("", 1, 1),
        ],
        ids=["running", "stopped", "docker-cannot-find-it"],
    )
    def test_it_answers_what_docker_reports(
        self, tmp_path, answer, status, expected,
    ):
        """Running is 0; stopped, or unknown to docker, is 1."""
        log = _fake_docker(tmp_path / "bin", stdout=answer, status=status)
        result = run_bash(
            'source "$1"; container_running "$2" || exit "$?"',
            str(_CONTAINER_LIB), "probe-db", path_prefix=tmp_path / "bin",
        )
        assert result.returncode == expected, result.stderr
        assert log.read_text(encoding="utf-8").splitlines() == [
            "inspect --format {{.State.Running}} probe-db",
        ]

    def test_the_backup_helper_asks_through_it(self, tmp_path):
        """``require_db_container`` refuses a stopped container, by name."""
        _fake_docker(tmp_path / "bin", stdout="false\n", status=0)
        result = run_bash(
            'source "$1"; require_db_container "$2" || exit "$?"',
            str(_BACKUP_LIB), "probe-db", path_prefix=tmp_path / "bin",
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert "Database container 'probe-db' is not running" in result.stdout

    def test_the_backup_helper_passes_a_running_container(self, tmp_path):
        """And lets a running one through, saying nothing."""
        _fake_docker(tmp_path / "bin", stdout="true\n", status=0)
        result = run_bash(
            'source "$1"; require_db_container "$2" || exit "$?"',
            str(_BACKUP_LIB), "probe-db", path_prefix=tmp_path / "bin",
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout == ""


class TestRestoreWaitsForTheAppThroughTheSharedCheck:
    """``scripts/restore.sh``'s ``start_app`` asks ``container_running``.

    Ruling R-BAL254's one home: the wait for an app container with no
    healthcheck spelled its own ``docker inspect``, compared to ``true``.
    The recorder tests put a RECORDER in ``container_running``'s place: the
    first sees ``start_app`` ask it (a spelling of its own would leave the
    recorder unasked and send docker the question instead), the second that
    a healthcheck still starting asks it nothing.
    """

    #: Stands in for ``container_running`` once the real one is sourced:
    #: records each question and answers with ``$RECORDED_ANSWER``.
    _RECORDER = textwrap.dedent("""\
        container_running() {
            printf 'asked %s\\n' "$1" >>"$RECORDER_LOG"
            return "$RECORDED_ANSWER"
        }
        """)

    def _start_app(self, tmp_path: Path, *,
                   app: _AppContainer = _AppContainer(),
                   recorded_answer: int | None = None,
                   ) -> tuple[subprocess.CompletedProcess, str, str]:
        """Run ``start_app`` from its own text, as ``main`` calls it.

        ``read_app_stack`` runs first, as ``check_prerequisites`` runs it,
        and reads the stub's labels.

        Args:
            tmp_path: pytest's per-test temporary directory.
            app: The app container docker reports.
            recorded_answer: When given, ``container_running`` is replaced
                by the recorder, answering with this status.

        Returns:
            The completed process, the docker stub's invocation log and the
            recorder's log.
        """
        log = _restore_stub(tmp_path / "bin", app=app)
        recorder_log = tmp_path / "asked.log"
        recorder_log.write_text("", encoding="utf-8")
        recorder = "" if recorded_answer is None else self._RECORDER
        result = run_bash(
            'source "$1"; eval "$2"; APP_CONTAINER=probe-app; '
            'RECORDER_LOG="$3"; RECORDED_ANSWER="$4"; eval "$5"; '
            'eval "$6"; eval "$7"; eval "$8"; '
            'read_app_stack; start_app',
            str(_BACKUP_LIB), recorder, str(recorder_log),
            str(recorded_answer or 0), _RESTORE_CONFIG,
            function_text(_RESTORE, "app_container_exists"),
            function_text(_RESTORE, "read_app_stack"),
            function_text(_RESTORE, "start_app"),
            path_prefix=tmp_path / "bin",
        )
        return (
            result, log.read_text(encoding="utf-8"),
            recorder_log.read_text(encoding="utf-8"),
        )

    @pytest.mark.parametrize(
        ("answer", "ready", "asked"), [(0, True, 1), (1, False, 30)],
        ids=["it-says-running", "it-says-not-running"],
    )
    def test_with_no_healthcheck_it_asks_the_shared_check(
        self, tmp_path, answer, ready, asked,
    ):
        """Each look asks ``container_running``; docker is never asked ``State.Running``."""
        result, calls, recorded = self._start_app(
            tmp_path, recorded_answer=answer,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert recorded.splitlines() == ["asked probe-app"] * asked, recorded
        assert "State.Running" not in calls, calls
        assert ("Application container is running" in result.stdout) is ready
        assert ("did not become ready within 60s" in result.stdout) is not ready

    def test_with_a_healthcheck_still_starting_it_asks_nothing_of_it(
        self, tmp_path,
    ):
        """A healthcheck decides; "running" alone is never ready then."""
        result, calls, recorded = self._start_app(
            tmp_path, app=_AppContainer(health="starting\n"), recorded_answer=0,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert recorded == "", recorded
        assert "Application container is running" not in result.stdout
        assert "did not become ready within 60s" in result.stdout
        assert calls.count("{{.State.Health.Status}} probe-app") == 30, calls

    @pytest.mark.parametrize(
        ("running", "status", "ready"),
        [("true\n", 0, True), ("false\n", 0, False), ("", 1, False)],
        ids=["running", "stopped", "docker-cannot-find-it"],
    )
    def test_the_real_check_answers_through_docker(
        self, tmp_path, running, status, ready,
    ):
        """End to end with the real helper: its one inspect, its answer."""
        result, calls, _ = self._start_app(
            tmp_path, app=_AppContainer(running=running, status=status),
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert ("Application container is running" in result.stdout) is ready
        asked = calls.splitlines().count(
            "inspect --format {{.State.Running}} probe-app"
        )
        assert asked == (1 if ready else 30), calls
