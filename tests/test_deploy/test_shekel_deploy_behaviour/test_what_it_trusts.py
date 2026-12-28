"""What a run will read: files no account but root and the one running it can change
(``trusted``), and settings in the one shape its file takes (``load_settings``).

step#5223, task#5297.  Root runs production's deploy, so a file it reads that another account
can write, or a folder above one that another account can rename, lets that account decide
what root's deploy does.  Each case here makes one such path writable by others, and the run
must stop before docker is called once, the pin untouched.  An entry another account owns is
the check's other arm, which ``test_another_accounts_file`` makes, as root in a container.
"""

from __future__ import annotations

import pathlib

import pytest

from tests._empty import EMPTY_LIST
from tests._repo_root import REPO_ROOT

from ._helpers import (
    Command, Machine, _HEALTHY, _NEW, _NO_MIGRATIONS, _OLD, _flat, _said, _write_tree,
)


def _refused(stack, result, entry: pathlib.Path, why: str) -> None:
    """Assert *result* stopped on *entry*, saying *why*, before any docker call or the pin.

    Args:
        stack: The stack the run used.
        result: The completed run.
        entry: The path the refusal must name.
        why: What the refusal must say of it.
    """
    calls = stack.invocations
    assert result.returncode == 1, _said(result, calls)
    assert f"ERROR: {entry}" in result.stderr, _said(result, calls)
    assert why in _flat(result.stderr), _said(result, calls)
    assert "Refusing to run; nothing has been changed." in _flat(result.stderr), (
        _said(result, calls))
    assert calls == EMPTY_LIST, f"docker was called before the refusal.  {_said(result, calls)}"
    assert stack.pin == _OLD, _said(result, calls)


def _record(stack) -> pathlib.Path:
    """The stack's record of checked versions, written first so there is a file to open.

    Args:
        stack: The stack whose record it is.

    Returns:
        Its path.
    """
    stack.record_file.write_text(f"{_OLD}\n", encoding="utf-8")
    return stack.record_file


#: Each path a run reads, by how to find it from the stack, and the bits that open it to
#: others.  The script's own file is checked first of all, by the path it was started by.
_OPENED = {
    "the script": (lambda stack: stack.script, 0o020),
    "its functions": (lambda stack: stack.tree / "deploy" / "_shekel_deploy_lib.sh", 0o020),
    "its refusals": (lambda stack: stack.tree / "deploy" / "_shekel_deploy_refusals.sh", 0o020),
    "its run": (lambda stack: stack.tree / "deploy" / "_shekel_deploy_run.sh", 0o020),
    "its move": (lambda stack: stack.tree / "deploy" / "_shekel_deploy_major.sh", 0o020),
    "its restore's run": (lambda stack: stack.tree / "deploy" / "_shekel_deploy_restore.sh",
                          0o020),
    "the running-check": (lambda stack: stack.tree / "scripts" / "_container_lib.sh", 0o002),
    "the tree's deploy folder": (lambda stack: stack.tree / "deploy", 0o020),
    "the tree's own folder": (lambda stack: stack.tree, 0o002),
    "the docker it runs": (lambda stack: stack.bin_dir / "docker", 0o020),
    "the folder holding docker": (lambda stack: stack.bin_dir, 0o002),
    "the pacman it runs": (lambda stack: stack.bin_dir / "pacman", 0o020),
    "the stack's folder": (lambda stack: stack.shekel_dir, 0o020),
    "the pin's file": (lambda stack: stack.env_file, 0o020),
    "the dumps' folder": (lambda stack: stack.backup_dir, 0o020),
    "the record of checked versions": (_record, 0o002),
    "the record's folder": (lambda stack: stack.record_file.parent, 0o020),
}


class TestAPathOthersCanWriteStopsTheRun:
    """Every file a run reads, every folder above one, and the folders it writes into."""

    @pytest.mark.parametrize("name", list(_OPENED))
    def test_a_path_writable_by_another_account_is_refused(self, stack, name):
        """Opened to its group or to everyone: refused, naming it, before docker is called."""
        where, bits = _OPENED[name]
        path = where(stack)
        path.chmod(path.stat().st_mode | bits)
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        _refused(stack, result, path, "is writable by another account")

    def test_the_settings_file_writable_by_another_account_is_refused(self, stack):
        """The file the run takes its settings from, holding the stack's own, so a check that
        let it through would still drive the stub and never production's defaults."""
        settings = stack.tree / "deploy" / "shekel-deploy.conf"
        settings.write_text(
            "".join(f"{key}={value}\n" for key, value in stack.settings().items()),
            encoding="utf-8",
        )
        settings.chmod(0o666)
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings_file=False), answers=_HEALTHY)
        _refused(stack, result, settings, "is writable by another account")

    def test_an_entry_deep_in_the_stack_s_folder_is_refused(self, stack):
        """Compose reads the stack's folder whole, so an entry at any depth counts."""
        deep = stack.shekel_dir / "secrets" / "owner_role_password"
        deep.parent.mkdir()
        deep.write_text("x\n", encoding="utf-8")
        deep.chmod(0o646)
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        _refused(stack, result, deep, "is writable by another account")

    def test_a_folder_of_the_stack_that_cannot_be_listed_is_refused(self, stack):
        """A folder in the stack's the run cannot open: what it could not list it could not
        check, so it refuses rather than pass over it, naming the stack's folder."""
        closed = stack.shekel_dir / "secrets"
        closed.mkdir()
        closed.chmod(0o000)
        try:
            result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        finally:
            closed.chmod(0o700)
        _refused(stack, result, stack.shekel_dir, "holds an entry this account cannot list")

    def test_the_ntfy_token_s_folder_is_refused_though_the_token_is_absent(self, stack):
        """The token is sent to ntfy, so the folder it would be read from counts before any
        token is there: another account could put a link to any file of root's in it."""
        tokens = stack.root / "tokens"
        tokens.mkdir()
        tokens.chmod(0o777)
        settings = {"SHEKEL_NTFY_TOKEN_FILE": str(tokens / "token")}
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings=settings), answers=_HEALTHY)
        _refused(stack, result, tokens, "is writable by another account")


def _stand_in(stack, function: str) -> None:
    """Have *function* stand in for a builtin or a program the run uses, from before it checks
    the stack's folder.

    The script starts itself again with an environment of its own, so nothing put in the
    caller's reaches it.  The stack's own copy of ``scripts/_container_lib.sh`` does: the
    script loads it first, and bash finds a function before a builtin or a program.

    Args:
        stack: The stack whose copy of the file gains the function.
        function: Its definition, as bash.
    """
    loaded = stack.tree / "scripts" / "_container_lib.sh"
    loaded.write_text(f"{loaded.read_text(encoding='utf-8')}\n{function}\n", encoding="utf-8")


class TestTheStacksFolderIsJudgedOnAWholeList:
    """The entries of the stack's folder come from a list ``find`` makes, which says itself that
    it is whole (step#6712).  Bash can lose how a program it read from ended, once in a while and
    more often on a busy machine, so what it answers of one decides nothing."""

    def test_a_shell_that_lost_how_find_ended_still_deploys(self, stack):
        """``wait`` answers 127 of every child, as bash does of one whose end it lost: the list
        is whole and nothing in the folder is another account's, so the deploy goes through."""
        _stand_in(stack, 'wait() { builtin wait "$@"; return 127; }')
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)

    @pytest.mark.parametrize("function", [
        "find() { return 127; }",
        'find() { /usr/bin/find "$@"; return 1; }',
        'find() { /usr/bin/find "$@"; kill -9 "$BASHPID"; }',
    ], ids=["missing", "failed-at-its-end", "its-shell-killed"])
    def test_a_list_find_did_not_finish_is_refused(self, stack, function):
        """No list, or one that names the folder's link, which is safe, and whose ``find`` then
        failed or whose shell was killed: a name in it does not say it is whole, so the run
        refuses, naming the stack's folder."""
        (stack.shekel_dir / "link").symlink_to(stack.env_file)
        _stand_in(stack, function)
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        _refused(stack, result, stack.shekel_dir, "holds an entry this account cannot list")


class TestTheAlertsTokenIsTheStacksOwn:
    """The alerts go with production's own token, in the stack's secrets folder (ruling#5544),
    root's as everything there is, so no other account can empty it and silence an alert."""

    def test_a_run_naming_no_token_sends_the_one_in_the_stack_s_secrets(self, stack):
        """A deploy whose settings name no token sends its alert with the one in
        ``secrets/ntfy_token`` in the stack's folder, which the stub ``curl`` records."""
        token = stack.shekel_dir / "secrets" / "ntfy_token"
        token.parent.mkdir()
        token.write_text("the-stack-s-token\n", encoding="utf-8")
        log = stack.root / "curl.log"
        curl = stack.bin_dir / "curl"
        curl.write_text("#!/usr/bin/env bash\n" f"printf '%s\\n' \"$@\" >>'{log}'\n",
                        encoding="utf-8")
        curl.chmod(0o755)
        result = stack.run(_NO_MIGRATIONS,
                           machine=Machine(settings={"SHEKEL_NTFY_TOKEN_FILE": None}),
                           answers=_HEALTHY)
        assert result.returncode == 0, _said(result, stack.invocations)
        assert "Authorization: Bearer the-stack-s-token" in (
            log.read_text(encoding="utf-8").splitlines()), _said(result, stack.invocations)


class TestLinksAreFollowedAndJudged:
    """A link is followed as the kernel follows it, and the folders on both sides count."""

    def test_a_link_in_the_stack_into_an_open_folder_is_refused(self, stack):
        """The stack's compose file a link into a folder others can write: refused, naming
        that folder, though the link and the stack's folder are the runner's."""
        elsewhere = stack.root / "open"
        elsewhere.mkdir()
        target = elsewhere / "docker-compose.yml"
        target.write_text("services: {}\n", encoding="utf-8")
        elsewhere.chmod(0o777)
        (stack.shekel_dir / "docker-compose.yml").symlink_to(target)
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        _refused(stack, result, elsewhere, "is writable by another account")

    def test_a_link_to_the_script_from_an_open_folder_is_refused(self, stack):
        """Started through a link that sits in a folder others can write, which could be
        pointed at another script: refused, naming that folder."""
        launcher = stack.root / "open-bin"
        launcher.mkdir()
        (launcher / "shekel-deploy").symlink_to(stack.script)
        launcher.chmod(0o777)
        result = stack.run(_NO_MIGRATIONS, command=Command(script=launcher / "shekel-deploy"),
                           answers=_HEALTHY)
        _refused(stack, result, launcher, "is writable by another account")

    def test_a_relative_link_through_a_folder_above_is_followed(self, stack):
        """A link holding ``..`` resolves against the folder holding it: the open folder it
        reaches is the one refused."""
        open_folder = stack.root / "shared"
        open_folder.mkdir()
        target = open_folder / "docker"
        target.write_bytes((stack.bin_dir / "docker").read_bytes())
        target.chmod(0o755)
        open_folder.chmod(0o777)
        link = stack.bin_dir / "docker-link"
        link.symlink_to(pathlib.Path("..") / "shared" / "docker")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings={"SHEKEL_DOCKER": str(link)}),
                           answers=_HEALTHY)
        _refused(stack, result, open_folder, "is writable by another account")


class TestAStickyFolderAbove:
    """A sticky folder, as /tmp is, may be open to others above a path: none of them can
    rename or remove an entry they do not own.  At a path's end it may not."""

    def test_a_tree_under_a_sticky_open_folder_runs(self, stack, tmp_path):
        """The control: the tree in a folder of mode 1777, its own entries the runner's."""
        sticky = tmp_path / "sticky"
        sticky.mkdir()
        sticky.chmod(0o1777)
        script = _write_tree(sticky / "tree")
        result = stack.run(_NO_MIGRATIONS, command=Command(script=script), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)

    def test_a_sticky_open_folder_a_run_writes_into_is_refused(self, stack):
        """The dumps' folder of mode 1777: another account could put a name there first."""
        stack.backup_dir.chmod(0o1777)
        result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
        _refused(stack, result, stack.backup_dir, "is writable by another account")


class TestTheSettingsFileTakesOneShape:
    """``load_settings``: blank lines, ``#`` comments and ``SHEKEL_<NAME>=value`` lines whose key
    the script reads a default for, each once, each with a value.  Anything else stops the run
    before docker is called, so a typo never leaves a default in force unnoticed."""

    @pytest.mark.parametrize("lines, why", [
        (["SHEKEL_BACKUPDIR=/elsewhere"], "sets SHEKEL_BACKUPDIR, which"),
        (["SHEKEL_DIR = /elsewhere"], "is not KEY=value with a SHEKEL_ key."),
        (["export SHEKEL_DIR=/elsewhere"], "is not KEY=value with a SHEKEL_ key."),
        (["DOCKER_HOST=tcp://elsewhere:2375"], "is not KEY=value with a SHEKEL_ key."),
        (["SHEKEL_DB_USER="], "gives SHEKEL_DB_USER no value."),
    ], ids=["unknown-key", "spaced", "exported", "not-shekel", "empty"])
    def test_a_line_of_another_shape_is_refused(self, stack, lines, why):
        """Each after the stack's own lines, so the line refused is the last."""
        settings = stack.tree / "deploy" / "shekel-deploy.conf"
        own = "".join(f"{key}={value}\n" for key, value in stack.settings().items())
        settings.write_text(own + "".join(f"{line}\n" for line in lines), encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings_file=False), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        number = len(stack.settings()) + len(lines)
        assert f"{settings}, line {number}, {why}" in _flat(result.stderr), (
            _said(result, calls))
        assert calls == EMPTY_LIST, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_a_key_given_twice_is_refused(self, stack):
        """The second ``SHEKEL_DIR`` names its line."""
        settings = stack.tree / "deploy" / "shekel-deploy.conf"
        own = "".join(f"{key}={value}\n" for key, value in stack.settings().items())
        settings.write_text(own + "# a comment\n\nSHEKEL_DIR=/elsewhere\n", encoding="utf-8")
        result = stack.run(_NO_MIGRATIONS, machine=Machine(settings_file=False), answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        number = len(stack.settings()) + 3
        assert f"{settings}, line {number}, sets SHEKEL_DIR a second time." in _flat(
            result.stderr), _said(result, calls)
        assert calls == EMPTY_LIST, _said(result, calls)

    def test_a_value_is_taken_as_written(self, stack):
        """No expansion and nothing run: a value holding ``$(...)`` is a path that holds it,
        so the stack's folder named so is one that does not exist, and nothing ran."""
        marker = stack.root / "ran"
        result = stack.run(_NO_MIGRATIONS,
                           machine=Machine(settings={"SHEKEL_DIR": f"$(touch {marker})"}),
                           answers=_HEALTHY)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert not marker.exists(), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)

    def test_production_s_settings_file_sets_nothing(self):
        """The repository's file, which production's tree installs, holds comments alone, so
        each of production's values has one home: its line in the script."""
        lines = (REPO_ROOT / "deploy" / "shekel-deploy.conf").read_text(
            encoding="utf-8").splitlines()
        assert not [line for line in lines if line and not line.startswith("#")], lines
