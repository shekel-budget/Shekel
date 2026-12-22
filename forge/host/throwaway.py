"""What homelab-apply's tests stand on: a throwaway repository a test commits to, as a session
would push to a source, packages to commit, a build run as the test's own account, a throwaway
machine to install onto, and a terminal at which Josh types."""

import dataclasses
import json
import os
import select
import shlex
import shutil
import subprocess
import termios
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from build import Built, Sandbox
from homelab_apply import Host
from machine import PACMAN, PACMAN_CONF, Commands, Machine

# Builds a commit of the files it is given (``conftest.py``'s ``built``); its packages.
Build = Callable[..., list[Built]]

# The name of a throwaway machine's repository.
_REPOSITORY = "throwaway"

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


def host(folder: Path, sources: Path, machine: Machine, typed_at: Path,
         sandbox: Sandbox = directly) -> Host:
    """Where a test's apply runs: its mirrors, builds and lock in ``folder``, the sources file
    ``sources``, ``machine``, the terminal ``typed_at`` Josh types at, and ``sandbox`` its
    build."""
    return Host(sources, folder / "mirrors", folder / "builds", folder / "lock", sandbox, machine,
                typed_at)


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


# How the throwaway machine's systemctl and busctl begin: with the units the test gives its
# systemd (``units``), by their paths on systemd's bus, and none before it gives any.
_GIVEN = """#!/usr/bin/python3 -I
import json, os, sys
units = json.load(open({units})) if os.path.exists({units}) else {{}}
"""


# The throwaway machine's systemctl: it notes each command it is told, a line each, and answers
# ``is-active`` from the units the test gives it, as this host's systemctl answers (systemd 262,
# measured 2026-12-22): a line for each unit in turn, a given unit's own state and ``inactive`` for
# any other, then exit 0 when one is active, else 4.  At a template's name it stops, as systemctl
# does, refusing it.  Any other command it does not run, but exits as it is made to, saying so when
# it fails.
_SYSTEMCTL = _GIVEN + """\
command = sys.argv[1:]
with open({told}, "a", encoding="utf-8") as told:
    told.write(" ".join(command) + "\\n")
if command[:2] == ["is-active", "--"]:
    given = {{properties["Id"][1]: properties["ActiveState"][1] for properties in units.values()}}
    states = [given.get(unit, "inactive") for unit in command[2:]]
    for unit, state in zip(command[2:], states):
        if unit.rpartition(".")[0].endswith("@"):
            sys.exit(f"Failed to retrieve unit state: Unit name {{unit}} is neither a valid "
                     "invocation ID nor unit name.")
        print(state)
    sys.exit(0 if "active" in states else 4)
if {status}:
    print(f"Job for {{' '.join(command)}} failed.", file=sys.stderr)
sys.exit({status})
"""


# The throwaway machine's busctl: it answers systemd's ListUnits and GetAll from the units the
# test gives it, as this host's busctl prints them with ``--json=short``, and nothing else.
_BUSCTL = _GIVEN + """\
_, _, _, _, path, interface, method, *arguments = sys.argv
if method == "ListUnits":
    print(json.dumps({{"type": "a(ssssssouso)", "data": [[
        [properties["Id"][1], "", "loaded", properties["ActiveState"][1], "", "", path, 0, "", "/"]
        for path, properties in units.items()]]}}))
elif method == "GetAll" and arguments == ["s", ""]:
    print(json.dumps({{"type": "a{{sv}}", "data": [{{
        name: {{"type": kind, "data": value}}
        for name, (kind, value) in units[path].items()}}]}}))
else:
    sys.exit(f"Call failed: {{method}} {{arguments}} is not a throwaway machine's")
"""


def new_machine(folder: Path) -> Machine:
    """A throwaway machine in ``folder``: a root folder, and a pacman database, configuration,
    repository and hooks folder of its own, a systemctl that changes nothing and a busctl, both
    answering with the units ``units`` gives them, an fc-list that lists the fonts ``fonts`` gives
    it, and no account but its owner.

    pacman runs under fakeroot, as the test's account, which owns each file it installs.  It
    takes an unsigned package as this host's configuration does, and runs no hook of this host's.
    """
    root, database, hooks = (folder / part for part in ("root", "pacman", "hooks"))
    for made in (root, database / "sync", hooks):
        made.mkdir(parents=True)
    # Its /, which root-inputs-check walks first, is writable by its owner alone, as a machine's
    # is, whatever the umask of the account running the test.
    root.chmod(0o755)
    configuration = folder / "pacman.conf"
    configuration.write_text(f"[options]\nLocalFileSigLevel = Optional\nHookDir = {hooks}/\n"
                             f"[{_REPOSITORY}]\nSigLevel = Never\nServer = file:///nonexistent\n",
                             encoding="utf-8")
    # Its repository, which holds no package until a test puts one in it (``in_repository``).
    subprocess.run(["/usr/bin/bsdtar", "-czf", str(database / "sync" / f"{_REPOSITORY}.db"),
                    "--files-from", "/dev/null"], check=True)
    busctl = folder / "busctl"
    busctl.write_text(_BUSCTL.format(units=repr(str(folder / "units.json"))), encoding="utf-8")
    busctl.chmod(0o755)
    return Machine(root, Commands(
        ("/usr/bin/fakeroot", PACMAN, "--config", str(configuration), "--root", str(root),
         "--dbpath", str(database)), (PACMAN_CONF, "--config", str(configuration)),
        _systemctl(folder, "systemctl", 0), (str(busctl),), _fonts(folder)),
        (os.getuid(), os.getgid()), list)


def in_repository(machine: Machine, built: list[Built]) -> None:
    """Put ``built`` in the throwaway ``machine``'s repository, as Arch's repositories hold its
    packages."""
    database = machine.root.parent / "repository" / f"{_REPOSITORY}.db.tar.gz"
    database.parent.mkdir(exist_ok=True)
    subprocess.run(["/usr/bin/repo-add", "--quiet", str(database),
                    *(str(package.path) for package in built)], check=True, capture_output=True,
                   env={"PATH": "/usr/bin", "LC_ALL": "C"})
    shutil.copyfile(database, machine.root.parent / "pacman" / "sync" / f"{_REPOSITORY}.db")


def service(user: str = "", command: list[str] | None = None, marks: list[str] | None = None,
            **settings: tuple[str, object]) -> dict[str, tuple[str, object]]:
    """A service's properties, as systemd's bus reports them: active, run as ``user`` (root when
    empty), running ``command`` with ``marks`` (``privileged`` for ``+``), and ``settings``, each a
    D-Bus type and its value."""
    run = [command[0], command] if command else []
    times = [0, 0, 0, 0, 0, 0, 0]
    return {"ActiveState": ("s", "active"),
            "FragmentPath": ("s", ""), "DropInPaths": ("as", []), "SourcePath": ("s", ""),
            "User": ("s", user), "DynamicUser": ("b", False),
            "ExecStart": ("a(sasbttttuii)", [[*run, False, *times]] if run else []),
            "ExecStartEx": ("a(sasasttttuii)", [[*run, marks or [], *times]] if run else []),
            "EnvironmentFiles": ("a(sb)", []), "LoadCredential": ("a(ss)", []),
            "LoadCredentialEncrypted": ("a(ss)", []), "WorkingDirectory": ("s", ""),
            "ReadWritePaths": ("as", [])} | settings


def make(machine: Machine, path: str, text: str = "", mode: int = 0o644) -> Path:
    """Make the file ``path`` on the throwaway ``machine``, holding ``text``, with ``mode``, and
    each folder above it that is missing, writable by its owner alone; where it is on this host."""
    where = machine.root / path.lstrip("/")
    make_folder(machine, str(Path(path).parent))
    where.write_text(text, encoding="utf-8")
    where.chmod(mode)
    return where


def make_folder(machine: Machine, path: str) -> Path:
    """Make the folder ``path`` on the throwaway ``machine``, and each above it that is missing,
    each writable by its owner alone; where it is on this host."""
    where = machine.root / path.lstrip("/")
    for made in [*reversed(where.parents), where]:
        if made.is_relative_to(machine.root) and not made.exists():
            made.mkdir()
            made.chmod(0o755)
    return where


def units(machine: Machine, given: dict[str, dict[str, tuple[str, object]]]) -> None:
    """Give the throwaway ``machine``'s systemd the units ``given``, each loaded: each by its
    name, to its properties, each a D-Bus type and its value as busctl prints it."""
    (machine.root.parent / "units.json").write_text(json.dumps({
        f"/org/freedesktop/systemd1/unit/{index}": properties | {"Id": ("s", name)}
        for index, (name, properties) in enumerate(given.items())}), encoding="utf-8")


def failing(machine: Machine) -> Machine:
    """The throwaway ``machine``, but each command its systemctl is told, but ``is-active``,
    fails."""
    return dataclasses.replace(machine, commands=dataclasses.replace(
        machine.commands, systemctl=_systemctl(machine.root.parent, "failing-systemctl", 1)))


def fonts(machine: Machine, paths: list[str]) -> None:
    """Have the throwaway ``machine``'s fc-list list the font files at ``paths``, the machine's."""
    (machine.root.parent / "fonts").write_text("".join(f"{path}\n" for path in paths),
                                               encoding="utf-8")


def _fonts(folder: Path) -> tuple[str, ...]:
    """The command line of the throwaway machine in ``folder``'s fc-list, which lists the files
    ``fonts`` gives it, and none before."""
    script = folder / "fc-list"
    listed = shlex.quote(str(folder / "fonts"))
    script.write_text(f"#!/bin/sh\n[ ! -e {listed} ] || cat {listed}\n", encoding="utf-8")
    script.chmod(0o755)
    return (str(script),)


def told(machine: Machine) -> list[str]:
    """Each command the throwaway ``machine``'s systemctl has been told, in order."""
    path = machine.root.parent / "told"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _systemctl(folder: Path, name: str, status: int) -> tuple[str, ...]:
    """The command line of a throwaway machine's systemctl, written as ``name`` in its ``folder``,
    whose every command but ``is-active`` exits ``status``."""
    script = folder / name
    script.write_text(_SYSTEMCTL.format(told=repr(str(folder / "told")),
                                        units=repr(str(folder / "units.json")), status=status),
                      encoding="utf-8")
    script.chmod(0o755)
    return (str(script),)


def install(on: Machine, built: list[Built]) -> None:
    """Install ``built`` on the throwaway machine ``on``, as an apply does."""
    on.install([package.path for package in built])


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
