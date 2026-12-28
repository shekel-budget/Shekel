"""Configuration tests: the rate limiter's settings, and the store each configuration names and
logs in to.
"""

import pytest

from app import create_app
from app.config import CONFIGURATION_NAMES, configuration
from tests._configurations import STORE_PASSWORD, production_environment

from ._helpers import _STORE_SOCKET, built, in_every_configuration


class TestRateLimitConfig:
    """Tests for Flask-Limiter's settings in every configuration.

    Closes audit finding F-034 (in-memory backend drift across Gunicorn
    workers).  See remediation Commit C-06 for the per-environment
    storage strategy and the developer's fail-closed Phase D-12 choice.
    """

    @pytest.mark.parametrize("name", ["development", "testing", "deploy"])
    def test_the_configs_with_no_valkey_store_counters_in_memory(self, monkeypatch, name):
        """The store is memory:// where no Valkey runs beside the process.

        So host ``flask run``, the suite and the deploy need no Valkey; the
        configurations beside Valkey name its socket instead
        (ruling#2633).
        """
        assert built(monkeypatch, name)["RATELIMIT_STORAGE_URI"] == "memory://"

    def test_no_environment_variable_moves_the_store(self, monkeypatch):
        """RATELIMIT_STORAGE_URI in the environment changes no configuration.

        ruling#2633: the deployment fixes where the store is, so the
        app names it in code and reads no setting for it.  Each
        configuration is built under the variable, and each still names
        its own store.
        """
        production_environment(
            monkeypatch, RATELIMIT_STORAGE_URI="valkey://elsewhere:6379/0",
        )
        stores = {
            name: configuration(name)["RATELIMIT_STORAGE_URI"]
            for name in CONFIGURATION_NAMES
        }
        assert stores == {
            "development": "memory://",
            "testing": "memory://",
            "deploy": "memory://",
            "development-container": _STORE_SOCKET,
            "production": _STORE_SOCKET,
        }

    @in_every_configuration
    def test_default_limits_string(self, monkeypatch, name):
        """Every configuration sets a per-IP ceiling for un-decorated routes.

        Format must be a Flask-Limiter limit string (semicolon-separated
        ``<count> per <window>`` clauses).  Verifies the ceiling closes
        the gap audit finding F-034 documents (4 of ~93 mutating routes
        were rate-limited; the ceiling now applies to the rest).
        """
        assert built(monkeypatch, name)["RATELIMIT_DEFAULT"] == "200 per hour;30 per minute"

    @in_every_configuration
    def test_fail_closed_flags(self, monkeypatch, name):
        """Every configuration enforces the developer's fail-closed posture.

        Both flags must be False so that a storage outage surfaces as a
        request error (eventually 500) rather than silently degrading
        to per-worker memory counts (which would re-introduce F-034
        drift mid-flight).  See
        shekel-audits/security-2026-04-15/remediation-plan.md Phase D-12.
        """
        config = built(monkeypatch, name)
        assert config["RATELIMIT_IN_MEMORY_FALLBACK_ENABLED"] is False
        assert config["RATELIMIT_SWALLOW_ERRORS"] is False

    @in_every_configuration
    def test_moving_window_strategy(self, monkeypatch, name):
        """Every configuration uses moving-window rate limiting.

        Flask-Limiter's default ``fixed-window`` strategy lets an
        attacker double the effective limit by straddling the window
        boundary (e.g. 5 hits at 14:59:59 plus 5 hits at 15:00:01 in a
        "5 per 15 minutes" rule).  The moving-window strategy keeps a
        sliding count and prevents that doubling.
        """
        assert built(monkeypatch, name)["RATELIMIT_STRATEGY"] == "moving-window"

    @in_every_configuration
    def test_headers_enabled(self, monkeypatch, name):
        """Every configuration opts in to X-RateLimit-* response headers.

        Without these headers a front-end retry library or operator
        diagnostic has to inspect Valkey directly to learn current
        consumption.  Enabling them costs nothing on the hot path.
        """
        assert built(monkeypatch, name)["RATELIMIT_HEADERS_ENABLED"] is True

    def test_development_stays_in_memory_given_a_password(self, monkeypatch):
        """Host ``flask run`` (development) is in memory even with a password.

        ruling#2619: host ``flask run`` cannot reach dev's Valkey,
        which listens only on a socket in a volume.  ruling#2651: the
        containerized dev app has a configuration of its own, so a store
        password in the host's environment switches nothing here.
        """
        config = built(monkeypatch, "development", VALKEY_PASSWORD=STORE_PASSWORD)
        assert config["RATELIMIT_STORAGE_URI"] == "memory://"
        assert "RATELIMIT_STORAGE_OPTIONS" not in config

    def test_the_suite_disables_rate_limiting(self):
        """The suite's configuration sets RATELIMIT_ENABLED=False.

        The vast majority of tests must not trip rate limits as a
        side effect of issuing many requests in quick succession.
        Tests that need rate limiting on (test_errors.py 429 tests,
        test_auth/ lockout tests) re-enable it
        temporarily on a fresh app instance.
        """
        assert configuration("testing")["RATELIMIT_ENABLED"] is False

    @pytest.mark.parametrize("name", ["development-container", "production"])
    def test_the_configs_beside_valkey_name_its_socket(self, monkeypatch, name):
        """The store's address, in code: Valkey's socket file.

        The socket ``deploy/valkey/start.sh`` makes in the volume the app
        mounts at /run/valkey (ruling#2612), and a scheme that makes
        limits use the valkey client, the one the lock holds (ruling
        R-BAL298), over a socket file.
        """
        assert built(monkeypatch, name)["RATELIMIT_STORAGE_URI"] == _STORE_SOCKET

    @pytest.mark.parametrize("given", [None, ""])
    def test_the_dev_container_refuses_to_build_without_the_password(
        self, monkeypatch, given
    ):
        """The containerized dev app refuses to boot without the store's password.

        ruling#2651: it needs the store as production does, so a
        missing or empty password stops it by name rather than leaving
        every rate-limited request to fail on a store it cannot log in to.
        """
        production_environment(monkeypatch, VALKEY_PASSWORD=given)
        with pytest.raises(ValueError, match="VALKEY_PASSWORD is not set"):
            configuration("development-container")

    def test_the_dev_container_logs_in_as_shekel_with_the_password(
        self, monkeypatch
    ):
        """Its store options: the ``shekel`` ACL user and the password read.

        The password rides as a storage option beside the address, never
        inside it, so no character it holds can change what the address
        names (task#2586's review finding 7).
        """
        config = built(
            monkeypatch, "development-container", VALKEY_PASSWORD="p/a?s#s@w:o%rd",
        )
        assert config["RATELIMIT_STORAGE_OPTIONS"] == {
            "username": "shekel", "password": "p/a?s#s@w:o%rd",
        }
        assert config["RATELIMIT_STORAGE_URI"] == _STORE_SOCKET

    @pytest.mark.parametrize("given", [None, ""])
    def test_production_refuses_to_build_without_the_password(
        self, monkeypatch, given
    ):
        """Production refuses a missing or empty store password by name.

        ruling#2633: with the limiter fail-closed, an app that could
        not log in to its store would fail every rate-limited request
        while the boot and /health passed.  Every other setting is valid,
        the passkey origin included (task#3488), so the refusal is the
        password's.
        """
        production_environment(monkeypatch, VALKEY_PASSWORD=given)
        with pytest.raises(ValueError, match="VALKEY_PASSWORD is not set"):
            configuration("production")

    def test_production_logs_in_as_shekel_with_the_password(self, monkeypatch):
        """The control for the refusals above: a password is accepted and carried."""
        config = built(monkeypatch, "production")
        assert config["RATELIMIT_STORAGE_OPTIONS"] == {
            "username": "shekel", "password": STORE_PASSWORD,
        }

    @pytest.mark.parametrize(("missing_too", "named"), [
        ({"SECRET_KEY": ""}, "SECRET_KEY is required"),
        ({"DATABASE_URL": None}, "DATABASE_URL"),
    ])
    def test_production_checks_the_password_after_its_other_settings(
        self, monkeypatch, missing_too, named
    ):
        """SECRET_KEY and DATABASE_URL are named before the store's password.

        An operator misconfiguring several settings sees the
        higher-severity error first; locking the order here stops a
        refactor from swapping them.
        """
        production_environment(monkeypatch, VALKEY_PASSWORD=None, **missing_too)
        with pytest.raises(ValueError, match=named):
            configuration("production")

    def test_the_options_reach_flask_config(self, monkeypatch):
        """``create_app`` hands Flask every setting of the configuration it builds.

        So the store's login reaches ``app.config``, where Flask-Limiter reads
        it.  No reference row is read, so nothing here connects anywhere.
        """
        production_environment(monkeypatch)

        config = create_app("development-container", init_ref_cache=False).config

        assert config["RATELIMIT_STORAGE_URI"] == _STORE_SOCKET
        assert config["RATELIMIT_STORAGE_OPTIONS"] == {
            "username": "shekel", "password": STORE_PASSWORD,
        }
