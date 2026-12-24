"""This checkout as a commit an apply would take, and what a package built from it installs beside
what the tree holds: what the test of each package under ``packages/`` stands on.

The commit is a throwaway repository's, made of the files a commit of this checkout would hold,
and fetched with this tree's own sources file, so the test builds what an apply of the landed
commit would build.
"""

import dataclasses
import hashlib
import os
import shutil
import stat
import subprocess
import tarfile
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from build import FILE, FOLDER, LINK, Built, Entry
from fetch import Fetched, fetch
from homelab_apply import PRODUCTION, SOURCES
from sources import read_sources
from throwaway import Repository

ROOT = Path(__file__).resolve().parents[2]

# An entry as a test compares it: its kind, its mode in octal, and a file's sha256 or a link's
# target, so that a difference reads in a line rather than as a whole file's bytes.
Seen = tuple[str, str, str]


@dataclasses.dataclass(frozen=True)
class Committed:
    """This checkout's tree as a commit of a throwaway Shekel, fetched as an apply fetches one,
    and the number of commits in its history."""

    fetched: Fetched
    count: int


def committed(folder: Path, branch: str, altered: dict[str, str] | None = None) -> Committed:
    """This checkout's tree, with the text of each file ``altered`` names replaced, committed in
    ``folder`` to a throwaway Shekel's ``branch``, as a merge puts a commit there, and to no other
    branch the sources file names."""
    [source] = [source for source in read_sources(SOURCES) if source.name == PRODUCTION[0]]
    shekel = Repository(folder / "remote" / source.name, branch)
    for other in source.branches:
        if other.name != branch:
            shekel.git("branch", other.name)
    # Added from this checkout itself: a copy of its thousands of files would stay in ``folder``,
    # which pytest keeps.  --force: a file git tracks may match the tree's own .gitignore.
    names = folder / "listed"
    names.write_bytes("\0".join(listed()).encode("utf-8"))
    shekel.git("--literal-pathspecs", f"--git-dir={shekel.path}/.git", f"--work-tree={ROOT}",
               "add", "--force", f"--pathspec-from-file={names}", "--pathspec-file-nul")
    for name, text in (altered or {}).items():
        copy = shekel.path / name
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, copy)
        copy.write_text(text, encoding="utf-8")
        shekel.git("add", "--force", "--", name)
    shekel.git("commit", "--quiet", "--message", "this checkout's tree")
    commit = shekel.git("rev-parse", "HEAD").strip()
    fetched = fetch([dataclasses.replace(source, url=str(shekel.path))], commit,
                    folder / "mirrors")
    return Committed(fetched, int(shekel.git("rev-list", "--count", commit)))


def listed() -> list[str]:
    """Each path a commit of this checkout would hold: every file and link git tracks or would
    add, but those deleted from the checkout."""
    ran = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        check=True, capture_output=True).stdout.decode()
    return sorted({name for name in ran.split("\0") if name and os.path.lexists(ROOT / name)})


def seen(entry: Entry) -> Seen:
    """``entry``, a package's, as a test compares it."""
    if entry.kind == LINK:
        return entry.kind, oct(entry.mode), entry.content.decode("utf-8")
    return entry.kind, oct(entry.mode), hashlib.sha256(entry.content).hexdigest()


def link(target: str) -> Seen:
    """A link to ``target``, as a test compares it."""
    return seen(Entry(LINK, 0o777, target.encode("utf-8")))


def as_held(path: Path) -> Seen:
    """The file or link at ``path`` in the tree, as a package must install it: a link as a link,
    and a file with the mode git records for it, 0755 where its owner may execute it and 0644
    where not."""
    if path.is_symlink():
        return link(os.readlink(path))
    executable = path.stat().st_mode & stat.S_IXUSR
    return seen(Entry(FILE, 0o755 if executable else 0o644, path.read_bytes()))


def folders(paths: Iterable[str]) -> dict[str, Seen]:
    """Each folder above ``paths``, a package's, each 0755."""
    return {folder.as_posix(): seen(Entry(FOLDER, 0o755, b""))
            for path in paths for folder in PurePosixPath(path).parents[:-1]}


def fields(package: Built) -> dict[str, list[str]]:
    """The fields of the ``.PKGINFO`` of the archive pacman installs, ``package``'s, each a list
    of its values in order."""
    with tarfile.open(package.path) as archive:
        read = archive.extractfile(".PKGINFO")
        assert read is not None, f"{package.path} holds no .PKGINFO file"
        pkginfo = read.read().decode("utf-8")
    found: dict[str, list[str]] = {}
    for line in pkginfo.splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition(" = ")
            found.setdefault(key, []).append(value)
    return found
