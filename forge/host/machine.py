"""The machine an apply installs onto: what homelab-apply and root-inputs-check read of it (its
files, the packages pacman holds, which of them were signed, their files and whether one changed,
what a transaction would add, which packages an upgrade leaves alone, pacman's hook folders,
systemd's units and their state, its fonts and its accounts), and what homelab-apply does to it
(the install, and the restart and start of its units).

``THIS`` is this host.  A test's machine is a throwaway folder with a pacman database of its own,
whose files the test's account owns, a systemctl that notes what it is told and changes nothing
and a busctl, both answering with the units the test gives them (``throwaway.py``).
"""

import grp
import json
import pwd
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from refusal import Refusal

PACMAN = "/usr/bin/pacman"
PACMAN_CONF = "/usr/bin/pacman-conf"
SYSTEMCTL = "/usr/bin/systemctl"
BUSCTL = "/usr/bin/busctl"
FC_LIST = "/usr/bin/fc-list"

# pacman's own hook folder, which it reads before those its configuration names (pacman.conf(5)).
SYSTEM_HOOKS = "/usr/share/libalpm/hooks"

# pacman's and systemctl's environment: their messages in English, which the tests read.
_ENVIRONMENT = {"PATH": "/usr/bin", "LC_ALL": "C"}


@dataclass(frozen=True)
class Commands:
    """The command lines that run, on a machine, pacman, pacman-conf, systemctl, busctl, and
    fc-list, which lists its fonts' files."""

    pacman: tuple[str, ...]
    pacman_conf: tuple[str, ...]
    systemctl: tuple[str, ...]
    busctl: tuple[str, ...]
    fonts: tuple[str, ...]


@dataclass(frozen=True)
class Machine:
    """The machine an apply installs onto.

    ``root`` is the folder its files are under; ``commands`` those that read and change it;
    ``owner`` the uid and gid of each file pacman installs on it, root's on this host; and
    ``others`` its accounts but the owner, as which root-inputs-check tries a write.
    """

    root: Path
    commands: Commands
    owner: tuple[int, int]
    others: Callable[[], list[pwd.struct_passwd]]

    def installed(self) -> set[str]:
        """The names of the packages pacman holds.

        Raises Refusal when pacman cannot say.
        """
        ran = self._run("-Qq")
        # Measured on pacman 7.1: with no package installed, -Qq exits 1 and prints nothing.
        if ran.returncode == 1 and not ran.stdout and not ran.stderr:
            return set()
        return set(self._output(ran, "say the installed packages").splitlines())

    def signed(self) -> set[str]:
        """The names of the installed packages whose signature pacman accepted when it installed
        each, as it recorded then: Arch's, on this host, never the homelab's own, which nobody
        signs.

        Whose signature it accepts is its repository's ``SigLevel``: on this host, by default,
        only a trusted key's.

        Raises Refusal when pacman cannot say, or its answer cannot be read.
        """
        ran = self._run("-Qi")
        # Measured on pacman 7.1: with no package installed, -Qi exits 1 and prints nothing.
        if ran.returncode == 1 and not ran.stdout and not ran.stderr:
            return set()
        signed = set()
        # An empty line ends each package's fields, ``KEY : VALUE``.  Each is split at a newline
        # alone, the one character a package's own text cannot hold: str.splitlines would let
        # another in it, such as a carriage return, begin a field.
        for package in self._output(ran, "describe the installed packages").strip("\n").split(
                "\n\n"):
            fields = {key.rstrip(): value for key, _, value in (
                line.partition(" : ") for line in package.split("\n"))}
            if not {"Name", "Validated By"} <= fields.keys():
                raise Refusal(f"pacman describes a package by {package!r}, not its name and how "
                              f"it was validated")
            # Measured on pacman 7.1: each way it was validated, two spaces between them.
            if "Signature" in fields["Validated By"].split("  "):
                signed.add(fields["Name"])
        return signed

    def files(self, name: str) -> set[str]:
        """The files and links the installed package ``name`` holds, each a path below ``root``.

        Raises Refusal when pacman cannot say, or lists a path outside ``root``.
        """
        listed = self._output(self._run("-Qlq", "--", name), f"say the files of {name}")
        # pacman lists each path below its root, and a folder with a closing slash.
        prefix = f"{str(self.root).rstrip('/')}/"
        held = set()
        for path in listed.splitlines():
            if not path.startswith(prefix):
                raise Refusal(f"pacman lists {path!r} for {name}, outside {self.root}")
            if not path.endswith("/"):
                held.add(path.removeprefix(prefix))
        return held

    def added(self, paths: list[Path], ours: set[str]) -> list[tuple[str, str, str]]:
        """Each package pacman's install of ``paths`` adds that is not ``ours``: its name, version
        and repository.

        Raises Refusal when pacman cannot plan the install, such as for a dependency no repository
        holds.
        """
        ran = self._run("-U", "--print", "--print-format", "%n %v %r", "--noconfirm", "--",
                        *(str(path) for path in paths))
        added = []
        for line in self._output(ran, "say what the install adds").splitlines():
            fields = line.split(" ")
            if len(fields) != 3:
                raise Refusal(f"pacman prints {line!r} for a package the install adds, not its "
                              f"name, version and repository")
            if fields[0] not in ours:
                added.append((fields[0], fields[1], fields[2]))
        return added

    def packaged(self, paths: list[str]) -> dict[str, tuple[str, list[str]]]:
        """Each of ``paths`` that an installed package holds, to its name and each way
        ``pacman -Qkk`` finds the file changed from it: none when it is unchanged.

        Each path is the machine's, with no link in its folders.  Raises Refusal when pacman
        cannot say.
        """
        names = {str(self.root / path.lstrip("/")): path for path in paths}
        held = {names[where]: package for where, package in self._holding(list(names)).items()}
        changed = self._altered(sorted(set(held.values())))
        return {path: (package, changed.get(str(self.root / path.lstrip("/")), []))
                for path, package in held.items()}

    def _holding(self, paths: list[str]) -> dict[str, str]:
        """Each of ``paths``, below ``root``, that a package pacman holds has, to its name.

        Each is given as pacman names it: absolute, its folders' links resolved.  Raises Refusal
        when pacman cannot say.
        """
        if not paths:
            return {}
        ran = self._run("-Qo", "--", *paths)
        held = {}
        for line in ran.stdout.splitlines():
            path, said, package = line.rpartition(" is owned by ")
            if not said or path not in paths:
                raise Refusal(f"pacman prints {line!r} for the packages holding files, not a "
                              f"path asked of it and the package holding it")
            held[path] = package.split(" ")[0]
        # Measured on pacman 7.1: -Qo exits with the number of paths no package holds, each
        # named on its standard error.
        unheld = [line for line in ran.stderr.splitlines()
                  if not line.startswith("error: No package owns ")]
        if unheld or ran.returncode != len(paths) - len(held):
            raise Refusal(f"pacman cannot say which packages hold files, exit {ran.returncode}: "
                          f"{ran.stderr.strip()}")
        return held

    def _altered(self, names: list[str]) -> dict[str, list[str]]:
        """Each file, below ``root``, of the installed packages ``names`` that ``pacman -Qkk``
        finds changed, to how: ``SHA256 checksum mismatch``.

        Raises Refusal when pacman cannot check them.
        """
        if not names:
            return {}
        ran = self._run("-Qkk", "--", *names)
        changed: dict[str, list[str]] = {}
        refused = []
        for line in ran.stderr.splitlines():
            name, said, rest = line.removeprefix("warning: ").partition(": ")
            path, opened, how = rest.rpartition(" (")
            if not (line.startswith("warning: ") and said and opened and how.endswith(")")
                    and name in names):
                refused.append(line)
                continue
            changed.setdefault(path, []).append(how.removesuffix(")"))
        if refused:
            raise Refusal(f"pacman cannot check {', '.join(names)}, exit {ran.returncode}: "
                          + "\n".join(refused))
        return changed

    def hook_folders(self) -> list[str]:
        """The folders pacman reads its hooks from, as the machine names them.

        Raises Refusal when pacman-conf cannot say.
        """
        return [SYSTEM_HOOKS, *(folder.rstrip("/") for folder in self._configured("HookDir"))]

    def ignored(self) -> list[str]:
        """The names, each a shell's pattern, of the packages an upgrade leaves alone: pacman's,
        and yay's, which reads the same setting.

        Raises Refusal when pacman-conf cannot say.
        """
        return self._configured("IgnorePkg")

    def _configured(self, setting: str) -> list[str]:
        """Each value pacman's configuration gives ``setting``: none when it does not name it.

        Raises Refusal when pacman-conf cannot say.
        """
        ran = subprocess.run([*self.commands.pacman_conf, setting], check=False,
                             capture_output=True, text=True, encoding="utf-8",
                             errors="surrogateescape", env=_ENVIRONMENT, stdin=subprocess.DEVNULL)
        return self._output(ran, f"say its {setting}").splitlines()

    def font_files(self) -> list[str]:
        """The files of the fonts the machine's programs, the login screen among them, may draw
        with, as fontconfig lists them, each once.

        Raises Refusal when it cannot list them.
        """
        ran = subprocess.run([*self.commands.fonts, "--format", "%{file}\n"], check=False,
                             capture_output=True, text=True, encoding="utf-8",
                             errors="surrogateescape", env=_ENVIRONMENT, stdin=subprocess.DEVNULL)
        if ran.returncode != 0:
            raise Refusal(f"fc-list cannot list the fonts, exit {ran.returncode}: "
                          f"{ran.stderr.strip()}")
        return list(dict.fromkeys(ran.stdout.splitlines()))

    def call(self, path: str, interface: str, method: str, *arguments: str) -> Any:
        """What systemd answers to ``method`` of ``interface``, on its object ``path``, called
        with ``arguments``: its reply's values, as busctl reads them.

        Raises Refusal, quoting busctl, when the call fails.
        """
        ran = subprocess.run([*self.commands.busctl, "--json=short", "call",
                              "org.freedesktop.systemd1", path, interface, method, *arguments],
                             check=False,
                             capture_output=True, text=True, encoding="utf-8",
                             errors="surrogateescape", env=_ENVIRONMENT,
                             stdin=subprocess.DEVNULL)
        if ran.returncode != 0:
            raise Refusal(f"busctl call {path} {interface} {method}, exit {ran.returncode}: "
                          f"{ran.stderr.strip()}")
        return json.loads(ran.stdout)["data"]

    def loaded(self) -> list[tuple[str, str, str]]:
        """Each unit systemd holds, running or not: its name, its state and its path on systemd's
        bus.

        Raises Refusal when systemd cannot list them.
        """
        return [(row[0], row[3], row[6]) for row in self.call(
            "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager", "ListUnits")[0]]

    def running(self, pattern: str) -> dict[str, str]:
        """Each instance of a template that is running now, by name, to its state: ``pattern``
        is systemctl's for them, ``NAME@*.service``.

        systemd holds one that has ended too, while another unit names it.  Raises Refusal when
        systemd cannot list its units.
        """
        before, _, after = pattern.partition("*")
        return {name: state for name, state, _ in sorted(self.loaded())
                if name.startswith(before) and name.endswith(after)
                and state not in ("inactive", "failed")}

    def states(self, units: list[str]) -> dict[str, str]:
        """Each of ``units``'s state now, as ``systemctl is-active`` says it: ``active`` when it
        is running.

        Raises Refusal when systemctl cannot say, as for a template's name.
        """
        ran = self._systemctl("is-active", "--", *units)
        # Its exit says only whether some unit is active, so each unit's state is its line, and a
        # line is missing for a unit systemctl could not read.
        states = ran.stdout.splitlines()
        if len(states) != len(units):
            raise Refusal(f"systemctl cannot say the state of {', '.join(units)}: "
                          f"{ran.stderr.strip()}")
        return dict(zip(units, states, strict=True))

    def install(self, paths: list[Path]) -> str:
        """Install the packages at ``paths`` in one pacman transaction; what pacman prints.

        pacman checks the whole transaction before it writes a file, so a package it refuses,
        such as for a dependency no repository holds or a file on the machine no package owns,
        refuses them all.  Raises Refusal, quoting pacman, when it fails.
        """
        return self._output(self._run("-U", "--noconfirm", "--", *(str(path) for path in paths)),
                            "install the packages")

    def restart(self, units: list[str]) -> None:
        """Have systemd read its units again, then restart each of ``units`` that is running, a
        pattern among them naming each instance of a template.

        Measured on systemd 262: a pattern restarts neither an instance that ended nor one that
        failed, and one that names none is no failure.  Raises Refusal, quoting systemctl, when
        the reload or the restart fails.
        """
        self._tell("daemon-reload")
        if units:
            self._tell("try-restart", "--", *units)

    def start(self, units: list[str]) -> None:
        """Have systemd start each of ``units`` that is not running; one running stays as it is.

        Raises Refusal, quoting systemctl, when a start fails.
        """
        self._tell("start", "--", *units)

    def _tell(self, *arguments: str) -> None:
        """Run systemctl ``arguments`` on the machine.

        Raises Refusal, quoting systemctl, when it fails.
        """
        ran = self._systemctl(*arguments)
        if ran.returncode != 0:
            raise Refusal(f"systemctl {' '.join(arguments)}, exit {ran.returncode}: "
                          f"{ran.stderr.strip()}")

    def _systemctl(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """systemctl ``arguments`` on the machine, whatever its exit."""
        return subprocess.run([*self.commands.systemctl, *arguments], check=False,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=_ENVIRONMENT, stdin=subprocess.DEVNULL)

    def _run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """pacman ``arguments`` on the machine, whatever its exit.

        A path is text as Python names files, so it compares with a package's entries.  What
        pacman printed is as it printed it: subprocess's own text would make each carriage return
        a newline, and so a line of its own of what follows one in a package's text.
        """
        ran = subprocess.run([*self.commands.pacman, *arguments], check=False,
                             capture_output=True, env=_ENVIRONMENT, stdin=subprocess.DEVNULL)
        return subprocess.CompletedProcess(ran.args, ran.returncode,
                                           ran.stdout.decode("utf-8", "surrogateescape"),
                                           ran.stderr.decode("utf-8", "surrogateescape"))

    @staticmethod
    def _output(ran: subprocess.CompletedProcess[str], doing: str) -> str:
        """What ``ran``, pacman run to do ``doing``, printed.

        Raises Refusal, quoting pacman, when it failed.  It prints some of why on its standard
        output, such as the dependency it cannot satisfy, so both are quoted.
        """
        if ran.returncode != 0:
            said = "\n".join(text.strip() for text in (ran.stderr, ran.stdout) if text.strip())
            raise Refusal(f"pacman cannot {doing}, exit {ran.returncode}: {said}")
        return ran.stdout


def named(uid: int, gid: int) -> str:
    """An owner, by its names where the host has them and its numbers: ``root:root (0:0)``."""
    try:
        user = pwd.getpwuid(uid).pw_name
    except KeyError:
        user = str(uid)
    try:
        group = grp.getgrgid(gid).gr_name
    except KeyError:
        group = str(gid)
    return f"{user}:{group} ({uid}:{gid})"


def _but_root() -> list[pwd.struct_passwd]:
    """This host's accounts, but root."""
    return [account for account in pwd.getpwall() if account.pw_uid != 0]


THIS = Machine(Path("/"), Commands((PACMAN,), (PACMAN_CONF,), (SYSTEMCTL,), (BUSCTL,), (FC_LIST,)),
               (0, 0), _but_root)
