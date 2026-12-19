"""Signing in to a running stack as its seeded owner, the way a browser does.

:mod:`tools.ci.deploy_runs` ends each of its deploys here.  An account reaches no page until it
has set up two-factor (``app/login_gate.py``), so the first sign-in sets it up and each later one
answers with a code: a page that then answers 200 was read through the web server's own database
login, its rate limiter's store and the key that encrypts the two-factor secret.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from http.cookiejar import CookieJar, DefaultCookiePolicy

#: How long one request may take.
_REQUEST_SECONDS = 15
#: RFC 6238's time step, and the digits of a code: the app's, and every authenticator's default.
_STEP_SECONDS = 30
_CODE_DIGITS = 6

#: The token each form posts back, and the secret the setup page shows beside its QR code.
_CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')
_MANUAL_KEY = re.compile(r"<code>([A-Z2-7]+)</code>")


class SignInFailed(Exception):
    """The stack did not let its seeded owner in; the message says where it stopped."""


def code_at(secret: str, step: int) -> str:
    """RFC 6238's code for the base32 ``secret`` at time step ``step``."""
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF
    return str(number % 10 ** _CODE_DIGITS).zfill(_CODE_DIGITS)


class _Browser:
    """One browser session against ``base``: it keeps cookies and follows redirects.

    The app marks its cookies ``Secure``, which a browser sends to ``localhost`` over http and
    Python's default policy does not, so the policy here names http beside https.
    """

    def __init__(self, base: str) -> None:
        """A session with no cookies yet, against the server at ``base``."""
        self._base = base
        policy = DefaultCookiePolicy(secure_protocols=("http", "https"))
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(CookieJar(policy)))

    def open(self, path: str, form: dict[str, str] | None = None) -> tuple[str, str]:
        """The path a request ends at once its redirects are followed, and that page's text.

        Raises:
            urllib.error.URLError: when the stack does not answer, or answers 400 or above.
        """
        data = None if form is None else urllib.parse.urlencode(form).encode()
        with self._opener.open(self._base + path, data, timeout=_REQUEST_SECONDS) as answer:
            return urllib.parse.urlsplit(answer.url).path, answer.read().decode()

    def submit(self, page: str, path: str, **fields: str) -> tuple[str, str]:
        """Post ``fields`` to ``path`` with the token ``page``'s form holds; as :meth:`open`.

        Raises:
            SignInFailed: when ``page`` holds no form token.
        """
        token = _CSRF.search(page)
        if token is None:
            raise SignInFailed(f"the page whose form posts to {path} holds no csrf_token")
        return self.open(path, {"csrf_token": token.group(1), **fields})


@dataclass
class SeededOwner:
    """The seeded account of one install, and the two-factor secret its first sign-in made."""

    email: str
    password: str
    _secret: str = field(default="", repr=False)
    _last_step: int = 0

    def sign_in(self, base: str) -> None:
        """Sign in at ``base`` in a fresh browser session and open the dashboard.

        Raises:
            SignInFailed: when a sign-in step does not lead where it should.
            urllib.error.URLError: when the stack does not answer, or answers 400 or above.
        """
        browser = _Browser(base)
        _, page = browser.open("/login")
        at, page = browser.submit(page, "/login", email=self.email, password=self.password)
        if self._secret:
            if at != "/mfa/verify":
                raise SignInFailed(f"the password led to {at}, not to the two-factor prompt")
            at, page = browser.submit(page, "/mfa/verify", totp_code=self._next_code())
        else:
            if at != "/mfa/setup":
                raise SignInFailed(f"the first sign-in led to {at}, not to two-factor setup")
            self._set_up_two_factor(browser, page)
        at, _ = browser.open("/dashboard")
        if at != "/dashboard":
            raise SignInFailed(f"signed in, /dashboard led to {at}")

    def _set_up_two_factor(self, browser: _Browser, page: str) -> None:
        """Confirm the secret the setup ``page`` shows with a code of it, and keep it.

        Raises:
            SignInFailed: when the page shows no secret, or its confirmation is sent back.
        """
        shown = _MANUAL_KEY.search(page)
        if shown is None:
            raise SignInFailed("/mfa/setup shows no key to enter (is TOTP_ENCRYPTION_KEY set?)")
        self._secret = shown.group(1)
        at, _ = browser.submit(page, "/mfa/confirm", totp_code=self._next_code())
        if at != "/mfa/confirm":
            raise SignInFailed(f"the two-factor confirmation led to {at}")

    def _next_code(self) -> str:
        """The current step's code, waiting out a step whose code was used: the app takes each
        step once."""
        while (step := int(time.time()) // _STEP_SECONDS) <= self._last_step:
            time.sleep(1)
        self._last_step = step
        return code_at(self._secret, step)
