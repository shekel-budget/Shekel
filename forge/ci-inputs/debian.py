#!/usr/bin/env python3
"""Keeps Debian's packages in the store: what the Dockerfile's ``apt-get`` steps download.

They are the one input no commit pins.  Each image build takes Debian's newest, so a security fix
arrives on its own, and the build's ``apt`` checks Debian's signature (ruling plan#4714).  So they
are fetched anew each day, and as soon as a branch brings a step they were not fetched for.

What a step downloads is learned by running it, as the image build does: with the ``apt`` and the
files of the image it runs on, but told to download and install nothing.  It runs in a sandbox
with no network (``bwrap``).  Its one way out is a proxy here, which fetches what it asks for and
keeps it.  So what is stored is what a job's ``apt`` asks for, at the addresses it asks by, and
``apt`` has checked all of it: the lists by Debian's signature, and the packages by the lists.

Every branch's steps run on the same lists, and what they downloaded replaces the last day's in
one step.  When anything cannot be downloaded or checked, the last day's stays, but not for ever:
Debian's security list expires 7 days after its date, and a build then stops at its ``apt-get
update`` (measured 2026-12-16, apt 3.0.4).

Usage, from its unit (``shekel-ci-debian-age.service``): debian.py STORE, which fails when they
were last fetched over two days ago, so that Josh hears of it before builds stop.
"""

import json
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from itertools import groupby
from operator import attrgetter
from pathlib import Path

from pins import PYTHON_IMAGE, Pin
from stock import BYTES, Stock
from store import Store, StoredFile
from web import FetchError

_DAY = 24 * 60 * 60
# How old the packages may be before Josh is told, in days.  A refresh that fails is tried again
# every few minutes, so this is a day of failures, with days left before builds stop.
_TELL_DAYS = 2
# How long one run of apt may take, in seconds.  This tree's longest took 11 (2026-12-16).
_APT_SECONDS = 1800
# How often the proxy looks whether apt has ended, in seconds.
_LOOK_SECONDS = 0.05
# What an address of Debian's holds when it can never hold anything else: a list by its own
# sha256, or a package by its version.
_LASTING = ("/by-hash/", "/pool/")
# How an image's layer names a file it deletes from the layers below, and a folder it empties.
_DELETED = ".wh."
_EMPTIED = ".wh..wh..opq"

# The sandbox's first program, run by the image's own Python.  It opens a socket on the sandbox's
# own loopback, hands it out to the filler, which answers on it, and becomes apt-get.
_HAND_OUT = """
import os, socket, sys
listening = socket.create_server(("127.0.0.1", 0))
with socket.socket(fileno=int(sys.argv[1])) as filler:
    socket.send_fds(filler, [b"."], [listening.fileno()])
os.environ["http_proxy"] = "http://127.0.0.1:%d" % listening.getsockname()[1]
os.execvp(sys.argv[2], sys.argv[2:])
"""
_SANDBOX = ("bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--uid", "0",
            "--gid", "0", "--clearenv", "--setenv", "PATH", "/usr/local/bin:/usr/sbin:/usr/bin")
# The sandbox holds one account, so apt cannot change to its own for a download.  An update that
# fetches only some of the lists is an error: apt calls it a warning, and uses the lists the image
# came with.  The proxy tries a download again itself, and answers once it has the whole file.
_APT = ("apt-get", "-o", "APT::Sandbox::User=root", "-o", "APT::Update::Error-Mode=any",
        "-o", "Acquire::Retries=0", "-o", f"Acquire::http::Timeout={_APT_SECONDS}")


class DebianPackages:
    """Debian's packages in a store, and the steps they were last fetched for."""

    def __init__(self, stock: Stock) -> None:
        """Keep them in ``stock``.  No step is known to be fetched for until the first refresh."""
        self._stock = stock
        self._steps: frozenset[Pin] = frozenset()

    def due(self, steps: set[Pin]) -> bool:
        """Whether they are a day old, or were fetched without one of ``steps``."""
        ready = self._ready(steps)
        return bool(ready) and (not ready <= self._steps or self._stock.debian_age() > _DAY)

    def refresh(self, steps: set[Pin]) -> dict[Pin, str]:
        """Fetch them anew for ``steps``; the steps apt refuses to take, each with what it said.

        Such a step names a package Debian does not have, say, and would stop its own image build
        anywhere.  It is left out, and the others are fetched for.  Raises FetchError, with the
        last ones left as they are, when anything cannot be downloaded or checked.
        """
        ready = self._ready(steps)
        downloads = _Downloads(self._stock)
        refused: dict[Pin, str] = {}
        for digest, ours in groupby(sorted(ready, key=attrgetter("fingerprint")),
                                    key=attrgetter("fingerprint")):
            root = self._stock.parts / "image"
            shutil.rmtree(root, ignore_errors=True)
            _unpack(_layers(self._stock, _image(digest)), root)
            if said := _apt(root, downloads, "update"):
                raise FetchError(f"apt-get update: {said}")
            for step in ours:
                act, *words = step.address.split()
                if said := _apt(root, downloads, act, "--simulate", *words):
                    refused[step] = said
                elif said := _apt(root, downloads, act, "--download-only", *words):
                    raise FetchError(f"apt-get {step.address}: {said}")
            shutil.rmtree(root)
        self._stock.replace_debian(downloads.files)
        self._steps = frozenset(ready)
        return refused

    def _ready(self, steps: set[Pin]) -> set[Pin]:
        """Those of ``steps`` whose image is stored; the others wait for it."""
        return {step for step in steps if self._stock.holds(_image(step.fingerprint))}


class _Downloads:
    """What one refresh has downloaded, by the address apt asked for it by."""

    def __init__(self, stock: Stock) -> None:
        """Nothing yet.  What ``stock`` holds at an address that never changes is taken as is."""
        self._stock = stock
        self._held = {address: file for address, file in stock.debian().items()
                      if any(part in address for part in _LASTING)}
        self.files: dict[str, StoredFile] = {}
        self.failure: FetchError | None = None

    def file_for(self, address: str) -> StoredFile | None:
        """The file at ``address``, the same one however often it is asked for; None once any
        download has failed.
        """
        if self.failure is None and address not in self.files:
            try:
                self.files[address] = self._held.get(address) or self._fetch(address)
            except FetchError as error:
                self.failure = error
        return None if self.failure else self.files[address]

    def _fetch(self, address: str) -> StoredFile:
        """Download ``address``, over TLS though apt asks without, and store it."""
        secure = f"https://{address.removeprefix('http://')}"
        return self._stock.take(self._stock.download(secure), BYTES)


class _Proxy(HTTPServer):
    """Answers one run of apt from ``downloads``, on the socket its sandbox handed out."""

    def __init__(self, listening: socket.socket, downloads: _Downloads) -> None:
        """Answer on ``listening`` in place of the socket http.server makes."""
        super().__init__(("", 0), _Request, bind_and_activate=False)
        self.socket.close()
        self.socket = listening
        self.downloads = downloads


class _Request(BaseHTTPRequestHandler):
    """One connection of apt's, on which it asks for one file after another."""

    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # pylint: disable=invalid-name
        """Answer with the file at the address asked for.

        Pylint: ``invalid-name`` -- http.server calls a method by the request's own name.
        """
        file = self.server.downloads.file_for(self.path)
        if file is None:
            self.send_error(HTTPStatus.BAD_GATEWAY)
            return
        with file.path.open("rb") as content:
            self.send_response_only(HTTPStatus.OK)
            self.send_header("Content-Length", str(file.path.stat().st_size))
            self.end_headers()
            shutil.copyfileobj(content, self.wfile)

    def log_message(self, format: str, *args: object) -> None:
        """Log nothing: a download that fails is logged once, with the refresh it fails."""


def _apt(root: Path, downloads: _Downloads, act: str, *words: str) -> str:
    """Run ``apt-get ACT WORDS`` in the image unpacked at ``root``: nothing when it succeeds, or
    what it said.

    Raises FetchError when a download failed, or the sandbox did.
    """
    ours, theirs = socket.socketpair()
    command = [*_SANDBOX, "--bind", root, "/", "--dev", "/dev", "--",
               "python3", "-Ic", _HAND_OUT, str(theirs.fileno()), *_APT, act, *words]
    with ours, theirs:
        try:
            process = subprocess.Popen(command, pass_fds=[theirs.fileno()],
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                       errors="replace")
        except OSError as error:
            raise FetchError(f"the sandbox did not start: {error}") from error
        theirs.close()
        with process:
            handed = socket.recv_fds(ours, 1, 1)[1]
            if not handed:
                raise FetchError(f"the sandbox did not start: {process.communicate()[1].strip()}")
            said = _answer(socket.socket(fileno=handed[0]), downloads, process)
    if downloads.failure is not None:
        raise downloads.failure
    if process.returncode == 0:
        return ""
    return said.strip() or f"it ended with {process.returncode}"


def _answer(listening: socket.socket, downloads: _Downloads, process: subprocess.Popen) -> str:
    """Answer on ``listening`` until ``process`` ends; what it wrote to its error output."""
    proxy = _Proxy(listening, downloads)
    thread = threading.Thread(target=proxy.serve_forever, args=[_LOOK_SECONDS])
    thread.start()
    try:
        return process.communicate(timeout=_APT_SECONDS)[1]
    except subprocess.TimeoutExpired as error:
        process.kill()
        raise FetchError(f"apt-get took longer than {_APT_SECONDS} s") from error
    finally:
        proxy.shutdown()
        thread.join()
        proxy.server_close()


# -- the image a step runs on ---------------------------------------------------


def _image(digest: str) -> Pin:
    """The pin of Docker's image of Python of that digest."""
    return Pin("image", f"{PYTHON_IMAGE}{digest}", digest)


def _layers(stock: Stock, image: Pin) -> list[Path]:
    """The layers of a stored image, the lowest first."""
    answers = stock.answers(image)
    repository = image.address.removesuffix(f"/manifests/{image.fingerprint}")
    for address, file in answers.items():
        if not address.startswith(f"{repository}/manifests/"):
            continue
        # The first with layers is the image: the records of how it was built are stored after it.
        if layers := json.loads(file.path.read_bytes()).get("layers"):
            return [answers[f"{repository}/blobs/{layer['digest']}"].path for layer in layers]
    raise FetchError(f"{image.address}: has no layers")


def _unpack(layers: list[Path], root: Path) -> None:
    """Unpack an image's layers into the new folder ``root``, each over the ones below it."""
    root.mkdir()
    for layer in layers:
        try:
            with tarfile.open(layer) as archive:
                members = archive.getmembers()
                for member in members:
                    _delete(root, Path(member.name))
                archive.extractall(root, [member for member in members
                                          if not Path(member.name).name.startswith(_DELETED)],
                                   filter="tar")
        except tarfile.TarError as error:
            raise FetchError(f"the image does not unpack: {error}") from error


def _delete(root: Path, named: Path) -> None:
    """Delete from ``root`` what the layers below left there, if ``named`` is a mark to do so."""
    folder = root / named.parent
    if not named.name.startswith(_DELETED) or not folder.is_dir():
        return
    if not folder.resolve().is_relative_to(root.resolve()):
        raise FetchError(f"the image deletes a file outside itself: {named}")
    emptied = named.name == _EMPTIED
    for path in folder.iterdir() if emptied else [folder / named.name.removeprefix(_DELETED)]:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)


def main() -> None:
    """Say how long ago the packages of the store the command line names were fetched."""
    if len(sys.argv) != 2:
        sys.exit(f"usage: {sys.argv[0]} STORE")
    made = Store(Path(sys.argv[1])).debian_made()
    days = (time.time() - made) / _DAY
    said = f"Debian's packages were last fetched {days:.1f} days ago" if made else (
        "Debian's packages have never been fetched")
    if days > _TELL_DAYS:
        sys.exit(f"{said}.  The app image cannot be built in CI once they are some 7 days old.  "
                 "Why they are not: journalctl -u shekel-ci-filler")
    print(said)


if __name__ == "__main__":
    main()
