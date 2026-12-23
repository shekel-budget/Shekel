"""Fetches one input of each kind into the store (``pins.py`` says what each kind is).

Each kind is checked by the commit's own pin before the store has it: a file by its sha256, an
image's manifest by its digest and its layers by the manifest, an action's commit by git, and
Python by the uv the commit pins, which carries the sha256 of every Python it installs.  What no
pin covers is not stored as its publisher gave it, but made here out of what was checked (ruling
plan#4933): a build tool's page and its metadata, the list of an image's signatures, and the tag of
an action's release.
"""

import json
import re
import shutil
import subprocess
import tarfile
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from urllib.parse import unquote, urlsplit

from pins import MALFORMED, UV_IMAGE, Pin
from sandbox import SANDBOX
from stock import BYTES, Stock
from store import StoredFile
from web import FetchError

# How PyPI serves a package's page to uv, which asks for this form before any other.
_INDEX = "application/vnd.pypi.simple.v1+json"
# When a build tool's page says each wheel was uploaded: long ago.  uv passes over a file younger
# than pyproject.toml's ``exclude-newer``, and one of no date (measured 2026-12-19, uv 0.14.0).
# That age is for choosing a version, and a build tool is chosen by its pin (ruling plan#2494).
_UPLOADED = "1970-01-01T00:00:00Z"
# A wheel's metadata, by its name in it, and the two ways a wheel's files are packed.
_METADATA = re.compile(r"[^/]+\.dist-info/METADATA")
_PACKED = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
# What reading an input raises when it is not in the form it should be: a wheel that is no sound
# zip raises the last three.
_MISSHAPEN = (*MALFORMED, StopIteration, zipfile.BadZipFile, zlib.error, RuntimeError)
# A list of images, or of anything else that has a manifest.
_LIST = "application/vnd.oci.image.index.v1+json"
# What an image's manifest may be: a list of one image for each platform, or one image, each in
# the Open Container Initiative's form or Docker's own.
_MANIFESTS = ", ".join((
    _LIST,
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
))
_PLATFORM = ("linux", "amd64")
# How a list marks a record of how one of its images was built: by that image's digest.  Docker
# fetches an image's records with it, and without them refuses the image (measured 2026-12-16,
# Docker 29.10.2).
_BUILT = "vnd.docker.reference.digest"
# The list of what refers to a manifest, its signatures, with nothing on it.  Docker asks for one
# for each such record and, told there is no such list, for a tag named for it (the same
# measurement).
# No job here checks a record's signature, and one that did would refuse a record with none.
_NOTHING_REFERS = json.dumps({"schemaVersion": 2, "mediaType": _LIST, "manifests": []}).encode()
# What every release of uv's Pythons has in its address, between its site and the release's name.
_RELEASES = "/releases/download/"
# What of this host uv is shown, to read: by its programs and libraries uv tells that it runs on
# glibc, and so which of the Pythons suits it.
_SYSTEM = ("/usr", "/bin", "/lib", "/lib64")
# How long uv may take over a Python of 31 MB that is already here, in seconds.
_UV_SECONDS = 300


def fetch_input(stock: Stock, pin: Pin) -> None:
    """Put the input ``pin`` names in the store; FetchError when it cannot be, whole."""
    if pin.kind == "git":
        stock.add_commit(pin)
        return
    if pin.kind == "tag":
        stock.add_tag(pin)
        return
    makers = {"file": _file, "image": _image, "index": _index, "python": _python}
    try:
        answers = makers[pin.kind](stock, pin)
    except _MISSHAPEN as error:
        raise FetchError(f"{pin.address}: not in the form its publisher gives it: "
                         f"{type(error).__name__}: {error}") from error
    stock.add(pin, answers)


def _sha256(fingerprint: str) -> str:
    """The sha256 that ``fingerprint`` spells with its name before it."""
    return fingerprint.removeprefix("sha256:")


def _made(stock: Stock, content: bytes, content_type: str) -> StoredFile:
    """A file of the filler's own, which holds ``content``."""
    part = stock.parts / "made"
    part.write_bytes(content)
    return stock.take(part, content_type)


def _file(stock: Stock, pin: Pin) -> dict[str, StoredFile]:
    """The one file at the pin's address."""
    return {pin.address: stock.fetch(pin.address, _sha256(pin.fingerprint))}


def _index(stock: Stock, pin: Pin) -> dict[str, StoredFile]:
    """The wheel of a build tool that the pin names, the metadata in it, which uv reads beside it,
    and the tool's page.

    PyPI's page says only where the wheel is, so that address is asked though the wheel be here.
    The page served is made here.  The last one made of a tool answers for it, and branches may pin
    different versions, so it names the wheel of every pin of the tool that the store holds.
    """
    wanted = _sha256(pin.fingerprint)
    page = json.loads(stock.download(pin.address, _INDEX).read_bytes())
    address = next(file["url"] for file in page["files"] if file["hashes"].get("sha256") == wanted)
    wheel = stock.fetch_anew(address, wanted)
    answers = {address: wheel, f"{address}.metadata": _made(stock, _metadata(wheel.path), BYTES)}
    files = [{"filename": unquote(urlsplit(at).path.rpartition("/")[2]), "url": at,
              "hashes": {"sha256": file.sha256}, "core-metadata": {"sha256": metadata.sha256},
              "upload-time": _UPLOADED}
             for held in (answers, *stock.answering(pin.address)) for at, file in held.items()
             if (metadata := held.get(f"{at}.metadata"))]
    tool = pin.address.removesuffix("/").rpartition("/")[2]
    made = {"meta": {"api-version": "1.0"}, "name": tool, "files": files}
    return answers | {pin.address: _made(stock, json.dumps(made).encode(), _INDEX)}


def _metadata(wheel: Path) -> bytes:
    """The metadata in ``wheel``."""
    with zipfile.ZipFile(wheel) as files:
        packed = next(file for file in files.infolist() if _METADATA.fullmatch(file.filename))
        if packed.compress_type not in _PACKED:
            raise ValueError(f"{packed.filename} is packed as no wheel's is")
        return files.read(packed)


def _image(stock: Stock, pin: Pin) -> dict[str, StoredFile]:
    """An image as Docker asks for it: its list, then this platform's image on it and the records
    of how that was built, each a manifest, its settings and its layers.

    The pinned manifest is always asked for.  A file is stored once, whoever named it, so without
    that an image of one repository would pass for any other's of the digest (plan#4922).  What it
    lists needs no asking: the pinned digest settles it.
    """
    repository = pin.address.removesuffix(f"/manifests/{pin.fingerprint}")
    answers: dict[str, StoredFile] = {}

    def manifest(digest: str, fetch: Callable[..., StoredFile] = stock.fetch) -> dict:
        """The manifest of that digest, stored under the type it gives itself."""
        address = f"{repository}/manifests/{digest}"
        file = fetch(address, _sha256(digest), accept=_MANIFESTS)
        read = json.loads(file.path.read_bytes())
        answers[address] = StoredFile(file.path, file.sha256, read["mediaType"])
        return read

    images = [manifest(pin.fingerprint, stock.fetch_anew)]
    if listed := images[0].get("manifests"):
        ours = next(one["digest"] for one in listed
                    if (one["platform"]["os"], one["platform"]["architecture"]) == _PLATFORM)
        records = [one["digest"] for one in listed
                   if one.get("annotations", {}).get(_BUILT) == ours]
        images = [manifest(digest) for digest in (ours, *records)]
        for digest in records:
            answers[f"{repository}/referrers/{digest}"] = _made(stock, _NOTHING_REFERS, _LIST)
    for image in images:
        for blob in (image["config"], *image["layers"]):
            address = f"{repository}/blobs/{blob['digest']}"
            answers[address] = stock.fetch(address, _sha256(blob["digest"]))
    return answers


def _python(stock: Stock, pin: Pin) -> dict[str, StoredFile]:
    """The Python a job's uv installs for the version the pin names.

    Only that uv knows the address and the sha256.  It is Astral's program and never the commit's:
    ``pins.py`` takes it from no other image, and ``_image`` from no other registry.  It says the
    address, and then installs from the file fetched here, which it checks.
    """
    work = stock.parts / "python"
    shutil.rmtree(work, ignore_errors=True)
    uv = _uv(stock.answers(Pin("image", f"{UV_IMAGE}{pin.fingerprint}", pin.fingerprint)), work)
    listed = json.loads(_run_uv(uv, "python", "list", pin.address, "--only-downloads",
                                "--output-format", "json"))
    address = listed[0]["url"]
    release, name = urlsplit(address).path.partition(_RELEASES)[2].split("/")
    part = work / release / unquote(name)
    part.parent.mkdir()
    stock.download(address).rename(part)
    _run_uv(uv, "python", "install", pin.address, "--no-bin", "--mirror", work.as_uri())
    answers = {address: stock.take(part, BYTES)}
    shutil.rmtree(work)
    return answers


def _uv(image: dict[str, StoredFile], work: Path) -> Path:
    """The program ``uv`` from the one layer of ``image`` that holds it, put in ``work``."""
    work.mkdir()
    for file in image.values():
        if file.content_type != BYTES:
            continue
        try:
            with tarfile.open(file.path) as layer:
                program = layer.extractfile("uv")
                with (work / "uv").open("wb") as written:
                    shutil.copyfileobj(program, written)
        except (tarfile.ReadError, KeyError):
            continue  # The image's settings, which are no archive, or a layer without it.
        (work / "uv").chmod(0o755)
        return work / "uv"
    raise FetchError("the image of uv that the Dockerfile names holds no uv")


def _run_uv(uv: Path, *arguments: str) -> str:
    """What ``uv`` prints for ``arguments``, run in the sandbox with its own folder alone to write;
    FetchError when it fails.
    """
    home = uv.parent
    settings = {"HOME": home, "UV_OFFLINE": "1", "UV_NO_CONFIG": "1",
                "UV_CACHE_DIR": home / "cache", "UV_PYTHON_INSTALL_DIR": home / "installed"}
    command = [*SANDBOX, "--dev", "/dev", "--bind", home, home, "--chdir", home]
    for folder in _SYSTEM:
        command += ["--ro-bind-try", folder, folder]
    for name, value in settings.items():
        command += ["--setenv", name, value]
    try:
        ran = subprocess.run([*command, "--", uv, *arguments], check=False, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=_UV_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise FetchError(f"the Dockerfile's uv did not run: {error}") from error
    if ran.returncode != 0:
        raise FetchError(f"uv {' '.join(arguments)}: {ran.stderr.strip()}")
    return ran.stdout
