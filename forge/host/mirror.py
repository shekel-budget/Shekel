"""Root's mirror of a source, and the one way homelab-apply runs git.

Each source (``sources.py``) has a bare mirror, ``MIRRORS/NAME.git``, in a folder only root
reads: homelab-apply fetches into it and reads only from it, never from a checkout, since a
checkout and its branches are whatever the account that owns it made them.  The commit last
installed from each of a source's branches is its mirror's ref ``installed(BRANCH)``, and root
pushes from it to move a ``descends from installed`` branch to that commit (``install.py``).

git reads no settings but the mirror's own: none of the caller's environment, home or system
configuration.  An ``ssh`` source is reached with a key of root's own, ``KEYS/NAME``, and its host
is checked against ``KNOWN_HOSTS``.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path

from refusal import Refusal
from sources import Source

MIRRORS = Path("/var/lib/homelab-apply/mirrors")
KEYS = Path("/etc/homelab-apply/keys")
KNOWN_HOSTS = Path("/etc/homelab-apply/known_hosts")
_INSTALLED = "refs/homelab-apply/installed"


def installed(branch: str) -> str:
    """The ref, in a mirror, of the commit last installed from its source's branch ``branch``."""
    return f"{_INSTALLED}/{branch}"


@dataclass(frozen=True)
class Mirror:
    """A source's mirror: the bare repository at ``path``."""

    source: Source
    path: Path

    @classmethod
    def of(cls, source: Source, mirrors: Path) -> "Mirror":
        """``source``'s mirror under the folder ``mirrors``."""
        return cls(source, mirrors / f"{source.name}.git")

    def run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        """git ``arguments`` in the mirror, whatever its exit."""
        return subprocess.run(self._git(arguments), check=False, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=self._environment())

    def export(self, commit: str) -> bytes:
        """``commit``'s tree, as the tar archive ``git archive`` writes.

        Raises Refusal, quoting git, when it fails.
        """
        ran = subprocess.run(self._git(("archive", "--format=tar", commit)), check=False,
                             capture_output=True, env=self._environment())
        if ran.returncode != 0:
            raise Refusal(f"git archive {commit} in {self.source.name}'s mirror: "
                          f"{ran.stderr.decode('utf-8', 'replace').strip()}")
        return ran.stdout

    def _git(self, arguments: tuple[str, ...]) -> list[str]:
        """The command line of git ``arguments`` in the mirror."""
        return ["git", "-C", str(self.path), *arguments]

    def _environment(self) -> dict[str, str]:
        """git's whole environment: no setting but the mirror's own, and root's key for ssh."""
        ssh = (f"ssh -F none -o BatchMode=yes -o IdentitiesOnly=yes "
               f"-o IdentityFile={KEYS / self.source.name} -o UserKnownHostsFile={KNOWN_HOSTS} "
               f"-o StrictHostKeyChecking=yes")
        return {"PATH": "/usr/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": ssh}

    def output(self, *arguments: str) -> str:
        """What git prints for ``arguments`` in the mirror.

        Raises Refusal, quoting git, when it fails.
        """
        ran = self.run(*arguments)
        if ran.returncode != 0:
            raise Refusal(f"git {' '.join(arguments)} in {self.source.name}'s mirror: "
                          f"{ran.stderr.strip()}")
        return ran.stdout
