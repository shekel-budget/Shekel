"""What homelab-apply's tests stand on: a throwaway repository a test commits to, as a session
would push to a source, packages to commit, a build run as the test's own account, a throwaway
machine to install onto, and a terminal at which Josh types."""

import dataclasses
import io
import json
import os
import select
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import termios
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from build import Built
from homelab_apply import Host
from machine import PACMAN, PACMAN_CONF, Commands, Machine
from sandbox import Sandbox

# Builds a commit of the files it is given (``conftest.py``'s ``built``); its packages.
Build = Callable[..., list[Built]]

# The name of a throwaway machine's repository.
_REPOSITORY = "throwaway"

# The line Josh adds to this host's pacman.conf, so an upgrade leaves the homelab's packages alone.
_IGNORING = "IgnorePkg = homelab-*\n"

# The setting by which a throwaway machine's repository serves only signed packages.
_SIGNED = "SigLevel = Required DatabaseOptional\n"

# What a throwaway machine's pacman runs under.  fakeroot ends its helper by SIGTERM alone, which
# an install's lock holds off all it starts (``alone.py``), so the helper would run for good.  This
# host's env, GNU's, lets SIGTERM through, so this pacman, unlike production's, does not have it
# held off.  Ubuntu 26.04's env, CI's, does not, but there fakeroot's own shell, dash, lets each
# signal through (measured 2026-12-23).
_FAKEROOT = ("/usr/bin/env", "--default-signal=TERM", "/usr/bin/fakeroot")

# The environment of the packaging tools the tests run themselves.
_ENVIRONMENT = {"PATH": "/usr/bin", "LC_ALL": "C"}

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


def directly(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
    """The command line that runs ``command``, with ``environment`` alone, as the test, which has
    the network whatever ``network`` says.

    It stands in for ``sandbox.systemd_run``, which only root can start.
    """
    del network
    return ["/usr/bin/env", "-i", *(f"{key}={value}" for key, value in environment.items()),
            *command]


def building(crafted: Sandbox) -> Sandbox:
    """A sandbox in which ``crafted`` stands in for the build of the packages alone: what each
    downloads is listed and fetched ``directly``."""
    def sandbox(command: list[str], environment: dict[str, str], network: bool) -> list[str]:
        """The command line that runs ``command``: ``crafted``'s for the build of the packages."""
        lists = any("--printsrcinfo" in argument for argument in command)
        return (directly if network or lists else crafted)(command, environment, network)
    return sandbox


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


def _both(alpha: str, beta: str) -> dict[str, str]:
    """A commit's files holding two packages: ``alpha``, a program, a link to it and its unit; and
    ``beta``, a config file."""
    return {f"packages/{alpha}/PKGBUILD": pkgbuild(
                alpha, 'install -Dm755 "$startdir/run" "$pkgdir/usr/lib/alpha/run"\n'
                       'ln -s run "$pkgdir/usr/lib/alpha/link"\n'
                       'install -Dm644 "$startdir/alpha.service" '
                       '"$pkgdir/usr/lib/systemd/system/alpha.service"'),
            f"packages/{alpha}/run": "echo alpha\n",
            f"packages/{alpha}/alpha.service": "[Service]\n",
            f"packages/{beta}/PKGBUILD": pkgbuild(
                beta, 'install -Dm644 "$startdir/beta.conf" "$pkgdir/etc/beta.conf"'),
            f"packages/{beta}/beta.conf": "beta = 1\n"}


# alpha and beta, by those names, for a case that names them to a source itself; and by the names
# a sources file may give them.
BOTH = _both("alpha", "beta")
NAMED = _both("homelab-alpha", "homelab-beta")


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
    repository, keyring, cache and hooks folder of its own, a systemctl that changes nothing and a
    busctl, both answering with the units ``units`` gives them, an fc-list that lists the fonts
    ``fonts`` gives it, and no account but its owner.

    pacman runs under fakeroot, as the test's account, which owns each file it installs.  It
    takes an unsigned package from a file and only a signed one from its repository, as this
    host's configuration does, and runs no hook of this host's.
    """
    root, database, hooks, keyring, cache, repository = (folder / part for part in (
        "root", "pacman", "hooks", "keyring", "cache", "repository"))
    for made in (root, database / "sync", hooks, keyring, cache, repository):
        made.mkdir(parents=True)
    # gpg warns of a keyring's folder another account can read.
    keyring.chmod(0o700)
    # Its /, which root-inputs-check walks first, is writable by its owner alone, as a machine's
    # is, whatever the umask of the account running the test.
    root.chmod(0o755)
    configuration = folder / "pacman.conf"
    configuration.write_text(f"[options]\n{_IGNORING}LocalFileSigLevel = Optional\n"
                             f"HookDir = {hooks}/\nGPGDir = {keyring}/\nCacheDir = {cache}/\n"
                             f"[{_REPOSITORY}]\n{_SIGNED}"
                             f"Server = file://{repository}\n", encoding="utf-8")
    # Its repository, which holds no package until a test puts one in it (``in_repository``).
    _no_packages(database / "sync" / f"{_REPOSITORY}.db")
    busctl = folder / "busctl"
    busctl.write_text(_BUSCTL.format(units=repr(str(folder / "units.json"))), encoding="utf-8")
    busctl.chmod(0o755)
    return Machine(root, Commands(
        (*_FAKEROOT, PACMAN, "--config", str(configuration), "--root", str(root), "--dbpath",
         str(database)), (PACMAN_CONF, "--config", str(configuration)),
        _systemctl(folder, "systemctl", 0), (str(busctl),), _fonts(folder)),
        (os.getuid(), os.getgid()), list)


def in_repository(machine: Machine, built: list[Built], signed: bool = True) -> None:
    """Have the throwaway ``machine``'s repository hold ``built``, and nothing else, each signed
    by a key its pacman trusts, as Arch's repositories hold their packages; or, unless ``signed``,
    none of them signed, in a repository its pacman takes unsigned packages from."""
    folder = machine.root.parent
    database = folder / "repository" / f"{_REPOSITORY}.db.tar.gz"
    _no_packages(database)
    held = [Path(shutil.copy(package.path, database.parent)) for package in built]
    if signed:
        _sign(folder / "keyring", held)
    else:
        configuration = folder / "pacman.conf"
        configuration.write_text(configuration.read_text(encoding="utf-8").replace(
            _SIGNED, "SigLevel = Optional\n"), encoding="utf-8")
    subprocess.run(["/usr/bin/repo-add", "--quiet", str(database), *(str(path) for path in held)],
                   check=True, capture_output=True, env=_ENVIRONMENT)
    shutil.copyfile(database, folder / "pacman" / "sync" / f"{_REPOSITORY}.db")


def not_ignoring(machine: Machine) -> None:
    """Take the line that has an upgrade leave the homelab's packages alone out of the throwaway
    ``machine``'s pacman.conf."""
    configuration = machine.root.parent / "pacman.conf"
    text = configuration.read_text(encoding="utf-8")
    assert _IGNORING in text
    configuration.write_text(text.replace(_IGNORING, ""), encoding="utf-8")


def stranger(folder: Path, name: str, version: str, *fields: str) -> Built:
    """A package no commit builds, made in ``folder``, as a repository may hold: ``name`` at
    ``version``, whose .PKGINFO gives ``fields`` too, and which installs nothing."""
    path = folder / f"{name}-{version}.pkg.tar"
    lines = [f"pkgname = {name}", f"pkgbase = {name}", f"pkgver = {version}", "arch = any",
             "size = 0", *fields]
    text = "".join(f"{line}\n" for line in lines).encode()
    with tarfile.open(path, "w") as archive:
        info = tarfile.TarInfo(".PKGINFO")
        info.size = len(text)
        archive.addfile(info, io.BytesIO(text))
    return Built(name, path, {})


def upgrade(machine: Machine) -> dict[str, str]:
    """Upgrade the throwaway ``machine`` from its repository, as ``pacman -Syu`` does this host,
    whether or not pacman refuses; then each package installed, to its version."""
    subprocess.run([*machine.commands.pacman, "-Su", "--noconfirm"], check=False,
                   capture_output=True, env=_ENVIRONMENT, stdin=subprocess.DEVNULL)
    listed = subprocess.run([*machine.commands.pacman, "-Q"], check=True, capture_output=True,
                            text=True, env=_ENVIRONMENT).stdout
    return dict(line.split(" ") for line in listed.splitlines())


def _no_packages(database: Path) -> None:
    """Make ``database`` a repository's that holds no package."""
    subprocess.run(["/usr/bin/bsdtar", "-czf", str(database), "--files-from", "/dev/null"],
                   check=True)


def from_repository(machine: Machine, built: list[Built], signed: bool = True) -> None:
    """Install ``built`` on the throwaway ``machine`` from its repository, as pacman installs
    Arch's packages on this host; or, unless ``signed``, from one that signs none."""
    in_repository(machine, built, signed)
    subprocess.run([*machine.commands.pacman, "-S", "--noconfirm", "--",
                    *(package.name for package in built)], check=True, capture_output=True,
                   env=_ENVIRONMENT, stdin=subprocess.DEVNULL)


def _sign(keyring: Path, packages: list[Path]) -> None:
    """Sign each of ``packages``, in a ``.sig`` beside it, with a key made for them, and have the
    pacman whose keyring is ``keyring`` trust the key."""
    def gpg(home: Path, *arguments: str, given: bytes = b"") -> bytes:
        """What gpg prints for ``arguments``, with its settings and keys in ``home``."""
        return subprocess.run(["/usr/bin/gpg", "--homedir", str(home), "--batch", "--quiet",
                               *arguments], input=given, check=True, capture_output=True,
                              env=_ENVIRONMENT).stdout
    # The secret key's folder is not the test's own: gpg's agent listens on a socket in it, whose
    # path the kernel keeps short.
    with tempfile.TemporaryDirectory() as made:
        home = Path(made)
        try:
            gpg(home, "--passphrase", "", "--quick-gen-key", "throwaway", "ed25519", "sign",
                "never")
            for package in packages:
                gpg(home, "--yes", "--detach-sign", str(package))
            # Its public keys need no agent, which would run on after the test.
            gpg(keyring, "--no-autostart", "--import", given=gpg(home, "--export"))
            gpg(keyring, "--no-autostart", "--import-ownertrust",
                given=gpg(home, "--export-ownertrust"))
        finally:
            subprocess.run(["/usr/bin/gpgconf", "--homedir", str(home), "--kill", "all"],
                           check=True, env=_ENVIRONMENT)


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
