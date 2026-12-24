"""The image a sealed machine built, read from its drive as a stranger's and written anew by root.

The machine that builds production's image writes it to a blank drive as ``docker save`` does
(``forge/ci-runner/app-image.sh``).  Root trusts nothing the machine wrote.  Docker loads the
archive root writes here, never the machine's: one crafted file could be read by Python, here, as
one image and by Docker as another (step#4380, the Decision on task#6099, choice 4).

What the machine wrote is a tar archive (measured on Docker 29.10.2): ``oci-layout``, which says it
is an OCI layout; ``index.json``, which names each image; ``manifest.json``, Docker's older list of
them; and ``blobs/sha256/DIGEST``, the parts, each named by its content's digest.  ``index.json``
names one part, the image's own index, which names two: the image's manifest, and the manifest of
its provenance record.  Each manifest names its config and its layers.

It is refused unless:

- it holds those files alone, each once, and names one image, which leads to each part it holds;
- that image has the name expected, its index says it is for this machine's kind, and its config
  has a commit label naming the commit built;
- each index and the image's manifest hold the fields the build writes and no other, and lead to
  parts of the kinds expected.  Docker acts on a field it knows: ``urls``, for one, has it fetch
  a layer;
- each part's content has the digest it is named by.

Two documents are held to less, since more would refuse the machine nothing it cannot do already:

- the image's config, of which the commit label alone is read.  It says what runs, as whom and
  with what settings, and the machine chooses those as it chooses the files in the layers;
- the provenance record: that it is for no machine, so Docker never runs it, and that the archive
  holds its parts.  Its own fields are BuildKit's to choose, and the one that built GitHub's
  release of 2026-12-23 wrote fewer than the machine's does.  What a part of it holds is not
  looked at, so it could be anything, a part of another image too: nothing names that image, so
  nothing runs it.

Root then writes ``oci-layout`` and ``index.json`` itself, and copies the parts, each hashed as it
is copied.  The image's digest is its index's, which the copy keeps.
"""

import hashlib
import io
import json
import os
import re
import stat
import tarfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from refusal import Refusal

# The label the build puts the commit in (``forge/ci-runner/app-image.sh``).
REVISION = "org.opencontainers.image.revision"

_INDEX = "application/vnd.oci.image.index.v1+json"
_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
_CONFIG = "application/vnd.oci.image.config.v1+json"
_LAYER = "application/vnd.oci.image.layer.v1.tar+gzip"

# What an index's entry says its image runs on: this machine, or, for a provenance record, nothing,
# so Docker never runs one.
_HERE = {"architecture": "amd64", "os": "linux"}
_NOWHERE = {"architecture": "unknown", "os": "unknown"}

_IMAGE_NAME = "io.containerd.image.name"
_TAG = "org.opencontainers.image.ref.name"

_LAYOUT_FILE = "oci-layout"
_LAYOUT = b'{"imageLayoutVersion":"1.0.0"}'
_INDEX_FILE = "index.json"
_BLOBS = "blobs/sha256/"
_FOLDERS = frozenset({"blobs", "blobs/sha256"})
_FILES = frozenset({_LAYOUT_FILE, _INDEX_FILE, "manifest.json"})
_BLOB = re.compile(rf"{_BLOBS}[0-9a-f]{{64}}")
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")

# The most files the archive may hold, and the most bytes a document of it may: Docker gives an
# image at most 127 layers, and its largest document was 10 kB on 2026-12-23.
_MOST_FILES = 256
_MOST_DOCUMENT = 1024 * 1024


@dataclass(frozen=True)
class _Part:
    """A part of an image, as the document that leads to it describes it."""

    digest: str
    size: int

    @property
    def path(self) -> str:
        """Where an archive holds it."""
        return _BLOBS + self.digest.removeprefix("sha256:")


@dataclass(frozen=True)
class _Archive:
    """The machine's archive: the drive it is on, and where each of its files is there, by its
    name: the first byte's place and how many there are."""

    drive: BinaryIO
    files: dict[str, tuple[int, int]]

    def document(self, name: str) -> bytes:
        """The content of its file ``name``, a document.

        Raises Refusal when it holds none, or one too large to be a document.
        """
        if name not in self.files:
            raise Refusal(f"the machine's archive holds no {name}")
        begins, size = self.files[name]
        if size > _MOST_DOCUMENT:
            raise Refusal(f"the machine's archive holds {name} of {size} bytes, and a document "
                          f"has at most {_MOST_DOCUMENT}")
        self.drive.seek(begins)
        return self.drive.read(size)

    def read(self, part: _Part) -> dict[str, Any]:
        """The document ``part`` is.

        Raises Refusal when its content is not what its digest names, or is no document.
        """
        content = self.document(part.path)
        _check_digest(part, hashlib.sha256(content).hexdigest())
        return _parsed(part.path, content)

    def check_held(self, part: _Part) -> None:
        """Raise Refusal unless it holds ``part``, at the size its document gives."""
        if part.path not in self.files:
            raise Refusal(f"the machine's archive holds no {part.path}, a part of its image")
        if self.files[part.path][1] != part.size:
            raise Refusal(f"the machine's archive holds {part.path} of "
                          f"{self.files[part.path][1]} bytes, not the {part.size} its image says")

    def copy(self, part: _Part, written: tarfile.TarFile) -> None:
        """Add ``part`` to the archive ``written``, hashed as it is copied.

        Raises Refusal when its content is not what its digest names.
        """
        self.drive.seek(self.files[part.path][0])
        content = _Hashed(self.drive)
        written.addfile(_member(part.path, part.size), content)
        _check_digest(part, content.sha256.hexdigest())


class _Hashed(io.RawIOBase):
    """What is read of a file from where it stands, hashed as it is read."""

    def __init__(self, file: BinaryIO) -> None:
        """Read ``file`` from its place now."""
        super().__init__()
        self._file = file
        self.sha256 = hashlib.sha256()

    def read(self, size: int = -1, /) -> bytes:
        """The file's next ``size`` bytes."""
        content = self._file.read(size)
        self.sha256.update(content)
        return content


def rewrite(drive: Path, name: str, commit: str, written: Path) -> str:
    """Write, as the new file ``written``, an archive holding the one image on the machine's
    ``drive`` and nothing else, for ``docker load``: the image's digest.

    Raises Refusal unless the drive holds that image alone, called ``name``, its commit label
    ``commit`` (this module's own text says what is refused).
    """
    with _opened(drive) as file:
        archive = _Archive(file, _files(file))
        image, parts = _image(archive, name, commit)
        with written.open("xb") as output:
            with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as rewritten:
                for path, content in ((_LAYOUT_FILE, _LAYOUT),
                                      (_INDEX_FILE, _naming(image, name))):
                    rewritten.addfile(_member(path, len(content)), io.BytesIO(content))
                for part in parts:
                    archive.copy(part, rewritten)
            output.flush()
            os.fsync(output.fileno())
    return image.digest


@contextmanager
def _opened(drive: Path) -> Iterator[BinaryIO]:
    """The machine's ``drive``, open to be read.

    Its folder is the slot's account's to write, so what is there may be a link, or a pipe that
    would never answer.  Raises Refusal when it is anything but a file.
    """
    try:
        descriptor = os.open(drive, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        raise Refusal(f"the machine's drive cannot be read: {error}") from error
    with open(descriptor, "rb") as file:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise Refusal(f"the machine's drive, {drive}, is not a file")
        yield file


def _files(drive: BinaryIO) -> dict[str, tuple[int, int]]:
    """Each file of the archive on ``drive``: its name, and its content's place and size.

    Each header is read alone, 512 bytes, so no size one gives has root read more than it means
    to.  Raises Refusal when the drive is blank or is no whole archive, or the archive holds
    anything ``docker save`` does not write, or a file twice.
    """
    length = os.fstat(drive.fileno()).st_size
    files: dict[str, tuple[int, int]] = {}
    place = 0
    while any(header := _at(drive, place, tarfile.BLOCKSIZE)):
        try:
            member = tarfile.TarInfo.frombuf(header, "utf-8", "surrogateescape")
        except tarfile.HeaderError as error:
            raise Refusal(f"the machine's drive holds no whole archive: {error} at byte "
                          f"{place}") from error
        begins = place + tarfile.BLOCKSIZE
        if not 0 <= member.size <= length - begins:
            raise Refusal(f"the machine's archive gives {member.name!r} {member.size} bytes, and "
                          f"the drive has {length - begins} left")
        place = begins + -(-member.size // tarfile.BLOCKSIZE) * tarfile.BLOCKSIZE
        if member.type == tarfile.DIRTYPE and member.name in _FOLDERS:
            continue
        if member.type != tarfile.REGTYPE or not (
                member.name in _FILES or _BLOB.fullmatch(member.name)):
            raise Refusal(f"the machine's archive holds {member.name!r}, which docker save does "
                          f"not write")
        if member.name in files:
            raise Refusal(f"the machine's archive holds {member.name} twice")
        files[member.name] = (begins, member.size)
        if len(files) > _MOST_FILES:
            raise Refusal(f"the machine's archive holds more than {_MOST_FILES} files")
    if not files:
        raise Refusal("the machine's drive is blank: it wrote no image")
    return files


def _at(drive: BinaryIO, place: int, size: int) -> bytes:
    """The ``size`` bytes of ``drive`` from ``place``: fewer where it ends."""
    drive.seek(place)
    return drive.read(size)


def _image(archive: _Archive, name: str, commit: str) -> tuple[_Part, list[_Part]]:
    """The one image ``archive`` holds, its index, and every part of it, that index first.

    Raises Refusal unless it is ``name``, built from ``commit``, and the archive holds nothing
    else.
    """
    listed = _entries(_INDEX_FILE, _parsed(_INDEX_FILE, archive.document(_INDEX_FILE)))
    if len(listed) != 1:
        raise Refusal(f"the machine's archive names {len(listed)} images, not the one it was "
                      f"asked for")
    image = _part(_INDEX_FILE, listed[0], _INDEX, "annotations")
    called = _text(listed[0]["annotations"], _IMAGE_NAME)
    if called != name:
        raise Refusal(f"the machine's image is called {called!r}, not {name}")
    manifest, record = _manifests(archive, image)
    config, *layers = _runs(archive, manifest)
    built_from = _built_from(archive.read(config))
    if built_from != commit:
        raise Refusal(f"the machine's image says it was built from {built_from!r}, not {commit}")
    parts = {part.digest: part for part in (
        image, manifest, config, *layers, record, *_records(archive, record))}
    held = {path for path in archive.files if path not in _FILES}
    if strays := held - {part.path for part in parts.values()}:
        raise Refusal(f"the machine's archive holds parts of no image it was asked for: "
                      f"{', '.join(sorted(strays))}")
    for part in parts.values():
        archive.check_held(part)
    return image, list(parts.values())


def _manifests(archive: _Archive, image: _Part) -> tuple[_Part, _Part]:
    """The two manifests that ``image``, its index, names: the one Docker runs, for this machine,
    and its provenance record's, which is for no machine.

    Raises Refusal when it names others.
    """
    entries = _entries(image.path, archive.read(image))
    if len(entries) != 2:
        raise Refusal(f"{image.path} names {len(entries)} manifests, not an image's and its "
                      f"provenance record's")
    manifest = _part(image.path, entries[0], _MANIFEST, "platform")
    record = _part(image.path, entries[1], _MANIFEST, "annotations", "platform")
    if (entries[0]["platform"], entries[1]["platform"]) != (_HERE, _NOWHERE):
        raise Refusal(f"{image.path} names an image for {entries[0]['platform']!r} and a "
                      f"provenance record for {entries[1]['platform']!r}, not for {_HERE!r} and "
                      f"{_NOWHERE!r}")
    return manifest, record


def _built_from(config: dict[str, Any]) -> str | None:
    """The commit an image's ``config`` says it was built from: None when it says none."""
    settings = config.get("config")
    return _text(settings.get("Labels") if isinstance(settings, dict) else None, REVISION)


def _entries(where: str, document: dict[str, Any]) -> list[Any]:
    """What ``document``, the index ``where``, names, in order.

    Raises Refusal when it is not what the build writes.
    """
    fields = _fields(where, document, "schemaVersion", "mediaType", "manifests")
    if fields["mediaType"] != _INDEX or not isinstance(fields["manifests"], list):
        raise Refusal(f"{where} is no index of images")
    return fields["manifests"]


def _runs(archive: _Archive, manifest: _Part) -> list[_Part]:
    """What ``manifest``, the image's, has Docker run: its config, then its layers in order.

    Raises Refusal when it is not what the build writes.
    """
    fields = _fields(manifest.path, archive.read(manifest), "schemaVersion", "mediaType",
                     "config", "layers")
    if fields["mediaType"] != _MANIFEST or not isinstance(fields["layers"], list):
        raise Refusal(f"{manifest.path} is no image's manifest")
    return [_part(manifest.path, fields["config"], _CONFIG),
            *(_part(manifest.path, layer, _LAYER) for layer in fields["layers"])]


def _records(archive: _Archive, record: _Part) -> list[_Part]:
    """The parts of the provenance record whose manifest is ``record``.

    Raises Refusal when it leads to none by a digest and a size.
    """
    fields = archive.read(record)
    layers = fields.get("layers")
    if not isinstance(layers, list):
        raise Refusal(f"{record.path} is no provenance record's manifest")
    return [_named(record.path, described) for described in (fields.get("config"), *layers)]


def _part(where: str, described: object, kind: str, *more: str) -> _Part:
    """The part that ``described``, in the document ``where``, leads to.

    Raises Refusal unless it is of ``kind``, and has the fields that say so, ``more``, and no
    other.
    """
    fields = _fields(where, described, "mediaType", "digest", "size", *more)
    if fields["mediaType"] != kind:
        raise Refusal(f"{where} leads to a part of the kind {fields['mediaType']!r}, not {kind}")
    return _named(where, fields)


def _named(where: str, described: object) -> _Part:
    """The part that ``described``, in the document ``where``, names by its digest and size.

    Raises Refusal when it names none.
    """
    fields = described if isinstance(described, dict) else {}
    digest, size = fields.get("digest"), fields.get("size")
    if not isinstance(digest, str) or not _DIGEST.fullmatch(digest) or not isinstance(size, int):
        raise Refusal(f"{where} leads to a part by the digest {digest!r} and the size {size!r}")
    return _Part(digest, size)


def _fields(where: str, given: object, *names: str) -> dict[str, Any]:
    """``given``, of the document ``where``, once it is known to have the fields ``names`` alone.

    Raises Refusal when it does not.
    """
    if not isinstance(given, dict) or given.keys() != set(names):
        raise Refusal(f"{where} holds {sorted(given) if isinstance(given, dict) else given!r} "
                      f"where the build writes exactly {sorted(names)}")
    return given


def _text(given: object, name: str) -> str | None:
    """What the field ``name`` of ``given`` says: None when it has none, or is no table."""
    said = given.get(name) if isinstance(given, dict) else None
    return said if isinstance(said, str) else None


def _parsed(where: str, content: bytes) -> dict[str, Any]:
    """``content``, the document ``where``.

    Raises Refusal when it is no JSON table, or gives two fields whose names differ only by case:
    Docker, written in Go, reads a field's name whatever its case, and would take the other.
    """
    def table(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        """The table ``pairs`` are."""
        if len({key.casefold() for key, _ in pairs}) != len(pairs):
            raise Refusal(f"{where} gives a field twice: {sorted(key for key, _ in pairs)}")
        return dict(pairs)

    try:
        document = json.loads(content.decode("utf-8"), object_pairs_hook=table)
    except (ValueError, RecursionError) as error:
        raise Refusal(f"{where} is no document: {error}") from error
    if not isinstance(document, dict):
        raise Refusal(f"{where} is no document's table")
    return document


def _check_digest(part: _Part, sha256: str) -> None:
    """Raise Refusal unless ``sha256``, of ``part``'s content, is the one it is named by."""
    if part.digest != f"sha256:{sha256}":
        raise Refusal(f"the machine's {part.path} holds the content of sha256:{sha256}")


def _member(path: str, size: int) -> tarfile.TarInfo:
    """The header of a file of ``size`` bytes at ``path``, root's and dated 1970, as docker save
    writes one."""
    member = tarfile.TarInfo(path)
    member.size = size
    member.mode = 0o444
    return member


def _naming(image: _Part, name: str) -> bytes:
    """The ``index.json`` that names ``image`` ``name``, as docker load reads it."""
    return json.dumps({"schemaVersion": 2, "mediaType": _INDEX, "manifests": [{
        "mediaType": _INDEX, "digest": image.digest, "size": image.size,
        "annotations": {_IMAGE_NAME: name, _TAG: name.rpartition(":")[2]}}]}).encode("utf-8")
