"""Configuration tests: production's refusals and defaults, and create_app's build of a
configuration, which is what runs them at every production boot.
"""

import pytest

from app import create_app
from app.config import configuration
from tests._configurations import VALID_SECRET_KEY, production_environment

from ._helpers import built


class TestProduction:
    """Tests for the production configuration's validation.

    Covers SECRET_KEY (empty / placeholder / short / valid),
    DATABASE_URL, PASSKEY_ORIGIN and TOTP_ENCRYPTION_KEY.
    """

    def test_production_rejects_empty_secret_key(self, monkeypatch):
        """Production raises ValueError when SECRET_KEY is empty (F-016).

        An unset env var is ``None`` once read.
        The empty-string case is the equivalent for an explicitly
        cleared variable.  Both paths must raise with a message that
        names SECRET_KEY and tells the operator how to generate one.
        """
        production_environment(monkeypatch, SECRET_KEY="")
        with pytest.raises(ValueError, match="SECRET_KEY is required"):
            configuration("production")

    def test_production_rejects_none_secret_key(self, monkeypatch):
        """Production raises ValueError when SECRET_KEY is unset.

        No fallback default stands in for it (F-016 fix).
        """
        production_environment(monkeypatch, SECRET_KEY=None)
        with pytest.raises(ValueError, match="SECRET_KEY is required"):
            configuration("production")

    def test_production_rejects_placeholder_dev_only(self, monkeypatch):
        """Production rejects any SECRET_KEY starting with ``dev-only``.

        Defends against the historical fallback default
        ``dev-only-change-me-in-production`` and any future placeholder
        following the same convention.  See F-110.
        """
        production_environment(monkeypatch, SECRET_KEY="dev-only-change-me-in-production")
        with pytest.raises(ValueError, match="known placeholder"):
            configuration("production")

    def test_production_rejects_placeholder_change_me(self, monkeypatch):
        """Production rejects the literal ``.env.example`` placeholder.

        ``change-me-to-a-random-secret-key`` was the literal value in
        ``.env.example:11`` before the F-110 fix.  An operator who
        copies ``.env.example`` to ``.env`` without editing must hit a
        startup failure, not silently deploy under a public key.
        """
        production_environment(monkeypatch, SECRET_KEY="change-me-to-a-random-secret-key")
        with pytest.raises(ValueError, match="known placeholder"):
            configuration("production")

    def test_production_rejects_placeholder_dev_secret(self, monkeypatch):
        """Production rejects the docker-compose.dev.yml placeholder.

        ``dev-secret-key-not-for-production`` was hardcoded in the dev
        compose file before the F-111 fix.  Belt-and-braces -- the
        compose file no longer hardcodes it, but if the value still
        leaks into a production deployment via copy/paste it must be
        rejected at startup.
        """
        production_environment(monkeypatch, SECRET_KEY="dev-secret-key-not-for-production")
        with pytest.raises(ValueError, match="known placeholder"):
            configuration("production")

    def test_production_rejects_short_secret_key(self, monkeypatch):
        """Production rejects SECRET_KEY shorter than 32 characters.

        ASVS L2 V6.4.2 floor.  31 characters is exactly one short.
        """
        production_environment(monkeypatch, SECRET_KEY="a" * 31)
        with pytest.raises(ValueError, match="at least 32 characters"):
            configuration("production")

    def test_production_accepts_valid_secret_key(self, monkeypatch):
        """Production builds cleanly with a 64-char hex key.

        Closes the loop on the rejection cases above by proving that
        a properly-shaped SECRET_KEY is accepted.  Without this test
        a buggy validator could reject everything and still pass the
        rejection tests.
        """
        config = built(monkeypatch, "production")
        assert config["SECRET_KEY"] == VALID_SECRET_KEY

    def test_production_validates_secret_key_before_database_url(
        self, monkeypatch
    ):
        """SECRET_KEY validation fires before DATABASE_URL validation.

        Operator misconfiguring both should see the SECRET_KEY error
        first because it is the higher-severity gap.  Locking the
        order in a test prevents an accidental refactor from swapping
        them.
        """
        production_environment(monkeypatch, SECRET_KEY="", DATABASE_URL=None)
        with pytest.raises(ValueError, match="SECRET_KEY is required"):
            configuration("production")

    def test_requires_database_url(self, monkeypatch):
        """Production raises ValueError when DATABASE_URL is missing.

        Unlike development, production must NEVER fall back to a default.
        Missing DATABASE_URL is a fatal deployment error.
        """
        production_environment(
            monkeypatch, DATABASE_URL=None, TOTP_ENCRYPTION_KEY="test-key",
        )
        with pytest.raises(ValueError, match="DATABASE_URL"):
            configuration("production")

    def test_production_has_pool_settings(self, monkeypatch):
        """Production explicitly sets connection pool options."""
        opts = built(monkeypatch, "production")["SQLALCHEMY_ENGINE_OPTIONS"]
        assert "pool_size" in opts
        assert "pool_recycle" in opts
        assert "pool_pre_ping" in opts
        assert opts["pool_pre_ping"] is True
        assert opts["connect_args"]["connect_timeout"] == 5

    def test_production_cookie_hardening(self, monkeypatch):
        """Every session-cookie flag required by audit C-02 is set in production.

        Closes audit finding F-096 (SESSION_COOKIE_NAME).  The session
        cookie hardening (SESSION_COOKIE_SECURE / HTTPONLY / SAMESITE)
        was already in place pre-C-02 but is asserted here so a future
        refactor cannot silently drop one of the four settings without
        breaking this test.  F-017's REMEMBER_COOKIE_* flags went with
        "Remember me" at step#2173 (ruling#2406): the app issues
        no remember-me cookie for them to harden.
        """
        config = built(monkeypatch, "production")
        # Session cookie -- pre-existing hardening.
        assert config["SESSION_COOKIE_SECURE"] is True
        assert config["SESSION_COOKIE_HTTPONLY"] is True
        assert config["SESSION_COOKIE_SAMESITE"] == "Lax"
        # Session cookie -- name with __Host- prefix for domain pinning.
        # The browser only honors the prefix when Secure=True (above)
        # and Path="/" (Flask default).  See F-096.
        assert config["SESSION_COOKIE_NAME"] == "__Host-session"

    def test_totp_key_optional_at_startup(self, monkeypatch):
        """Production does not crash when TOTP_ENCRYPTION_KEY is missing.

        The key is only needed when a user enables MFA, not at app
        startup.  Enforcement happens in mfa_service.get_encryption_key().
        """
        config = built(monkeypatch, "production", TOTP_ENCRYPTION_KEY=None)
        assert config["TOTP_ENCRYPTION_KEY"] is None

    @pytest.mark.parametrize("given", [None, ""])
    def test_production_refuses_to_build_without_a_passkey_origin(
        self, monkeypatch, given
    ):
        """Production refuses an unset or empty PASSKEY_ORIGIN by name (task#3488).

        Unset is the environment naming none; empty is a bundled install
        whose ``.env`` names none, which ``docker-compose.yml``'s
        ``${PASSKEY_ORIGIN:-}`` hands the app as the empty string.  Every
        other setting is valid, the store's password included, so the
        refusal is the origin's.
        """
        production_environment(monkeypatch, PASSKEY_ORIGIN=given)
        with pytest.raises(ValueError, match="PASSKEY_ORIGIN is not set") as caught:
            configuration("production")
        assert "deploy/docker-compose.prod.yml" in str(caught.value)
        assert ".env" in str(caught.value)

    @pytest.mark.parametrize("given", [
        "https://budget.example.com/",   # a trailing slash
        "budget.example.com",            # no scheme
        "http://budget.example.com",     # insecure, and not localhost
    ])
    def test_production_refuses_an_origin_no_browser_writes(
        self, monkeypatch, given
    ):
        """An origin no browser writes is refused at the boot, naming the value.

        Every ceremony compares the browser's origin with this one exactly,
        so such a value would refuse every passkey while the app served
        everything else: the boot refuses it instead, by the service's own
        statement of an origin (``app.utils.passkey_origin``), whose every
        form is graded in ``tests/test_utils/test_passkey_origin.py``.
        """
        production_environment(monkeypatch, PASSKEY_ORIGIN=given)
        with pytest.raises(ValueError, match="PASSKEY_ORIGIN must be an origin") as caught:
            configuration("production")
        assert repr(given) in str(caught.value)

    def test_production_carries_its_passkey_origin(self, monkeypatch):
        """The control for the refusals above: an origin a browser writes builds, carried."""
        config = built(monkeypatch, "production")
        assert config["PASSKEY_ORIGIN"] == "https://budget.example.com"

    @pytest.mark.parametrize(("missing_too", "named"), [
        ({"SECRET_KEY": ""}, "SECRET_KEY is required"),
        ({"DATABASE_URL": None}, "DATABASE_URL"),
        ({}, "PASSKEY_ORIGIN is not set"),
    ])
    def test_the_origin_is_named_after_the_secret_key_and_database_url(
        self, monkeypatch, missing_too, named
    ):
        """SECRET_KEY, then DATABASE_URL, then PASSKEY_ORIGIN, each before the store's password.

        Every case leaves the origin and the store's password unset too, so
        the refusal it names is the first an operator who misconfigured
        all of them reads; locking the order stops a refactor from swapping
        them.  That the store's password is named after a valid origin is
        ``test_production_refuses_to_build_without_the_password``'s.
        """
        production_environment(
            monkeypatch, PASSKEY_ORIGIN=None, VALKEY_PASSWORD=None, **missing_too,
        )
        with pytest.raises(ValueError, match=named):
            configuration("production")


class TestCreateAppBuildsTheConfiguration:
    """``create_app`` builds its configuration, so production's refusals run (finding#2652).

    A configuration was once a class whose constructor refused, and
    ``create_app`` handed Flask the class, so no boot ran it: measured
    2026-11-02, ``create_app("production")`` booted with a one-character
    SECRET_KEY.  Each case refuses in ``create_app`` before any extension
    binds, so none touches a database or the limiter.
    """

    def test_a_short_secret_key_stops_the_production_boot(self, monkeypatch):
        """A one-character SECRET_KEY: ``create_app`` raises, naming it."""
        production_environment(monkeypatch, SECRET_KEY="x")
        with pytest.raises(ValueError, match="SECRET_KEY must be at least"):
            create_app("production")

    def test_a_missing_store_password_stops_the_production_boot(self, monkeypatch):
        """Every other setting valid and no store password: ``create_app`` raises, naming it."""
        production_environment(monkeypatch, VALKEY_PASSWORD=None)
        with pytest.raises(ValueError, match="VALKEY_PASSWORD is not set"):
            create_app("production")

    def test_a_missing_passkey_origin_stops_the_production_boot(self, monkeypatch):
        """Every other setting valid and no origin: ``create_app`` raises, naming it (task#3488).

        The deploy's own boot, entrypoint step 3's ``create_app``, so a
        release whose host files name no origin stops there and
        ``shekel-deploy`` rolls the image back.
        """
        production_environment(monkeypatch, PASSKEY_ORIGIN=None)
        with pytest.raises(ValueError, match="PASSKEY_ORIGIN is not set"):
            create_app("production")

    def test_a_missing_store_password_stops_the_dev_container_boot(self, monkeypatch):
        """The containerized dev app's configuration refuses in ``create_app`` too."""
        production_environment(monkeypatch, VALKEY_PASSWORD=None)
        with pytest.raises(ValueError, match="VALKEY_PASSWORD is not set"):
            create_app("development-container")
