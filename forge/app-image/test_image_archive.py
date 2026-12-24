"""What root accepts of a sealed machine's drive, and what it writes again (``image_archive.py``).

Each refusal is of an image that is whole and right but for one thing (``stand_ins.Image``), whose
digests agree with what it holds, so that thing alone is refused.
"""

import io
import json
import os
import tarfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from image_archive import REVISION, rewrite
from refusal import Refusal
from stand_ins import Edit, Image, blob, saved

NAME = "shekel.invalid/app:20261223T170000Z"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
OTHER = "f" * 40

WriteDrive = Callable[[bytes], Path]


def _sets(field: str, value: object, *path: str | int) -> Edit:
    """An edit that sets ``field`` of what ``path`` leads to in a document."""
    def edit(document: dict[str, Any]) -> None:
        """Set it."""
        place: Any = document
        for step in path:
            place = place[step]
        place[field] = value
    return edit


def _refused(drive: Path, why: str) -> None:
    """Check that root refuses ``drive`` for ``why``."""
    with pytest.raises(Refusal, match=why):
        rewrite(drive, NAME, COMMIT, drive.with_name("root.tar"))


def test_root_writes_the_one_image_again_and_nothing_else(
        write_drive: WriteDrive, tmp_path: Path) -> None:
    """The archive root writes holds the image's every part as the machine left it, under a layout
    and an index root wrote itself, and Docker's older list of images is not carried over; the
    digest is the image's index's."""
    image = Image(NAME, COMMIT)
    written = tmp_path / "root.tar"
    assert rewrite(write_drive(saved(image.files)), NAME, COMMIT, written) == image.digest
    with tarfile.open(written) as archive:
        members = archive.getmembers()
        held = {member.name: archive.extractfile(member).read() for member in members}
    assert len(held) == len(members)
    assert {(member.type, member.mode, member.uid, member.gid, member.mtime)
            for member in members} == {(tarfile.REGTYPE, 0o444, 0, 0, 0)}
    named = json.loads(held.pop("index.json"))
    assert named == json.loads(image.files.pop("index.json"))
    del image.files["manifest.json"]
    assert held == image.files | {"oci-layout": b'{"imageLayoutVersion":"1.0.0"}'}


def test_a_provenance_record_with_fewer_fields_is_an_image_too(
        write_drive: WriteDrive, tmp_path: Path) -> None:
    """The record's own fields are BuildKit's to choose: the one that built GitHub's release of
    2026-12-23 wrote no ``artifactType`` and no ``subject``."""
    def older(record: dict[str, Any]) -> None:
        """Write the record as that BuildKit did."""
        del record["artifactType"], record["subject"]
    image = Image(NAME, COMMIT, record=older)
    assert rewrite(write_drive(saved(image.files)), NAME, COMMIT,
                   tmp_path / "root.tar") == image.digest


def _second_image(named: dict[str, Any]) -> None:
    """Have ``index.json`` name another image after the one asked for."""
    named["manifests"].append(named["manifests"][0] | {"annotations": {
        "io.containerd.image.name": "shekel.invalid/app:other"}})


def _third_manifest(index: dict[str, Any]) -> None:
    """Have the image's index name another image, for a newer kind of this machine, which Docker
    would run before the one root read."""
    index["manifests"].append(index["manifests"][0] | {"platform": {
        "architecture": "amd64", "os": "linux", "variant": "v3"}})


@pytest.mark.parametrize(("edits", "why"), [
    ({"named": _second_image}, "names 2 images, not the one"),
    ({"named": _sets("manifests", [])}, "names 0 images, not the one"),
    ({"named": _sets("manifests", {})}, "index.json is no index of images"),
    ({"named": _sets("mediaType", "application/json")}, "index.json is no index of images"),
    ({"named": _sets("io.containerd.image.name", "ghcr.io/shekel-budget/shekel:latest",
                     "manifests", 0, "annotations")},
     "is called 'ghcr.io/shekel-budget/shekel:latest', not shekel.invalid/app"),
    ({"named": _sets("annotations", {}, "manifests", 0)}, "is called None, not"),
    ({"named": _sets("digest", "sha256:../../etc", "manifests", 0)}, "by the digest 'sha256:../"),
    ({"named": _sets("size", "9", "manifests", 0)}, "and the size '9'"),
    ({"index": _third_manifest}, "names 3 manifests, not an image's and its"),
    ({"index": _sets("mediaType", "application/vnd.oci.image.manifest.v1+json", "manifests", 0,
                     "platform")}, "names an image for"),
    ({"index": _sets("platform", {"architecture": "amd64", "os": "linux", "variant": "v3"},
                     "manifests", 1)}, "a provenance record for .*'v3'"),
    ({"manifest": _sets("subject", {})}, "holds .*'subject'.* where the build writes exactly"),
    ({"manifest": _sets("urls", ["https://example.invalid/layer"], "layers", 0)},
     "holds .*'urls'.* where the build writes exactly"),
    ({"manifest": _sets("mediaType", "application/vnd.oci.image.layer.nondistributable.v1.tar",
                        "layers", 0)}, "of the kind 'application/vnd.oci.image.layer.nondist"),
    ({"manifest": _sets("layers", None)}, "is no image's manifest"),
    ({"record": _sets("layers", None)}, "is no provenance record's manifest"),
    ({"record": _sets("config", None)}, "by the digest None"),
    ({"config": _sets("Labels", {REVISION: OTHER}, "config")},
     f"was built from '{OTHER}', not {COMMIT}"),
    ({"config": _sets("Labels", None, "config")}, "was built from None, not"),
    ({"config": _sets("config", None)}, "was built from None, not"),
    ({"config": _sets("Config", {"Labels": {REVISION: OTHER}})}, "gives a field twice"),
])
def test_an_image_other_than_the_one_asked_for_is_refused(
        write_drive: WriteDrive, edits: dict[str, Edit], why: str) -> None:
    """A second image, another name, another commit's image, and a document that would have Docker
    do what root did not read are each refused, before Docker is asked for anything."""
    _refused(write_drive(saved(Image(NAME, COMMIT, **edits).files)), why)


def _without_a_layer(files: dict[str, bytes]) -> None:
    """Take a layer the image leads to out of its archive."""
    del files[blob(b"the first layer")]


def _with_a_changed_layer(files: dict[str, bytes]) -> None:
    """Give a layer other content of its own length, under the digest it had."""
    files[blob(b"the first layer")] = b"the wrong layer"


def _with_a_shorter_layer(files: dict[str, bytes]) -> None:
    """Give a layer less content than its image says."""
    files[blob(b"the first layer")] = b"the first"


def _with_a_changed_document(files: dict[str, bytes]) -> None:
    """Give the image's config another label, under the digest it had."""
    path, = (path for path, content in files.items() if b"diff_ids" in content)
    files[path] = files[path].replace(b"amd64", b"arm64")


@pytest.mark.parametrize(("change", "why"), [
    (lambda files: files.update({blob(b"another image's"): b"another image's"}),
     "holds parts of no image it was asked for: blobs/sha256/"),
    (_without_a_layer, "holds no blobs/sha256/.*, a part of its image"),
    (_with_a_changed_layer, "holds the content of sha256:"),
    (_with_a_shorter_layer, "of 9 bytes, not the 15 its image says"),
    (_with_a_changed_document, "holds the content of sha256:"),
    (lambda files: files.pop("index.json"), "holds no index.json"),
    (lambda files: files.update({"index.json": b"\xff"}), "index.json is no document"),
    (lambda files: files.update({"index.json": b"[" * 100_000}), "index.json is no document"),
    (lambda files: files.update({"index.json": b"[]"}), "index.json is no document's table"),
    (lambda files: files.update({"index.json": bytes(1024 * 1024 + 1)}),
     "a document has at most 1048576"),
    (lambda files: files.update({"etc/passwd": b""}), "'etc/passwd', which docker save does not"),
    (lambda files: files.update({"blobs/sha256/../../x": b""}), "which docker save does not"),
    (lambda files: files.update({blob(b"%d" % count): b"%d" % count for count in range(256)}),
     "holds more than 256 files"),
])
def test_an_archive_that_is_not_the_one_image_whole_is_refused(
        write_drive: WriteDrive, change: Callable[[dict[str, bytes]], None], why: str) -> None:
    """Each part must be there, at its size and of the content its digest names, and nothing may be
    there that the image does not lead to."""
    files = dict(Image(NAME, COMMIT).files)
    change(files)
    _refused(write_drive(saved(files)), why)


def _with(member: tarfile.TarInfo, content: bytes = b"") -> bytes:
    """The archive of the image asked for, with ``member``, holding ``content``, after it."""
    written = io.BytesIO(saved(Image(NAME, COMMIT).files))
    with tarfile.open(fileobj=written, mode="a") as archive:
        archive.addfile(member, io.BytesIO(content))
    return written.getvalue()


def _link() -> tarfile.TarInfo:
    """A link, by a name docker save gives a part."""
    member = tarfile.TarInfo(blob(b"linked"))
    member.type, member.linkname = tarfile.SYMTYPE, "/etc/shadow"
    return member


def _sized(size: bytes) -> bytes:
    """The archive of the image asked for, its first file's header giving it ``size``, 12 bytes as
    a header holds them, with the header's own sum made right again."""
    content = bytearray(saved(Image(NAME, COMMIT).files))
    begins = 2 * tarfile.BLOCKSIZE  # past the two folders'
    header = content[begins:begins + tarfile.BLOCKSIZE]
    header[124:136], header[148:156] = size, b" " * 8
    header[148:156] = b"%06o\0 " % sum(header)
    content[begins:begins + tarfile.BLOCKSIZE] = header
    return bytes(content)


@pytest.mark.parametrize(("content", "why"), [
    (b"", "is blank: it wrote no image"),
    (b"not an archive" * 100, "holds no whole archive"),
    # Cut after its first part, and inside the header of its second.
    (saved(Image(NAME, COMMIT).files)[:4 * tarfile.BLOCKSIZE], "holds no index.json"),
    (saved(Image(NAME, COMMIT).files)[:4 * tarfile.BLOCKSIZE + 100],
     "no whole archive: bad checksum at byte 2048"),
    (_with(_link()), "which docker save does not write"),
    (_with(tarfile.TarInfo("index.json")), "holds index.json twice"),
    (_sized(b"77777777777\0"), "8589934591 bytes, and the drive has"),
    (_sized(b"\xff" * 11 + b"\x00"), "-256 bytes, and the drive has"),
])
def test_a_drive_that_holds_no_whole_archive_is_refused(
        write_drive: WriteDrive, content: bytes, why: str) -> None:
    """A machine whose build failed leaves its drive blank, or the archive cut short; and no size a
    header gives leads root past the drive's end, or back to where it has been."""
    _refused(write_drive(content), why)


def _linked(drive: Path) -> None:
    """Put a link to another file at ``drive``."""
    drive.symlink_to("/etc/hostname")


@pytest.mark.parametrize(("put", "why"), [
    (_linked, "cannot be read: .*symbolic links"),
    (os.mkfifo, "is not a file"),
    (lambda drive: None, "cannot be read: .*No such file"),
])
def test_a_drive_that_is_no_file_is_refused(
        tmp_path: Path, put: Callable[[Path], None], why: str) -> None:
    """The slot's account may write the drive's folder, so root follows no link there, and waits on
    no pipe."""
    drive = tmp_path / "drive.tar"
    put(drive)
    _refused(drive, why)
