"""The app's configuration: production refuses the Docker-secret placeholder as its SECRET_KEY, and
development states its cookie posture (audit findings F-112, F-148).
"""

from __future__ import annotations

import ast

import pytest

from app.config import configuration
from tests._configurations import production_environment

from ._helpers import APP_CONFIG


class TestProductionRejectsDockerSecretPlaceholder:
    """Production rejects ``replaced_by_docker_secret`` as a SECRET_KEY value.

    Defense-in-depth complement to the entrypoint.sh case statement:
    the entrypoint catches the placeholder before the server starts;
    this Python-side check catches it again when the configuration is
    built.  Both fire at different layers of the boot sequence so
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
    def test_production_rejects_docker_secret_placeholder(
        self, placeholder_value: str, monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Production refuses to build when SECRET_KEY is the documented placeholder.

        Both the exact placeholder and longer ``startswith`` variants
        must surface the ``known placeholder`` error.  Without these
        rejections, an operator on Posture 2 whose docker secret file
        is missing or unreadable would boot under the publicly-known
        placeholder value -- exactly the F-148 weakness Commit C-38
        is closing.
        """
        production_environment(monkeypatch, SECRET_KEY=placeholder_value)
        with pytest.raises(ValueError, match="known placeholder"):
            configuration("production")


# ──────────────────────────────────────────────────────────────────
# F-112: development's pragma for its HTTP-localhost cookie posture
# ──────────────────────────────────────────────────────────────────


class TestDevelopmentsPragma:
    """Development's configuration carries an explicit pragma for its cookie posture.

    The audit-verified gap: development keeps Flask's defaults for
    ``SESSION_COOKIE_SECURE`` (False), ``SESSION_COOKIE_SAMESITE``
    (None), and ``SESSION_COOKIE_HTTPONLY`` (True), but did not
    document why it diverges from production's hardened settings.  An
    operator skim-reading config.py would see it as a hole.
    The C-38 pragma makes the rationale explicit so a future reader
    -- or a future audit -- understands the divergence is deliberate.
    """

    def test_developments_docstring_covers_the_cookie_flags(self) -> None:
        """The docstring of the function that builds it covers the cookie-flag pragma.

        It must mention the specific cookie flags that are NOT set, not
        just a generic "dev mode" line.
        """
        module = ast.parse(APP_CONFIG.read_text(encoding="utf-8"))
        builders = {
            node.name: node for node in module.body if isinstance(node, ast.FunctionDef)
        }
        pragma = ast.get_docstring(builders["_development"])
        # Must mention the specific finding ID so a future audit
        # reviewer can match the pragma to the audit catalog.
        assert "F-112" in pragma, (
            "development's docstring does not reference audit finding F-112; "
            "future audit reviewers cannot match the pragma to the "
            "audit catalog."
        )
        # Must mention the load-bearing cookie flag the pragma is
        # explaining.  ``SESSION_COOKIE_SECURE`` is the flag that
        # would silently break dev if development adopted production's
        # posture, so it is the one that matters most.
        assert "SESSION_COOKIE_SECURE" in pragma, (
            "development's docstring does not mention SESSION_COOKIE_SECURE; "
            "the pragma is supposed to explain why dev does NOT set "
            "this flag (Flask's default is False; production sets True)."
        )
