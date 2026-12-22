"""The store of CI's inputs: which file answers for each public address.

A folder, written by the filler and only ever read here:

- ``files/AA/SHA256``: a file, named by its own sha256, AA its first two digits;
- ``maps/NAME.json``: the public addresses that files answer for, as ``{address: {"sha256": ...,
  "type": ...}}``, the type its Content-Type.  A map is replaced whole, by a rename, so a reader
  sees the old one or the new one and never half of each.  Where two name one address, the one
  written last answers: a build tool's newest page names every wheel of it stored (``inputs.py``);
- ``maps/debian.json``: the map of Debian's packages, made anew each day (``debian.py``), and
  ``maps/debian-before.json``, the one it replaced.  A build that began on the older lists still
  finds the packages they name;
- ``git/HOST/OWNER/NAME.git``: a bare repository, for an address a client reaches by git, each
  commit it is wanted for under ``refs/pinned/COMMIT``, and under ``refs/tags/TAG`` too when a
  commit pins it as the release of that tag;
- ``passed``: an empty file whose time is when the filler's last finished pass began.  A commit
  pushed before then has had its inputs looked for;
- ``parts/``: what the filler is still fetching, which nothing here reads.
"""

import json
import re
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

_SHA256 = re.compile(r"[0-9a-f]{64}")
# One part of a repository's address: no slash, and no leading dot, so neither "." nor "..".
_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")

# The map of Debian's packages, and the one before it.
DEBIAN_MAP = "debian.json"
DEBIAN_MAP_BEFORE = "debian-before.json"

# git run over a stored repository, with no settings of its host's.
GIT_ENVIRONMENT = {"PATH": "/usr/bin", "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": "/dev/null"}


def pinned_ref(commit: str) -> str:
    """The name a stored repository keeps ``commit`` under."""
    return f"refs/pinned/{commit}"


def file_path(root: Path, sha256: str) -> Path:
    """Where the store at ``root`` keeps the file of that sha256.

    Raises ValueError when it is no sha256, and so would name some other path.
    """
    if _SHA256.fullmatch(sha256) is None:
        raise ValueError(f"{sha256!r} is no sha256")
    return root / "files" / sha256[:2] / sha256


@dataclass(frozen=True)
class StoredFile:
    """A file that answers for an address: where it is, its sha256 and its Content-Type."""

    path: Path
    sha256: str
    content_type: str


class Store:
    """Reads a store folder, taking up a map the filler adds, replaces or deletes as it does."""

    def __init__(self, root: Path) -> None:
        """Read the store at ``root``, whose maps are read on the first question."""
        self._root = root
        self._lock = threading.Lock()
        self._read: dict[str, tuple[int, int]] | None = None
        self._files: dict[str, StoredFile] = {}

    def file_for(self, address: str) -> StoredFile | None:
        """The file that answers for ``address``, spelled as the client asks; None when none does.

        Raises ValueError when a map names a file by something that is no sha256.
        """
        with self._lock:
            found = self._maps_on_disk()
            if found != self._read:
                self._files = self._load(found)
                self._read = found
            return self._files.get(address)

    def repository_for(self, host: str, owner: str, name: str) -> Path | None:
        """The bare repository that answers for ``https://HOST/OWNER/NAME``; None when none does.

        ``owner`` and ``name`` come from a client, so each must be a plain name.
        """
        name = name.removesuffix(".git")
        if _NAME.fullmatch(owner) is None or _NAME.fullmatch(name) is None:
            return None
        repository = self._root / "git" / host / owner / f"{name}.git"
        return repository if repository.is_dir() else None

    def holds_commits(self, repository: Path, commits: list[str]) -> bool:
        """Whether ``repository`` is stored for every one of ``commits``.

        The repositories are the filler's account's, and git answers the server's account about
        them only when told it may (measured 2026-12-16, git 2.56).
        """
        names = [pinned_ref(commit) for commit in commits]
        asked = ["git", "-c", "safe.directory=*", "-C", repository,
                 "show-ref", "--verify", "--quiet", "--", *names]
        return not names or subprocess.run(asked, env=GIT_ENVIRONMENT, check=False).returncode == 0

    def passed(self) -> int:
        """When the filler's last finished pass began, in nanoseconds; 0 before the first."""
        try:
            return (self._root / "passed").stat().st_mtime_ns
        except FileNotFoundError:
            return 0

    def debian_made(self) -> float:
        """When the map of Debian's packages was made, in seconds; 0 before the first."""
        try:
            return (self._root / "maps" / DEBIAN_MAP).stat().st_mtime
        except FileNotFoundError:
            return 0

    def _maps_on_disk(self) -> dict[str, tuple[int, int]]:
        """Each map's name, with the inode and time that change when it is replaced.

        Empty before the filler's first.  Raises OSError when the folder cannot be listed: glob
        would say nothing of it, and a store read as empty refuses every input it holds.
        """
        found = {}
        try:
            listed = list((self._root / "maps").iterdir())
        except FileNotFoundError:
            return found
        for path in listed:
            if path.suffix != ".json":
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue  # Deleted since it was listed.
            found[path.name] = (stat.st_ino, stat.st_mtime_ns)
        return found

    def _load(self, names: dict[str, tuple[int, int]]) -> dict[str, StoredFile]:
        """Every address the maps ``names`` hold, with its file."""
        files = {}
        for name in sorted(names, key=lambda name: names[name][1]):
            try:
                entries = json.loads((self._root / "maps" / name).read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue  # Deleted since it was listed, which the next question finds.
            for address, entry in entries.items():
                files[address] = StoredFile(file_path(self._root, entry["sha256"]),
                                            entry["sha256"], entry["type"])
        return files
