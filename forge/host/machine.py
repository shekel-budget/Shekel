"""The machine an apply installs onto: what homelab-apply reads of it (its files, the packages
pacman holds and their files, what a transaction would add, and the state of its units), and what
it does to it (the install, and the restart of its units).

``THIS`` is this host.  A test's machine is a throwaway folder with a pacman database of its own,
whose files the test's account owns, and a systemctl that only notes what it is told.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path

from refusal import Refusal

PACMAN = "/usr/bin/pacman"
SYSTEMCTL = "/usr/bin/systemctl"

# pacman's and systemctl's environment: their messages in English, which the tests read.
_ENVIRONMENT = {"PATH": "/usr/bin", "LC_ALL": "C"}


@dataclass(frozen=True)
class Machine:
    """The machine an apply installs onto.

    ``root`` is the folder its files are under, ``pacman`` and ``systemctl`` the commands that run
    pacman and systemctl on it, and ``owner`` the uid and gid of each file pacman installs on it.
    """

    root: Path
    pacman: tuple[str, ...]
    systemctl: tuple[str, ...]
    owner: tuple[int, int]

    def installed(self) -> set[str]:
        """The names of the packages pacman holds.

        Raises Refusal when pacman cannot say.
        """
        ran = self._run("-Qq")
        # Measured on pacman 7.1: with no package installed, -Qq exits 1 and prints nothing.
        if ran.returncode == 1 and not ran.stdout and not ran.stderr:
            return set()
        return set(self._output(ran, "say the installed packages").splitlines())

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
        """Have systemd read its units again, then restart each of ``units`` that is running.

        Raises Refusal, quoting systemctl, when either fails.
        """
        self._tell("daemon-reload")
        if units:
            self._tell("try-restart", "--", *units)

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
        return subprocess.run([*self.systemctl, *arguments], check=False, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env=_ENVIRONMENT,
                              stdin=subprocess.DEVNULL)

    def _run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """pacman ``arguments`` on the machine, whatever its exit.

        A path is text as Python names files, so it compares with a package's entries.
        """
        return subprocess.run([*self.pacman, *arguments], check=False, capture_output=True,
                              text=True, encoding="utf-8", errors="surrogateescape",
                              env=_ENVIRONMENT, stdin=subprocess.DEVNULL)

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


THIS = Machine(Path("/"), (PACMAN,), (SYSTEMCTL,), (0, 0))
