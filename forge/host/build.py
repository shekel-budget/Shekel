"""How homelab-apply builds the commit's packages: as a throwaway account, then re-packed by root.

Every package the commit holds that a branch taking it names (``convention.select``) is built at
every apply and installed, so each apply makes the machine match the commit.  What an apply
changes is then what each package installs, against the machine, never a guess from which folders
the commit changed.

1. **The build.**  The commit's tree, exported from root's mirror, goes to the standard input of
   one ``systemd-run`` unit (``systemd_run``).  It runs as an account made for it alone
   (``DynamicUser=``), with no network and no home folders, and is stopped after LIMIT.  It unpacks
   the tree in a folder of its own, runs ``makepkg`` in each package's folder with the commit's
   version, and writes the packages it made to its standard output, as a tar archive.  Root reads
   nothing else the build made.
2. **The re-pack.**  Root reads each package and writes it again: each entry's path, kind, mode
   and content, root's, with the ``.MTREE`` that ``bsdtar`` writes for them, as makepkg writes its
   own.  pacman installs that archive, so it installs exactly what root read.  Were it to install
   the build's own archive, a build could craft one that Python, here, and libarchive, in pacman,
   read as two packages, or give a file an extended attribute, an ACL or a file capability, which
   pacman would set and no diff of modes and contents would show.

A package is refused when:

- its name or version is not its folder's and the commit's;
- it has an install script, which pacman would run as root, out of the diff's sight;
- it lists a ``backup=`` file (``convention.py`` says why);
- it holds an entry that is not a file, a folder or a link, or whose path is not plain and
  relative;
- an entry is not root's, can be written by another account, or is setuid, setgid or sticky.
"""

import gzip
import io
import subprocess
import tarfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import convention
from fetch import Fetched
from refusal import Refusal

# How long the build may run before systemd stops it.
LIMIT = "10min"

# The build's script, run as the throwaway account with the names of the packages to build.
# makepkg's own output goes to the standard error, so the standard output carries the packages
# alone, ``NAME/FILE``.
_SCRIPT = r"""
set -eu
work=$(mktemp -d)
mkdir "$work/tree" "$work/packages"
tar -x -f - -C "$work/tree"
for name in "$@"; do
    mkdir "$work/packages/$name"
    cd "$work/tree/$FOLDER/$name"
    HOME="$work" PKGDEST="$work/packages/$name" PKGEXT=.pkg.tar \
        makepkg --nodeps --noconfirm --nocolor --noprogressbar >&2
done
tar -c -f - -C "$work/packages" .
"""

# makepkg's ``.MTREE``: what ``pacman -Qkk`` checks each installed file against.
_MTREE_OPTIONS = "!all,use-set,type,uid,gid,mode,time,size,sha256,link"

FILE, FOLDER, LINK = "file", "folder", "link"

# A package's own files, which pacman reads and does not install.  Root writes ``.MTREE`` itself.
_METADATA = (".PKGINFO", ".BUILDINFO", ".MTREE")

# The mode bits no entry may have: writable by its group or by others, setuid, setgid, sticky.
_REFUSED_MODE = 0o7022

# How the build's command is run: its command line and environment in, the command line to run
# out.
Sandbox = Callable[[list[str], dict[str, str]], list[str]]


@dataclass(frozen=True)
class Entry:
    """What a package installs at one path, as root's.

    ``content`` is a file's bytes, or a link's target; a folder has none.
    """

    kind: str
    mode: int
    content: bytes


@dataclass(frozen=True)
class Built:
    """A package built from the commit and re-packed by root.

    ``path`` is the archive pacman installs, and ``entries`` what it installs, by its path below
    the root folder.
    """

    name: str
    path: Path
    entries: dict[str, Entry]


def systemd_run(command: list[str], environment: dict[str, str]) -> list[str]:
    """The command line that runs ``command``, with ``environment``, as a throwaway account."""
    return ["/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect",
            "--service-type=exec", "--property=DynamicUser=yes", "--property=PrivateNetwork=yes",
            "--property=ProtectHome=yes", f"--property=RuntimeMaxSec={LIMIT}",
            *(f"--setenv={key}={value}" for key, value in environment.items()), *command]


def build(fetched: Fetched, names: list[str], folder: Path, sandbox: Sandbox) -> list[Built]:
    """The packages ``names`` of ``fetched``'s commit, built in ``sandbox`` and re-packed into
    ``folder``, in that order.

    An apply builds those ``convention.select`` chooses, and no other.  Raises Refusal when the
    build fails or a package breaks the convention.
    """
    if not names:
        return []
    mirror, commit = fetched.mirror, fetched.commit
    pkgver = convention.version(mirror, commit)
    command = ["/bin/sh", "-c", _SCRIPT, "homelab-apply-build", *names]
    environment = {"PATH": "/usr/bin", "FOLDER": convention.FOLDER,
                   convention.VERSION_VARIABLE: pkgver}
    ran = subprocess.run(sandbox(command, environment), input=mirror.export(commit),
                         capture_output=True, check=False, env={"PATH": "/usr/bin"})
    if ran.returncode != 0:
        raise Refusal(f"the build of {commit}'s packages failed, exit {ran.returncode}:\n"
                      f"{ran.stderr.decode('utf-8', 'replace').rstrip()}")
    archives = _packages(ran.stdout, names)
    return [_repack(name, pkgver, archives[name], folder) for name in names]


def _members(archive: bytes, what: str) -> Iterator[tuple[tarfile.TarInfo, bytes]]:
    """Each member of the tar ``archive``, which is ``what``, with a file's bytes.

    Raises Refusal when it is not an uncompressed tar archive.
    """
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as opened:
            for member in opened:
                read = opened.extractfile(member) if member.isreg() else None
                yield member, read.read() if read else b""
    except tarfile.TarError as error:
        raise Refusal(f"{what} is not a tar archive: {error}") from error


def _packages(archive: bytes, names: list[str]) -> dict[str, bytes]:
    """The package the build made for each of ``names``, from its output ``archive``.

    Raises Refusal unless it holds one file, ``NAME/FILE``, for each name, and nothing else.
    """
    made: dict[str, bytes] = {}
    for member, content in _members(archive, "the build's output"):
        parts = Path(member.name).parts
        if member.isdir() and len(parts) < 2 and (not parts or parts[0] in names):
            continue
        if not member.isreg() or len(parts) != 2 or parts[0] not in names:
            raise Refusal(f"the build's output holds {member.name!r}, which is not the package "
                          f"of a folder it built")
        if parts[0] in made:
            raise Refusal(f"the build of {convention.FOLDER}/{parts[0]} made more than one "
                          f"package")
        made[parts[0]] = content
    if missing := [name for name in names if name not in made]:
        raise Refusal(f"the build made no package for {', '.join(missing)}")
    return made


def _repack(name: str, pkgver: str, archive: bytes, folder: Path) -> Built:
    """``archive``, the package built for ``name`` at ``pkgver``, re-packed into ``folder``.

    Raises Refusal when it breaks the convention.
    """
    where = f"the package built from {convention.FOLDER}/{name}"
    metadata: dict[str, tuple[tarfile.TarInfo, bytes]] = {}
    entries: dict[str, Entry] = {}
    for member, content in _members(archive, where):
        path = member.name
        if path in metadata or path in entries:
            raise Refusal(f"{where} holds {path!r} twice")
        if path.startswith("."):
            _check_metadata(where, path, member)
            metadata[path] = (member, content)
        else:
            entries[path] = _entry(where, member, content)
    if ".PKGINFO" not in metadata:
        raise Refusal(f"{where} has no .PKGINFO")
    pkginfo, text = metadata[".PKGINFO"]
    _check_pkginfo(where, name, pkgver, text)
    written = folder / f"{name}.pkg.tar"
    contents = {path: content for path, (_, content) in metadata.items()}
    written.write_bytes(_written(contents, entries, pkginfo.mtime))
    return Built(name, written, entries)


def _check_metadata(where: str, path: str, member: tarfile.TarInfo) -> None:
    """Raise Refusal unless ``member``, at ``path``, is makepkg's own metadata.

    It is one of the package's own files, which pacman reads and does not install.  An install
    script is refused too.
    """
    if path == ".INSTALL":
        raise Refusal(f"{where} has an install script, which pacman would run as root, out of "
                      f"the diff's sight")
    if path not in _METADATA or not member.isreg():
        raise Refusal(f"{where} holds {path!r}: a package's own files are "
                      f"{', '.join(_METADATA)}, and pacman installs no path that starts with '.'")


def _entry(where: str, member: tarfile.TarInfo, content: bytes) -> Entry:
    """What the package's ``member``, holding ``content``, installs.

    Raises Refusal when it breaks the convention.
    """
    path = member.name
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise Refusal(f"{where} holds {path!r}, which is not a plain relative path")
    if (member.uid, member.gid, member.uname, member.gname) != (0, 0, "root", "root"):
        raise Refusal(f"{where} makes {path} belong to {member.uname}:{member.gname} "
                      f"({member.uid}:{member.gid}): a package's files are root's")
    if member.issym():
        return Entry(LINK, 0o777, member.linkname.encode("utf-8", "surrogateescape"))
    if not (member.isreg() or member.isdir()):
        raise Refusal(f"{where} holds {path}, which is not a file, a folder or a link")
    if member.mode & _REFUSED_MODE:
        raise Refusal(f"{where} gives {path} the mode {member.mode:04o}: no account but root "
                      f"may write a package's files, and none is setuid, setgid or sticky")
    if member.isdir():
        return Entry(FOLDER, member.mode, b"")
    return Entry(FILE, member.mode, content)


def _check_pkginfo(where: str, name: str, pkgver: str, pkginfo: bytes) -> None:
    """Raise Refusal unless ``pkginfo`` names ``name`` at ``pkgver``, and no backup file."""
    fields: dict[str, list[str]] = {}
    for line in pkginfo.decode("utf-8", "replace").splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition(" = ")
            fields.setdefault(key, []).append(value)
    if fields.get("pkgname") != [name]:
        raise Refusal(f"{where} is named {fields.get('pkgname')}, not {name}: a package is named "
                      f"by its folder")
    if fields.get("pkgver") != [f"{pkgver}-1"]:
        raise Refusal(f"{where} has the version {fields.get('pkgver')}, not {pkgver}-1: a "
                      f"PKGBUILD's pkgver is ${convention.VERSION_VARIABLE}, and its pkgrel 1")
    if "backup" in fields:
        raise Refusal(f"{where} lists backup= files, {fields['backup']}: pacman would keep a "
                      f"changed one and install the approved one beside it")


def _written(contents: dict[str, bytes], entries: dict[str, Entry], mtime: int) -> bytes:
    """The package archive of the metadata ``contents`` and ``entries``, each dated ``mtime``.

    Its ``.MTREE`` is the one ``bsdtar`` writes for the rest, as makepkg's is.
    """
    members = {name: Entry(FILE, 0o644, content) for name, content in contents.items()
               if name != ".MTREE"} | entries
    ran = subprocess.run(["/usr/bin/bsdtar", "-cf", "-", "--format=mtree",
                          f"--options={_MTREE_OPTIONS}", "@-"],
                         input=_tar(members, mtime), capture_output=True, check=False,
                         env={"PATH": "/usr/bin", "LANG": "C"})
    if ran.returncode != 0:
        raise Refusal(f"bsdtar cannot write a .MTREE: {ran.stderr.decode('utf-8', 'replace')}")
    mtree = Entry(FILE, 0o644, gzip.compress(ran.stdout, mtime=0))
    return _tar(members | {".MTREE": mtree}, mtime)


def _tar(members: dict[str, Entry], mtime: int) -> bytes:
    """A tar archive of ``members``, by path, in order, each root's and dated ``mtime``."""
    types = {FILE: tarfile.REGTYPE, FOLDER: tarfile.DIRTYPE, LINK: tarfile.SYMTYPE}
    written = io.BytesIO()
    with tarfile.open(fileobj=written, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path in sorted(members):
            entry = members[path]
            info = tarfile.TarInfo(path)
            info.type, info.mode, info.mtime = types[entry.kind], entry.mode, mtime
            info.uname = info.gname = "root"
            if entry.kind == LINK:
                info.linkname = entry.content.decode("utf-8", "surrogateescape")
            if entry.kind == FILE:
                info.size = len(entry.content)
                archive.addfile(info, io.BytesIO(entry.content))
            else:
                archive.addfile(info)
    return written.getvalue()
