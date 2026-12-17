"""The store of CI's inputs: which file answers for each public address.

A folder, written by the filler and only ever read here:

- ``files/AA/SHA256``: a file, named by its own sha256, AA its first two digits;
- ``maps/NAME.json``: the public addresses that files answer for, as ``{address: {"sha256": ...,
  "type": ...}}``, the type its Content-Type.  A map is replaced whole, by a rename, so a reader
  sees the old one or the new one and never half of each;
- ``git/HOST/OWNER/NAME.git``: a bare repository, for an address a client reaches by git.
"""

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

_SHA256 = re.compile(r"[0-9a-f]{64}")
# One part of a repository's address: no slash, and no leading dot, so neither "." nor "..".
_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")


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

        Raises ValueError when a map names something that is not a sha256, which would otherwise
        become a path.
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

    def _maps_on_disk(self) -> dict[str, tuple[int, int]]:
        """Each map's name, with the inode and time that change when it is replaced."""
        found = {}
        for path in (self._root / "maps").glob("*.json"):
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue  # Deleted since it was listed.
            found[path.name] = (stat.st_ino, stat.st_mtime_ns)
        return found

    def _load(self, names: dict[str, tuple[int, int]]) -> dict[str, StoredFile]:
        """Every address the maps ``names`` hold, with its file."""
        files = {}
        for name in sorted(names):
            entries = json.loads((self._root / "maps" / name).read_text(encoding="utf-8"))
            for address, entry in entries.items():
                sha256 = entry["sha256"]
                if _SHA256.fullmatch(sha256) is None:
                    raise ValueError(f"{name}: {address} names no sha256: {sha256!r}")
                path = self._root / "files" / sha256[:2] / sha256
                files[address] = StoredFile(path, sha256, entry["type"])
        return files
