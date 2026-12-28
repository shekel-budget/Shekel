"""An entry a run reads that another account owns stops it (``trusted``, ``trusted_tree``).

step#5223, task#6013.  An entry's owner can write it whatever its mode says, so in production,
where root runs the deploy, one file of a login account's among those it reads would let that
account decide what root's deploy does.  ``test_what_it_trusts`` holds the check's other arm, an
entry its mode opens to others; this one needs entries of two accounts, which only root can make.

So each test copies the stack into a container and runs the script there as root, as production
does: every entry root's, but for one the test gives to the account numbered 1000.  The entries
are copied, never mounted, so none of theirs is left in pytest's folder.  A control, the same stack
with nothing given away, deploys, so each refusal is of the one entry given.

``docker``-marked: ``scripts/test.sh`` deselects them unless asked
(``PYTEST_MARKER_EXPR=docker``), CI runs them, and this package's conftest refuses the system
daemon outside CI.  A container that does not start FAILS the test rather than skipping it.
"""

from __future__ import annotations

import io
import pathlib
import secrets
import subprocess
import tarfile

import pytest

from tests._empty import EMPTY_LIST
from tests.test_deploy._dockerfile import python_base_image

from ._helpers import (
    _HEALTHY, _NEW, _NO_MIGRATIONS, _OLD, _Stack, _flat, _said,
)

pytestmark = pytest.mark.docker

#: The account an entry is given to: a login account's number, as production's machine has.
_ANOTHER = 1000

#: The group postgres reads its key by (``scripts/generate_pg_cert.sh``).
_POSTGRES_GID = 70

#: How long one docker command may take, a cold pull of the pinned image included.
_DOCKER_TIMEOUT_S = 40


def _docker(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    """Run ``docker`` with ``args``, its output captured; its exit status is the caller's."""
    return subprocess.run(["docker", *args], input=stdin, capture_output=True,
                          timeout=_DOCKER_TIMEOUT_S, check=False)


def _made(*args: str, stdin: bytes | None = None) -> None:
    """Run ``docker`` with ``args``.

    Raises:
        AssertionError: when it fails, with its error.
    """
    done = _docker(*args, stdin=stdin)
    assert done.returncode == 0, f"docker {' '.join(args[:2])}: {done.stderr.decode()}"


class _RootsStack(_Stack):
    """A stack laid out as production's is, run by root in a container of its own, every entry
    root's but for the one :attr:`given` names."""

    def __init__(self, tmp_path: pathlib.Path):
        """Add to the stack an entry of each kind the check follows, and postgres's key.

        Args:
            tmp_path: pytest's per-test temporary directory.
        """
        super().__init__(tmp_path)
        #: The entry the account numbered :data:`_ANOTHER` owns; none until a test names it.
        self.given: pathlib.Path | None = None
        self.compose_file = self.shekel_dir / "docker-compose.yml"
        self.compose_file.write_text("services: {}\n", encoding="utf-8")
        self.secrets_dir = self.shekel_dir / "secrets"
        self.secrets_dir.mkdir()
        self.elsewhere = self.root / "elsewhere"
        self.elsewhere.mkdir()
        override = self.elsewhere / "docker-compose.override.yml"
        override.write_text("services: {}\n", encoding="utf-8")
        self.link = self.shekel_dir / override.name
        self.link.symlink_to(override)
        #: Root's, readable by postgres's group: production's one entry of another group.
        self.key = self.shekel_dir / "deploy" / "postgres" / "server.key"
        self.key.parent.mkdir(parents=True)
        self.key.write_text("a key\n", encoding="utf-8")
        self.key.chmod(0o640)

    def _owned(self, entry: tarfile.TarInfo) -> tarfile.TarInfo:
        """Give *entry* the owner it has in the container; its mode stays its own.

        Args:
            entry: An entry of the stack, by its path without the leading ``/``.

        Returns:
            The entry.
        """
        path = pathlib.Path("/", entry.name)
        entry.uid = _ANOTHER if path == self.given else 0
        entry.gid = _POSTGRES_GID if path == self.key else 0
        entry.uname = entry.gname = ""
        return entry

    def _start(self, command: list[str],
               environment: dict[str, str]) -> subprocess.CompletedProcess:
        """Run *command* as root in a container holding the stack at its own path, then bring
        back the two files a test reads the run by: the stub ``docker``'s log and ``.env``.

        Args:
            command: The script's path, then its arguments.
            environment: Variables the container is started with.

        Returns:
            The completed process, stdout and stderr captured separately.

        Raises:
            AssertionError: when docker cannot make, fill or read the container.
        """
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w") as entries:
            entries.add(self.root, filter=self._owned)
        variables = [word for key, value in environment.items()
                     for word in ("--env", f"{key}={value}")]
        name = f"shekel-test-deploy-owner-{secrets.token_hex(4)}"
        try:
            _made("create", "--name", name, "--network", "none", "--user", "0:0", *variables,
                  python_base_image(), *command)
            _made("cp", "-", f"{name}:/", stdin=archive.getvalue())
            ran = _docker("start", "--attach", name)
            for written in (self.log, self.env_file):
                _made("cp", f"{name}:{written}", str(written))
        finally:
            _docker("rm", "--force", name)
        return subprocess.CompletedProcess(
            command, ran.returncode, ran.stdout.decode(), ran.stderr.decode())


@pytest.fixture(name="stack")
def _stack(tmp_path) -> _RootsStack:
    """A stack root runs in a container, every entry root's until a test gives one away.

    Args:
        tmp_path: pytest's per-test temporary directory.

    Returns:
        The prepared :class:`_RootsStack`.
    """
    return _RootsStack(tmp_path)


def test_a_stack_that_is_root_s_whole_deploys(stack):
    """The control: every entry root's, postgres's key readable by its group, a link into
    another folder of root's.  The deploy goes through and pins the target."""
    result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
    calls = stack.invocations
    assert result.returncode == 0, _said(result, calls)
    assert [call for call in calls if call.startswith("compose up")], _said(result, calls)
    assert stack.pin == _NEW, _said(result, calls)


@pytest.mark.parametrize("entry", [
    lambda stack: stack.compose_file,
    lambda stack: stack.secrets_dir,
    lambda stack: stack.link,
    lambda stack: stack.elsewhere,
    lambda stack: stack.tree / "deploy" / "_shekel_deploy_lib.sh",
], ids=["a-file-of-the-stack", "a-folder-of-the-stack", "a-link-in-the-stack",
        "the-folder-above-a-link-s-target", "a-file-of-the-tree"])
def test_an_entry_of_another_account_s_is_refused(stack, entry):
    """One entry given to another account, no mode opened: refused, naming the entry and the
    account's number, before docker is called once and with the pin untouched."""
    stack.given = entry(stack)
    result = stack.run(_NO_MIGRATIONS, answers=_HEALTHY)
    calls = stack.invocations
    assert result.returncode == 1, _said(result, calls)
    assert f"ERROR: {stack.given}" in result.stderr, _said(result, calls)
    said = _flat(result.stderr)
    assert f"is owned by the account numbered {_ANOTHER}." in said, _said(result, calls)
    assert ("so an account other than root could decide what it does. Refusing to run; nothing "
            "has been changed.") in said, _said(result, calls)
    assert calls == EMPTY_LIST, f"docker was called before the refusal.  {_said(result, calls)}"
    assert stack.pin == _OLD, _said(result, calls)
