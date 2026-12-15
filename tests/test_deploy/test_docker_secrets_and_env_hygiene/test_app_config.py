"""The app's configuration: ProdConfig refuses the Docker-secret placeholder as its SECRET_KEY, and
DevConfig states its cookie posture (audit findings F-112, F-148).
"""

from __future__ import annotations

import re
from importlib import reload

import pytest

from app import config as config_module

from ._helpers import APP_CONFIG


# ──────────────────────────────────────────────────────────────────
# F-112: DevConfig pragma comment for HTTP-localhost cookie posture
# ──────────────────────────────────────────────────────────────────


class TestProdConfigRejectsDockerSecretPlaceholder:
    """ProdConfig rejects ``replaced_by_docker_secret`` as a SECRET_KEY value.

    Defense-in-depth complement to the entrypoint.sh case statement:
    the entrypoint catches the placeholder before any deploy script
    runs; this Python-side check catches it again at Flask config
    load time.  Both fire at different layers of the boot sequence so
    a regression in either one is caught by the other.
    """

    @pytest.mark.parametrize(
        "placeholder_value",
        [
            # Exact match -- the placeholder set membership branch.
            "replaced_by_docker_secret",
            # Long-enough padding to clear the 32-char length floor;
            # the ``startswith`` branch is what catches it.
            "replaced_by_docker_secret_padded_to_be_long_enough_to_pass_length_check",
        ],
        ids=["exact-match", "padded-long"],
    )
    def test_prodconfig_rejects_docker_secret_placeholder(
        self, placeholder_value: str, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """ProdConfig refuses to load when SECRET_KEY is the documented placeholder.

        Both the exact placeholder and longer ``startswith`` variants
        must surface the ``known placeholder`` error.  Without these
        rejections, an operator on Posture 2 whose docker secret file
        is missing or unreadable would boot under the publicly-known
        placeholder value -- exactly the F-148 weakness Commit C-38
        is closing.
        """
        # ProdConfig reads SECRET_KEY at class-attribute time
        # (BaseConfig.SECRET_KEY = os.getenv(...)) so we must set the
        # env var BEFORE the module reload.  Use monkeypatch so any
        # exception in the test body still rolls the env back.
        monkeypatch.setenv("SECRET_KEY", placeholder_value)
        monkeypatch.setenv("DATABASE_URL", "postgresql://x:x@x:5432/x")
        try:
            reload(config_module)
            with pytest.raises(ValueError, match="known placeholder"):
                config_module.ProdConfig()
        finally:
            # Reload once more after the test so the next test that
            # touches config_module sees the original env-driven
            # class attributes.
            reload(config_module)


class TestDevConfigPragma:
    """``DevConfig`` carries an explicit pragma for its cookie posture.

    The audit-verified gap: DevConfig inherits Flask's defaults for
    ``SESSION_COOKIE_SECURE`` (False), ``SESSION_COOKIE_SAMESITE``
    (None), and ``SESSION_COOKIE_HTTPONLY`` (True), but does not
    document why it diverges from ProdConfig's hardened defaults.  An
    operator skim-reading config.py would see DevConfig as a hole.
    The C-38 pragma makes the rationale explicit so a future reader
    -- or a future audit -- understands the divergence is deliberate.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def config_text(cls) -> str:
        """Return the full app/config.py source as a string."""
        return APP_CONFIG.read_text(encoding="utf-8")

    def test_devconfig_class_has_substantive_docstring(
        self, config_text: str,
    ) -> None:
        """DevConfig's docstring covers the cookie-flag pragma.

        Match the DevConfig class header and isolate its body before
        the next class or end-of-file.  The docstring must mention
        the specific cookie flags that are NOT set, not just a
        generic "dev mode" line.
        """
        # Capture from "class DevConfig" up to the next "class " or
        # end of file.  ``re.DOTALL`` lets ``.`` cross newlines.
        match = re.search(
            r"class DevConfig\(BaseConfig\):(.+?)(?=\nclass |\Z)",
            config_text,
            re.DOTALL,
        )
        assert match is not None, "DevConfig class not found in app/config.py"
        body = match.group(1)
        # Must mention the specific finding ID so a future audit
        # reviewer can match the pragma to the audit catalog.
        assert "F-112" in body, (
            "DevConfig docstring does not reference audit finding F-112; "
            "future audit reviewers cannot match the pragma to the "
            "audit catalog."
        )
        # Must mention the load-bearing cookie flag the pragma is
        # explaining.  ``SESSION_COOKIE_SECURE`` is the flag that
        # would silently break dev if DevConfig adopted ProdConfig's
        # posture, so it is the one that matters most.
        assert "SESSION_COOKIE_SECURE" in body, (
            "DevConfig docstring does not mention SESSION_COOKIE_SECURE; "
            "the pragma is supposed to explain why dev does NOT set "
            "this flag (Flask's default is False; ProdConfig sets True)."
        )
