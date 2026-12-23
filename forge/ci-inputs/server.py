#!/usr/bin/env python3
"""Answers CI's job machines in the place of the public sites their inputs come from.

A job machine reaches no internet (ruling plan#4457), yet ``uv.lock``, the Dockerfile and the
workflows name each input by its publisher's public address.  So the machine's clients take this
server as their HTTP proxy, and it answers for those addresses (``publishers.py``) from the files
the filler stored beforehand (``store.py``).  It ends the TLS itself, with a certificate only a job
machine trusts (``certificate.sh``).

It never asks a publisher for anything: an address it holds no file for is refused and logged, so
no request of a job's reaches the internet (ruling plan#4715).  A job can start before the filler
has looked at its commit, so the refusal waits until the filler has finished a pass that began
after the request; a file that comes in meanwhile is answered with.  A list of a repository's refs
waits as long, since the one stored may lack the tag it is asked for.  The wait tells the filler
nothing: it passes over the branches every few seconds, asked or not.

That no request leaves does not rest on this code.  Its unit (``shekel-ci-inputs.service``) gives
it no network, and it is handed the socket it listens on.

Nothing here says a file is the right one: the job's client checks each against its own pin, the
lock's sha256, an image's digest or an action's commit, or by Debian's signature (ruling
plan#2471).  What has neither the filler made itself, out of what it had checked (``inputs.py``): a
build tool's page and metadata, the list of an image's signatures, and the tag of an action's
release.  An action's archive is checked by no one, so none is stored and the runner fetches the
action by git (plan#4710).

Jobs share it, so what one connection can make it hold is limited, and a wait ends when its client
hangs up: the network limits the connections a machine holds, and not those it has closed.

Usage, from its unit: server.py STORE CERTIFICATE, with its listening socket as systemd passes it.
"""

import os
import re
import select
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from collections.abc import Callable
from http import HTTPStatus
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import BaseServer, ThreadingMixIn
from types import SimpleNamespace
from typing import BinaryIO
from urllib.parse import urlsplit

from publishers import ARCHIVES, PLAIN_PUBLISHERS, TLS_PUBLISHERS
from store import Store, StoredFile

# The first socket systemd passes (sd_listen_fds(3)).
_LISTEN_FD = 3
# How long a connection may say nothing before it is closed, in seconds.
_IDLE_SECONDS = 60
# The longest a request waits for the filler, in seconds: longer than it takes over a new image.  A
# client with less patience asks again (uv does, after 30 seconds).
_WAIT_SECONDS = 600
# How often a waiting request looks at the store, in seconds.
_LOOK_SECONDS = 0.5
# How many gits run at once; a fetch past them waits its turn, which takes a tenth of a second.
# With no such limit, 256 fetches at once took 2.5 GB and more files than a process may open
# (measured 2026-12-16).
_GITS_AT_ONCE = 8
# Where git's answer waits for its client to read it: on the disk, since one that reads slowly
# keeps it for as long as it likes, and 600 of them kept 802 MB in memory (measured 2026-12-19).
_ANSWERS = "/var/tmp"
# The most a request's headers may take together, which http.server lets one of them take alone.
_MAX_HEADERS = 64 * 1024
# The most a git fetch may ask with.  A fetch of one pinned commit asks with under a kilobyte.
_MAX_GIT_REQUEST = 64 * 1024
# The two halves of a fetch, as git's smart HTTP protocol names them.
_GIT_REFS = "info/refs"
_GIT_FETCH = "git-upload-pack"
# A commit a fetch asks for, in either version of that protocol.
_GIT_WANT = re.compile(rb"want ([0-9a-f]{40})")
# What asks for a repository's refs, and what narrows them to some.  ``git ls-remote`` asks for
# them all, whatever it was told to show (measured 2026-12-21, git 2.56.1).
_GIT_LIST = b"command=ls-refs"
_GIT_NARROWED = b"ref-prefix "
# The image registries, whose clients are told a manifest's digest in a header.
_REGISTRIES = ("https://registry-1.docker.io/", "https://ghcr.io/")


class _BadRequest(Exception):
    """A request body that cannot be read: what is wrong with it, for the answer and the log."""


def _escaped(text: str) -> str:
    """``text`` for a line of the log, its odd characters escaped: a job may have chosen them."""
    return text.encode("unicode_escape").decode("ascii")


class InputsHandler(BaseHTTPRequestHandler):
    """One client's connection: proxy requests, then, after a CONNECT, requests to one site."""

    protocol_version = "HTTP/1.1"
    server_version = "shekel-ci-inputs"
    sys_version = ""
    timeout = _IDLE_SECONDS
    # The site a CONNECT named, "https://HOST"; None while requests are the proxy's own.
    _site: str | None = None

    # -- the requests ----------------------------------------------------------

    def parse_request(self) -> bool:
        """Read the request's headers as http.server does, and refuse more than ``_MAX_HEADERS``.

        It limits one header and how many there are, which together let a connection send 6 MB.
        """
        whole, left = self.rfile, _MAX_HEADERS

        def readline(limit: int) -> bytes:
            """One header, or the empty line that ends them."""
            nonlocal left
            line = whole.readline(min(limit, left + 1))
            left -= len(line)
            if left < 0:
                raise HTTPException(f"more than {_MAX_HEADERS} bytes of headers")
            return line

        self.rfile = SimpleNamespace(readline=readline)
        try:
            return super().parse_request()
        finally:
            self.rfile = whole

    def do_CONNECT(self) -> None:  # pylint: disable=invalid-name
        """Take the connection over as the TLS site it names, when that is a publisher.

        Pylint: ``invalid-name`` -- http.server calls a method by the request's own name.
        """
        host, _, port = self.path.partition(":")
        if self._site is not None or host not in TLS_PUBLISHERS or port != "443":
            self._refuse(HTTPStatus.FORBIDDEN, self.path, "not a publisher of CI's inputs")
            return
        self.send_response_only(HTTPStatus.OK)
        self.end_headers()
        secured = self.server.certificate.wrap_socket(self.connection, server_side=True)
        self.connection = secured
        self.rfile = secured.makefile("rb")
        self.wfile = secured.makefile("wb", buffering=0)
        self._site = f"https://{host}"
        self.close_connection = False

    def do_GET(self) -> None:  # pylint: disable=invalid-name
        """Answer with the file stored for the address, or the refs of a stored repository.

        Pylint: ``invalid-name`` -- http.server calls a method by the request's own name.
        """
        address = self._address()
        if address is None:
            self._refuse(HTTPStatus.FORBIDDEN, self.path, "not a publisher of CI's inputs")
            return
        if self.command == "GET" and urlsplit(address).query == f"service={_GIT_FETCH}":
            self._answer_git(address, _GIT_REFS, b"")
            return
        stored = self._once_filled(address, lambda: self.server.store.file_for(address))
        if stored is None:
            self._refuse(HTTPStatus.NOT_FOUND, address, "not stored")
            return
        with stored.path.open("rb") as content:
            self.send_response_only(HTTPStatus.OK)
            self.send_header("Content-Type", stored.content_type)
            self.send_header("Content-Length", str(os.fstat(content.fileno()).st_size))
            if address.startswith(_REGISTRIES):
                self.send_header("Docker-Content-Digest", f"sha256:{stored.sha256}")
            self.end_headers()
            if self.command == "GET":
                shutil.copyfileobj(content, self.wfile)
        self._say("served", address)

    do_HEAD = do_GET

    def do_POST(self) -> None:  # pylint: disable=invalid-name
        """Answer a git fetch, the one thing a client may send; anything else is refused.

        Pylint: ``invalid-name`` -- http.server calls a method by the request's own name.
        """
        address = self._address()
        if address is None or not address.endswith(f"/{_GIT_FETCH}"):
            self._refuse(HTTPStatus.FORBIDDEN, address or self.path, "nothing is written here")
            return
        try:
            asked = self._body()
        except _BadRequest as error:
            self._refuse(HTTPStatus.BAD_REQUEST, address, str(error))
            return
        self._answer_git(address, _GIT_FETCH, asked)

    # -- the answers -----------------------------------------------------------

    def _address(self) -> str | None:
        """The public address asked for, spelled as the client spells it; None when refused."""
        if self._site is not None:
            return f"{self._site}{self.path}" if self.path.startswith("/") else None
        try:
            asked = urlsplit(self.path)
        except ValueError:
            return None  # No address at all: "http://[", say.
        if asked.scheme == "http" and asked.netloc in PLAIN_PUBLISHERS:
            return self.path
        return None

    def _answer_git(self, address: str, half: str, asked: bytes) -> None:
        """Answer one half of a fetch from the stored repository the address names."""
        commits = [commit.decode() for commit in _GIT_WANT.findall(asked)]
        repository = self._once_filled(address, lambda: self._repository(address, half, commits),
                                       whole=_GIT_LIST in asked and _GIT_NARROWED not in asked)
        if repository is None:
            self._refuse(HTTPStatus.NOT_FOUND, address, "no such repository or commit stored")
            return
        advertise = half == _GIT_REFS
        with tempfile.TemporaryFile(dir=_ANSWERS) as answer:
            if advertise:
                answer.write(b"001e# service=git-upload-pack\n0000")
                answer.flush()
            ran = self._upload_pack(repository, advertise, asked, answer)
            if ran.returncode != 0:
                said = ran.stderr.decode(errors="replace").strip()
                self._refuse(HTTPStatus.INTERNAL_SERVER_ERROR, address, f"git: {said}")
                return
            kind = "advertisement" if advertise else "result"
            self.send_response_only(HTTPStatus.OK)
            self.send_header("Content-Type", f"application/x-{_GIT_FETCH}-{kind}")
            self.send_header("Content-Length", str(os.fstat(answer.fileno()).st_size))
            self.end_headers()
            answer.seek(0)
            shutil.copyfileobj(answer, self.wfile)
        self._say("served", address)

    def _once_filled[Found: (StoredFile, Path)](
        self, address: str, look: Callable[[], Found | None], whole: bool = False,
    ) -> Found | None:
        """What ``look`` finds stored for ``address``, waiting for the filler to have looked too:
        only for as long as it finds nothing, unless it is wanted ``whole``, with whatever the
        filler has yet to add to it.

        None once the filler has finished a pass that began after this was asked, or after the
        longest wait; at once for an archive, of which none is ever stored.  Raises
        ConnectionAbortedError when the client has hung up.
        """
        asked = time.time_ns()
        latest = time.monotonic() + _WAIT_SECONDS
        while True:
            # Read before looking, so what that pass stored last is not missed.
            over = (self.server.store.passed() > asked or time.monotonic() > latest
                    or address.startswith(f"https://{ARCHIVES}/"))
            found = look()
            if over or (found is not None and not whole):
                return found
            if self._client_left():
                raise ConnectionAbortedError(f"the client left while {address} was waited for")
            time.sleep(_LOOK_SECONDS)

    def _client_left(self) -> bool:
        """Whether the client has closed its side of the connection."""
        watched = select.poll()
        watched.register(self.connection, select.POLLRDHUP)
        return bool(watched.poll(0))

    def _repository(self, address: str, half: str, commits: list[str]) -> Path | None:
        """The stored repository of ``https://HOST/OWNER/NAME/HALF``; None unless it is stored
        for every one of ``commits``.
        """
        asked = urlsplit(address)
        owner, _, rest = asked.path.removeprefix("/").partition("/")
        name, _, named_half = rest.partition("/")
        if named_half != half or asked.hostname is None:
            return None
        repository = self.server.store.repository_for(asked.hostname, owner, name)
        if repository is None:
            return None
        with self.server.git_turns:
            held = self.server.store.holds_commits(repository, commits)
        return repository if held else None

    def _upload_pack(
        self, repository: Path, advertise: bool, asked: bytes, answer: BinaryIO,
    ) -> subprocess.CompletedProcess[bytes]:
        """Run git's own ``upload-pack``, which can only answer a fetch, over ``asked``, and add
        what it says to the file ``answer``.
        """
        protocol = "version=2" if self.headers.get("Git-Protocol") == "version=2" else ""
        with self.server.git_turns:
            return subprocess.run(
                ["git", "upload-pack", "--stateless-rpc",
                 *(["--advertise-refs"] if advertise else []), str(repository)],
                input=asked, stdout=answer, stderr=subprocess.PIPE, check=False,
                env={"PATH": "/usr/bin", "GIT_PROTOCOL": protocol},
            )

    def _body(self) -> bytes:
        """The request's body, whole: sent by length or in chunks, gzipped or not.

        Raises _BadRequest when it is malformed, or longer than a fetch has any need to be.
        """
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            body = self._chunks()
        else:
            body = self._read_exactly(self.headers.get("Content-Length", ""), 10)
        if self.headers.get("Content-Encoding", "").lower() != "gzip":
            return body
        try:
            unpacked = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16)
            body = unpacked.decompress(body, _MAX_GIT_REQUEST)
        except zlib.error as error:
            raise _BadRequest(f"a gzipped body that does not unpack: {error}") from error
        if not unpacked.eof:
            raise _BadRequest("a gzipped body cut short, or too long")
        return body

    def _chunks(self) -> bytes:
        """A chunked body, joined."""
        body = b""
        while chunk := self._read_exactly(self._line().partition(b";")[0].decode("latin-1"), 16):
            body += chunk
            if len(body) > _MAX_GIT_REQUEST:
                raise _BadRequest("a longer body than a fetch sends")
            self._line()
        while self._line():
            pass  # Trailers, which say nothing a fetch needs.
        return body

    def _line(self) -> bytes:
        """One line of a chunked body, without its end."""
        line = self.rfile.readline(_MAX_GIT_REQUEST)
        if not line.endswith(b"\n"):
            raise _BadRequest("a body cut short")
        return line.strip()

    def _read_exactly(self, length: str, base: int) -> bytes:
        """Read as many bytes as ``length`` says, a number written in ``base``."""
        try:
            count = int(length.strip(), base)
        except ValueError as error:
            raise _BadRequest(f"a body of no length: {length!r}") from error
        if not 0 <= count <= _MAX_GIT_REQUEST:
            raise _BadRequest(f"a body of {count} bytes")
        read = self.rfile.read(count)
        if len(read) != count:
            raise _BadRequest("a body cut short")
        return read

    def _refuse(self, status: HTTPStatus, address: str, why: str) -> None:
        """Refuse a request, saying why in the log and then to the client, and end the connection.

        The log comes first, so a client that hangs up before its answer is in it all the same.
        The connection ends because a refused request's body, if it has one, is left unread.
        """
        self._say(f"refused ({why})", address)
        content = f"{why}: {address}\n".encode()
        self.send_response_only(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def _say(self, what: str, address: str) -> None:
        """Log what was done with an address."""
        print(f"{what} {self.command} {_escaped(address)}", flush=True)

    # -- http.server's own -----------------------------------------------------

    def log_message(self, format: str, *args: object) -> None:
        """Log what http.server itself says: a malformed request, a connection gone quiet."""
        print(f"http: {_escaped(format % args)}", flush=True)

    def finish(self) -> None:
        """Close the TLS connection a CONNECT opened: http.server closes only the plain one."""
        super().finish()
        if self._site is not None:
            self.connection.close()


class InputsServer(ThreadingMixIn, BaseServer):
    """Answers each connection on a thread of its own, on a socket already listening.

    Not http.server's own class, which opens an internet socket as it is made, whatever it is told
    to listen on: the unit refuses this process any (measured 2026-12-16, it never started).
    """

    daemon_threads = True

    def __init__(self, listening: socket.socket, store: Store, certificate: Path) -> None:
        """Serve ``store`` on ``listening``, as the TLS names of the PEM file ``certificate``."""
        super().__init__(listening.getsockname(), InputsHandler)
        self.socket = listening
        self.store = store
        self.git_turns = threading.BoundedSemaphore(_GITS_AT_ONCE)
        self.certificate = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.certificate.load_cert_chain(certificate)

    def fileno(self) -> int:
        """The socket serve_forever waits on."""
        return self.socket.fileno()

    def get_request(self) -> tuple[socket.socket, object]:
        """The next connection, and the address it comes from."""
        return self.socket.accept()

    def close_request(self, request: socket.socket) -> None:
        """Close a connection once it is answered."""
        request.close()

    def server_close(self) -> None:
        """Stop listening."""
        super().server_close()
        self.socket.close()

    def handle_error(self, request: socket.socket, client_address: object) -> None:
        """Log a connection that ended early in a line, and any other fault with its trace."""
        error = sys.exception()
        if isinstance(error, OSError):
            print(f"http: a connection ended early: {_escaped(str(error))}", flush=True)
            return
        super().handle_error(request, client_address)


def main() -> None:
    """Serve the store and certificate the command line names, on the socket systemd passed."""
    if len(sys.argv) != 3:
        sys.exit(f"usage: {sys.argv[0]} STORE CERTIFICATE")
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        sys.exit("started without the one listening socket its socket unit passes")
    listening = socket.socket(fileno=_LISTEN_FD)
    InputsServer(listening, Store(Path(sys.argv[1])), Path(sys.argv[2])).serve_forever()


if __name__ == "__main__":
    main()
