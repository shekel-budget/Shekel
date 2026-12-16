"""The sign-in each of CI's deploys ends with, against a stub of the pages it walks.

CI walks the app's own pages on every pull request (``ci.yml``'s ``image`` job), so what is
graded here is what a passing stack never shows: that each page leading elsewhere than it should
is refused, by name.  The codes are checked against RFC 6238's own table.
"""
from __future__ import annotations

import base64
import http.server
import threading
import urllib.error
import urllib.parse
from collections.abc import Iterator
from http import HTTPStatus
from types import SimpleNamespace

import pytest

from tools.ci import sign_in
from tools.ci.sign_in import SeededOwner, SignInFailed, code_at

EMAIL, PASSWORD = "owner@example.com", "a password of the owner's"
#: RFC 6238's SHA-1 test key, in base32 as an authenticator takes one.
SECRET = base64.b32encode(b"12345678901234567890").decode()
CSRF = "a-token"
FORM = f'<input type="hidden" name="csrf_token" value="{CSRF}">'


@pytest.mark.parametrize(("seconds", "code"), [
    (59, "287082"), (1111111109, "081804"), (1111111111, "050471"),
    (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130"),
])
def test_a_code_is_rfc_6238_s(seconds, code):
    """RFC 6238's Appendix B, the SHA-1 rows: the last six of each eight digits it lists."""
    assert code_at(SECRET, seconds // 30) == code


class _Stack(http.server.ThreadingHTTPServer):
    """A stub of the app's sign-in pages: one account, held at two-factor setup until it has
    confirmed a code, and a code taken once.  ``instead`` answers a request, by ``"METHOD
    path"``, as the app would not: a path it redirects to (``/dashboard`` signed in), a page, or
    ``500``."""

    def __init__(self, clock: SimpleNamespace) -> None:
        """A stack with no account signed in, reading the time from ``clock``."""
        super().__init__(("127.0.0.1", 0), _Pages)
        self.clock = clock
        self.instead: dict[str, str] = {}
        self.two_factor = False
        self.used: list[str] = []

    @property
    def base(self) -> str:
        """The address a browser opens it at."""
        return f"http://localhost:{self.server_address[1]}"

    def takes(self, code: str) -> bool:
        """Whether ``code`` is the current step's and was not used before."""
        good = code == code_at(SECRET, int(self.clock.time()) // 30) and code not in self.used
        self.used.append(code)
        return good


class _Pages(http.server.BaseHTTPRequestHandler):
    """The stub's pages.  A session is a ``Secure`` cookie naming how far it got."""

    server: _Stack

    def log_message(self, format: str, *args: object) -> None:
        """Say nothing on stderr."""

    def _send(self, body: str = "", to: str = "", session: str = "") -> None:
        """Answer with ``body``, or a redirect ``to`` a path, setting the ``session`` cookie."""
        self.send_response(HTTPStatus.FOUND if to else HTTPStatus.OK)
        if to:
            self.send_header("Location", to)
        if session:
            self.send_header("Set-Cookie", f"session={session}; Secure; HttpOnly; Path=/")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def _elsewhere(self) -> bool:
        """Answer as ``instead`` says, when it names this request."""
        answer = self.server.instead.get(f"{self.command} {self.path}")
        if answer is None:
            return False
        if answer == "500":
            self.send_error(HTTPStatus.INTERNAL_SERVER_ERROR)
        elif answer.startswith("/"):
            self._send(to=answer, session="in" if answer == "/dashboard" else "")
        else:
            self._send(answer)
        return True

    def do_GET(self) -> None:  # pylint: disable=invalid-name
        """A page: each form's, and the dashboard for a session signed in all the way.

        Pylint: ``invalid-name`` -- BaseHTTPRequestHandler dispatches to ``do_<METHOD>``.
        """
        if self._elsewhere():
            return
        if self.path == "/dashboard" and "session=in" not in (self.headers["Cookie"] or ""):
            self._send(to="/login")
        else:
            self._send({"/mfa/setup": f"<p><code>{SECRET}</code></p>"}.get(self.path, "") + FORM)

    def do_POST(self) -> None:  # pylint: disable=invalid-name
        """A form posted back: refused without its token, else the app's next page.

        Pylint: ``invalid-name`` -- BaseHTTPRequestHandler dispatches to ``do_<METHOD>``.
        """
        sent = dict(urllib.parse.parse_qsl(
            self.rfile.read(int(self.headers["Content-Length"])).decode()))
        if sent.get("csrf_token") != CSRF:
            self.send_error(HTTPStatus.BAD_REQUEST)
        elif self._elsewhere():
            pass
        elif self.path == "/login":
            if (sent["email"], sent["password"]) != (EMAIL, PASSWORD):
                self._send(FORM)
            elif self.server.two_factor:
                self._send(to="/mfa/verify", session="held")
            else:
                self._send(to="/mfa/setup", session="in")
        elif not self.server.takes(sent["totp_code"]):
            self._send(to="/mfa/setup" if self.path == "/mfa/confirm" else "/mfa/verify")
        elif self.path == "/mfa/confirm":
            self.server.two_factor = True
            self._send("backup codes")
        else:
            self._send(to="/dashboard", session="in")


@pytest.fixture(name="stack")
def _stack(monkeypatch) -> Iterator[_Stack]:
    """A served stub, on a clock of its own that only a sleep moves."""
    now = [59.0]
    clock = SimpleNamespace(time=lambda: now[0],
                            sleep=lambda seconds: now.__setitem__(0, now[0] + seconds))
    monkeypatch.setattr(sign_in, "time", clock)
    with _Stack(clock) as server:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        yield server
        server.shutdown()


def test_the_first_sign_in_sets_two_factor_up_and_a_later_one_answers_it(stack):
    """The first confirms the secret the setup page shows; the second, in the same time step,
    waits for the next one, as the app takes each step once.  Each ends at ``/dashboard`` by a
    cookie marked ``Secure``, over http to localhost, as a browser's does."""
    owner = SeededOwner(EMAIL, PASSWORD)
    owner.sign_in(stack.base)
    assert stack.two_factor
    owner.sign_in(stack.base)
    # RFC 6238's code at 59 s, then the step after it.
    assert stack.used == ["287082", code_at(SECRET, 2)]
    assert stack.clock.time() == 60.0


@pytest.mark.parametrize(("instead", "said"), [
    ({"GET /login": "a page with no form"}, "holds no csrf_token"),
    ({"POST /login": "/login"}, "the first sign-in led to /login"),
    ({"POST /login": "/dashboard"}, "the first sign-in led to /dashboard"),
    ({"GET /mfa/setup": FORM}, "/mfa/setup shows no key to enter"),
    ({"POST /mfa/confirm": "/mfa/setup"}, "the two-factor confirmation led to /mfa/setup"),
    ({"GET /dashboard": "/login"}, "signed in, /dashboard led to /login"),
])
def test_a_first_sign_in_led_elsewhere_is_refused(stack, instead, said):
    """Each step of the first sign-in, sent elsewhere than the app sends it."""
    stack.instead = instead
    with pytest.raises(SignInFailed, match=said):
        SeededOwner(EMAIL, PASSWORD).sign_in(stack.base)


@pytest.mark.parametrize(("instead", "said"), [
    ({"POST /login": "/dashboard"}, "the password led to /dashboard, not to the two-factor"),
    ({"POST /mfa/verify": "/mfa/verify"}, "signed in, /dashboard led to /login"),
])
def test_a_later_sign_in_led_elsewhere_is_refused(stack, instead, said):
    """An account with two-factor let in on its password alone, and a code sent back."""
    owner = SeededOwner(EMAIL, PASSWORD)
    owner.sign_in(stack.base)
    stack.instead = instead
    with pytest.raises(SignInFailed, match=said):
        owner.sign_in(stack.base)


def test_a_wrong_password_and_a_failing_page_are_refused(stack):
    """A password the stack does not hold, as after a restore of another database, and a page
    that answers 500."""
    with pytest.raises(SignInFailed, match="the first sign-in led to /login"):
        SeededOwner(EMAIL, "another password").sign_in(stack.base)
    stack.instead = {"GET /dashboard": "500"}
    with pytest.raises(urllib.error.HTTPError, match="500"):
        SeededOwner(EMAIL, PASSWORD).sign_in(stack.base)
