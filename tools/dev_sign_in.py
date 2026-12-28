"""The dev-app tools' one sign-in: the password, then the current code of the dev key.

Every account must use two-factor (step#3452), so a dev-app tool signs in as a person does: the
password, then a code at ``/mfa/verify``.  The dev copy's account answers to a key of dev's own,
which :mod:`tools.dev_two_factor` writes onto it; that module says why.  The key is the base32
secret in ``SHEKEL_DEV_TOTP_SECRET``, read from the process environment, then from the
checkout's ``.env`` (git-ignored, never committed).  Make one with ``.venv/bin/python -c "import
pyotp; print(pyotp.random_base32())"``.

It imports nothing of ``app``: a tool here drives the running dev app from outside it, so it
starts without loading the app or its settings.
"""

from __future__ import annotations

import binascii
import os
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pyotp
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

if TYPE_CHECKING:
    from playwright.sync_api import Page

#: The environment variable holding the dev key, a base32 TOTP secret.
SECRET_VARIABLE = "SHEKEL_DEV_TOTP_SECRET"

#: The checkout's ``.env``, the key's second source and the tools' credentials'.
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"

#: The sign-in form, the code form a password leads to, and the prefix of every
#: two-factor page: a page under it (the code form, or the setup an account
#: without two-factor is held at) is not signed in yet, whatever the cookie says.
LOGIN_PATH = "/login"
CODE_PATH = "/mfa/verify"
TWO_FACTOR_PREFIX = "/mfa/"

#: The sign-in form's fields and button (``app/templates/auth/login.html``).
_EMAIL_FIELD = "#email"
_PASSWORD_FIELD = "#password"
_PASSWORD_SUBMIT = 'button[type="submit"]'

#: The code form's field and its own submit button on ``/mfa/verify``
#: (``app/templates/auth/mfa_verify.html``): the page holds a second form,
#: for a backup code, with a submit button of its own.
_CODE_FIELD = "#totp_code"
_CODE_SUBMIT = 'form:has(#totp_code) button[type="submit"]'


def read_env_file(keys: tuple[str, ...]) -> dict[str, str]:
    """Return the requested ``KEY=VALUE`` pairs found in the checkout's ``.env``.

    A minimal dependency-free parser: only ``KEY=VALUE`` lines are honoured,
    ``#`` comments and blanks are skipped, and surrounding quotes are stripped.
    Missing file or missing keys simply yield an absent entry.

    Args:
        keys: The env-var names to extract.

    Returns:
        A mapping of found key to value (only keys present in the file appear).
    """
    wanted = set(keys)
    found: dict[str, str] = {}
    if not ENV_FILE.exists():
        return found
    for raw_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name = name.strip()
        if name in wanted:
            found[name] = value.strip().strip("'\"")
    return found


def dev_secret() -> str:
    """Return the dev key, from the process environment, then the checkout's ``.env``.

    Returns:
        The base32 TOTP secret.

    Raises:
        SystemExit: When neither source sets it, or it is not base32, saying
            how to make one.
    """
    secret = os.getenv(SECRET_VARIABLE) or read_env_file((SECRET_VARIABLE,)).get(
        SECRET_VARIABLE,
    )
    if not secret:
        raise SystemExit(
            f"{SECRET_VARIABLE} is not set in the environment or in {ENV_FILE}.  "
            "Make a key with: .venv/bin/python -c \"import pyotp; "
            "print(pyotp.random_base32())\", put it in .env as "
            f"{SECRET_VARIABLE}=<key>, then write it onto the copy's account with "
            "python -m tools.dev_two_factor <email>."
        )
    try:
        pyotp.TOTP(secret).byte_secret()
    except binascii.Error as exc:
        raise SystemExit(
            f"{SECRET_VARIABLE} is not a base32 secret ({exc}); make one with "
            ".venv/bin/python -c \"import pyotp; print(pyotp.random_base32())\"."
        ) from exc
    return secret


def type_dev_code(page: Page) -> None:
    """Type the dev key's current code into ``/mfa/verify`` and submit it.

    The one step the dev-app tools take at the code form, after the password
    form sent the browser there.  The browser is not trusted (the form's
    "Trust this device" stays clear), so each sign-in types a code.

    Args:
        page: A Playwright page showing ``/mfa/verify``.
    """
    page.fill(_CODE_FIELD, pyotp.TOTP(dev_secret()).now())
    page.click(_CODE_SUBMIT)


def signed_in(url: str) -> bool:
    """Return whether a settled *url* is past the sign-in doors.

    Not the sign-in form, and not a two-factor page: the code form a password
    leads to, or the setup an account without two-factor is held at.

    Args:
        url: The page's settled URL.

    Returns:
        True when the browser is on one of the account's pages.
    """
    path = urlsplit(url).path
    return path != LOGIN_PATH and not path.startswith(TWO_FACTOR_PREFIX)


def sign_in_with_dev_key(
    page: Page, base_url: str, email: str, password: str, timeout_ms: int,
) -> bool:
    """Sign *page* in to the dev app as *email*: the password, then the dev key's code.

    The one sign-in every dev-app tool performs (``tools/playwright/
    shekel_shot.py``, ``tests/manual/save_dev_session.py``,
    ``tests/manual/verify_anchor_ack.py``).  The password sends the browser to
    ``/mfa/verify``, where :func:`type_dev_code` types the code.  CSRF needs no
    handling: the browser submits each rendered form's own token.

    Args:
        page: An open Playwright page.
        base_url: The dev app's origin, e.g. ``http://127.0.0.1:5000``.
        email: The account's email.
        password: Its password.
        timeout_ms: How long each form's answer may take to settle.

    Returns:
        True when the browser reached the account's pages.  False when it
        stopped at the sign-in form, the code form or setup;
        :func:`why_not_signed_in` says which and its fix, from ``page.url``.
    """
    page.goto(base_url + LOGIN_PATH, wait_until="domcontentloaded")
    page.fill(_EMAIL_FIELD, email)
    page.fill(_PASSWORD_FIELD, password)
    page.click(_PASSWORD_SUBMIT)
    try:
        page.wait_for_url(
            lambda url: urlsplit(url).path != LOGIN_PATH, timeout=timeout_ms,
        )
        if urlsplit(page.url).path == CODE_PATH:
            type_dev_code(page)
            page.wait_for_url(signed_in, timeout=timeout_ms)
    except PlaywrightTimeoutError:
        return False
    return signed_in(page.url)


def why_not_signed_in(url: str, email: str) -> str:
    """Return where a sign-in that did not finish stopped, why, and its fix.

    Args:
        url: The page's settled URL, one :func:`signed_in` says is not past
            the sign-in doors.
        email: The account's email, for the fix's command.

    Returns:
        One sentence naming the page and what to do.
    """
    path = urlsplit(url).path
    if path == LOGIN_PATH:
        return (
            f"It stopped at {path}: the email or password was refused; check "
            "the credentials."
        )
    fix = f"python -m tools.dev_two_factor {email}"
    if path == CODE_PATH:
        return (
            f"It stopped at {path}: the code was refused.  Either a sign-in in "
            "the same 30 seconds used it already (retry after them), or the "
            "copy's account does not have the dev key, as a production copy's "
            f"does not (its secret is under production's key): {fix}"
        )
    return (
        f"It stopped at {path}: the account has no two-factor, so it is held "
        f"at its setup: {fix}"
    )
