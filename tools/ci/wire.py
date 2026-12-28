"""The network as the tests of ``tools/`` stand it in for the plan tracker's door client
(:mod:`tools.ci.plan_door`): ``http.client``'s own connection over a stand-in socket
(:func:`wired`), so the bytes a test reads are the ones ``http.client`` would send, and each
answer a test gives (:class:`Reply`) is read as ``http.client`` reads one off the wire.
Nothing reaches a network.  Test code, shared by ``tools/ci/test_plan_door.py`` and
``tools/quill/test__ci_door.py``, as :mod:`tools.ci.scratch` is.
"""
from __future__ import annotations

import http.client
import io
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from http import HTTPStatus


@dataclass(frozen=True)
class Reply:
    """An answer of ``status`` whose body is ``body`` in UTF-8, of the type ``kind``, with the
    header fields ``fields`` beside those (a ``Content-Length`` among them overriding the
    body's own); the connection ends once it is sent."""

    status: int
    body: str = ""
    kind: str = "text/html"
    fields: Mapping[str, str] = field(default_factory=dict)

    def sent(self) -> bytes:
        """The answer as the door sends it: its status line, its header fields, its body."""
        data = self.body.encode()
        named = {"Content-Type": self.kind, "Content-Length": str(len(data)), **self.fields}
        head = "".join(f"{name}: {value}\r\n" for name, value in named.items())
        return (f"HTTP/1.1 {self.status} {HTTPStatus(self.status).phrase}\r\n{head}\r\n"
                .encode() + data)


@dataclass(frozen=True)
class Unanswered:
    """A connection that takes the request and answers nothing: reading the answer raises
    ``error`` (a read that times out, or a connection reset)."""

    error: OSError


@dataclass
class Opened:
    """One connection the client opened: the ``host`` and ``timeout`` it was opened with, the
    bytes sent over it, and whether the client closed it."""

    host: str
    timeout: float | None
    data: bytearray = field(default_factory=bytearray)
    closed: bool = False

    def _parts(self) -> tuple[bytes, bytes, bytes]:
        """The request line, the header fields and the body sent."""
        head, _, body = bytes(self.data).partition(b"\r\n\r\n")
        line, _, fields = head.partition(b"\r\n")
        return line, fields, body

    @property
    def line(self) -> str:
        """The request line sent, ``POST /ci/landing HTTP/1.1``."""
        return self._parts()[0].decode()

    @property
    def headers(self) -> http.client.HTTPMessage:
        """The header fields sent, as ``http.client`` parses them."""
        return http.client.parse_headers(io.BytesIO(self._parts()[1] + b"\r\n\r\n"))

    @property
    def body(self) -> bytes:
        """The body sent."""
        return self._parts()[2]


class _Raw(io.RawIOBase):
    """The answer's side of a stand-in socket: ``data``, then ``then`` raised, or the end."""

    def __init__(self, data: bytes, then: OSError | None) -> None:
        """Hold what to give."""
        super().__init__()
        self._data, self._then = data, then

    def readable(self) -> bool:
        """It is read."""
        return True

    def readinto(self, buffer) -> int:
        """The next of the data into ``buffer``; at its end, ``then`` raised, or nothing."""
        if not self._data:
            if self._then is not None:
                raise self._then
            return 0
        size = min(len(buffer), len(self._data))
        buffer[:size], self._data = self._data[:size], self._data[size:]
        return size


class _Socket:
    """A stand-in socket: what is sent over it kept in ``opened``, and ``answer`` given."""

    def __init__(self, opened: Opened, answer: Reply | Unanswered) -> None:
        """Hold where to keep what is sent, and what to answer."""
        self._opened = opened
        self._answer = (answer.sent(), None) if isinstance(answer, Reply) else (b"",
                                                                              answer.error)

    def sendall(self, data: bytes) -> None:
        """Keep ``data``."""
        self._opened.data += data

    def makefile(self, _mode: str) -> io.BufferedReader:
        """The answer, to be read as bytes, the one way ``http.client`` reads one."""
        return io.BufferedReader(_Raw(*self._answer))

    def close(self) -> None:
        """Nothing to close."""


class _Connection(http.client.HTTPConnection):
    """``http.client``'s connection, to the stand-in socket that gives ``answer``."""

    def __init__(self, opened: Opened, answer: Reply | Unanswered | OSError) -> None:
        """Hold where to keep what is sent, and what to answer."""
        super().__init__(opened.host, timeout=opened.timeout)
        self._opened, self._answer = opened, answer

    def connect(self) -> None:
        """Raise the answer's ``OSError``, or connect to a stand-in socket giving it."""
        if isinstance(self._answer, OSError):
            raise self._answer
        self.sock = _Socket(self._opened, self._answer)

    def close(self) -> None:
        """Close as ``http.client`` does, kept in what was opened."""
        self._opened.closed = True
        super().close()


def wired(opened: list[Opened], *answers: Reply | Unanswered | OSError
          ) -> Callable[..., http.client.HTTPConnection]:
    """The network, as the client's ``connect`` (``http.client.HTTPSConnection`` in its stead):
    each connection takes the next of ``answers``, a :class:`Reply` or an :class:`Unanswered` it
    gives once the request is sent, or an ``OSError`` its connecting raises (a connection refused,
    or one that times out); each kept in ``opened``."""
    left = list(answers)

    def connect(host: str, timeout: float | None = None) -> http.client.HTTPConnection:
        """A new connection to ``host``, ``http.client``'s own over a stand-in socket."""
        answer = left.pop(0)
        opened.append(Opened(host, timeout))
        return _Connection(opened[-1], answer)

    return connect
