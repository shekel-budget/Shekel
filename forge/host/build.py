"""How homelab-apply builds the commit's packages: as a throwaway account, then re-packed by root.

Every package the commit holds that a branch taking it names (``convention.select``) is built at
every apply and installed, so each apply makes the machine match the commit.  What an apply
changes is then what each package installs, against the machine, never a guess from which folders
the commit changed.

1. **The downloads.**  makepkg lists what each package's ``PKGBUILD`` names in ``source``, which
   runs the ``PKGBUILD``, so it is run as the build is (2).  Root fetches each file it lists, with
   the network, and checks its sha256 (``downloads.py``).  A commit whose packages name none
   fetches nothing.
2. **The build.**  The commit's tree, exported from root's mirror, and the downloads go to the
   standard input of one ``systemd-run`` unit (``sandbox.py``).  It runs as an account made for it
   alone, with no network and no home folders, for a limited time.  It unpacks the tree in a folder
   of its own, each file with the mode git records, 0755 or 0644, and each folder 0755, whatever
   umask it was started with, so a ``package()`` that copies one keeps its mode.  It runs
   ``makepkg`` in each package's folder with the commit's version and the package's downloads as
   its ``SRCDEST``, whose sha256 makepkg checks again, and writes the packages it made to its
   standard output, as a tar archive.  Root reads nothing else the build made.
3. **The re-pack.**  Root reads each package and writes it again: each entry's path, kind, mode
   and content, root's; a ``.PKGINFO`` of its own, from the fields of the build's that it checked
   (``_PKGINFO``); and the ``.MTREE`` that ``bsdtar`` writes for them, as makepkg writes its own.
   The build's ``.BUILDINFO``, which pacman reads nothing of at an install, is dropped.  pacman
   installs that archive, so it installs exactly what root read.  Were it to install the build's
   own archive, a build could craft one that Python, here, and libarchive, in pacman, read as two
   packages, or give a file an extended attribute, an ACL or a file capability, which pacman would
   set and no diff of modes and contents would show.  Were it to install the build's own
   ``.PKGINFO``, a key holding a NUL, which libalpm reads only up to the NUL, would give pacman a
   name, a version or a ``backup=`` file root never saw (measured on pacman 7.1).

A package is refused when:

- its name or version is not its folder's and the commit's;
- it has an install script, which pacman would run as root, out of the diff's sight;
- it lists a ``backup=`` file (``convention.py`` says why);
- its ``.PKGINFO`` holds a line that is neither a comment nor ``KEY = VALUE`` in printable ASCII,
  gives a field root writes once more than once, or gives a field root neither writes again nor
  drops: pacman acts on some, such as ``conflict``, ``provides`` and ``replaces``, out of the
  diff's sight;
- it holds an entry that is not a file, a folder or a link, or whose path is not plain and
  relative;
- an entry is not root's, can be written by another account, or is setuid, setgid or sticky.
"""

import gzip
import io
import re
import subprocess
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import convention
from downloads import downloaded
from fetch import Fetched
from refusal import Refusal
from sandbox import Sandbox

# The build's script, run as the throwaway account with the names of the packages, once to list
# what each downloads and once to build each.  Its standard input is a tar archive of the commit's
# tree, ``tree.tar``, itself one, and of each download, ``downloads/NAME/FILE``.  makepkg's own
# messages go to the standard error, so the standard output carries alone what it made for each
# package, ``NAME/FILE``.  The folder it works in goes when it ends, built or failed.
_SCRIPT = r"""
set -eu
umask 022
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/tree" "$work/made"
tar -x -f - -C "$work"
tar -x -f "$work/tree.tar" -C "$work/tree"
export HOME="$work" SRCDEST PKGDEST PKGEXT=.pkg.tar
for name in "$@"; do
    SRCDEST="$work/downloads/$name"
    PKGDEST="$work/made/$name"
    mkdir "$PKGDEST"
    cd "$work/tree/$FOLDER/$name"
    makepkg {options}
done
tar -c -f - -C "$work/made" .
"""

# What the script makes for each package, and makepkg's options for it.
_LISTING = ("listing", '--printsrcinfo >"$PKGDEST/SRCINFO"')
_PACKAGE = ("package", "--nodeps --noconfirm --nocolor --noprogressbar >&2")

# makepkg's ``.MTREE``: what ``pacman -Qkk`` checks each installed file against.
_MTREE_OPTIONS = "!all,use-set,type,uid,gid,mode,time,size,sha256,link"

FILE, FOLDER, LINK = "file", "folder", "link"

# A package's own files, which pacman reads and does not install.  Root writes ``.PKGINFO`` and
# ``.MTREE`` itself, and drops ``.BUILDINFO``.
_METADATA = (".PKGINFO", ".BUILDINFO", ".MTREE")

# A line of a ``.PKGINFO`` that is not a comment: ``KEY = VALUE``, in printable ASCII.  libalpm
# ends a line at a newline alone, skips one that is empty or begins ``#``, and takes the key up to
# the first space, which here is the one before `` = ``, so it reads each such line as root does.
_PKGINFO_LINE = re.compile(rb"([a-z]+) = ([ -~]*)")

# The fields of the build's ``.PKGINFO`` that root writes again as they were (PKGBUILD(5),
# makepkg's ``write_pkginfo``), each with whether it may be given more than once.  Root writes
# ``pkgname``, ``pkgbase`` and ``pkgver`` itself, once it has checked them, and ``builddate`` and
# ``size`` from what it re-packs.
_PKGINFO = {"pkgdesc": False, "url": False, "arch": False, "license": True, "depend": True}

# The fields makepkg 7.1 writes that root reads and drops: pacman acts on none of them at an
# install.  Any field neither here, in ``_PKGINFO`` nor root's own is refused.
_DROPPED = frozenset({"builddate", "packager", "size", "xdata", "optdepend", "makedepend",
                      "checkdepend"})

# The mode bits no entry may have: writable by its group or by others, setuid, setgid, sticky.
_REFUSED_MODE = 0o7022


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


def build(fetched: Fetched, names: list[str], folder: Path, sandbox: Sandbox) -> list[Built]:
    """The packages ``names`` of ``fetched``'s commit, built in ``sandbox`` and re-packed into
    ``folder``, in that order.

    An apply builds those ``convention.select`` chooses, and no other.  Raises Refusal when a
    download is refused, the build fails or a package breaks the convention.
    """
    if not names:
        return []
    mirror, commit = fetched.mirror, fetched.commit
    pkgver = convention.version(mirror, commit)
    makepkg = _Makepkg(commit, names, pkgver, sandbox)
    given = {"tree.tar": Entry(FILE, 0o644, mirror.export(commit))}
    listings = makepkg.each(_LISTING, given)
    given |= {f"downloads/{path}": Entry(FILE, 0o644, content)
              for path, content in downloaded(listings, sandbox).items()}
    archives = makepkg.each(_PACKAGE, given)
    return [_repack(name, pkgver, archives[name], folder) for name in names]


@dataclass(frozen=True)
class _Makepkg:
    """makepkg, run in ``sandbox`` with no network in the folder of each of ``commit``'s packages
    ``names``, at the version ``pkgver``."""

    commit: str
    names: list[str]
    pkgver: str
    sandbox: Sandbox

    def each(self, step: tuple[str, str], given: dict[str, Entry]) -> dict[str, bytes]:
        """What it makes for each package in ``step``, ``_LISTING`` or ``_PACKAGE``, once the
        script is given the files ``given``.

        Raises Refusal when it fails, or does not make one file for each.
        """
        made, options = step
        command = ["/bin/sh", "-c", _SCRIPT.format(options=options), "homelab-apply-build",
                   *self.names]
        environment = {"PATH": "/usr/bin", "FOLDER": convention.FOLDER,
                       convention.VERSION_VARIABLE: self.pkgver}
        ran = subprocess.run(self.sandbox(command, environment, False), input=_tar(given, 0),
                             capture_output=True, check=False, env={"PATH": "/usr/bin"})
        if ran.returncode != 0:
            raise Refusal(f"the build of {self.commit}'s packages failed, exit "
                          f"{ran.returncode}:\n{ran.stderr.decode('utf-8', 'replace').rstrip()}")
        return _one_each(ran.stdout, self.names, made)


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


def _one_each(archive: bytes, names: list[str], what: str) -> dict[str, bytes]:
    """The ``what``, a listing or a package, the build made for each of ``names``, in their order,
    from its output ``archive``.

    Raises Refusal unless it holds one file, ``NAME/FILE``, for each name, and nothing else.
    """
    made: dict[str, bytes] = {}
    for member, content in _members(archive, "the build's output"):
        parts = Path(member.name).parts
        if member.isdir() and len(parts) < 2 and (not parts or parts[0] in names):
            continue
        if not member.isreg() or len(parts) != 2 or parts[0] not in names:
            raise Refusal(f"the build's output holds {member.name!r}, which is not the {what} "
                          f"of a folder it built")
        if parts[0] in made:
            raise Refusal(f"the build of {convention.FOLDER}/{parts[0]} made more than one "
                          f"{what}")
        made[parts[0]] = content
    if missing := [name for name in names if name not in made]:
        raise Refusal(f"the build made no {what} for {', '.join(missing)}")
    return {name: made[name] for name in names}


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
    member, text = metadata[".PKGINFO"]
    # The build's date, which root gives the .PKGINFO it writes and every entry of the archive.
    date = int(member.mtime)
    pkginfo = _pkginfo(name, pkgver, _fields(where, name, pkgver, text), entries, date)
    written = folder / f"{name}.pkg.tar"
    written.write_bytes(_written(pkginfo, entries, date))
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


def _fields(where: str, name: str, pkgver: str, pkginfo: bytes) -> dict[str, list[str]]:
    """The fields of the build's ``.PKGINFO``, ``pkginfo``, by key, each value in order.

    Raises Refusal unless each line is a comment or ``KEY = VALUE`` in printable ASCII, it names
    ``name`` at ``pkgver``, lists no backup file, and gives no field root neither writes again
    nor drops, nor one it writes once more than once.
    """
    fields: dict[str, list[str]] = {}
    for line in pkginfo.split(b"\n"):
        if not line or line.startswith(b"#"):
            continue
        if not (matched := _PKGINFO_LINE.fullmatch(line)):
            raise Refusal(f"{where}'s .PKGINFO holds the line {line!r}, which is neither a "
                          f"comment nor KEY = VALUE in printable ASCII: pacman could read it "
                          f"otherwise than root")
        fields.setdefault(matched[1].decode("ascii"), []).append(matched[2].decode("ascii"))
    if fields.get("pkgname") != [name]:
        raise Refusal(f"{where} is named {fields.get('pkgname')}, not {name}: a package is named "
                      f"by its folder")
    if fields.get("pkgbase", [name]) != [name]:
        raise Refusal(f"{where} has the base {fields['pkgbase']}, not {name}: a package is its "
                      f"own base, named by its folder")
    if fields.get("pkgver") != [f"{pkgver}-1"]:
        raise Refusal(f"{where} has the version {fields.get('pkgver')}, not {pkgver}-1: a "
                      f"PKGBUILD's pkgver is ${convention.VERSION_VARIABLE}, and its pkgrel 1")
    if "backup" in fields:
        raise Refusal(f"{where} lists backup= files, {fields['backup']}: pacman would keep a "
                      f"changed one and install the approved one beside it")
    for key, values in fields.items():
        if key in ("pkgname", "pkgbase", "pkgver") or key in _DROPPED:
            continue
        if key not in _PKGINFO:
            raise Refusal(f"{where}'s .PKGINFO gives {key}: root writes again only "
                          f"{', '.join(_PKGINFO)}, since pacman acts on some other fields, such "
                          f"as conflict, provides and replaces, out of the diff's sight")
        if len(values) > 1 and not _PKGINFO[key]:
            raise Refusal(f"{where}'s .PKGINFO gives {key} more than once")
    return fields


def _pkginfo(name: str, pkgver: str, fields: dict[str, list[str]], entries: dict[str, Entry],
             builddate: int) -> bytes:
    """The ``.PKGINFO`` root writes for the package ``name`` at ``pkgver``, built at
    ``builddate``, which installs ``entries``: its name and version, the build's ``fields`` root
    writes again, and its size, the bytes of its files."""
    size = sum(len(entry.content) for entry in entries.values() if entry.kind == FILE)
    lines = [f"pkgname = {name}", f"pkgbase = {name}", f"pkgver = {pkgver}-1",
             f"builddate = {builddate}", f"size = {size}"]
    lines += [f"{key} = {value}" for key in _PKGINFO for value in fields.get(key, [])]
    return "".join(f"{line}\n" for line in lines).encode("ascii")


def _written(pkginfo: bytes, entries: dict[str, Entry], mtime: int) -> bytes:
    """The package archive of root's ``pkginfo`` and ``entries``, each dated ``mtime``.

    Its ``.MTREE`` is the one ``bsdtar`` writes for the rest, as makepkg's is.
    """
    members = {".PKGINFO": Entry(FILE, 0o644, pkginfo)} | entries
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
