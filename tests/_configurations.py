"""
Shekel Budget App -- Building a Configuration for a Test

A configuration reads the environment when it is built
(:func:`app.config.configuration`), so a test about one states the
environment (:func:`set_environment`, :func:`production_environment`) and
builds it.  A test about the app under a setting the suite's configuration
does not have builds an app of its own with that setting changed from the
start (:func:`suite_app_with`).
"""

import secrets

import pytest

import app as app_package
from app.config import configuration

#: A SECRET_KEY production takes, made for this run: 64-character hex (256
#: bits), so no key is written into the repository.
VALID_SECRET_KEY = secrets.token_hex(32)

#: A rate-limit store password for the configurations beside Valkey
#: (production, the containerized dev app): from ruling#2633 each refuses to
#: build without one.
STORE_PASSWORD = "a-store-password"

#: A passkey origin for production, which from task#3488 refuses to build
#: without one, or with one no browser writes.  Not the suite's own, so a test
#: reading it back reads the value it set.
PASSKEY_ORIGIN = "https://budget.example.com"

#: The database a production environment here names: nothing connects to it.
PRODUCTION_DATABASE_URL = "postgresql:///shekel"


def set_environment(monkeypatch, **values):
    """Set each variable named, or unset it where its value is ``None``.

    Args:
        monkeypatch: The test's ``monkeypatch``, which puts each back after it.
        **values: Each variable's value.
    """
    for name, value in values.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


def production_environment(monkeypatch, **changes):
    """Give the process an environment production builds from, but for what the test changes.

    Every setting production refuses to build without is valid, and
    ``DATABASE_URL_APP`` is unset, so a refusal is the one the test's change
    earned.

    Args:
        monkeypatch: The test's ``monkeypatch``.
        **changes: The variables that differ, ``None`` for unset.
    """
    set_environment(monkeypatch, **{
        "SECRET_KEY": VALID_SECRET_KEY,
        "DATABASE_URL_APP": None,
        "DATABASE_URL": PRODUCTION_DATABASE_URL,
        "PASSKEY_ORIGIN": PASSKEY_ORIGIN,
        "VALKEY_PASSWORD": STORE_PASSWORD,
    } | changes)


def suite_app_with(**settings):
    """Build an app under the suite's configuration with *settings* changed from the start.

    From the start, as a configuration that set them would have it: an
    extension such as the rate limiter reads its settings while ``create_app``
    runs, so one changed on the built app comes too late.

    Args:
        **settings: Flask settings, by name.

    Returns:
        The app.
    """
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(
            app_package, "configuration",
            lambda name, database_url: configuration(name, database_url) | settings,
        )
        return app_package.create_app("testing")
