"""What homelab-apply's tests stand on: a throwaway repository a test commits to, as a session
would push to a source, packages to commit, a build run as the test's own account, a throwaway
machine to install onto, and a terminal at which Josh types."""

import os
import select
import subprocess
import termios
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from build import Built
from machine import PACMAN, Machine

# Builds a commit of the files it is given (``conftest.py``'s ``built``); its packages.
Build = Callable[..., list[Built]]

# How long Josh waits to be asked before he gives up, so a test that never asks ends.
_PATIENCE = 30

# The tests' own git, which commits as nobody and reads none of the account's settings.
_GIT_ENVIRONMENT = {"PATH": "/usr/bin", "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": "test",
                    "GIT_AUTHOR_EMAIL": "test@example.invalid", "GIT_COMMITTER_NAME": "test",
                    "GIT_COMMITTER_EMAIL": "test@example.invalid"}


class Repository:
    """A repository a source names, which the test commits to as a session would push."""

    def __init__(self, path: Path, branch: str) -> None:
        """Make the repository at ``path``, on ``branch``, with one commit."""
        self.path = path
        path.mkdir(parents=True)
        self.git("init", "--quiet", f"--initial-branch={branch}")
        self.commit("first")

    def git(self, *arguments: str) -> str:
        """What git prints for ``arguments`` in the repository; it must succeed."""
        return subprocess.run(["git", "-C", str(self.path), *arguments], check=True,
                              capture_output=True, text=True, env=_GIT_ENVIRONMENT).stdout

    def commit(self, name: str, files: dict[str, str] | None = None) -> str:
        """Commit ``files`` (path to text), or a file called ``name``, on the branch checked out.

        Returns the commit's id.
        """
        for path, text in (files or {name: name}).items():
            (self.path / path).parent.mkdir(parents=True, exist_ok=True)
            (self.path / path).write_text(text, encoding="utf-8")
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", name)
        return self.git("rev-parse", "HEAD").strip()

    def switch(self, branch: str, create: bool = False) -> None:
        """Check out ``branch``, made from the one checked out when ``create``."""
        self.git("switch", "--quiet", *(["--create"] if create else []), branch)


def directly(command: list[str], environment: dict[str, str]) -> list[str]:
    """The command line that runs a build's ``command``, with ``environment`` alone, as the test.

    The build in place of ``build.systemd_run``, which only root can start.
    """
    return ["/usr/bin/env", "-i", *(f"{key}={value}" for key, value in environment.items()),
            *command]


def pkgbuild(name: str, body: str, more: str = "") -> str:
    """A PKGBUILD of the convention for the package ``name``, whose ``package()`` runs ``body``."""
    return (f'pkgname={name}\npkgver="${{HOMELAB_APPLY_PKGVER:?homelab-apply builds this '
            f'package}}"\npkgrel=1\npkgdesc="a test"\narch=(any)\n{more}\n'
            f'package() {{\n{body}\n}}\n')


# alpha: a program, a link to it and its unit; beta: a config file.
ALPHA = pkgbuild("alpha", 'install -Dm755 "$startdir/run" "$pkgdir/usr/lib/alpha/run"\n'
                          'ln -s run "$pkgdir/usr/lib/alpha/link"\n'
                          'install -Dm644 "$startdir/alpha.service" '
                          '"$pkgdir/usr/lib/systemd/system/alpha.service"')
BETA = pkgbuild("beta", 'install -Dm644 "$startdir/beta.conf" "$pkgdir/etc/beta.conf"')
BOTH = {"packages/alpha/PKGBUILD": ALPHA, "packages/alpha/run": "echo alpha\n",
        "packages/alpha/alpha.service": "[Service]\n", "packages/beta/PKGBUILD": BETA,
        "packages/beta/beta.conf": "beta = 1\n"}


def new_machine(folder: Path) -> Machine:
    """A throwaway machine in ``folder``: a root folder, and a pacman database, configuration and
    hooks folder of its own.

    pacman runs under fakeroot, as the test's account, which owns each file it installs.  It
    takes an unsigned package as this host's configuration does, and runs no hook of this host's.
    """
    root, database, hooks = (folder / part for part in ("root", "pacman", "hooks"))
    for made in (root, database, hooks):
        made.mkdir(parents=True)
    configuration = folder / "pacman.conf"
    configuration.write_text(f"[options]\nLocalFileSigLevel = Optional\nHookDir = {hooks}/\n",
                             encoding="utf-8")
    return Machine(root, ("/usr/bin/fakeroot", PACMAN, "--config", str(configuration), "--root",
                          str(root), "--dbpath", str(database)), (os.getuid(), os.getgid()))


def install(on: Machine, built: list[Built]) -> None:
    """Install ``built`` on the throwaway machine ``on``, with its pacman."""
    subprocess.run([*on.pacman, "-U", "--noconfirm", "--", *(str(package.path)
                                                             for package in built)],
                   check=True, capture_output=True, env={"PATH": "/usr/bin", "LC_ALL": "C"},
                   stdin=subprocess.DEVNULL)


@contextmanager
def terminal(answer: str, before: str = "") -> Iterator[Path]:
    """A terminal, by its path, at which Josh types ``before`` at once, and ``answer`` once he is
    asked something.

    It does not echo what he types, so only a question is written back to him.
    """
    controller, typed_at = os.openpty()
    attributes = termios.tcgetattr(typed_at)
    attributes[3] &= ~termios.ECHO
    termios.tcsetattr(typed_at, termios.TCSANOW, attributes)

    def josh() -> None:
        """Wait to be asked, then answer."""
        if select.select([controller], [], [], _PATIENCE)[0]:
            os.read(controller, 4096)
            os.write(controller, answer.encode())
    os.write(controller, before.encode())
    answering = threading.Thread(target=josh)
    answering.start()
    try:
        yield Path(os.ttyname(typed_at))
    finally:
        answering.join()
        os.close(controller)
        os.close(typed_at)
