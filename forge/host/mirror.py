"""Root's mirror of a source, and the one way homelab-apply runs git.

Each source (``sources.py``) has a bare mirror, ``MIRRORS/NAME.git``, in a folder only root
reads: homelab-apply fetches into it and reads only from it, never from a checkout, since a
checkout and its branches are whatever the account that owns it made them.  The commit last
installed from each of a source's branches is its mirror's ref ``installed(BRANCH)``, and root
pushes from it to move a ``descends from installed`` branch to that commit (``install.py``).

git reads no settings but the mirror's own: none of the caller's environment, home or system
configuration.  An ``ssh`` source is reached with a key of root's own, ``KEYS/NAME``, and its host
is checked against ``KNOWN_HOSTS``.

A source that gives an ``account`` is a folder of that account's on this host (``sources.py``).
The git that reads it, ``git upload-pack``, runs as that account and may do nothing else, and
root's git takes from it what it takes from a server: root's never opens the folder, whose settings
and links are the account's to write.  No other transport is allowed there, so nothing that
answers on a port can stand in for the folder.
"""

import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from refusal import Refusal
from sources import Source

MIRRORS = Path("/var/lib/homelab-apply/mirrors")
KEYS = Path("/etc/homelab-apply/keys")
KNOWN_HOSTS = Path("/etc/homelab-apply/known_hosts")
_INSTALLED = "refs/homelab-apply/installed"

# The program that starts another as another account, giving up every right of root's.
SETPRIV = "/usr/bin/setpriv"
_FOLDER_ALONE = ("-c", "protocol.allow=never", "-c", "protocol.file.allow=always")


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

    def fetch(self, wanted: str) -> subprocess.CompletedProcess[str]:
        """Fetch ``wanted``, a refspec or a commit's full id, from the source, whatever git's
        exit: as its folder's own account when it gives one.

        git is not told to be quiet: it then gives no reason when it refuses to move a branch
        backwards.
        """
        account = self.source.account
        settings, reader = ((), ()) if account is None else (
            _FOLDER_ALONE, (f"--upload-pack={_reader(account)}",))
        return self.run(*settings, "fetch", "--no-tags", *reader, "--", self.source.url, wanted)

    def newest(self, branch: str) -> str:
        """The newest commit of the source's branch ``branch``, as last fetched.

        Raises Refusal when the mirror holds no such branch.
        """
        return self.output("rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}").strip()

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


def _reader(account: int) -> str:
    """The command, as git hands it to a shell, that reads a folder of ``account``'s for a fetch:
    ``git upload-pack``, with that account's number and its group's, and no right of root's."""
    return shlex.join([SETPRIV, f"--reuid={account}", f"--regid={account}", "--clear-groups",
                       "--no-new-privs", "--bounding-set=-all", "--", "/usr/bin/git-upload-pack"])
