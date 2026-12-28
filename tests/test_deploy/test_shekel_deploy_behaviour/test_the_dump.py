"""No dump, no deploy: the database is dumped and read back before the pin moves, and --dump-only
takes that dump and nothing else.
"""

from __future__ import annotations

import pathlib
import re
import subprocess

import pytest
from tests._empty import EMPTY_LIST

from ._helpers import (
    Command, _HEALTHY, _MIGRATION_BEARING, _NEW_DIGEST, _NO_MIGRATIONS, _OLD, _OLD_DIGEST, _flat,
    _said,
)


class TestNoDumpNoDeploy:
    """The database is dumped before the deploy, or the deploy does not run."""

    def test_a_dump_exists_before_compose_is_called(self, stack):
        """When compose runs, a completed dump is already on disk.

        Observed, not inferred: the stub records whether a ``*.dump`` existed
        at the moment ``docker compose`` was invoked.
        """
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "compose-saw-dump" in stack.invocations, (
            f"docker compose ran with no dump on disk; 'no dump, no deploy' "
            f"is not what the script does.  Invocations: {stack.invocations}"
        )
        assert len(stack.dumps) == 1

    def test_pg_dump_failing_aborts_before_anything_is_touched(self, stack):
        """A dump failure leaves the pin alone and never starts a container."""
        result = stack.run(_MIGRATION_BEARING, answers={"FAKE_PGDUMP_RC": "1"})
        assert result.returncode == 1
        assert "no dump, no deploy" in result.stdout + result.stderr
        assert stack.pin == _OLD, "the pin moved despite the dump failing"
        assert not any(i.startswith("compose") for i in stack.invocations), (
            f"a container was started after the dump failed: "
            f"{stack.invocations}"
        )
        assert stack.dumps == EMPTY_LIST, "a dump artifact survived a failed pg_dump"

    def test_a_missing_folder_of_dumps_is_refused_and_never_made(self, stack):
        """No folder of dumps: no dump, no deploy, and no folder made.

        Production's package makes the folder, readable by one group alone
        (ruling#5487); one the run made would be readable by every account.
        """
        stack.backup_dir.rmdir()
        result = stack.run(_MIGRATION_BEARING)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert (
            f"{stack.backup_dir}, the folder of dumps, does not exist"
            in result.stdout + result.stderr
        ), _said(result, calls)
        assert not stack.backup_dir.exists(), "the run made the folder of dumps"
        assert stack.pin == _OLD, _said(result, calls)
        assert not any(c.startswith("compose") for c in calls), (
            _said(result, calls)
        )

    def test_an_unreadable_dump_is_rejected_and_not_renamed(self, stack):
        """A truncated archive fails ``pg_restore -l`` and aborts the deploy.

        The property the ``.part`` rename exists for: a truncated dump wearing
        a valid name is the artifact the refusal path tells the operator to
        restore from.
        """
        result = stack.run(_MIGRATION_BEARING, answers={"FAKE_DUMP_TRUNCATED": "1"})
        assert result.returncode == 1
        assert "truncated" in result.stdout + result.stderr
        assert stack.dumps == EMPTY_LIST, (
            "an unreadable dump was renamed into place as if it were valid"
        )
        assert not list(stack.backup_dir.glob("*.part")), (
            "the rejected .part file was left behind"
        )
        assert stack.pin == _OLD

    def test_the_database_being_down_aborts_the_deploy(self, stack):
        """No reachable database means no dump, so no deploy."""
        result = stack.run(_MIGRATION_BEARING, answers={"FAKE_DB_RUNNING": "false"})
        assert result.returncode == 1
        assert "no dump, no deploy" in result.stdout + result.stderr
        assert stack.pin == _OLD

    def test_a_database_container_docker_cannot_find_aborts_the_deploy(
        self, stack,
    ):
        """docker cannot inspect it at all: not running, so no deploy.

        Plan step balance:X-dm: the running-check is ``container_running``
        in ``scripts/_container_lib.sh`` now (ruling R-BAL254), and a failed
        inspect is its NO, as the replaced ``| grep -q true`` read it.
        """
        result = stack.run(_MIGRATION_BEARING, answers={"FAKE_DB_INSPECT_RC": "1"})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert (
            "database container 'probe-db' is not running; no dump, no deploy"
            in result.stdout + result.stderr
        ), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not any(c.startswith("compose") for c in calls), (
            _said(result, calls)
        )


#: The four docker calls a dump-only run makes, in order, and no other: the
#: daemon check, the database's running-check, the dump and its readback.
_DUMP_ONLY_CALLS = [
    "info",
    "inspect --format {{.State.Running}} probe-db",
    "exec probe-db pg_dump -U shekel_user -d shekel -Fc",
    "exec -i probe-db pg_restore -f /dev/null",
]


def _docker_calls(calls: list[str]) -> list[str]:
    """Return *calls* without the stub's own ``*-saw*`` markers.

    Args:
        calls: The stub's invocation log, in order.

    Returns:
        The docker invocations alone.
    """
    return [call for call in calls if "-saw" not in call.split(" ", 1)[0]]


def _dump_written_as_part(
    calls: list[str], dump: pathlib.Path, result: subprocess.CompletedProcess,
) -> None:
    """Assert that while pg_dump wrote, the backup directory held only *dump*'s ``.part``.

    Args:
        calls: The stub's invocation log, in order.
        dump: The completed dump the run left.
        result: The completed run, rendered on failure.
    """
    assert f"pg_dump-saw {dump.name}.part" in calls, _said(result, calls)


class TestDumpOnlyTakesTheDeploysDumpAndNothingElse:
    """``--dump-only``: the same-day dump a release rehearsal restores (card X-cx L9).

    The deploy's own dump function, with its ``.part`` file and its decode of
    every data block, run alone: no pull, no cosign, no pre-flight (listing
    an image's migrations starts a container), no pin written, and no
    container started, stopped or recreated.  The dump's path is the last
    line printed, for a caller to read.
    """

    def test_it_dumps_prints_the_path_and_makes_no_other_call(self, stack):
        """One decoded dump named for the current pin, its path last, four calls.

        .env is not rewritten, not even with the same bytes: its inode,
        modification time and change time are unchanged.
        """
        env_before = stack.env_file.read_bytes()
        stat_before = stack.env_file.stat()
        result = stack.run(command=Command(args=["--dump-only"]))
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _docker_calls(calls) == _DUMP_ONLY_CALLS, _said(result, calls)
        assert len(stack.dumps) == 1, _said(result, calls)
        assert re.fullmatch(
            rf"shekel_prod_dump_{_OLD_DIGEST[7:19]}_\d{{8}}_\d{{6}}\.dump",
            stack.dumps[0].name,
        ), stack.dumps[0].name
        _dump_written_as_part(calls, stack.dumps[0], result)
        assert result.stdout.splitlines()[-1] == str(stack.dumps[0]), (
            _said(result, calls)
        )
        assert not list(stack.backup_dir.glob("*.part")), _said(result, calls)
        stat_after = stack.env_file.stat()
        assert stack.env_file.read_bytes() == env_before, (
            f"--dump-only rewrote .env.  {_said(result, calls)}"
        )
        assert (stat_after.st_ino, stat_after.st_mtime_ns,
                stat_after.st_ctime_ns) == (
            stat_before.st_ino, stat_before.st_mtime_ns, stat_before.st_ctime_ns,
        ), f"--dump-only replaced or touched .env.  {_said(result, calls)}"

    def test_a_read_only_env_file_still_dumps(self, stack):
        """It writes no pin, so it needs .env readable, not writable."""
        stack.env_file.chmod(0o400)
        result = stack.run(command=Command(args=["--dump-only"]))
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert len(stack.dumps) == 1, _said(result, calls)

    def test_a_deploy_still_refuses_a_read_only_env_file(self, stack):
        """The control: a deploy writes the pin, so it refuses before any call."""
        stack.env_file.chmod(0o400)
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert "not writable by" in result.stderr, _said(result, calls)
        assert calls == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    @pytest.mark.parametrize("failure, says", [
        ({"FAKE_PGDUMP_RC": "1"}, "pg_dump exited 1"),
        ({"FAKE_DUMP_TRUNCATED": "1"}, "does not decode end to end"),
        ({"FAKE_DB_RUNNING": "false"}, "is not running; no dump"),
        ({"FAKE_DB_INSPECT_RC": "1"}, "is not running; no dump"),
    ], ids=["pg_dump-fails", "truncated", "database-down", "database-unknown"])
    def test_a_dump_that_fails_leaves_no_file_and_prints_no_path(
        self, stack, failure, says,
    ):
        """Each dump refusal these tests drive for a deploy refuses here too, with no path."""
        result = stack.run(command=Command(args=["--dump-only"]), answers=failure)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert says in _flat(result.stdout + result.stderr), _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not list(stack.backup_dir.glob("*.part")), _said(result, calls)
        # The path line a caller reads; the log may name the dump it tried.
        assert not [
            line for line in result.stdout.splitlines()
            if line.startswith(str(stack.backup_dir))
        ], _said(result, calls)

    @pytest.mark.parametrize("env_text", [
        "OTHER=1\n", "SHEKEL_IMAGE=\n", "SHEKEL_IMAGE=latest\n",
        f"SHEKEL_IMAGE={_OLD_DIGEST}\n",
        f"SHEKEL_IMAGE={_OLD.split('@', 1)[0]}:latest\n",
        f"SHEKEL_IMAGE={_OLD.split('@', 1)[0]}@sha256:\n",
        f"SHEKEL_IMAGE={_OLD.split('@', 1)[0]}@sha256:zz\n",
        f"SHEKEL_IMAGE={_OLD}0\n",
        f"SHEKEL_IMAGE={_OLD.replace('shekel@', 'Shekel@')}\n",
        f"SHEKEL_IMAGE={_OLD.replace('shekel@', 'shekel&x@')}\n",
        f"SHEKEL_IMAGE_DIGEST={_OLD_DIGEST}\n",
    ], ids=["no-pin-line", "empty-pin", "not-a-reference", "no-address", "tag-not-digest",
            "bare-prefix", "not-hex", "too-long", "capital-in-the-name", "sed-reads-it",
            "the-layout-before"])
    def test_a_pin_it_cannot_read_dumps_nothing(self, stack, env_text):
        """The dump is named for the current pin, so no readable pin, no dump."""
        stack.env_file.write_text(env_text, encoding="utf-8")
        result = stack.run(command=Command(args=["--dump-only"]))
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert "SHEKEL_IMAGE" in result.stderr, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)
        assert not [c for c in calls if c.startswith("exec")], (
            _said(result, calls)
        )

    @pytest.mark.parametrize("args", [
        ["--dump-only", "--dry-run"],
        ["--dry-run", "--dump-only"],
        ["--dump-only", _NEW_DIGEST],
        [_NEW_DIGEST, "--dump-only"],
        ["--dump-only", "--dump-only"],
        ["--dump-only", "--rollback", _OLD],
    ])
    def test_it_takes_no_other_argument(self, stack, args):
        """Beside a digest, a rollback or a dry run it would read as one: refused first."""
        result = stack.run(command=Command(args=args))
        calls = stack.invocations
        assert result.returncode == 2, _said(result, calls)
        assert "--dump-only takes no other argument" in result.stderr, (
            _said(result, calls)
        )
        assert calls == EMPTY_LIST, _said(result, calls)
        assert stack.dumps == EMPTY_LIST, _said(result, calls)

    def test_a_deploy_s_dump_is_still_named_for_its_target(self, stack):
        """The shared function keeps the deploy's own name: predeploy, then the TARGET."""
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert len(stack.dumps) == 1, _said(result, calls)
        assert re.fullmatch(
            rf"shekel_prod_predeploy_{_NEW_DIGEST[7:19]}_\d{{8}}_\d{{6}}\.dump",
            stack.dumps[0].name,
        ), stack.dumps[0].name
        _dump_written_as_part(calls, stack.dumps[0], result)
