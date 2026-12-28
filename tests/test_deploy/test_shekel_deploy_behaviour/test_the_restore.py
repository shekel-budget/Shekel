"""The restore after a failed release, one command (ruling#5486): the deploy started by its
third entry, ``shekel-restore.sh <version> <dump>``.

Each run drives the tree's own ``scripts/restore.sh`` with the stub ``docker``, so what is
observed is the restore production runs, under the environment the deploy hands it: the version
is one the record holds, the dump one a deploy took into the folder of dumps, and the version is
asked whether it can run on the database the dump holds; only then is the app stopped, the pin
written and the dump restored, and the version checked running healthy after.  Each refusal
before the stop has changed nothing: the pin is the failed release's, nothing was stopped and
no safety dump taken.
"""

from __future__ import annotations

import pathlib
import shlex

import pytest
from tests._empty import EMPTY_LIST

from ._helpers import (
    Command, Machine, Schema, _HEALTHY, _MIGRATION_BEARING, _NEW, _NEW_SHORT, _OLD, _OLD_SHORT,
    _UNHEALTHY, _as_read, _flat, _image_id, _said, _write_settings,
)
from .test_the_emergency_command import _alerts, _titles

#: The stamp a dump is taken at, which the version the restore returns to resolves.
_STAMP = "0001"

#: The version's migrations: it resolves :data:`_STAMP` and nothing after it.
_VERSION_MIGRATIONS = "0001_a.py\n"

#: The failed release's, the pin when a restore starts: it added two.
_FAILED_MIGRATIONS = "0001_a.py\n0002_b.py\n0003_c.py\n"

#: What a stack holds once the failed release's migrations are in the database: the version
#: before, the target of the way back, resolves the first alone.
_AFTER_THE_FAILURE = Schema(old_migrations=_FAILED_MIGRATIONS, new_migrations=_VERSION_MIGRATIONS,
                            stamped="0003")

#: The start restore.sh makes of the app, from the compose project its labels name.
_START = "--pull never -d app"


def _dump(stack, *, stamp: str = _STAMP, folder: pathlib.Path | None = None,
          name: str = f"shekel_prod_predeploy_{_NEW_SHORT}_20261221_000000.dump",
          whole: bool = True) -> pathlib.Path:
    """Write a dump as the stub's ``pg_dump`` writes one (``_stub_programs``), its payload this
    test's own, so the archive restored is told from any other.

    Args:
        stack: The stack whose folder of dumps it goes in, unless *folder* is given.
        stamp: The revision ``alembic_version`` held when it was taken; ``""`` for none.
        folder: Where it is written.
        name: Its file's name.
        whole: False for an archive cut short.

    Returns:
        Its path.
    """
    path = (folder or stack.backup_dir) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    body = f"PGDMP-FAKE|{stamp}|payload-of-this-test|ENDOFARCHIVE" if whole else (
        f"PGDMP-FAKE|{stamp}|payl")
    path.write_text(body, encoding="utf-8")
    return path


def _restore(stack, dump: pathlib.Path | str | list[str], *, script: pathlib.Path | None = None,
             machine: Machine = Machine(), answers: dict[str, str] | None = None):
    """Run the tree's restore of *dump* to :data:`_OLD`, after a failed release: the pin is the
    failed release's, :data:`_NEW`, which the record holds beside that version.

    Args:
        stack: The stack.
        dump: The dump's path, as the command is given it after the version, or the command's
            arguments whole.
        script: The entry it is run by, when not the restore's own.
        machine: What the run finds, as :meth:`_Stack.run` takes it.
        answers: The stubs' answers, over an app that reports healthy.

    Returns:
        The completed run.
    """
    stack.env_file.write_text(f"SHEKEL_IMAGE={_NEW}\n", encoding="utf-8")
    return stack.run(
        _AFTER_THE_FAILURE, machine=machine, answers={**_HEALTHY, **(answers or {})},
        command=Command(returning_to=_OLD, script=script or stack.restore,
                        args=dump if isinstance(dump, list) else [_OLD, str(dump)]))


def _changed_nothing(stack, result) -> None:
    """The pin is still the failed release's, nothing was stopped, restored or started, and no
    safety dump was taken.

    Args:
        stack: The stack.
        result: The completed run, which refused.
    """
    calls = stack.invocations
    assert result.returncode != 0, _said(result, calls)
    assert stack.pin == _NEW, _said(result, calls)
    assert not [call for call in calls if call.startswith(("stop", "compose"))], (
        _said(result, calls))
    assert not [call for call in calls if call.startswith("restored")], _said(result, calls)
    assert not list(stack.backup_dir.glob("pre_restore_safety_*")), _said(result, calls)


class TestARestoreReturnsToTheVersionOnTheDump:
    """The version is asked first, then the app is stopped, the pin written, the dump restored
    by ``scripts/restore.sh``, and the version seen running healthy."""

    def test_it_asks_then_stops_then_pins_then_restores_then_checks(self, stack):
        """Every act in its order, and the dump given is the one restored."""
        dump = _dump(stack)
        result = _restore(stack, dump)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        layout = next(i for i, call in enumerate(calls)
                      if call.startswith("run ") and _OLD in call and "owner_entrypoint" in call)
        stop = calls.index("stop probe-app")
        safety = next(i for i, call in enumerate(calls) if "pg_dump" in call)
        restored = calls.index(f"restored {dump.read_text(encoding='utf-8')}")
        start = next(i for i, call in enumerate(calls) if call.endswith(_START))
        assert layout < stop < safety < restored < start, _said(result, calls)
        assert ("exec --env POSTGRES_DB=shekel probe-db "
                "/docker-entrypoint-initdb.d/10-provision-roles.sh") in calls[restored:start], (
            _said(result, calls))
        # The start ran the image the pin named then, the version's: the pin was written before
        # the restore, whose start is the one that ran.
        running = (stack.root / "running-app").read_text(encoding="utf-8").strip()
        assert running == _image_id(_OLD), _said(result, calls)
        assert len(list(stack.backup_dir.glob("pre_restore_safety_*.sql.gz"))) == 1, (
            _said(result, calls))
        assert "Restore complete." in result.stdout, _said(result, calls)
        assert f"restore OK: {dump} restored, {_NEW_SHORT} -> {_OLD_SHORT}" in result.stdout, (
            _said(result, calls))

    def test_installed_files_of_another_commit_are_warned_of(self, stack):
        """As a rollback's: the version ran under its own commit's files, so it goes on, saying
        which install would put them back."""
        result = _restore(stack, _dump(stack),
                          answers={"FAKE_INSTALLED_VERSION": "r1." + "0" * 40 + "-1"})
        assert result.returncode == 0, _said(result, stack.invocations)
        said = _as_read(result.stdout)
        assert "WARN: production's installed files are not those of the commit" in said, said
        assert "sudo shekel-install " in said, said

    def test_it_alerts_that_the_restore_ran(self, stack):
        """The operator hears of it at once, as of a rollback."""
        settings, log = _alerts(stack)
        result = _restore(stack, _dump(stack), machine=Machine(settings=settings))
        assert result.returncode == 0, _said(result, stack.invocations)
        assert _titles(log) == ["Shekel restored"], _said(result, stack.invocations)

    def test_containers_running_another_image_fail_it(self, stack):
        """The containers do not run the version after the restore's start: refused, alerting,
        whatever the health check says."""
        settings, log = _alerts(stack)
        result = _restore(stack, _dump(stack), machine=Machine(settings=settings),
                          answers={"FAKE_REPIN_IMAGE_ID": "sha256:" + "c" * 64})
        assert result.returncode == 1, _said(result, stack.invocations)
        assert f"does not run {_OLD_SHORT} healthy" in _as_read(result.stderr), (
            _said(result, stack.invocations))
        assert _titles(log) == ["Shekel restore FAILED, app UNHEALTHY"], (
            _said(result, stack.invocations))

    def test_an_app_that_never_reports_healthy_fails_it(self, stack):
        """The containers run the version, but its app never reports healthy."""
        result = _restore(stack, _dump(stack), answers={"FAKE_HEALTH": "none"})
        assert result.returncode == 1, _said(result, stack.invocations)
        assert f"does not run {_OLD_SHORT} healthy" in _as_read(result.stderr), (
            _said(result, stack.invocations))

    def test_an_app_that_will_not_stop_ends_it_before_anything_is_changed(self, stack):
        """docker refuses the stop: no safety dump, no pin written, nothing restored or started.
        An app still serving would write between the safety dump and the restore, and what it
        wrote would be in neither."""
        result = _restore(stack, _dump(stack), answers={"FAKE_STOP_RC": "1"})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert calls[-1] == "stop probe-app", _said(result, calls)
        assert ("could not stop probe-app (docker's error is above). Nothing has been changed."
                in _as_read(result.stderr)), _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert not list(stack.backup_dir.glob("pre_restore_safety_*")), _said(result, calls)

    def test_a_restore_that_stops_part_way_says_so_with_the_pin_moved(self, stack):
        """restore.sh refuses (its safety dump fails): the pin is the version's, nothing is
        restored, and the run says to run it again once what stopped it is put right."""
        settings, log = _alerts(stack)
        result = _restore(stack, _dump(stack), machine=Machine(settings=settings),
                          answers={"FAKE_PGDUMP_RC": "1"})
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert not [call for call in calls if call.startswith("restored")], _said(result, calls)
        assert "did not run to its end" in _flat(result.stderr), _said(result, calls)
        assert _titles(log) == ["Shekel restore FAILED"], _said(result, calls)


class TestWhatItRefusesBeforeAnythingIsChanged:
    """A version, a dump or a tree the restore does not take, and a version that could not run
    on the database the dump holds: refused before the app is stopped."""

    def test_a_version_the_record_does_not_hold(self, stack):
        """Only a version that passed the check here and ran healthy (ruling#5291)."""
        result = _restore(stack, _dump(stack), machine=Machine(recorded=[_NEW]))
        _changed_nothing(stack, result)
        assert "the restore returns only to one of those" in _as_read(result.stderr)

    def test_a_version_this_machine_does_not_hold(self, stack):
        """It runs the copy held here and pulls nothing."""
        result = _restore(stack, _dump(stack), machine=Machine(held=[_NEW]))
        _changed_nothing(stack, result)
        assert f"holds no image {_OLD}" in _as_read(result.stderr)

    @pytest.mark.parametrize("where, why", [
        (lambda stack: "shekel_prod_predeploy_x.dump", "takes the dump's full path"),
        (lambda stack: stack.backup_dir / "absent.dump", "is no file"),
        (lambda stack: _dump(stack, folder=stack.root / "elsewhere"), "is not in"),
        (lambda stack: _dump(stack, name="shekel_20261221_000000.sql.gz"),
         "is not a dump a deploy took"),
    ], ids=["a-bare-name", "absent", "another-folder", "not-a-deploy-s"])
    def test_a_dump_it_does_not_take(self, stack, where, why):
        """A full path to a .dump file in the folder of dumps itself, and nothing else."""
        result = _restore(stack, where(stack))
        _changed_nothing(stack, result)
        assert why in _as_read(result.stderr), _said(result, stack.invocations)

    def test_a_link_in_the_folder_to_a_dump_elsewhere(self, stack):
        """The link is followed, and what it names is not in the folder."""
        link = stack.backup_dir / "shekel_prod_predeploy_link.dump"
        link.symlink_to(_dump(stack, folder=stack.root / "elsewhere"))
        result = _restore(stack, link)
        _changed_nothing(stack, result)
        assert "is not in" in _as_read(result.stderr), _said(result, stack.invocations)

    def test_a_dump_cut_short(self, stack):
        """It does not decode end to end."""
        result = _restore(stack, _dump(stack, whole=False))
        _changed_nothing(stack, result)
        assert "does not decode end to end" in _as_read(result.stderr)

    def test_a_dump_whose_stamp_the_version_cannot_resolve(self, stack):
        """The version's deploy would die at step 3 on the restored database."""
        result = _restore(stack, _dump(stack, stamp="0003"))
        _changed_nothing(stack, result)
        assert "the dump is stamped at: 0003" in result.stdout, _said(result, stack.invocations)
        assert f"{_OLD_SHORT} cannot resolve the revision the dump is stamped at" in (
            _as_read(result.stderr))

    def test_a_dump_without_a_stamp(self, stack):
        """No row of ``alembic_version`` to ask the version of."""
        result = _restore(stack, _dump(stack, stamp=""))
        _changed_nothing(stack, result)
        assert "could not read public.alembic_version from" in _as_read(result.stderr)

    def test_a_version_that_cannot_run_under_the_compose_files(self, stack):
        """As a rollback's target: its migrate container could not start."""
        result = _restore(stack, _dump(stack), answers={"FAKE_NEW_LAYOUT_RC": "1"})
        _changed_nothing(stack, result)
        assert "the TARGET image cannot run under the compose files in place" in (
            _as_read(result.stderr))

    def test_a_database_that_is_not_running(self, stack):
        """The dump cannot be read, nor restored."""
        result = _restore(stack, _dump(stack), answers={"FAKE_DB_RUNNING": "false"})
        _changed_nothing(stack, result)
        assert "is not running" in _as_read(result.stderr)

    @pytest.mark.parametrize("name", ["restore.sh", "_backup_lib.sh"])
    def test_a_tree_without_the_restore_or_its_library(self, stack, name):
        """Each is the tree's own, read only from there."""
        (stack.tree / "scripts" / name).unlink()
        result = _restore(stack, _dump(stack))
        _changed_nothing(stack, result)
        assert f"cannot load {stack.tree.resolve() / 'scripts' / name}," in result.stderr, (
            _said(result, stack.invocations))

    @pytest.mark.parametrize("where", [
        lambda stack: stack.tree / "scripts" / "restore.sh",
        lambda stack: stack.tree / "scripts" / "_backup_lib.sh",
        _dump,
    ], ids=["the-restore", "its-library", "the-dump"])
    def test_a_file_another_account_can_write(self, stack, where):
        """Checked as every file the deploy reads is."""
        path = where(stack)
        path.chmod(path.stat().st_mode | 0o020)
        dump = path if path.suffix == ".dump" else _dump(stack)
        result = _restore(stack, dump)
        _changed_nothing(stack, result)
        assert "is writable by another account" in _as_read(result.stderr)

    def test_a_docker_restore_sh_would_not_run(self, stack):
        """restore.sh runs docker by name, so a DOCKER named otherwise would split the two."""
        renamed = stack.bin_dir / "docker-cli"
        renamed.write_bytes((stack.bin_dir / "docker").read_bytes())
        renamed.chmod(0o755)
        result = _restore(stack, _dump(stack),
                          machine=Machine(settings={"SHEKEL_DOCKER": str(renamed)}))
        _changed_nothing(stack, result)
        assert "is not named docker" in _as_read(result.stderr)


class TestItsGrammar:
    """Two arguments, the version's full reference and the dump; -h prints the header."""

    @pytest.mark.parametrize("args", [[], [_OLD], [_OLD, "/a.dump", "/b.dump"],
                                      ["--rollback", _OLD, "/a.dump"]],
                             ids=["none", "one", "three", "a-deploy-s-flag"])
    def test_another_count_is_refused(self, stack, args):
        """Refused with status 2, before docker is called."""
        result = _restore(stack, args)
        assert result.returncode == 2, _said(result, stack.invocations)
        assert "takes two arguments" in _as_read(result.stderr)
        assert stack.invocations == EMPTY_LIST, _said(result, stack.invocations)

    def test_a_version_not_a_full_reference_is_refused(self, stack):
        """A digest alone names no address."""
        result = _restore(stack, ["sha256:" + "a" * 64, "/a.dump"])
        assert result.returncode == 2, _said(result, stack.invocations)
        assert "takes the version as <address>@sha256:" in _as_read(result.stderr)
        assert stack.invocations == EMPTY_LIST, _said(result, stack.invocations)

    def test_help_prints_the_header_naming_the_restore(self, stack):
        """The same header as the deploy's, which names its third entry."""
        result = _restore(stack, ["-h"])
        assert result.returncode == 0, result.stderr
        assert "shekel-restore.sh <address>@sha256:abc... <dump>" in result.stdout


class TestTheRefusalsRestoreRunsAsPrinted:
    """A failed release refuses its rollback and names the restore; that line, run as printed,
    returns production to the previous version on the dump the deploy took."""

    def test_the_named_restore_returns_to_the_previous_version(self, stack):
        """The deploy's own dump, taken at the stamp the previous version resolves."""
        failed = stack.run(_MIGRATION_BEARING, answers=_UNHEALTHY)
        named = [line for line in failed.stdout.splitlines() if "shekel-restore" in line]
        assert len(named) == 1, _said(failed, stack.invocations)
        *command, version, dump = shlex.split(named[0].removeprefix("[shekel-deploy]"))
        assert command == ["sudo", "shekel-restore"], _said(failed, stack.invocations)
        _write_settings(stack.script, stack.settings())
        result = stack.run(Schema(new_migrations="0001_a.py\n", old_migrations=_FAILED_MIGRATIONS,
                                  stamped="0003"),
                           command=Command(script=stack.restore, returning_to=version,
                                           args=[version, dump]), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert f"restored PGDMP-FAKE|{_STAMP}|payload|ENDOFARCHIVE" in calls, (
            _said(result, calls))

    def test_the_alert_names_the_restart_and_the_restore_as_printed(self, stack):
        """The alert, read first and away from the terminal, carries both ways out whole."""
        settings, log = _alerts(stack)
        failed = stack.run(_MIGRATION_BEARING, machine=Machine(settings=settings),
                           answers=_UNHEALTHY)
        alert = log.read_text(encoding="utf-8")
        restore = f"sudo shekel-restore {_OLD} '{stack.dumps[0]}'"
        restart = f"cd {stack.shekel_dir} && sudo docker compose up -d app"
        for way_out in (restart, restore):
            assert way_out in failed.stdout, _said(failed, stack.invocations)
            assert way_out in alert, alert
