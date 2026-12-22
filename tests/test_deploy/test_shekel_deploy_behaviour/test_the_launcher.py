"""The launcher production's ``shekel-deploy`` runs: it starts the deploy of the tree it sits
in as a unit of root's service manager, handing it every argument as typed and handing
``systemd-run`` none of the caller's environment (step#5223, task#5297, ruling#5376).

The launcher names ``systemd-run`` by full path, as root's copy must, so nothing of a caller's
can put another program in its place, and a test cannot either without a mount namespace of
its own.  So each test runs a tree whose launcher's one ``/usr/bin/systemd-run`` is a stub's
path, the stub recording what it was handed: the launcher's whole act is the command it hands
``systemd-run``.  What ``systemd-run`` then does with that command (the unit, the system log,
the stream, a killed reader, one run at a time) is systemd's, measured on 2026-12-21 and
recorded in the launcher's header.
"""

from __future__ import annotations

import pathlib
import subprocess

import pytest

from ._helpers import _marker_program, _write_tree


#: What the launcher runs, by the full path the tests put a stub's in place of.
_SYSTEMD_RUN = "/usr/bin/systemd-run"


#: The options the launcher hands ``systemd-run`` ahead of the deploy's command, each measured
#: (the launcher's header): one run at a time, unloaded after a failure, its arguments
#: unexpanded, waited on and streamed from the system log without the journal's prefixes.
_OPTIONS = {
    "--unit=shekel-deploy", "--collect", "--expand-environment=no", "--wait", "--verbose",
    "--quiet", "--output=cat",
}


#: The status the stub ``systemd-run`` exits with, which a deploy never does.
_STUB_STATUS = 7


class _Launch:
    """An installed layout around a tree's launcher, with a stub ``systemd-run``.

    The layout is production's: the tree in a folder of its commit, a ``current`` link to it,
    and a link to the launcher through ``current``, ``shekel-deploy``, the emergency command
    ``shekel-deploy-unchecked`` or the restore ``shekel-restore``, as the installer lays it out
    (task#5299).
    """

    def __init__(self, root: pathlib.Path, name: str = "shekel-deploy") -> None:
        """Write the layout and the stub under *root*; :attr:`script` is the commit's deploy.

        Args:
            root: The test's folder.
            name: The name of the link to the launcher, the command the caller runs.
        """
        self.handed = root / "handed"
        stub = root / "systemd-run"
        # The stub records its arguments and the environment it was started with, each
        # NUL-separated, then answers on both streams and exits with a status of its own.
        stub.write_text(
            "#!/usr/bin/bash\n"
            f"printf '%s\\0' \"$@\" >'{self.handed}.argv'\n"
            f"/usr/bin/cat /proc/$$/environ >'{self.handed}.environ'\n"
            "printf 'the stub on stdout\\n'\n"
            "printf 'the stub on stderr\\n' >&2\n"
            f"exit {_STUB_STATUS}\n",
            encoding="utf-8",
        )
        stub.chmod(0o755)
        commit = root / "installed" / "commit-a"
        self.script = _write_tree(commit)
        launcher = self.script.parent / "shekel-deploy-launcher.sh"
        text = launcher.read_text(encoding="utf-8")
        assert text.count(_SYSTEMD_RUN) == 1, (
            f"{launcher} names {_SYSTEMD_RUN} {text.count(_SYSTEMD_RUN)} times, where it "
            "runs it once, by that path: these tests put their stub in its place")
        launcher.write_text(text.replace(_SYSTEMD_RUN, str(stub)), encoding="utf-8")
        (root / "installed" / "current").symlink_to("commit-a")
        self.command = root / "usr-local-bin" / name
        self.command.parent.mkdir()
        self.command.symlink_to(root / "installed" / "current" / "deploy" / launcher.name)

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
        return (self.handed.parent / f"{self.handed.name}.argv").read_bytes().decode(
            "utf-8").split("\0")[:-1]

    def environ(self) -> bytes:
        """The environment the stub ``systemd-run`` was started with, as the kernel holds it."""
        return (self.handed.parent / f"{self.handed.name}.environ").read_bytes()


def _split(argv: list[str]) -> tuple[set[str], list[str]]:
    """Split ``systemd-run``'s arguments at the first ``--``.

    Args:
        argv: The arguments the stub was handed.

    Returns:
        The options before it, and the command after it.
    """
    assert "--" in argv, f"systemd-run was handed no `--` ahead of the command: {argv}"
    end = argv.index("--")
    return set(argv[:end]), argv[end + 1:]


class TestTheLauncher:
    """``shekel-deploy`` starts its tree's deploy through ``systemd-run`` and nothing else."""

    def test_it_starts_the_deploy_of_the_commit_it_resolves_to(self, tmp_path):
        """Started through ``shekel-deploy`` and ``current``, with a caller's hostile
        environment, it hands ``systemd-run`` its options, then the deploy in the commit's own
        folder, which a later install's new ``current`` cannot change, and no environment at
        all; its status and output are ``systemd-run``'s."""
        launch = _Launch(tmp_path)
        marker = tmp_path / "caller-ran.log"
        callers_bin = tmp_path / "callers-bin"
        for program in ("env", "readlink", "systemd-run", "bash"):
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
        said = f"exit {result.returncode}\nstdout: {result.stdout}\nstderr: {result.stderr}"
        assert result.returncode == _STUB_STATUS, said
        assert result.stdout == "the stub on stdout\n", said
        assert result.stderr == "the stub on stderr\n", said
        assert not marker.exists(), (
            f"the caller's {marker.read_text(encoding='utf-8').split()} ran.  {said}")
        options, command = _split(launch.argv())
        assert options == _OPTIONS, said
        assert command == [str(launch.script.resolve()), "--dry-run"], said
        assert launch.environ() == b"", launch.environ()

    def test_each_argument_reaches_the_deploy_as_typed(self, tmp_path):
        """Arguments the shell or ``systemd-run`` could rewrite, split or read as their own (a
        variable, a specifier, a space, a newline, an empty one, a ``--`` and options of
        ``systemd-run``'s) follow the deploy's path in order, unchanged: the deploy's parse is
        the one that judges them."""
        launch = _Launch(tmp_path)
        arguments = ("--rollback", "${HOME}", "$PATH", "%h", "a b", "x\ny", "", "--",
                     "--unit=another", "-p", "User=nobody")
        result = launch.run(*arguments)
        assert result.returncode == _STUB_STATUS, result.stderr
        _, command = _split(launch.argv())
        assert command == [str(launch.script.resolve()), *arguments], command


class TestTheNameChoosesTheDeploy:
    """The launcher started as ``shekel-deploy-unchecked`` runs the emergency command's entry,
    started as ``shekel-restore`` the restore's (ruling#5486), and started by any other name the
    deploy that checks (task#5298): no argument chooses."""

    @pytest.mark.parametrize("name, entry", [
        ("shekel-deploy-unchecked", "shekel-deploy-unchecked.sh"),
        ("shekel-restore", "shekel-restore.sh"),
    ], ids=["the-emergency-command", "the-restore"])
    def test_a_command_of_its_own_starts_its_entry(self, tmp_path, name, entry):
        """Through its command's name: the entry beside the deploy, not resolved, since the
        deploy takes which it is from that path."""
        launch = _Launch(tmp_path, name=name)
        result = launch.run("--dry-run")
        assert result.returncode == _STUB_STATUS, result.stderr
        options, command = _split(launch.argv())
        assert options == _OPTIONS, options
        assert command == [str(launch.script.resolve().parent / entry), "--dry-run"], command

    @pytest.mark.parametrize("name", ["shekel-deploy-launcher.sh", "shekel-deploy-unchecked.sh",
                                      "Shekel-Deploy-Unchecked", "shekel-restore.sh",
                                      "Shekel-Restore"])
    def test_any_other_name_starts_the_deploy_that_checks(self, tmp_path, name):
        """The launcher's own file name, the entry's and another spelling: the deploy."""
        launch = _Launch(tmp_path, name=name)
        result = launch.run("--no-verify")
        assert result.returncode == _STUB_STATUS, result.stderr
        _, command = _split(launch.argv())
        assert command == [str(launch.script.resolve()), "--no-verify"], command
