"""What the builder's tests stand on: an image's archive as ``docker save`` writes one, which a
test may change in any part, a Docker that loads one, and a sealed machine that builds one.

The archive's shape is the one Docker 29.10.2 wrote, with BuildKit's provenance record, on
2026-12-23: the version in CI's machines.
"""

import hashlib
import io
import json
import sys
import tarfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from engine import Docker
from image_archive import REVISION
from shekel_build import Commands

INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
CONFIG = "application/vnd.oci.image.config.v1+json"
LAYER = "application/vnd.oci.image.layer.v1.tar+gzip"

# Changes a document of an image before what names it by its digest is written.
Edit = Callable[[dict[str, Any]], None]


def blob(content: bytes) -> str:
    """The path of the part whose content is ``content``."""
    return f"blobs/sha256/{hashlib.sha256(content).hexdigest()}"


@dataclass(frozen=True)
class Image:
    """An image as the files of its archive, each path to its content, and its index's digest."""

    files: dict[str, bytes]
    digest: str


def image(name: str, commit: str, **edits: Edit) -> Image:
    """An image built from ``commit``, called ``name``.

    ``edits`` changes a document before its digest is taken, by which one: ``config``,
    ``manifest``, ``record`` (the provenance record's manifest), ``index`` (the image's own) or
    ``named`` (``index.json``).
    """
    files: dict[str, bytes] = {}
    document = partial(_document, files, edits)
    layers = [_part(files, content, LAYER) for content in (b"the first layer", b"the second")]
    config = document("config", {
        "architecture": "amd64", "os": "linux", "config": {"Labels": {REVISION: commit}},
        "rootfs": {"type": "layers", "diff_ids": []}}, CONFIG)
    manifest = document("manifest", {
        "schemaVersion": 2, "mediaType": MANIFEST, "config": config, "layers": layers},
        MANIFEST, platform={"architecture": "amd64", "os": "linux"})
    subject = {key: manifest[key] for key in ("mediaType", "digest", "size")}
    record = document("record", {
        "schemaVersion": 2, "mediaType": MANIFEST,
        "artifactType": "application/vnd.docker.attestation.manifest.v1+json",
        "config": _part(files, b"{}", "application/vnd.oci.empty.v1+json", data="e30="),
        "layers": [_part(files, b"what built it", "application/vnd.in-toto+json", annotations={
            "in-toto.io/predicate-type": "https://slsa.dev/provenance/v1"})],
        "subject": subject}, MANIFEST,
        annotations={"vnd.docker.reference.digest": manifest["digest"],
                     "vnd.docker.reference.type": "attestation-manifest"},
        platform={"architecture": "unknown", "os": "unknown"})
    index = document("index", {
        "schemaVersion": 2, "mediaType": INDEX, "manifests": [manifest, record]}, INDEX,
        annotations={"io.containerd.image.name": name,
                     "org.opencontainers.image.ref.name": name.rpartition(":")[2]})
    named = {"schemaVersion": 2, "mediaType": INDEX, "manifests": [index]}
    _edited(edits, "named", named)
    files |= {"index.json": json.dumps(named).encode(), "manifest.json": b"[]",
              "oci-layout": b'{"imageLayoutVersion":"1.0.0"}'}
    return Image(files, index["digest"])


def _edited(edits: Mapping[str, Edit], which: str, document: dict[str, Any]) -> None:
    """Change ``document`` by the one of ``edits`` for ``which``, if any."""
    if which in edits:
        edits[which](document)


def _document(files: dict[str, bytes], edits: Mapping[str, Edit], which: str,
              document: dict[str, Any], kind: str, **more: object) -> dict[str, Any]:
    """Add the document ``which`` to ``files``, once its edit is applied: how another names it."""
    _edited(edits, which, document)
    return _part(files, json.dumps(document).encode(), kind, **more)


def _part(files: dict[str, bytes], content: bytes, kind: str, **more: object) -> dict[str, Any]:
    """Add a part of ``kind`` to ``files``: how a document names it, with the fields ``more``."""
    path = blob(content)
    files[path] = content
    return {"mediaType": kind, "digest": f"sha256:{path.rpartition('/')[2]}",
            "size": len(content), **more}


def saved(files: dict[str, bytes]) -> bytes:
    """The archive holding ``files``, as docker save writes it, its folders first."""
    written = io.BytesIO()
    with tarfile.open(fileobj=written, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for folder in ("blobs", "blobs/sha256"):
            member = tarfile.TarInfo(folder)
            member.type = tarfile.DIRTYPE
            archive.addfile(member)
        for path, content in files.items():
            member = tarfile.TarInfo(path)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    return written.getvalue()


# The Docker of the tests: it answers as Docker 29.10.2 answered on 2026-12-23, from the folder
# STATE.  ``images`` is a JSON table of the images it holds, each name to its digest and labels;
# ``used``, once a test writes it, the names a container uses, a line each; ``down``, once a test
# makes it, has it answer nothing; and ``reads``, once a test writes it, is the commit it says the
# image it next loads was built from, whatever that image's own label is.
_DOCKER = """#!{python} -I
import json, pathlib, sys, tarfile
state = pathlib.Path({state!r})
images = json.loads((state / "images").read_text())
if (state / "down").exists():
    sys.exit("failed to connect to the docker API")
asked = sys.argv[1:]
if asked[:4] == ["image", "load", "--quiet", "--input"]:
    with tarfile.open(asked[4]) as archive:
        read = lambda path: json.loads(archive.extractfile(path).read())
        part = lambda given: "blobs/" + given["digest"].replace(":", "/")
        named, = read("index.json")["manifests"]
        config = read(part(read(part(read(part(named))["manifests"][0]))["config"]))
    labels = config["config"]["Labels"]
    if (state / "reads").exists():
        labels = {{key: (state / "reads").read_text() for key in labels}}
    images[named["annotations"]["io.containerd.image.name"]] = [named["digest"], labels]
elif asked[:4] == ["image", "inspect", "--format", "{{{{json .Id}}}} {{{{json .Config.Labels}}}}"]:
    address, _, digest = asked[4].partition("@")
    held = [labels for name, (its, labels) in images.items()
            if its == digest and name.rpartition(":")[0] == address]
    if not held:
        sys.exit(f"Error response from daemon: No such image: {{asked[4]}}")
    print(json.dumps(digest), json.dumps(held[0]))
elif asked[:3] == ["image", "ls", "--quiet"]:
    if asked[3] in images:
        print(images[asked[3]][0][7:19])
elif asked[:2] == ["image", "rm"]:
    if asked[2] not in images:
        sys.exit(f"Error response from daemon: No such image: {{asked[2]}}")
    if (state / "used").exists() and asked[2] in (state / "used").read_text().splitlines():
        sys.exit(f"Error response from daemon: conflict: unable to delete {{asked[2]}} (must be "
                 "forced) - container 0123 is using its referenced image")
    del images[asked[2]]
else:
    sys.exit(f"the tests' docker is not asked {{asked}}")
(state / "images").write_text(json.dumps(images))
"""


@dataclass(frozen=True)
class FakeDocker:
    """The tests' Docker: as the builder asks it, and the folder of what it holds."""

    asked: Docker
    state: Path

    def images(self) -> dict[str, list[Any]]:
        """Each image it holds: its name, to its digest and labels."""
        return json.loads((self.state / "images").read_text(encoding="utf-8"))

    def hold(self, name: str) -> None:
        """Have it hold an image called ``name``."""
        (self.state / "images").write_text(json.dumps(
            self.images() | {name: ["sha256:" + "0" * 64, {}]}), encoding="utf-8")

    def tell(self, what: str, text: str = "") -> None:
        """Make its file ``what`` hold ``text``: ``used``, ``down`` or ``reads``."""
        (self.state / what).write_text(text, encoding="utf-8")


def program(path: Path, text: str) -> tuple[str, ...]:
    """Write the program ``text`` at ``path``: the command that runs it."""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return (str(path),)


def fake_docker(state: Path) -> FakeDocker:
    """A Docker holding no image, whose folder is ``state``."""
    state.mkdir()
    (state / "images").write_text("{}", encoding="utf-8")
    return FakeDocker(Docker(program(state / "docker", _DOCKER.format(
        python=sys.executable, state=str(state)))), state)


# The slots' script of the tests, whose machine builds what the real one does: the image asked for,
# its label the commit the source's archive names.  It notes each step it is asked in STATE's
# ``asked``.  A test may write what the machine leaves on its drive instead (``left``), and a step
# that fails and its exit (``exits``).
_SLOT = """#!{python} -I
import json, os, pathlib, subprocess, sys
sys.path[0:0] = {path!r}
from stand_ins import image, saved
state = pathlib.Path({state!r})
step, slot, *more = sys.argv[1:]
with (state / "asked").open("a") as asked:
    print(json.dumps([step, slot, *more]), file=asked)
drive = state / "image.tar"
if step == "source":
    (state / "source").write_text(json.dumps(more))
    drive.write_bytes(bytes(1024))
    print(drive)
if step == "boot":
    print("shekel-init: the machine's console\\r", flush=True)
    print("\\x1b[31ma colour\\x1b[0m\\r", file=sys.stderr)
    source, name, _ = json.loads((state / "source").read_text())
    with open(source, "rb") as archive:
        commit = subprocess.run(["git", "get-tar-commit-id"], stdin=archive, check=True,
                                capture_output=True, text=True).stdout.strip()
    left = state / "left"
    drive.write_bytes(left.read_bytes() if left.exists()
                      else saved(image(name, commit).files) + bytes(4096))
exits = state / "exits"
if exits.exists() and exits.read_text().split()[0] == step:
    print(f"the slots' script cannot {{step}}", file=sys.stderr)
    sys.exit(int(exits.read_text().split()[1]))
"""

# systemd-cat and journalctl of the tests: the journal is STATE's ``journal``.
_SYSTEMD_CAT = """#!{python} -I
import pathlib, subprocess, sys
with (pathlib.Path({state!r}) / "journal").open("a") as journal:
    asked = [word for word in sys.argv[1:] if word.startswith("--")]
    assert asked[0] == "--namespace=shekel-ci" and asked[2:] == ["--level-prefix=no"], asked
    sys.exit(subprocess.run(sys.argv[1 + len(asked):], stdout=journal, stderr=journal).returncode)
"""
_JOURNALCTL = """#!/bin/sh
case "$*" in
    '--namespace=shekel-ci --sync') ;;
    '--namespace=shekel-ci --quiet --no-pager --output=cat --identifier=shekel-build-'*' --lines=40')
        tail -n 40 '{state}/journal' ;;
    *) echo "the tests' journalctl is not asked $*" >&2; exit 1 ;;
esac
"""


@dataclass(frozen=True)
class FakeMachine:
    """The tests' sealed machine: the commands that make it, and its folder."""

    commands: Commands
    state: Path

    def asked(self) -> list[list[str]]:
        """Each step the slots' script was asked, with its arguments, in order."""
        noted = self.state / "asked"
        return ([json.loads(line) for line in noted.read_text(encoding="utf-8").splitlines()]
                if noted.exists() else [])


def fake_machine(state: Path) -> FakeMachine:
    """A sealed machine that builds what it is asked, whose folder is ``state``."""
    state.mkdir()
    here = Path(__file__).resolve().parent
    path = [str(here), str(here.parent / "host")]
    return FakeMachine(Commands(
        program(state / "slot", _SLOT.format(python=sys.executable, state=str(state), path=path)),
        program(state / "systemd-cat", _SYSTEMD_CAT.format(python=sys.executable,
                                                           state=str(state))),
        program(state / "journalctl", _JOURNALCTL.format(state=state))), state)
