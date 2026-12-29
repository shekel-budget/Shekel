"""The deploy moves the database to another PostgreSQL major by itself, when the compose files in
place pin one (ruling#5624, step#5603's Decision of 2026-12-22,
``deploy/_shekel_deploy_major.sh``).

What is graded is what a run leaves: which cluster is in the volume, which server runs, whether
the app runs, the pin, and what was said and alerted.  The stub's volumes are real folders and its
database starts by the image's own rule (``_stub_database``), so a move that skipped a step, or a
way back that left a copy behind, is seen there.
"""

from __future__ import annotations

import pathlib
import subprocess

import pytest
from tests._empty import EMPTY_LIST
from tests.test_deploy._stub_database import DATABASE, ROWS, STARTS, VOLUME

from ._helpers import (
    Command, Machine, Schema, _COMPOSE_FAILS, _HEALTHY, _MIGRATION_BEARING, _NEW, _NO_MIGRATIONS,
    _OLD, _STEP_3_ROLLED_BACK, _UNHEALTHY, _as_read, _commit, _said, _stopped_while_it_stalls,
    _version,
)
from .test_the_emergency_command import _alerts, _titles
from .test_the_restore import _changed_nothing, _dump, _restore

#: The files pin 19 and the server runs 18.
_TO_19 = {"FAKE_PINNED_MAJOR": "19"}

#: The new major's container and volume.
_NEXT = f"{DATABASE}-next"

#: A disk one kilobyte short of three times the old major's files.
_NO_ROOM = {"FAKE_ROOM": "98000\n293999"}

#: What the dump loads, a row of it changed, and what the copy in the volume holds, the same.
_LOADED_WRONG = {"FAKE_LOADED": ROWS.replace("aaaa", "bbbb")}
_COPIED_WRONG = {"FAKE_COPIED": "table public.alembic_version 1 rows 0002\n"
                                + ROWS.replace("aaaa", "bbbb")}


def _clusters(stack) -> list[str]:
    """Every entry of the database's volume, sorted: each a cluster's folder.

    Args:
        stack: The stack.

    Returns:
        The names.
    """
    return sorted(path.name for path in (stack.root / "volumes" / VOLUME).iterdir())


def _contents(stack, major: str) -> str:
    """What the volume's cluster of *major* holds.

    Args:
        stack: The stack.
        major: Its folder's name.

    Returns:
        Its ``contents``.
    """
    return (stack.root / "volumes" / VOLUME / major / "docker" / "contents").read_text(
        encoding="utf-8")


def _server(stack) -> list[str]:
    """The database container's major and whether it runs.

    Args:
        stack: The stack.

    Returns:
        ``[major, "running" or "exited"]``.
    """
    return (stack.root / "databases" / DATABASE).read_text(encoding="utf-8").split()[:2]


def _app_stopped(stack) -> bool:
    """Whether the app's container was left stopped.

    Args:
        stack: The stack.

    Returns:
        True when a stop of it was the last thing asked of it.
    """
    return (stack.root / "stopped" / "probe-app").exists()


def _nothing_of_the_copy(stack, said: str) -> None:
    """The database's is the only container left, and the new major's volume is gone.

    Args:
        stack: The stack.
        said: The run, rendered on failure.
    """
    assert [path.name for path in (stack.root / "databases").iterdir()] == [DATABASE], said
    assert not (stack.root / "volumes" / _NEXT).exists(), said


def _first(calls: list[str], part: str, said: str, after: int = -1) -> int:
    """Where the first call holding *part* past *after* sits.

    Args:
        calls: The stub's calls, in order.
        part: A part of the call's arguments.
        said: The run, rendered on failure.
        after: The index it must follow.

    Returns:
        Its index.
    """
    for index, call in enumerate(calls):
        if index > after and part in call:
            return index
    raise AssertionError(f"no call holding {part!r} after {after}.  {said}")


def _is_as_it_was(stack, result: subprocess.CompletedProcess, alerts: pathlib.Path,
                  status: int = 1) -> None:
    """A move that stopped has left production as the run found it, and said so.

    18's own container runs on 18's own files, holding every row, with nothing beside them in the
    volume; the app runs; the pin is the old version's; nothing was started by compose's ``up``.

    Args:
        stack: The stack.
        result: The completed run.
        alerts: The log of its alerts.
        status: The exit status it ends with.
    """
    said = _said(result, stack.invocations)
    assert result.returncode == status, said
    assert _clusters(stack) == ["18"], said
    assert ROWS in _contents(stack, "18"), said
    assert _server(stack) == ["18", "running"], said
    assert not _app_stopped(stack), said
    assert stack.pin == _OLD, said
    assert not [call for call in stack.invocations if call.startswith("compose up")], said
    _nothing_of_the_copy(stack, said)
    assert "are back, and nothing is lost." in result.stdout, said
    assert _titles(alerts) == ["Shekel deploy FAILED, nothing lost"], said


class TestTheDeployMovesTheDatabase:
    """The files pin 19 and the server runs 18."""

    def test_it_moves_the_data_and_then_deploys(self, stack):
        """19 alone is in the volume, holding what 18 held, and the release runs on it."""
        settings, alerts = _alerts(stack)
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings),
                           answers={**_HEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert _clusters(stack) == ["19"], said
        assert _contents(stack, "19") == f"table public.alembic_version 1 rows 0002\n{ROWS}", said
        assert _server(stack) == ["19", "running"], said
        assert stack.pin == _NEW, said
        assert len(stack.dumps) == 1, said
        _nothing_of_the_copy(stack, said)
        assert _titles(alerts) == ["Shekel deployed"], said

    def test_each_act_follows_the_one_that_makes_it_safe(self, stack):
        """The app is stopped before the dump, 18 only once 19 has been loaded and compared, and
        18's files are deleted only once 19 has been started from the volume it stays in.  The copy
        is on the disk before it is given 19's place, and that place before 18's files are deleted,
        so a power cut leaves 19 there only when it is whole, and 18 whole until then."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **_TO_19})
        calls = stack.invocations
        said = _said(result, calls)
        at = -1
        for part in (
            "stop -t 60 probe-app", " pg_dump ", f"volume create {_NEXT}",
            f"--volume {_NEXT}:/var/lib/postgresql db", "--single-transaction",
            f"exec --env POSTGRES_DB=shekel {_NEXT} /docker-entrypoint-initdb.d/",
            f"exec -i {_NEXT} psql", f"exec -i {DATABASE} psql", f"exec -i {_NEXT} psql",
            f"stop -t 60 {_NEXT}", f"stop -t 60 {DATABASE}",
            "cp -a /next/19 /var/lib/postgresql/incoming", "on the disk: 18 incoming",
            "PGDATA=/var/lib/postgresql/incoming/docker db", f"exec -i {_NEXT} psql",
            "mv /var/lib/postgresql/incoming /var/lib/postgresql/19", "on the disk: 18 19",
            "rm -rf /var/lib/postgresql/18", "compose up -d",
        ):
            at = _first(calls, part, said, at)

    def test_no_client_reaches_the_copy_while_it_is_checked(self, stack):
        """18's address is free from its stop, and docker gives it to the next start: the copy's,
        which so listens inside its container alone.  In its place 19 listens as 18 did."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        assert (stack.root / STARTS).read_text(encoding="utf-8").splitlines() == [
            f"{_NEXT} 19 open", f"{_NEXT} 19 closed", f"{DATABASE} 19 open"], said

    def test_before_18_stops_it_says_how_to_start_it_if_it_is_cut_off(self, stack):
        """The volume tells which major to start, and where it is and both commands are given."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        told = _as_read(result.stdout.split("If this run is cut off", 1)[1])
        assert f"sudo ls {stack.root / 'volumes' / VOLUME} " in told, said
        assert (f"With no 19 there, start 18 again, as it was: sudo docker start {DATABASE} "
                "probe-app With 19 there, it holds everything 18 did. Start it: "
                f"cd {stack.shekel_dir} && sudo docker compose up -d app") in told, said
        assert "PostgreSQL 19 is in place" in told, said

    def test_an_app_already_down_does_not_stop_the_move(self, stack):
        """It is not stopped, the data moves, and the release starts it."""
        result = stack.run(_NO_MIGRATIONS,
                           answers={**_HEALTHY, "FAKE_FOUND_HEALTH": "unhealthy", **_TO_19,
                                    "FAKE_APP_RUNNING": "false"})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert not [call for call in stack.invocations if call == "stop -t 60 probe-app"], said
        assert _clusters(stack) == ["19"], said

    def test_a_migrate_container_still_running_is_stopped_before_the_dump(self, stack):
        """The dump would miss what it went on to write."""
        result = stack.run(_NO_MIGRATIONS,
                           answers={**_HEALTHY, "FAKE_MIGRATE_RUNNING": "true", **_TO_19})
        calls = stack.invocations
        said = _said(result, calls)
        assert _first(calls, "stop -t 60 probe-migrate", said) < _first(
            calls, " pg_dump ", said), said

    def test_a_rollback_under_older_files_moves_it_back(self, stack):
        """19 runs and the files pin 18: the same act, the other way."""
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_NEW),
                           answers={**_HEALTHY, "FAKE_SERVER_MAJOR": "19",
                                    "FAKE_PINNED_MAJOR": "18"})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert _clusters(stack) == ["18"], said
        assert ROWS in _contents(stack, "18"), said
        assert _server(stack) == ["18", "running"], said

    def test_what_a_run_cut_off_left_is_cleared_first(self, stack):
        """A container, its volume, a half-made copy and a stale 19 in the volume, each holding
        other rows: none of it reaches the database that runs."""
        stack.run(_NO_MIGRATIONS, command=Command(dry_run=True), answers=_TO_19)
        for folder in (f"{_NEXT}/19", f"{VOLUME}/incoming", f"{VOLUME}/19"):
            stale = stack.root / "volumes" / folder / "docker"
            stale.mkdir(parents=True)
            (stale / "PG_VERSION").write_text("19\n", encoding="utf-8")
            (stale / "contents").write_text("table budget.stale 1 rows ffff\n", encoding="utf-8")
        (stack.root / "databases" / _NEXT).write_text(
            f"19 exited {stack.root}/volumes/{_NEXT}/19/docker\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert _clusters(stack) == ["19"], said
        assert "stale" not in _contents(stack, "19"), said
        assert ROWS in _contents(stack, "19"), said

    def test_old_files_that_cannot_be_deleted_stop_nothing(self, stack):
        """The release goes on, and the command that deletes them is printed."""
        result = stack.run(_NO_MIGRATIONS,
                           answers={**_HEALTHY, **_TO_19,
                                    "FAKE_FAILS": "rm -rf /var/lib/postgresql/18"})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert _server(stack) == ["19", "running"], said
        assert f"docker exec {DATABASE} rm -rf /var/lib/postgresql/18" in result.stdout, said


class TestAFailureBringsTheOldDatabaseBack:
    """Every step up to the new major taking its place, failed in turn."""

    @pytest.mark.parametrize("answers", [
        {"FAKE_FAILS": "stop -t 60 probe-app"},
        {"FAKE_FAILS": " pg_dump "},
        {"FAKE_FAILS": "volume create"},
        {"FAKE_FAILS": "compose run --detach"},
        {"FAKE_NEXT_DIES": "1"},
        {"FAKE_READY_RC": "2"},
        {"FAKE_FAILS": "--single-transaction"},
        {"FAKE_FAILS": "exec --env POSTGRES_DB"},
        {"FAKE_FAILS": f"exec -i {DATABASE} psql"},
        {"FAKE_READS_NOTHING": "1"},
        _LOADED_WRONG,
        {"FAKE_LOADED": ROWS.replace("_seq 3", "_seq 2")},
        {"FAKE_LOADED": ""},
        {"FAKE_ROLES": "role made_by_hand\nrole shekel_app\n"},
        {"FAKE_WRITTEN_DURING_THE_LOAD": "table budget.accounts 1 rows cccc"},
        {"FAKE_FAILS": f"exec -i {_NEXT} psql", "FAKE_FAILS_ON": "5"},
        {"FAKE_FAILS": f"stop -t 60 {DATABASE}", "FAKE_FAILS_ON": "2"},
        {"FAKE_FAILS": "cp -a"}, _COPIED_WRONG,
        {"FAKE_FAILS": "compose run --detach", "FAKE_FAILS_ON": "2"},
        {"FAKE_FAILS": f"exec -i {_NEXT} psql", "FAKE_FAILS_ON": "6"},
        {"FAKE_FAILS": f"exec -i {_NEXT} psql", "FAKE_FAILS_ON": "9"},
        {"FAKE_FAILS": "mv /var/lib"},
    ], ids=[
        "the-app-does-not-stop", "no-dump", "no-volume", "19-does-not-start",
        "19-stops-as-it-starts", "19-never-answers", "the-load", "the-logins",
        "18-cannot-be-read", "two-reads-that-found-nothing", "a-row-differs", "a-sequence-differs",
        "a-table-is-missing", "a-role-is-missing", "written-during-the-load",
        "19-cannot-be-closed-to-clients", "18-does-not-stop", "the-copy", "the-copy-differs",
        "19-does-not-start-in-the-volume",
        "19-cannot-be-read-in-the-volume", "19-cannot-be-opened-again", "the-rename",
    ])
    def test_18_and_the_app_run_as_they_did(self, stack, answers):
        """Nothing is lost, whichever step it was, and a second deploy then moves it."""
        settings, alerts = _alerts(stack)
        settings["SHEKEL_DB_START_TIMEOUT_S"] = "1"
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings),
                           answers={**_HEALTHY, **_TO_19, **answers})
        _is_as_it_was(stack, result, alerts)

        stack.log.write_text("", encoding="utf-8")
        again = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings),
                          answers={**_HEALTHY, **_TO_19,
                                   "FAKE_LOADED": _contents(stack, "18").split("\n", 1)[1]})
        said = _said(again, stack.invocations)
        assert again.returncode == 0, said
        assert _clusters(stack) == ["19"], said

    @pytest.mark.parametrize("differs, where, stopped", [
        (_LOADED_WRONG, "loaded from the dump", False),
        (_COPIED_WRONG, "in the volume it will run from", True),
    ], ids=["loaded", "copied"])
    def test_a_difference_stops_the_move_at_the_first_check_that_can_see_it(
            self, stack, differs, where, stopped):
        """What was loaded is compared while 18 still runs, so a difference there never stops it.
        The copy is compared in the volume, the last check before 18's files are deleted."""
        result = stack.run(_NO_MIGRATIONS, answers={**_TO_19, **differs})
        said = _said(result, stack.invocations)
        assert f"PostgreSQL 19 does not hold what 18 does, {where}:" in result.stderr, said
        assert (f"stop -t 60 {DATABASE}" in stack.invocations) is stopped, said
        assert not [call for call in stack.invocations
                    if "rm -rf /var/lib/postgresql/18" in call], said

    def test_a_difference_is_named(self, stack):
        """The refusal prints the line of each side that differs, and no line that agrees."""
        result = stack.run(_NO_MIGRATIONS, answers={**_TO_19, **_LOADED_WRONG})
        said = _said(result, stack.invocations)
        assert "-shekel: table budget.transactions 3 rows aaaa" in result.stderr, said
        assert "+shekel: table budget.transactions 3 rows bbbb" in result.stderr, said
        assert "shekel: sequence" not in result.stderr, said

    def test_a_server_that_stops_is_not_waited_for(self, stack):
        """The run ends on the stop, with two minutes of its wait left, and shows the log."""
        result = stack.run(_NO_MIGRATIONS, answers={**_TO_19, "FAKE_NEXT_DIES": "1"})
        said = _said(result, stack.invocations)
        assert f"{_NEXT} is not running." in result.stdout, said
        assert "PostgreSQL 19 did not start (above)." in result.stderr, said
        assert f"logs --tail 20 {_NEXT}" in stack.invocations, said

    def test_it_says_how_to_put_the_files_back(self, stack):
        """18 runs under files that pin 19, so the install of the old version's is named."""
        result = stack.run(_NO_MIGRATIONS, answers={**_TO_19, "FAKE_FAILS": "cp -a"})
        said = _said(result, stack.invocations)
        assert "start nothing here with docker compose" in _as_read(result.stdout), said
        assert f"sudo shekel-install {_commit(_OLD)}" in result.stdout, said

    def test_an_app_that_was_down_is_left_down(self, stack):
        """The way back starts what the run stopped and nothing else."""
        result = stack.run(_NO_MIGRATIONS,
                           answers={"FAKE_FOUND_HEALTH": "unhealthy", **_TO_19,
                                    "FAKE_APP_RUNNING": "false", "FAKE_FAILS": "cp -a"})
        said = _said(result, stack.invocations)
        assert result.returncode == 1, said
        assert _server(stack) == ["18", "running"], said
        assert not [call for call in stack.invocations
                    if call.startswith(("start", "restart")) and "probe-app" in call], said

    def test_a_way_back_that_fails_says_shekel_is_down_and_how_to_start_it(self, stack):
        """18's container does not start again: its files are whole, and the command is given."""
        settings, alerts = _alerts(stack)
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings),
                           answers={**_TO_19, "FAKE_FAILS": "cp -a",
                                    "FAKE_ALWAYS_FAILS": f"restart -t 60 {DATABASE}"})
        said = _said(result, stack.invocations)
        assert result.returncode == 1, said
        assert _clusters(stack) == ["18"], said
        assert ROWS in _contents(stack, "18"), said
        assert "are back, and nothing is lost" not in result.stdout, said
        assert f"sudo docker start {DATABASE} probe-app" in _as_read(
            result.stdout.split("NOT everything came back", 1)[1]), said
        assert str(stack.dumps[0]) in result.stdout, said
        assert _titles(alerts) == ["Shekel deploy FAILED, Shekel is DOWN"], said

    @pytest.mark.parametrize("stalls", [
        {"FAKE_LOAD_STALLS": "1"}, {"FAKE_STOP_STALLS": DATABASE},
        {"FAKE_VOLUME_STALLS": "cp -a"}, {"FAKE_VOLUME_STALLS": "mv "},
        {"FAKE_VOLUME_ENDS_LATE": "mv "},
        {"FAKE_VOLUME_STALLS": "cp -a", "FAKE_ENDS_BY_ITSELF": "1"},
    ], ids=["while-the-dump-loads", "while-18-is-stopping", "while-19-is-copied",
            "while-19-is-put-in-its-place", "with-19-in-its-place-unsaid", "as-the-copy-ends"])
    def test_a_signal_brings_it_back(self, stack, stalls):
        """The daemon goes on with what the run was waiting for: stopping 18, which the way back
        waits for, or a copy or a rename in the volume, whose container it removes first.  Once the
        rename is done and before the run has said so, 19 is in its place and still goes: 18 runs
        again beside it, and the next ``up`` would start 19 without the rows written since."""
        settings, alerts = _alerts(stack)
        result = _stopped_while_it_stalls(stack, _NO_MIGRATIONS,
                                          machine=Machine(settings=settings),
                                          answers={**_TO_19, **stalls})
        _is_as_it_was(stack, result, alerts, status=143)


    def test_a_name_left_on_the_network_does_not_stop_the_next_move(self, stack):
        """The disk filled during the copy, so docker keeps the name of the container that made it,
        and would refuse the way back's next container and the next deploy's."""
        result = _stopped_while_it_stalls(stack, _NO_MIGRATIONS,
                                          answers={**_HEALTHY, **_TO_19,
                                                   "FAKE_VOLUME_STALLS": "cp -a",
                                                   "FAKE_DISK_FILLED": "1"})
        said = _said(result, stack.invocations)
        assert result.returncode == 143 and "WARN: the copy in" not in result.stdout, said
        again = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **_TO_19})
        said = _said(again, stack.invocations)
        assert again.returncode == 0 and _clusters(stack) == ["19"], said


def _says_the_files_stay(result, said: str) -> None:
    """The run says to leave the installed files, once, and names no install of the files before
    them, which pin 18.

    Args:
        result: The run.
        said: What it said, for a failure's message.
    """
    told = _as_read(result.stdout)
    assert told.count("Leave the installed files in place: they pin PostgreSQL 19, which the "
                      "database runs now.") == 1, said
    assert "run pin 18, which cannot open its data" in told, said
    assert "shekel-install" not in result.stdout, said


class TestAFailureAfterTheMoveReturnsTheAppAlone:
    """The database is moved and checked, so it stays on 19 with the same rows."""

    @pytest.mark.parametrize("failure", [_UNHEALTHY, _COMPOSE_FAILS],
                             ids=["unhealthy", "compose"])
    def test_the_previous_version_runs_on_19(self, stack, failure):
        """The ordinary rollback: the pin is the old version's and the database 19's."""
        result = stack.run(_STEP_3_ROLLED_BACK, answers={**_TO_19, **failure})
        said = _said(result, stack.invocations)
        assert result.returncode == 1, said
        assert stack.pin == _OLD, said
        assert _clusters(stack) == ["19"], said
        assert _server(stack) == ["19", "running"], said
        assert "bringing PostgreSQL" not in result.stdout, said
        _says_the_files_stay(result, said)

    def test_a_pin_that_cannot_be_written_starts_the_app_on_19(self, stack):
        """The run stops between the move and its ``up``: the old version is started, on 19."""
        settings, alerts = _alerts(stack)
        folder = stack.root / "read-only"
        folder.mkdir()
        env_file = folder / ".env"
        env_file.write_text(f"SHEKEL_IMAGE={_OLD}\n", encoding="utf-8")
        folder.chmod(0o555)
        try:
            result = stack.run(_NO_MIGRATIONS,
                               machine=Machine(settings={**settings,
                                                         "SHEKEL_ENV_FILE": str(env_file)}),
                               answers={**_HEALTHY, **_TO_19})
        finally:
            folder.chmod(0o755)
        said = _said(result, stack.invocations)
        assert result.returncode == 1, said
        assert _clusters(stack) == ["19"], said
        assert _server(stack) == ["19", "running"], said
        assert not _app_stopped(stack), said
        assert "are back, and nothing is lost." in result.stdout, said
        assert _titles(alerts) == ["Shekel deploy FAILED, nothing lost"], said
        _says_the_files_stay(result, said)

    def test_a_refused_rollback_names_the_restore_as_before(self, stack):
        """Migrations committed on 19 and then a failure: the restore, onto 19."""
        result = stack.run(_MIGRATION_BEARING, answers={**_UNHEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        assert "REFUSING to roll back." in result.stdout, said
        assert f"sudo shekel-restore {_OLD} '{stack.dumps[0]}'" in result.stdout, said
        assert _clusters(stack) == ["19"], said
        _says_the_files_stay(result, said)


def _names_the_install_for(result, major: str, said: str) -> None:
    """The run names the install of the old version's files once, after saying that the database
    is on *major* once it ends and that files pinning another are to be left out.

    Args:
        result: The run.
        major: The major the run leaves the database on.
        said: What it said, for a failure's message.
    """
    told = _as_read(result.stdout)
    before, install, after = told.partition(f"sudo shekel-install {_commit(_OLD)}")
    assert install and "shekel-install" not in before + after, said
    assert before.endswith(
        f"The files warned of above: after this run the database is on PostgreSQL {major}, and "
        "files that pin another major bring no database up. Before you install the version's "
        "own, read which one they pin: docs/runbook/2_deployment.md 2.3 has the command. If it "
        "is another, leave the installed files in place: 2.7 there is the way back to it. If it "
        f"is {major}, the install that puts them in place: "), said
    assert f"WARN: production's installed files are not those of the commit {_OLD} was" in (
        before), said


class TestALaterRunSaysWhichMajorTheFilesMustPin:
    """A release has moved the database to 19, and its files are in place.  The old version's own
    pin 18, which no run after that one can tell, so each that names their install says first what
    decides whether to run it."""

    #: The files pin 19 and the server runs it.
    _ON_19 = {"FAKE_PINNED_MAJOR": "19", "FAKE_SERVER_MAJOR": "19"}

    #: The files in place: the release's.
    _ITS_FILES = _version(_commit(_NEW))

    def _moved(self, stack, schema: Schema, ends: dict[str, str]) -> None:
        """Make the release that moves it, and clear the log.

        Args:
            stack: The stack.
            schema: The release's migrations.
            ends: How it ends, as the stub's answers.
        """
        result = stack.run(schema, answers={**_TO_19, **ends})
        assert _server(stack) == ["19", "running"], _said(result, stack.invocations)
        stack.log.write_text("", encoding="utf-8")

    def test_the_restore_after_a_refused_rollback(self, stack):
        """The restore that refusal names, back to the old version, on 19."""
        self._moved(stack, _MIGRATION_BEARING, _UNHEALTHY)
        result = _restore(stack, stack.dumps[0],
                          answers={"FAKE_INSTALLED_VERSION": self._ITS_FILES, **self._ON_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0 and stack.pin == _OLD, said
        assert _server(stack) == ["19", "running"], said
        _names_the_install_for(result, "19", said)

    @pytest.mark.parametrize("dry_run", [False, True], ids=["rollback", "dry-run"])
    def test_a_rollback_by_hand(self, stack, dry_run):
        """The release ran healthy and is left later, by hand."""
        self._moved(stack, _NO_MIGRATIONS, _HEALTHY)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD, dry_run=dry_run),
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": self._ITS_FILES,
                                    **self._ON_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0 and stack.pin == (_NEW if dry_run else _OLD), said
        _names_the_install_for(result, "19", said)

    def test_a_rollback_by_hand_with_nothing_to_do(self, stack):
        """The release failed and was rolled back, and the rollback is then asked for again."""
        self._moved(stack, _NO_MIGRATIONS, _UNHEALTHY)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": self._ITS_FILES,
                                    **self._ON_19})
        said = _said(result, stack.invocations)
        assert "already at target; nothing to do." in result.stdout, said
        _names_the_install_for(result, "19", said)

    @pytest.mark.parametrize("failure", [_UNHEALTHY, _COMPOSE_FAILS],
                             ids=["unhealthy", "compose"])
    def test_a_second_release_that_fails(self, stack, failure):
        """The first was rolled back, on 19, and the second moves nothing: the old version is
        returned to again, by a run that knows of no move."""
        self._moved(stack, _NO_MIGRATIONS, _UNHEALTHY)
        result = stack.run(_NO_MIGRATIONS, command=Command(target="sha256:" + "f" * 64),
                           answers={**self._ON_19, **failure})
        said = _said(result, stack.invocations)
        assert result.returncode == 1 and stack.pin == _OLD, said
        assert "Leave the installed files in place" not in result.stdout, said
        _names_the_install_for(result, "19", said)

    def test_a_rollback_by_hand_that_moves_it_names_the_major_it_moves_to(self, stack):
        """The release failed before its move, so 18 runs, under files that pin 19: this run moves
        the database, and the old version's files would bring none up after it."""
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, "FAKE_INSTALLED_VERSION": self._ITS_FILES,
                                    **_TO_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0 and _server(stack) == ["19", "running"], said
        assert "sudo shekel-install" in result.stdout, said
        assert "is on PostgreSQL 18" not in _as_read(result.stdout), said
        assert "after this run the database is on PostgreSQL 19" in _as_read(
            result.stdout), said

    def test_a_move_that_did_not_finish_names_the_major_brought_back(self, stack):
        """18 runs again, so files that pin 18 are the ones to install."""
        result = stack.run(_NO_MIGRATIONS, answers={**_TO_19, "FAKE_FAILS": "cp -a"})
        said = _said(result, stack.invocations)
        assert _server(stack) == ["18", "running"], said
        _names_the_install_for(result, "18", said)

    def test_a_rollback_under_the_version_s_own_files_names_none(self, stack):
        """Nothing is warned of, so there is nothing to install."""
        self._moved(stack, _NO_MIGRATIONS, _HEALTHY)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, **self._ON_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert "shekel-install" not in result.stdout, said
        assert "warned of above" not in result.stdout, said

    def test_a_version_naming_no_commit_is_warned_of_and_names_none(self, stack):
        """Its image says no commit, so there is no install to name."""
        self._moved(stack, _NO_MIGRATIONS, _HEALTHY)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, "FAKE_TARGET_COMMIT": "", **self._ON_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert "WARN: production's installed files are not those of the commit" in (
            result.stdout), said
        assert "shekel-install" not in result.stdout, said
        assert "warned of above" not in result.stdout, said


class TestTheDataFollowsTheFilesAtTheSameVersion:
    """19 runs, the version at the pin runs healthy, and its own files, back in place, pin 18."""

    #: What the files pin and the server runs.
    _BACK_TO_18 = {"FAKE_PINNED_MAJOR": "18", "FAKE_SERVER_MAJOR": "19"}

    def test_a_rollback_to_the_version_at_the_pin_moves_it(self, stack):
        """Not "nothing to do": the next start by those files would bring no database up."""
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, **self._BACK_TO_18})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert "nothing to do" not in result.stdout, said
        assert _clusters(stack) == ["18"], said
        assert ROWS in _contents(stack, "18"), said
        assert _server(stack) == ["18", "running"], said
        assert not _app_stopped(stack), said
        assert stack.pin == _OLD, said

    def test_its_dry_run_says_so_and_moves_nothing(self, stack):
        """The plan names the move, and 19 goes on running."""
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD, dry_run=True),
                           answers={**_HEALTHY, **self._BACK_TO_18})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert "nothing to do" not in result.stdout, said
        assert ("dry-run: would stop probe-app and move the database from PostgreSQL 19 to 18."
                in result.stdout), said
        assert _clusters(stack) == ["19"] and stack.dumps == EMPTY_LIST, said

    def test_a_major_that_cannot_be_read_is_not_nothing_to_do(self, stack):
        """Refused, since whether the two agree is not known."""
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, "FAKE_FAILS": "SHOW server_version_num"})
        said = _said(result, stack.invocations)
        assert result.returncode == 1, said
        assert "nothing to do" not in result.stdout, said
        assert "could not tell the PostgreSQL major" in result.stderr, said


class TestTheNextDeployDeletesWhatACutOffMoveLeft:
    """A run stopped as 18's files are deleted, 19 in its place: the old version runs on 19, and
    the files and the copy are left."""

    @staticmethod
    def _cut_off(stack) -> None:
        """Make that run, and show that it left them."""
        result = _stopped_while_it_stalls(stack, _NO_MIGRATIONS,
                                          answers={**_HEALTHY, **_TO_19,
                                                   "FAKE_VOLUME_STALLS":
                                                       "rm -rf /var/lib/postgresql/18"})
        said = _said(result, stack.invocations)
        assert result.returncode == 143, said
        assert _server(stack) == ["19", "running"] and _clusters(stack) == ["18", "19"], said
        assert (stack.root / "databases" / _NEXT).exists(), said
        assert (stack.root / "volumes" / _NEXT).exists(), said
        stack.log.write_text("", encoding="utf-8")

    def test_once_it_has_its_dump(self, stack):
        """19 alone is left, holding what it held, and the release runs on it."""
        self._cut_off(stack)
        held = _contents(stack, "19")
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **_TO_19})
        calls = stack.invocations
        said = _said(result, calls)
        assert result.returncode == 0 and stack.pin == _NEW, said
        assert _clusters(stack) == ["19"] and _contents(stack, "19") == held, said
        assert _server(stack) == ["19", "running"], said
        _nothing_of_the_copy(stack, said)
        assert _first(calls, " pg_dump ", said) < _first(calls, "for held in", said), said

    def test_its_dry_run_says_so_and_deletes_nothing(self, stack):
        """Both are there after it."""
        self._cut_off(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(dry_run=True),
                           answers={**_HEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert f"A move that was cut off left a copy of it, {_NEXT}: this deploy deletes that" in (
            _as_read(result.stdout)), said
        assert _clusters(stack) == ["18", "19"], said
        assert (stack.root / "volumes" / _NEXT).exists(), said

    def test_a_run_with_nothing_to_do_deletes_it_too(self, stack):
        """The version at the pin runs healthy on 19: both are gone, with no dump taken and the
        app not stopped."""
        self._cut_off(stack)
        held = _contents(stack, "19")
        dumps = stack.dumps
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                           answers={**_HEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0 and stack.pin == _OLD, said
        assert "already at target; nothing to do." in result.stdout, said
        assert _clusters(stack) == ["19"] and _contents(stack, "19") == held, said
        assert _server(stack) == ["19", "running"] and not _app_stopped(stack), said
        _nothing_of_the_copy(stack, said)
        assert stack.dumps == dumps, said

    def test_the_dry_run_of_one_says_so_and_deletes_nothing(self, stack):
        """Both are there after it."""
        self._cut_off(stack)
        result = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD, dry_run=True),
                           answers={**_HEALTHY, **_TO_19})
        said = _said(result, stack.invocations)
        assert result.returncode == 0, said
        assert "already at target; nothing to do." in result.stdout, said
        assert f"A move that was cut off left a copy of it, {_NEXT}: this deploy deletes that" in (
            _as_read(result.stdout)), said
        assert _clusters(stack) == ["18", "19"], said
        assert (stack.root / "volumes" / _NEXT).exists(), said

    @pytest.mark.parametrize("fails", ["for held in", "volume rm"])
    def test_what_cannot_be_deleted_stops_nothing_and_is_met_again(self, stack, fails):
        """The release runs, the copy's volume stays as the sign, and the next run deletes it."""
        self._cut_off(stack)
        result = stack.run(_NO_MIGRATIONS,
                           answers={**_HEALTHY, **_TO_19, "FAKE_ALWAYS_FAILS": fails})
        said = _said(result, stack.invocations)
        assert result.returncode == 0 and stack.pin == _NEW, said
        assert "WARN: not all of it could be deleted" in result.stdout, said
        assert (stack.root / "volumes" / _NEXT).exists(), said
        again = stack.run(_NO_MIGRATIONS, command=Command(returning_to=_OLD),
                          answers={**_HEALTHY, **_TO_19})
        said = _said(again, stack.invocations)
        assert again.returncode == 0 and _clusters(stack) == ["19"], said
        _nothing_of_the_copy(stack, said)


class TestAMoveTheDiskHasNoRoomForIsRefused:
    """Three times the old major's files are asked for: 294,000 kB, for 98,000 of files."""

    @pytest.mark.parametrize("answers", [_NO_ROOM, {"FAKE_ROOM": "98000"}, {"FAKE_ROOM": ""}],
                             ids=["a-kilobyte-short", "no-free-space-read", "nothing-read"])
    @pytest.mark.parametrize("dry_run", [False, True], ids=["deploy", "dry-run"])
    def test_with_nothing_changed(self, stack, answers, dry_run):
        """The app is not stopped, and no dump is taken."""
        result = stack.run(_NO_MIGRATIONS, command=Command(dry_run=dry_run),
                           answers={**_HEALTHY, **_TO_19, **answers})
        calls = stack.invocations
        said = _said(result, calls)
        assert result.returncode == 1, said
        assert "Nothing has been changed." in result.stderr, said
        assert _server(stack) == ["18", "running"] and stack.dumps == EMPTY_LIST, said
        assert stack.pin == _OLD, said
        assert not [call for call in calls if call.startswith(("stop", "compose", "volume"))], said

    def test_it_says_how_much_is_free_and_how_much_is_asked(self, stack):
        """293,999 kB is 287 whole MB, and 294,000 kB is 287.1, asked for as 288."""
        result = stack.run(_NO_MIGRATIONS, answers={**_TO_19, **_NO_ROOM})
        assert "has 287 MB free, and moving it to PostgreSQL 19 asks for 288 MB, 3 times" in (
            _as_read(result.stderr)), _said(result, stack.invocations)

    def test_just_enough_is_enough(self, stack):
        """294,000 kB free: it moves."""
        result = stack.run(_NO_MIGRATIONS,
                           answers={**_HEALTHY, **_TO_19, "FAKE_ROOM": "98000\n294000"})
        assert result.returncode == 0 and _clusters(stack) == ["19"], _said(
            result, stack.invocations)

    def test_a_deploy_that_moves_nothing_asks_for_none(self, stack):
        """Equal majors on the same disk: it deploys."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **_NO_ROOM})
        assert result.returncode == 0, _said(result, stack.invocations)


class TestNothingMovesOtherwise:
    """Equal majors, a dry run, and an answer that is no major."""

    def test_equal_majors_move_nothing(self, stack):
        """The app is not stopped, and no container or volume is made."""
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        calls = stack.invocations
        said = _said(result, calls)
        assert result.returncode == 0, said
        assert not [call for call in calls if call.startswith(
            ("stop", "volume create", "volume rm", "compose run", "start", "rm"))], said
        assert "the database runs PostgreSQL 18, the major the compose files pin." in (
            result.stdout), said
        assert "cut off" not in result.stdout, said

    def test_a_dry_run_says_it_would_move_and_moves_nothing(self, stack):
        """Said in the pre-flight and in the plan."""
        result = stack.run(_NO_MIGRATIONS, command=Command(dry_run=True), answers=_TO_19)
        calls = stack.invocations
        said = _said(result, calls)
        assert result.returncode == 0, said
        assert "deploy MOVES the database." in _as_read(result.stdout), said
        assert ("dry-run: would stop probe-app and move the database from PostgreSQL 18 to 19."
                in result.stdout), said
        assert not [call for call in calls if call.startswith(
            ("stop", "volume", "compose", "start", "rm"))], said
        assert stack.dumps == EMPTY_LIST, said
        assert _clusters(stack) == ["18"], said

    @pytest.mark.parametrize("answers", [
        {"FAKE_PINNED_ENV": "LANG=en_US.utf8"}, {"FAKE_PINNED_ENV": "PG_MAJOR="},
        {"FAKE_SERVER_VERSION": "19beta1"}, {"FAKE_FAILS": "SHOW server_version_num"},
        {"FAKE_FAILS": "range .Config.Env"},
    ], ids=["no-major-named", "an-empty-major", "no-number", "no-server", "no-image"])
    def test_a_major_that_cannot_be_read_refuses_the_deploy(self, stack, answers):
        """Never guessed: nothing is dumped, stopped or pinned."""
        result = stack.run(_NO_MIGRATIONS, answers={**_HEALTHY, **answers})
        calls = stack.invocations
        said = _said(result, calls)
        assert result.returncode == 1, said
        assert "could not tell the PostgreSQL major" in result.stderr, said
        assert "Nothing has been changed." in result.stderr, said
        assert stack.pin == _OLD and stack.dumps == EMPTY_LIST, said
        assert not [call for call in calls if call.startswith(("stop", "compose"))], said


class TestARestoreIsRefusedWhileTheMajorsDiffer:
    """18 runs under files that pin 19, as a move that did not finish leaves them."""

    def test_the_restore_changes_nothing(self, stack):
        """Refused before the app is stopped: its start would bring no database up.  That is the
        reason given whatever room the disk has, since a restore moves nothing."""
        result = _restore(stack, _dump(stack), answers={**_TO_19, **_NO_ROOM})
        _changed_nothing(stack, result)
        said = _as_read(result.stderr)
        assert "pin PostgreSQL 19, and probe-db runs 18" in said, said
        assert "sudo shekel-install <commit>" in said, said

    def test_it_names_no_install_before_that_refusal_s(self, stack):
        """The files are another commit's than the version's, which is said, and what to install
        is the refusal's alone to say."""
        result = _restore(stack, _dump(stack),
                          answers={"FAKE_INSTALLED_VERSION": _version(_commit(_NEW)), **_TO_19})
        _changed_nothing(stack, result)
        said = _said(result, stack.invocations)
        assert "WARN: production's installed files are not those of the commit" in (
            result.stdout), said
        assert "shekel-install" not in result.stdout, said
