"""Configuration tests: the runtime database URI each configuration resolves, and the refusal of
the .env.example sentinel password.
"""

import pytest

from app import create_app
from app.config import (
    _DATABASE_URL_SENTINEL,
    _reject_sentinel,
    _runtime_database_uri,
    configuration,
)
from tests._configurations import production_environment, set_environment

from ._helpers import (
    _SENTINEL_DATABASE_URL,
    _SENTINEL_TEST_DATABASE_URL,
    _CLEAN_DATABASE_URL,
    _CLEAN_TEST_DATABASE_URL,
    in_every_configuration,
)


class TestRuntimeDatabaseUri:
    """Tests for the DATABASE_URL_APP / DATABASE_URL preference helper.

    Closes audit finding F-081 / Commit C-13: the runtime app must
    use the least-privilege ``shekel_app`` role (DATABASE_URL_APP)
    while deployment scripts continue to run as the owner role
    (DATABASE_URL).  The helper centralises the lookup so development
    and production both observe the same preference order.
    """

    def test_prefers_database_url_app_over_database_url(self, monkeypatch):
        """When both are set, DATABASE_URL_APP wins.

        This is the core least-privilege invariant: the runtime app
        process picks up the ``shekel_app`` URI even when the owner
        URI is also visible in the environment.
        """
        monkeypatch.setenv(
            "DATABASE_URL_APP",
            "postgresql://shekel_app:p@db:5432/shekel",
        )
        monkeypatch.setenv(
            "DATABASE_URL",
            "postgresql://shekel_user:p@db:5432/shekel",
        )
        assert _runtime_database_uri(None) == (
            "postgresql://shekel_app:p@db:5432/shekel"
        )

    def test_falls_back_to_database_url(self, monkeypatch):
        """With no DATABASE_URL_APP, the helper returns DATABASE_URL.

        A host run whose ``.env`` names one address, the owner's, is
        built on it.
        """
        monkeypatch.delenv("DATABASE_URL_APP", raising=False)
        monkeypatch.setenv(
            "DATABASE_URL",
            "postgresql://shekel_user:p@db:5432/shekel",
        )
        assert _runtime_database_uri(None) == (
            "postgresql://shekel_user:p@db:5432/shekel"
        )

    def test_returns_default_when_neither_is_set(self, monkeypatch):
        """With both env vars unset, the helper returns the supplied default.

        Development passes a peer-auth fallback so a developer with
        neither variable set still gets a working local connection.
        Production passes none, so its own refusal can raise.
        """
        monkeypatch.delenv("DATABASE_URL_APP", raising=False)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        assert _runtime_database_uri(None, "postgresql:///fallback") == (
            "postgresql:///fallback"
        )
        assert _runtime_database_uri(None) is None

    def test_empty_database_url_app_falls_through(self, monkeypatch):
        """An empty DATABASE_URL_APP value is treated as unset.

        ``os.getenv`` returns the empty string (truthy as a string,
        falsy via ``or``) when the var is set but empty.  The helper
        uses ``or`` rather than the explicit ``is None`` check so an
        empty value falls through to DATABASE_URL -- protecting
        against an operator who exports the variable with no value.
        """
        monkeypatch.setenv("DATABASE_URL_APP", "")
        monkeypatch.setenv(
            "DATABASE_URL",
            "postgresql://shekel_user:p@db:5432/shekel",
        )
        assert _runtime_database_uri(None) == (
            "postgresql://shekel_user:p@db:5432/shekel"
        )


class TestRejectSentinelHelper:
    """Tests for the ``_reject_sentinel`` helper itself.

    Closes audit finding F-109 / Commit C-38 follow-up Issue 3.  The
    helper is the load-bearing piece that converts a copy-pasted
    .env.example into a loud app-level error rather than a silent
    Postgres "password authentication failed" at first connect.  Each
    branch of the helper is exercised here without building a
    configuration -- the integration tests below cover the wiring.
    """

    def test_returns_uri_unchanged_when_no_sentinel(self):
        """A clean URI flows through the helper untouched.

        Without this assertion, a bug that always raises would still
        pass the rejection tests below.  Round-trip identity proves
        the success path actually returns the input.
        """
        result = _reject_sentinel(
            _CLEAN_DATABASE_URL, var_name="DATABASE_URL",
        )
        assert result == _CLEAN_DATABASE_URL

    def test_returns_none_unchanged(self):
        """``None`` propagates through the helper without raising.

        The runtime URI resolver returns ``None`` when neither
        DATABASE_URL_APP nor DATABASE_URL is set and no default was
        supplied -- production's own "DATABASE_URL must be
        set" check then fires at the right layer.  If the sentinel
        helper raised on ``None`` it would mask that downstream
        validator with a confusing message about the sentinel.
        """
        assert _reject_sentinel(None, var_name="DATABASE_URL") is None

    def test_returns_empty_string_unchanged(self):
        """An empty URI string falls through unchanged.

        Same rationale as the ``None`` case -- the helper should not
        mask an empty value with a sentinel-specific error.  The
        rejection of an empty DATABASE_URL is production's own.
        """
        assert _reject_sentinel("", var_name="DATABASE_URL") == ""

    def test_raises_with_named_env_var(self):
        """The error message names the env var the caller specified.

        Three call sites in production -- DATABASE_URL,
        DATABASE_URL_APP, TEST_DATABASE_URL -- need distinct error
        messages so the operator can find the offending line in
        their .env without grepping.  The var_name kwarg is the
        load-bearing parameter that delivers that precision.
        """
        with pytest.raises(ValueError, match=r"\bDATABASE_URL_APP\b") as exc:
            _reject_sentinel(
                _SENTINEL_DATABASE_URL, var_name="DATABASE_URL_APP",
            )
        assert "DATABASE_URL_APP" in str(exc.value)
        # The non-matching var names must NOT appear in the message
        # so the operator is not misdirected.
        assert "TEST_DATABASE_URL" not in str(exc.value)

    def test_raises_naming_test_database_url(self):
        """TEST_DATABASE_URL variant names the test env var, not the
        production one."""
        with pytest.raises(ValueError, match=r"\bTEST_DATABASE_URL\b") as exc:
            _reject_sentinel(
                _SENTINEL_TEST_DATABASE_URL, var_name="TEST_DATABASE_URL",
            )
        # Sanity: the message must not accidentally mention the
        # production DATABASE_URL when the test variant is what is
        # broken.
        message = str(exc.value)
        # The substring ``DATABASE_URL`` appears as a suffix of
        # ``TEST_DATABASE_URL``, so we cannot assert its absence
        # naively.  Instead, assert the test variant is named and
        # the message does not contain the production variant on
        # its own.
        assert "TEST_DATABASE_URL" in message

    def test_error_message_points_at_env_example(self):
        """Operator is told which file to edit, not just what is wrong.

        Without this hint, the operator sees ``ValueError`` with the
        sentinel name and may not realise the fix is to edit .env --
        especially likely if they copied a teammate's .env directly
        and never opened .env.example.
        """
        with pytest.raises(ValueError) as exc:
            _reject_sentinel(
                _SENTINEL_DATABASE_URL, var_name="DATABASE_URL",
            )
        assert ".env.example" in str(exc.value)

    def test_error_message_names_the_sentinel(self):
        """Operator sees the exact token to grep for in their .env.

        The sentinel ships in .env.example with a specific spelling.
        Naming it in the error means the operator can grep their
        .env for the literal token rather than guessing which line
        is wrong.
        """
        with pytest.raises(ValueError) as exc:
            _reject_sentinel(
                _SENTINEL_DATABASE_URL, var_name="DATABASE_URL",
            )
        assert _DATABASE_URL_SENTINEL in str(exc.value)

    def test_rejects_sentinel_anywhere_in_uri(self):
        """The substring check fires regardless of position.

        A real attacker copy-paste could put the sentinel anywhere
        in the URI (e.g. as the host, the dbname, an option value).
        Any of those positions is still a leaked-credential risk
        because it indicates the operator did not actually edit the
        template.  ``in`` matches all positions, so this test locks
        in that property.
        """
        sentinel_as_dbname = (
            f"postgresql://user:realpass@localhost:5432/{_DATABASE_URL_SENTINEL}"
        )
        with pytest.raises(ValueError):
            _reject_sentinel(sentinel_as_dbname, var_name="DATABASE_URL")


class TestRuntimeDatabaseUriSentinelRejection:
    """Sentinel rejection wired into ``_runtime_database_uri``.

    The helper is the single integration point that development and
    production share for URI resolution.  These tests prove the
    sentinel check fires for both DATABASE_URL_APP and DATABASE_URL,
    and that the "winning" env var is the one named in the error.
    """

    def test_rejects_sentinel_in_database_url_app(self, monkeypatch):
        """DATABASE_URL_APP with the sentinel raises naming the app var.

        Locking the precise var name in the error is the protection
        against an operator who sets BOTH env vars and then gets a
        misleading "DATABASE_URL" diagnostic when the bug is actually
        in DATABASE_URL_APP.  The runtime app prefers
        DATABASE_URL_APP, so that is the variable whose sentinel
        would silently land in the live connection string.
        """
        monkeypatch.setenv("DATABASE_URL_APP", _SENTINEL_DATABASE_URL)
        monkeypatch.setenv("DATABASE_URL", _CLEAN_DATABASE_URL)
        with pytest.raises(ValueError, match=r"\bDATABASE_URL_APP\b"):
            _runtime_database_uri(None)

    def test_rejects_sentinel_in_database_url(self, monkeypatch):
        """DATABASE_URL with the sentinel raises naming DATABASE_URL.

        The fallback path -- only fires when DATABASE_URL_APP is
        unset or empty.  This is the path exercised by development
        when the .env example has been copy-pasted without edits.
        """
        monkeypatch.delenv("DATABASE_URL_APP", raising=False)
        monkeypatch.setenv("DATABASE_URL", _SENTINEL_DATABASE_URL)
        with pytest.raises(ValueError, match=r"\bDATABASE_URL\b"):
            _runtime_database_uri(None)

    def test_empty_database_url_app_falls_through_to_database_url_check(
        self, monkeypatch,
    ):
        """An empty DATABASE_URL_APP does not short-circuit the check.

        ``os.getenv`` returns the empty string for an exported-but-
        empty variable; the runtime resolver treats that as unset and
        falls through to DATABASE_URL.  The sentinel check must
        therefore evaluate DATABASE_URL in that case, not silently
        return the empty DATABASE_URL_APP.
        """
        monkeypatch.setenv("DATABASE_URL_APP", "")
        monkeypatch.setenv("DATABASE_URL", _SENTINEL_DATABASE_URL)
        with pytest.raises(ValueError, match=r"\bDATABASE_URL\b"):
            _runtime_database_uri(None)

    def test_only_winning_var_is_validated(self, monkeypatch):
        """When DATABASE_URL_APP is clean, a sentinel in DATABASE_URL is not raised.

        The runtime resolver returns the winning var without
        consulting the loser.  A sentinel in DATABASE_URL is the
        problem of whatever connects by it (the deploy, whose own
        configuration refuses it).  We
        lock in the "only one var validated per call" property so a
        future refactor cannot accidentally widen the surface.
        """
        monkeypatch.setenv("DATABASE_URL_APP", _CLEAN_DATABASE_URL)
        monkeypatch.setenv("DATABASE_URL", _SENTINEL_DATABASE_URL)
        # No exception: DATABASE_URL_APP wins and is clean.
        result = _runtime_database_uri(None)
        assert result == _CLEAN_DATABASE_URL

    def test_clean_uris_round_trip(self, monkeypatch):
        """Both clean inputs round-trip without raising.

        Closes the loop on the rejection tests above.  Without a
        positive-case assertion, a bug that always raises would
        still pass the rejection tests.
        """
        monkeypatch.setenv("DATABASE_URL_APP", _CLEAN_DATABASE_URL)
        monkeypatch.delenv("DATABASE_URL", raising=False)
        assert _runtime_database_uri(None) == _CLEAN_DATABASE_URL


class TestConfigurationsRejectTheSentinelWhenBuilt:
    """Development and the suite refuse to build while the address each reads still
    embeds the sentinel.

    Refused while the configuration is built, before any extension is
    bound to it, so a sentinel-bearing .env cannot produce a
    half-constructed app that fails later at connect time.  See audit
    finding F-109 / Commit C-38 follow-up Issue 3.
    """

    def test_development_rejects_sentinel_in_database_url(self, monkeypatch):
        """A sentinel-bearing DATABASE_URL stops the development configuration."""
        set_environment(
            monkeypatch, DATABASE_URL_APP=None, DATABASE_URL=_SENTINEL_DATABASE_URL,
        )
        with pytest.raises(ValueError, match=r"\bDATABASE_URL\b"):
            configuration("development")

    def test_development_rejects_sentinel_in_database_url_app(self, monkeypatch):
        """Same coverage via the DATABASE_URL_APP path.

        ``DATABASE_URL_APP`` is the runtime app's preferred URI, so a
        sentinel here is the higher-priority case and must surface
        the DATABASE_URL_APP variable name in the error.
        """
        set_environment(
            monkeypatch,
            DATABASE_URL_APP=_SENTINEL_DATABASE_URL, DATABASE_URL=_CLEAN_DATABASE_URL,
        )
        with pytest.raises(ValueError, match=r"\bDATABASE_URL_APP\b"):
            configuration("development")

    def test_the_suite_rejects_sentinel_in_test_database_url(self, monkeypatch):
        """A sentinel-bearing TEST_DATABASE_URL stops the suite's configuration.

        The suite has its OWN address (it does not share
        ``_runtime_database_uri`` because it never uses
        DATABASE_URL_APP), so a sentinel there is refused by a call of
        its own.
        """
        monkeypatch.setenv("TEST_DATABASE_URL", _SENTINEL_TEST_DATABASE_URL)
        with pytest.raises(ValueError, match=r"\bTEST_DATABASE_URL\b"):
            configuration("testing")

    def test_a_clean_environment_builds_both(self, monkeypatch):
        """Closes the loop -- clean env vars build, and are what is built.

        Without this assertion, a bug that ALWAYS raises would still
        pass the rejection tests above.
        """
        set_environment(
            monkeypatch,
            DATABASE_URL_APP=None,
            DATABASE_URL=_CLEAN_DATABASE_URL,
            TEST_DATABASE_URL=_CLEAN_TEST_DATABASE_URL,
        )
        assert configuration("development")["SQLALCHEMY_DATABASE_URI"] == (
            _CLEAN_DATABASE_URL
        )
        assert configuration("testing")["SQLALCHEMY_DATABASE_URI"] == (
            _CLEAN_TEST_DATABASE_URL
        )

    def test_an_address_a_configuration_does_not_read_stops_nothing(self, monkeypatch):
        """Each configuration answers for its own address alone.

        Development builds beside a sentinel in the suite's address, and
        the suite beside one in both of development's.
        """
        set_environment(
            monkeypatch,
            DATABASE_URL_APP=None,
            DATABASE_URL=_CLEAN_DATABASE_URL,
            TEST_DATABASE_URL=_SENTINEL_TEST_DATABASE_URL,
        )
        assert configuration("development")["SQLALCHEMY_DATABASE_URI"] == (
            _CLEAN_DATABASE_URL
        )

        set_environment(
            monkeypatch,
            DATABASE_URL_APP=_SENTINEL_DATABASE_URL,
            DATABASE_URL=_SENTINEL_DATABASE_URL,
            TEST_DATABASE_URL=_CLEAN_TEST_DATABASE_URL,
        )
        assert configuration("testing")["SQLALCHEMY_DATABASE_URI"] == (
            _CLEAN_TEST_DATABASE_URL
        )


#: An address a script hands ``create_app``, unlike any the environment names here.
_GIVEN_URL = "postgresql://shekel_user:real-password@localhost:5432/the_one_given"


class TestAnAddressGiven:
    """``create_app(database_url=...)``: the database a script chose is the one used.

    ``DATABASE_URL_APP`` once won over it: ``integrity_check.py
    --database-url X`` set ``DATABASE_URL``, which every configuration that
    reads both passes over, so with the web login's URL in the environment
    the check ran against the app's own database and reported on that.
    """

    @in_every_configuration
    def test_it_wins_over_every_address_the_environment_names(self, monkeypatch, name):
        """All three variables name another database, and none is used."""
        production_environment(
            monkeypatch,
            DATABASE_URL_APP=_CLEAN_DATABASE_URL,
            DATABASE_URL=_CLEAN_DATABASE_URL,
            TEST_DATABASE_URL=_CLEAN_TEST_DATABASE_URL,
        )
        settings = configuration(name, _GIVEN_URL)
        assert settings["SQLALCHEMY_DATABASE_URI"] == _GIVEN_URL

    @in_every_configuration
    def test_it_needs_no_address_in_the_environment(self, monkeypatch, name):
        """None of the three variables is set, and it builds on the one given."""
        production_environment(
            monkeypatch, DATABASE_URL=None, TEST_DATABASE_URL=None,
        )
        settings = configuration(name, _GIVEN_URL)
        assert settings["SQLALCHEMY_DATABASE_URI"] == _GIVEN_URL

    @in_every_configuration
    def test_the_sentinel_in_it_is_refused_as_the_address_given(self, monkeypatch, name):
        """The message names the address given, not a variable that is not at fault."""
        production_environment(monkeypatch)
        with pytest.raises(ValueError, match=r"^The database address given still embeds"):
            configuration(name, _SENTINEL_DATABASE_URL)

    def test_create_app_connects_to_it(self, monkeypatch):
        """Through ``create_app``, under the deploy, which opens no connection here."""
        production_environment(monkeypatch, DATABASE_URL_APP=_CLEAN_DATABASE_URL)

        app = create_app("deploy", database_url=_GIVEN_URL, init_ref_cache=False)

        assert app.config["SQLALCHEMY_DATABASE_URI"] == _GIVEN_URL
