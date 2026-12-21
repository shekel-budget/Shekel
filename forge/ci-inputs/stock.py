"""The filler's side of the store: writes what ``store.py`` reads, whose docstring is its layout.

Each input has a map of its own, named for its pin, so an input is in the store whole or not at
all: its map is written once every file it names is there.  An action is there once its commit has
its ref, and a release's tag once it names that commit.  Debian's packages, which no pin names,
have one map for them all (``debian.py``).  A file no map names is never served, and the next
``tidy`` deletes it.
"""

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

from pins import Pin
from store import (
    DEBIAN_MAP,
    DEBIAN_MAP_BEFORE,
    GIT_ENVIRONMENT,
    Store,
    StoredFile,
    file_path,
    pinned_ref,
)
from web import ANYTHING, SILENCE_SECONDS, FetchError, Web

# What a wheel, an image's layer or a tool is served as: its client reads the bytes alone.
BYTES = "application/octet-stream"
# What git is told whenever it asks a publisher: to ask over TLS alone, and to be sent on nowhere.
_ASKING = ("-c", "http.followRedirects=false", "-c", "protocol.allow=never",
           "-c", "protocol.https.allow=always")


class Stock:
    """Adds inputs to a store folder and deletes them; one program at a time may hold one."""

    def __init__(self, root: Path, size_limit: int) -> None:
        """The store at ``root``, made if it is not there, to hold ``size_limit`` bytes at most."""
        self._root = root
        self._size_limit = size_limit
        self._store = Store(root)
        self._web = Web()
        self.parts = root / "parts"
        if self.parts.is_dir():
            shutil.rmtree(self.parts)  # Whatever a filler that was stopped was fetching.
        for folder in ("files", "maps", "git", "parts"):
            (root / folder).mkdir(parents=True, exist_ok=True)

    # -- what is there ---------------------------------------------------------

    def holds(self, pin: Pin) -> bool:
        """Whether the input ``pin`` names is in the store."""
        if pin.kind not in ("git", "tag"):
            return self._map(pin).exists()
        repository = self._repository(pin)
        if not repository.is_dir():
            return False
        if pin.kind == "git":
            return self._store.holds_commits(repository, [pin.fingerprint])
        # A tag may be there and name another commit: one a branch pinned it by before.
        named = git("-C", repository, "for-each-ref", "--format=%(objectname)", _tag_ref(pin))
        return named.strip() == pin.fingerprint

    def answers(self, pin: Pin) -> dict[str, StoredFile]:
        """The stored files the input ``pin`` names is made of, by address; FetchError if none."""
        if not self._map(pin).exists():
            raise FetchError(f"{pin.address}@{pin.fingerprint} is not in the store")
        return self._read_map(self._map(pin))

    def answering(self, address: str) -> list[dict[str, StoredFile]]:
        """The stored files of each input that answers for ``address``, by address."""
        inputs = map(self._read_map, (self._root / "maps").glob("*.json"))
        return [answers for answers in inputs if address in answers]

    def debian(self) -> dict[str, StoredFile]:
        """The stored files of Debian's packages and their lists, by address; none at first."""
        return self._read_map(self._debian) if self._debian.exists() else {}

    def debian_age(self) -> float:
        """How long ago the map of Debian's packages was made, in seconds."""
        return time.time() - self._store.debian_made()

    def size(self) -> int:
        """How many bytes the store's files take."""
        return sum(path.stat().st_size for path in self._root.rglob("*") if path.is_file())

    def _room(self) -> int:
        """How many bytes more the store may hold."""
        return max(0, self._size_limit - self.size())

    # -- adding ----------------------------------------------------------------

    def fetch(self, address: str, sha256: str, content_type: str = BYTES,
              accept: str = ANYTHING) -> StoredFile:
        """The file at ``address``, downloaded unless it is here; FetchError if not ``sha256``."""
        if self._file(sha256).exists():
            return StoredFile(self._file(sha256), sha256, content_type)
        return self.fetch_anew(address, sha256, content_type, accept)

    def fetch_anew(self, address: str, sha256: str, content_type: str = BYTES,
                   accept: str = ANYTHING) -> StoredFile:
        """The same, downloaded even when the file is here: another address may have brought it,
        and only an answer from this one says that this publisher holds it.
        """
        part = self.download(address, accept)
        found = _sha256(part)
        if found != sha256:
            part.unlink()
            raise FetchError(f"{address} is not the file pinned: its sha256 is {found}, "
                             f"not {sha256}")
        return self._stored(part, found, content_type)

    def download(self, address: str, accept: str = ANYTHING) -> Path:
        """Whatever is at ``address``, checked by nothing yet, as a file in ``parts``."""
        part = self.parts / "download"
        try:
            self._web.save(address, part, self._room(), accept)
        except FetchError:
            part.unlink(missing_ok=True)  # The half that came would take room.
            raise
        return part

    def take(self, part: Path, content_type: str) -> StoredFile:
        """Move ``part``, which its caller has checked, into the store."""
        return self._stored(part, _sha256(part), content_type)

    def _stored(self, part: Path, sha256: str, content_type: str) -> StoredFile:
        """Move ``part`` to where the file of that sha256, its own, is kept."""
        file = self._file(sha256)
        file.parent.mkdir(exist_ok=True)
        _finish(part, file)
        return StoredFile(file, sha256, content_type)

    def add(self, pin: Pin, answers: dict[str, StoredFile]) -> None:
        """Put the input ``pin`` names in the store, made of ``answers``, all of them in it."""
        self._write_map(answers, self._map(pin))

    def replace_debian(self, answers: dict[str, StoredFile]) -> None:
        """Make ``answers`` the map of Debian's packages, beside the one it replaces."""
        if self._debian.exists():
            self._debian.rename(self._debian.with_name(DEBIAN_MAP_BEFORE))
        self._write_map(answers, self._debian)

    def add_commit(self, pin: Pin) -> None:
        """Fetch the commit ``pin`` names from its repository, which git checks by the commit.

        All of it comes as one file, a pack, so the limit on a file is the limit on the fetch.  One
        over it ends git with the half that came left there.
        """
        repository = self._repository(pin)
        if not repository.is_dir():
            made = self.parts / "repository"
            git("init", "--quiet", "--bare", "--template=", made)
            repository.parent.mkdir(parents=True, exist_ok=True)
            made.rename(repository)
        try:
            git("-C", repository, *_ASKING, "-c", "maintenance.auto=false",
                "-c", "fetch.unpackLimit=1",
                "fetch", "--quiet", "--depth", "1", "--no-tags", "--", pin.address,
                f"+{pin.fingerprint}:{pinned_ref(pin.fingerprint)}", largest_file=self._room())
        except FetchError:
            for half in (repository / "objects" / "pack").glob("tmp_*"):
                half.unlink()
            raise

    def add_tag(self, pin: Pin) -> None:
        """Make the tag ``pin`` names, once its repository says that it names the commit pinned.

        Its commit is here already, or git makes no tag of it.  An annotated tag is made a plain
        one: what else it says is checked by nothing.
        """
        tag = _tag_ref(pin)
        listed = git(*_ASKING, "ls-remote", "--", urldefrag(pin.address).url, tag, f"{tag}^{{}}")
        commits = {name: commit for commit, name in map(str.split, listed.splitlines())}
        named = commits.get(f"{tag}^{{}}", commits.get(tag))
        if named != pin.fingerprint:
            raise FetchError("its repository has no such tag" if named is None
                             else f"its repository's names {named}")
        git("-C", self._repository(pin), "update-ref", tag, pin.fingerprint)

    # -- deleting --------------------------------------------------------------

    def tidy(self, kept: set[Pin]) -> None:
        """Delete every input but those in ``kept``, and every file none of those is made of."""
        maps = {self._map(pin) for pin in kept if pin.kind not in ("git", "tag")}
        maps |= {self._debian, self._debian.with_name(DEBIAN_MAP_BEFORE)}
        named = set()
        for path in (self._root / "maps").iterdir():
            if path not in maps:
                path.unlink()
                continue
            entries = json.loads(path.read_text(encoding="utf-8"))
            named |= {entry["sha256"] for entry in entries.values()}
        for path in (self._root / "files").glob("*/*"):
            if path.name not in named:
                path.unlink()
        refs: dict[Path, set[str]] = {}
        for pin in kept:
            if pin.kind in ("git", "tag"):
                ref = _tag_ref(pin) if pin.kind == "tag" else pinned_ref(pin.fingerprint)
                refs.setdefault(self._repository(pin), set()).add(ref)
        for repository in (self._root / "git").glob("*/*/*.git"):
            if repository in refs:
                _tidy_repository(repository, refs[repository])
            else:
                shutil.rmtree(repository)

    def mark_pass(self, began: int) -> None:
        """Record that a pass which began at ``began``, in nanoseconds, is finished.

        In one step: between a file's making and its time's setting it says now, which to a job
        waiting would be a pass begun since it asked.
        """
        part = self.parts / "passed"
        part.touch()
        os.utime(part, ns=(began, began))
        part.rename(self._root / "passed")

    # -- where things are ------------------------------------------------------

    def _file(self, sha256: str) -> Path:
        """Where the file of that sha256 is; ValueError when it is no sha256."""
        return file_path(self._root, sha256)

    def _map(self, pin: Pin) -> Path:
        """The map of the input ``pin`` names."""
        name = hashlib.sha256(f"{pin.address} {pin.fingerprint}".encode()).hexdigest()
        return self._root / "maps" / f"{pin.kind}-{name}.json"

    @property
    def _debian(self) -> Path:
        """The map of Debian's packages."""
        return self._root / "maps" / DEBIAN_MAP

    def _read_map(self, path: Path) -> dict[str, StoredFile]:
        """The stored files the map at ``path`` names, by address."""
        entries = json.loads(path.read_text(encoding="utf-8"))
        return {address: StoredFile(self._file(entry["sha256"]), entry["sha256"], entry["type"])
                for address, entry in entries.items()}

    def _write_map(self, answers: dict[str, StoredFile], path: Path) -> None:
        """Write the map at ``path``, replacing it whole, by which ``answers`` are served."""
        entries = {address: {"sha256": file.sha256, "type": file.content_type}
                   for address, file in answers.items()}
        part = self.parts / "map"
        part.write_text(json.dumps(entries, indent=1), encoding="utf-8")
        _finish(part, path)

    def _repository(self, pin: Pin) -> Path:
        """The stored repository of the action, or the release's tag, that ``pin`` names."""
        asked = urlsplit(pin.address)
        return self._root / "git" / asked.netloc / f"{asked.path.removeprefix('/')}.git"


def git(*arguments: str | Path, largest_file: int | None = None) -> str:
    """What git prints for ``arguments``; FetchError, quoting git, when it fails.

    It may write no file longer than ``largest_file`` bytes.  It gives up on a site that says
    nothing, asks nobody anything, and reads no settings but those its unit gives it by
    environment: Gitea's credential (``shekel-ci-filler.service``).
    """
    # One that meets the limit is ended by a signal, which would leave this host a core dump.
    limit = [] if largest_file is None else ["prlimit", "--core=0", f"--fsize={largest_file}"]
    ran = subprocess.run([*limit, "git", *arguments], check=False, capture_output=True, text=True,
                         encoding="utf-8", errors="replace",
                         env=os.environ | GIT_ENVIRONMENT | {
                             "GIT_TERMINAL_PROMPT": "0", "GIT_HTTP_LOW_SPEED_LIMIT": "1",
                             "GIT_HTTP_LOW_SPEED_TIME": str(SILENCE_SECONDS)})
    if ran.returncode != 0:
        raise FetchError(f"git {' '.join(map(str, arguments))}: {ran.stderr.strip()}")
    return ran.stdout


def _tag_ref(pin: Pin) -> str:
    """The name git gives the release's tag that ``pin`` names."""
    return f"refs/tags/{urldefrag(pin.address).fragment}"


def _finish(part: Path, place: Path) -> None:
    """Give ``part`` its name, once it is on the disk: a power cut then leaves it whole or gone."""
    with part.open("rb") as written:
        os.fsync(written.fileno())
    part.rename(place)


def _sha256(path: Path) -> str:
    """The sha256 of the file at ``path``."""
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _tidy_repository(repository: Path, kept: set[str]) -> None:
    """Delete from ``repository`` every ref not in ``kept``, and what none of those names."""
    dropped = set(git("-C", repository, "for-each-ref", "--format=%(refname)").split()) - kept
    for ref in dropped:
        git("-C", repository, "update-ref", "-d", ref)
    if dropped:
        git("-C", repository, "gc", "--quiet", "--prune=now")
