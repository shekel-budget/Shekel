"""The restore asks whether it can write its safety dump's directory before it asks anything else
of the operator, and offers ``--skip-safety-dump`` only when the dump itself failed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ._helpers import (
    _START,
    _restore_functions,
    _restore_main,
)

#: The calls that begin a change, or the dump before it, as the stub logs them.
_ACTS = ("exec probe-db pg_dump", "stop ", "exec probe-db psql", "exec -i probe-db psql")

#: The one ``psql`` call that begins none: the prerequisites' read of the server's major
#: (``compare_pg_majors``, task#5631), whole, so no other statement passes for it.
_READ = ("exec probe-db psql -U shekel_user -d postgres --no-psqlrc -tAc "
         "SHOW server_version_num")


def _begun(calls: list[str], acts: tuple[str, ...]) -> list[str]:
    """The calls that begin one of *acts*, as their first words name it.

    Args:
        calls: The stub's log, a line per call.
        acts: The first words of each act.

    Returns:
        Those calls, :data:`_READ` left out.
    """
    return [call for call in calls if call.startswith(acts) and call != _READ]


def _unwritable(tmp_path: Path) -> Path:
    """A directory that exists and its user cannot write, as ``/var/backups/shekel`` is to the
    operating user on production's host."""
    directory = tmp_path / "roots"
    directory.mkdir()
    directory.chmod(0o555)
    return directory


def _cannot_be_made(tmp_path: Path) -> Path:
    """A directory that does not exist and cannot be made: its parent is a file."""
    parent = tmp_path / "a-file"
    parent.write_text("", encoding="utf-8")
    return parent / "dumps"


class TestRestoreAsksForItsSafetyDumpsDirectoryFirst:
    """finding#4251: the default directory is root's on production's host.

    The restore found that out at its safety dump, after the operator had
    confirmed, and its message offered ``--skip-safety-dump``, the flag for a
    database already lost, where another directory was the way on.
    """

    @pytest.mark.parametrize("directory", [_unwritable, _cannot_be_made])
    def test_a_directory_it_cannot_write_is_refused_before_the_prompt(
        self, tmp_path, directory,
    ):
        """Refused by the directory's name and the variable that moves it: the
        prompt is never printed, no flag is offered, and nothing is dumped,
        stopped or restored."""
        dump_dir = directory(tmp_path)
        result, calls = _restore_main(
            tmp_path, safety_dump=True, skip_confirm=False, dump_dir=dump_dir,
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert f"The safety dump cannot be written in {dump_dir}." in result.stdout
        assert "Set BACKUP_LOCAL_DIR to a directory this user can write" in result.stdout
        assert "Nothing has been changed." in result.stdout
        assert "This will REPLACE ALL DATA" not in result.stdout
        assert "--skip-safety-dump" not in result.stdout + result.stderr
        assert not _begun(calls, _ACTS), calls

    def test_a_directory_it_can_make_is_made_and_the_prompt_is_asked(self, tmp_path):
        """The control of the refusal above: the same run with a directory that
        is only missing makes it and reaches the prompt, which reads no answer
        here, so nothing is dumped."""
        dump_dir = tmp_path / "new" / "dumps"
        result, calls = _restore_main(
            tmp_path, safety_dump=True, skip_confirm=False, dump_dir=dump_dir,
        )
        assert "This will REPLACE ALL DATA" in result.stdout
        assert "cannot be written" not in result.stdout
        assert dump_dir.is_dir()
        assert not _begun(calls, _ACTS), calls

    def test_skipping_the_safety_dump_asks_nothing_of_its_directory(self, tmp_path):
        """The disaster case writes no dump, so a directory it cannot write stops
        nothing: the restore runs to its end."""
        result, calls = _restore_main(tmp_path, dump_dir=_unwritable(tmp_path))
        assert result.returncode == 0, result.stdout + result.stderr
        assert "Pre-restore safety dump SKIPPED (--skip-safety-dump)" in result.stdout
        assert _START in calls, calls


class TestTheSkipFlagIsOfferedOnlyWhenTheDumpItselfFailed:
    """A ``pg_dump`` that fails may mean the database is lost, which the flag is
    for; a file that could not be written says nothing of the database."""

    def test_a_failed_pg_dump_offers_the_flag(self, tmp_path):
        """``pg_dump`` failed: the flag is offered for the disaster case, the
        directory is not blamed, the part-written file is gone, and nothing is
        stopped or restored."""
        result, calls = _restore_main(
            tmp_path, safety_dump=True, failing=frozenset({"safety-dump"}),
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert "Pre-restore safety dump FAILED." in result.stdout
        assert "--skip-safety-dump. Refusing to drop the database otherwise." in result.stdout
        assert "cannot be written" not in result.stdout
        assert not list((tmp_path / "dumps").iterdir())
        assert not _begun(calls, _ACTS[1:]), calls

    @pytest.mark.parametrize("failing", [frozenset(), frozenset({"safety-dump"})],
                             ids=["pg_dump-finished", "pg_dump-cut-off"])
    def test_a_file_that_cannot_be_written_names_the_directory(self, tmp_path, failing):
        """The write failed after the directory passed its check, a full disk's
        case (here the directory has gone), whether or not ``pg_dump``'s end
        failed with it: the refusal names the directory, and no flag."""
        gone = tmp_path / "gone"
        result, _ = _restore_functions(
            tmp_path, 'BACKUP_LOCAL_DIR="$1"; take_safety_dump', str(gone),
            failing=failing,
        )
        assert result.returncode == 1, result.stdout + result.stderr
        assert f"The safety dump cannot be written in {gone}." in result.stdout
        assert "Nothing has been changed." in result.stdout
        assert "--skip-safety-dump" not in result.stdout + result.stderr
