"""The launcher production's ``shekel-deploy`` runs: it starts the deploy of the tree it sits
in as a unit of root's service manager, handing it every argument as typed and handing
``systemd-run`` none of the caller's environment (step#5223, task#5297, ruling#5376), and the
unit holds the lock every install takes for the run's whole length (task#5299).

The launcher names ``systemd-run`` and ``homelab-apply-hold`` by full path, as root's copy must, so
nothing of a caller's can put another program in its place, and a test cannot either without a
mount namespace of its own.  So each test runs a tree whose launcher's one
``/usr/bin/systemd-run`` is a stub's path, and whose one ``/usr/bin/homelab-apply-hold`` is this
checkout's (``forge/host/alone.py``), taking a lock that is a file of the test's.  The stub
records what it was handed, then starts the command, as systemd starts a unit's, and the tree's
deploy is a stub that records how it was started and whether the lock was held.  What
``systemd-run`` itself does with the command (the unit, the system log, the stream, a killed
reader, one run at a time) is systemd's, measured on 2026-12-21 and recorded in the launcher's
header.
"""

from __future__ import annotations

import fcntl
import pathlib
import subprocess
import sys

import pytest

from tests._repo_root import REPO_ROOT

from ._helpers import _marker_program, _write_tree


#: What the launcher runs, by the full path the tests put a stub's in place of.
_SYSTEMD_RUN = "/usr/bin/systemd-run"


#: The command the unit starts the deploy by, which takes the lock and becomes it:
#: homelab-apply's, whose package test holds this file's to be one it installs.
_HOLD = "/usr/bin/homelab-apply-hold"


#: That command of this checkout's, but for its lock.
_TEST_HOLD = """#!{python} -EsB
import pathlib, sys
sys.path.insert(0, {modules!r})
import alone
alone.LOCK = pathlib.Path({lock!r})
alone.main(sys.argv[1:])
"""


#: The options the launcher hands ``systemd-run`` ahead of the deploy's command, each measured
#: (the launcher's header): one run at a time, unloaded after a failure, its arguments
#: unexpanded, waited on and streamed from the system log without the journal's prefixes, and
#: given the time a stopped run needs to bring back what a database move stopped (task#5631).
_OPTIONS = {
    "--unit=shekel-deploy", "--collect", "--expand-environment=no", "--wait", "--verbose",
    "--quiet", "--output=cat", "--property=TimeoutStopSec=10min",
}


#: The status the stub deploy exits with, which a deploy never does.
_STUB_STATUS = 7


#: The stub deploy.  Started again with an environment of its own, as the deploy starts itself
#: (its "Nothing of the caller's"), it records how it was started, NUL-separated, and whether
#: the lock was held, by trying to take it on a descriptor of its own, then answers on both
#: streams and exits with a status of its own.
_STUB_DEPLOY = """#!/usr/bin/bash
if [ "${{AGAIN:-}}" != yes ]; then
    exec /usr/bin/env -i AGAIN=yes /usr/bin/bash "$0" "$@"
fi
printf '%s\\0' "$0" "$@" >'{started}'
if /usr/bin/flock --nonblock '{lock}' /usr/bin/true; then
    printf 'free' >'{held}'
else
    printf 'held' >'{held}'
fi
printf 'the deploy on stdout\\n'
printf 'the deploy on stderr\\n' >&2
exit {status}
"""


class _Launch:
    """An installed layout around a tree's launcher, with a stub ``systemd-run`` and a stub
    deploy.

    The layout is production's (``packages/homelab-shekel``): the tree, and a link to its launcher
    by the command's name, ``shekel-deploy``, the emergency command ``shekel-deploy-unchecked``
    or a restore, ``shekel-restore`` or ``shekel-restore-unchecked``.
    """

    def __init__(self, root: pathlib.Path, name: str = "shekel-deploy") -> None:
        """Write the layout and the stubs under *root*; :attr:`script` is the tree's deploy.

        Args:
            root: The test's folder.
            name: The name of the link to the launcher, the command the caller runs.
        """
        self.handed = root / "handed"
        self.lock = root / "lock"
        self.started = root / "started"
        self.held = root / "held"
        stub = root / "systemd-run"
        # The stub records its arguments and the environment it was started with, each
        # NUL-separated, then starts the command after its options, as the unit's.
        stub.write_text(
            "#!/usr/bin/bash\n"
            f"printf '%s\\0' \"$@\" >'{self.handed}.argv'\n"
            f"/usr/bin/cat /proc/$$/environ >'{self.handed}.environ'\n"
            'while [ "$1" != -- ]; do shift; done\n'
            "shift\n"
            'exec "$@"\n',
            encoding="utf-8",
        )
        stub.chmod(0o755)
        self.script = _write_tree(root / "tree")
        self.script.write_text(_STUB_DEPLOY.format(
            started=self.started, lock=self.lock, held=self.held, status=_STUB_STATUS),
            encoding="utf-8")
        self.hold = root / "homelab-apply-hold"
        self.hold.write_text(_TEST_HOLD.format(
            python=sys.executable, modules=str(REPO_ROOT / "forge" / "host"),
            lock=str(self.lock)), encoding="utf-8")
        self.hold.chmod(0o755)
        launcher = self.script.parent / "shekel-deploy-launcher.sh"
        text = launcher.read_text(encoding="utf-8")
        for program, ours in ((_SYSTEMD_RUN, stub), (_HOLD, self.hold)):
            assert text.count(program) == 1, (
                f"{launcher} names {program} {text.count(program)} times, where it runs it "
                "once, by that path: these tests put their own in its place")
            text = text.replace(program, str(ours))
        launcher.write_text(text, encoding="utf-8")
        self.command = root / "usr-local-bin" / name
        self.command.parent.mkdir()
        self.command.symlink_to(launcher)

    def run(self, *arguments: str,
            environment: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Run ``shekel-deploy`` with *arguments*, in *environment* when given.

        Args:
            *arguments: What the caller types after ``shekel-deploy``.
            environment: The caller's environment; this process's when None.

        Returns:
            The finished run.
        """
        return subprocess.run(
            [str(self.command), *arguments], env=environment, capture_output=True,
            text=True, timeout=30, check=False,
        )

    def argv(self) -> list[str]:
        """The arguments the stub ``systemd-run`` was handed, in order."""
        return _nul_separated(self.handed.parent / f"{self.handed.name}.argv")

    def environ(self) -> bytes:
        """The environment the stub ``systemd-run`` was started with, as the kernel holds it."""
        return (self.handed.parent / f"{self.handed.name}.environ").read_bytes()

    def deploy_started(self) -> list[str]:
        """How the stub deploy was started: the path it was started by, then its arguments."""
        return _nul_separated(self.started)


def _nul_separated(path: pathlib.Path) -> list[str]:
    """The NUL-separated fields of the file at *path*.

    Args:
        path: The file a stub wrote.

    Returns:
        Its fields, in order.
    """
    return path.read_bytes().decode("utf-8").split("\0")[:-1]


def _options(argv: list[str]) -> set[str]:
    """The options handed to ``systemd-run`` ahead of the first ``--``.

    Args:
        argv: The arguments the stub was handed.

    Returns:
        The options before it.
    """
    assert "--" in argv, f"systemd-run was handed no `--` ahead of the command: {argv}"
    return set(argv[:argv.index("--")])


def _said(result: subprocess.CompletedProcess[str]) -> str:
    """A finished run's status and output, for an assertion's message.

    Args:
        result: The run.

    Returns:
        Its exit status, standard output and standard error.
    """
    return f"exit {result.returncode}\nstdout: {result.stdout}\nstderr: {result.stderr}"


class TestTheLauncher:
    """``shekel-deploy`` starts its tree's deploy through ``systemd-run`` and nothing else."""

    def test_it_starts_the_deploy_of_the_tree_it_resolves_to(self, tmp_path):
        """Started through ``shekel-deploy``, with a caller's hostile environment, it hands
        ``systemd-run`` its options, then ``homelab-apply-hold`` by full path starting the deploy
        beside the launcher it resolves to, and no environment at all; its status and output are
        the deploy's."""
        launch = _Launch(tmp_path)
        marker = tmp_path / "caller-ran.log"
        callers_bin = tmp_path / "callers-bin"
        for program in ("env", "readlink", "systemd-run", "bash", "python3",
                        "homelab-apply-hold"):
            _marker_program(callers_bin, program, marker)
        bash_env = tmp_path / "bash_env.sh"
        bash_env.write_text(f"printf 'BASH_ENV\\n' >>'{marker}'\n", encoding="utf-8")
        result = launch.run("--dry-run", environment={
            "PATH": f"{callers_bin}:/usr/bin",
            "BASH_ENV": str(bash_env),
            # A function named for a builtin the launcher runs is found before the builtin.
            "BASH_FUNC_set%%": f"() {{ printf 'set\\n' >>'{marker}'; }}",
            "BASH_FUNC_exec%%": f"() {{ printf 'exec\\n' >>'{marker}'; }}",
            "SHEKEL_IMAGE": f"registry.example/decoy@sha256:{'d' * 64}",
            "SYSTEMD_LOG_LEVEL": "debug",
        })
        said = _said(result)
        assert result.returncode == _STUB_STATUS, said
        assert result.stdout == "the deploy on stdout\n", said
        assert result.stderr == "the deploy on stderr\n", said
        assert not marker.exists(), (
            f"the caller's {marker.read_text(encoding='utf-8').split()} ran.  {said}")
        argv = launch.argv()
        assert _options(argv) == _OPTIONS, said
        assert argv[argv.index("--") + 1:] == [
            str(launch.hold), str(launch.script.resolve()), "--dry-run"], argv
        assert launch.environ() == b"", launch.environ()
        assert launch.deploy_started() == [str(launch.script.resolve()), "--dry-run"], said

    def test_each_argument_reaches_the_deploy_as_typed(self, tmp_path):
        """Arguments the shell or ``systemd-run`` could rewrite, split or read as their own (a
        variable, a specifier, a space, a newline, an empty one, a ``--`` and options of
        ``systemd-run``'s and Python's) reach the deploy in order, unchanged: the deploy's
        parse is the one that judges them."""
        launch = _Launch(tmp_path)
        arguments = ("--rollback", "${HOME}", "$PATH", "%h", "a b", "x\ny", "", "--",
                     "--unit=another", "-p", "User=nobody", "-c", "--help")
        result = launch.run(*arguments)
        assert result.returncode == _STUB_STATUS, _said(result)
        assert launch.deploy_started() == [str(launch.script.resolve()), *arguments], (
            launch.deploy_started())


class TestTheNameChoosesTheDeploy:
    """The launcher started as ``shekel-deploy-unchecked`` runs the emergency command's entry,
    started as ``shekel-restore`` or ``shekel-restore-unchecked`` that restore's (ruling#5486),
    and started by any other name the deploy that checks (task#5298): no argument chooses."""

    @pytest.mark.parametrize("name, entry", [
        ("shekel-deploy-unchecked", "shekel-deploy-unchecked.sh"),
        ("shekel-restore", "shekel-restore.sh"),
        ("shekel-restore-unchecked", "shekel-restore-unchecked.sh"),
    ], ids=["the-emergency-command", "the-restore", "the-unchecked-restore"])
    def test_a_command_of_its_own_starts_its_entry(self, tmp_path, name, entry):
        """Through its command's name: the entry beside the deploy, not resolved, since the
        deploy takes which it is from that path."""
        launch = _Launch(tmp_path, name=name)
        result = launch.run("--dry-run")
        assert result.returncode == _STUB_STATUS, _said(result)
        assert _options(launch.argv()) == _OPTIONS, launch.argv()
        assert launch.deploy_started() == [
            str(launch.script.resolve().parent / entry), "--dry-run"], launch.deploy_started()

    @pytest.mark.parametrize("name", ["shekel-deploy-launcher.sh", "shekel-deploy-unchecked.sh",
                                      "Shekel-Deploy-Unchecked", "shekel-restore.sh",
                                      "Shekel-Restore", "shekel-restore-unchecked.sh"])
    def test_any_other_name_starts_the_deploy_that_checks(self, tmp_path, name):
        """The launcher's own file name, the entry's and another spelling: the deploy."""
        launch = _Launch(tmp_path, name=name)
        result = launch.run("--no-verify")
        assert result.returncode == _STUB_STATUS, _said(result)
        assert launch.deploy_started() == [str(launch.script.resolve()), "--no-verify"], (
            launch.deploy_started())


class TestTheLock:
    """The unit takes the lock every install takes before it opens the deploy, and the deploy
    holds it to its end (task#5299)."""

    def test_the_deploy_runs_holding_the_lock(self, tmp_path):
        """The deploy, started again with an environment of its own as the real one starts
        itself, still holds it: a take of its own is refused."""
        launch = _Launch(tmp_path)
        result = launch.run("--dry-run")
        assert result.returncode == _STUB_STATUS, _said(result)
        assert launch.held.read_text(encoding="utf-8") == "held"

    @pytest.mark.parametrize("name", ["shekel-deploy", "shekel-deploy-unchecked",
                                      "shekel-restore", "shekel-restore-unchecked"])
    def test_while_an_install_holds_it_nothing_runs(self, tmp_path, name):
        """An install holds the lock: the deploy, the emergency command and the restores are each
        refused, saying so, and their entry never starts.  Once it is let go, each runs."""
        launch = _Launch(tmp_path, name=name)
        with launch.lock.open("w", encoding="utf-8") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            result = launch.run("--dry-run")
        said = _said(result)
        assert result.returncode == 1, said
        assert result.stdout == "", said
        assert result.stderr == (
            "homelab-apply-hold: refused: an install, or a deploy or restore of production's, is "
            f"running, holding {launch.lock}: nothing was changed; run it again once that "
            "ends\n"), said
        assert not launch.started.exists(), launch.deploy_started()
        assert launch.run("--dry-run").returncode == _STUB_STATUS
