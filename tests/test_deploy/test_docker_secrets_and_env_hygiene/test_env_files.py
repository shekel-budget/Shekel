"""The env files hold no working secret: .env.dev is gone and ignored, and .env.example's password
and connection URIs are empty placeholders (audit findings F-108, F-109).
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

import pytest

from ._helpers import ENV_EXAMPLE, ENV_DEV, GITIGNORE, ENV_EXAMPLE_DB_URL_SENTINEL


# ──────────────────────────────────────────────────────────────────
# F-108: .env.dev removed from the branch
# ──────────────────────────────────────────────────────────────────


class TestEnvDevRemoved:
    """``.env.dev`` is gone from the working tree and gitignored.

    The audit verified that ``.env.dev:1`` referenced
    ``FLASK_APP=src/flask_app/app.py`` -- a path that has never existed
    in this repo.  The C-38 fix deletes the file outright and adds a
    ``.gitignore`` entry so an operator who recreates a local
    ``.env.dev`` for any reason cannot accidentally commit it.
    """

    def test_env_dev_file_does_not_exist(self) -> None:
        """``.env.dev`` is absent from the working tree."""
        assert not ENV_DEV.exists(), (
            f".env.dev still present at {ENV_DEV}; the F-108 cleanup did not "
            "complete (the file referenced a nonexistent FLASK_APP path "
            "and is documented for deletion in remediation Commit C-38)."
        )

    def test_gitignore_covers_env_dev(self) -> None:
        """``.gitignore`` lists ``.env.dev`` so a recreated copy stays untracked."""
        text = GITIGNORE.read_text(encoding="utf-8")
        # We require an exact entry on a line by itself rather than a
        # broader glob match -- the audit's ask is the literal
        # ``.env.dev`` filename.  ``re.MULTILINE`` so ``^`` matches the
        # start of any line.
        assert re.search(r"^\.env\.dev\s*$", text, re.MULTILINE), (
            ".gitignore does not list ``.env.dev`` on its own line; "
            "an operator recreating a local .env.dev (e.g. for a test "
            "Flask entrypoint) could accidentally commit it (F-108)."
        )


# ──────────────────────────────────────────────────────────────────
# F-109: .env.example sanitized of the functional dev password
# ──────────────────────────────────────────────────────────────────


class TestEnvExampleSanitized:
    """``.env.example`` ships an empty ``POSTGRES_PASSWORD`` placeholder."""

    @pytest.fixture(scope="class")
    @classmethod
    def env_example_text(cls) -> str:
        """Return the full .env.example source as a string."""
        return ENV_EXAMPLE.read_text(encoding="utf-8")

    def test_postgres_password_field_is_empty(self, env_example_text: str) -> None:
        """``POSTGRES_PASSWORD=`` is empty by default in .env.example.

        Asserts on a line-anchored exact match.  A regression to
        ``POSTGRES_PASSWORD=shekel_pass`` (or any other non-empty
        functional default) would re-introduce the F-109 finding: a
        copy-paste of .env.example would carry a working dev password
        into a production environment.  The base
        ``docker-compose.yml`` then reuses that password in
        DATABASE_URL, so the audit treats it as a leaked credential
        even though the file is committed as a template.
        """
        # Match the exact assignment with nothing after the ``=``
        # except optional whitespace.  This catches both the original
        # ``POSTGRES_PASSWORD=shekel_pass`` regression AND a sneakier
        # ``POSTGRES_PASSWORD= `` (trailing space) form that bash
        # would still treat as empty but a copy-paste would not.
        assert re.search(
            r"^POSTGRES_PASSWORD=\s*$",
            env_example_text,
            re.MULTILINE,
        ), (
            ".env.example does not ship POSTGRES_PASSWORD with an "
            "empty value; F-109 regression -- the file would carry a "
            "functional dev password into production for any operator "
            "who copies it verbatim to .env."
        )

    def test_postgres_password_section_documents_generation(
        self, env_example_text: str,
    ) -> None:
        """The POSTGRES_PASSWORD section explains how to generate a value.

        Without an inline generation command the operator falls back
        to whatever they had in their previous .env, which on a fresh
        checkout means they invent a weak default (``password123``).
        The C-34 SECRET_KEY block established the precedent that
        every required secret in this file ships its own generation
        command; this test enforces that POSTGRES_PASSWORD now
        follows the same pattern.
        """
        # Find the POSTGRES_PASSWORD assignment and read backwards
        # through the comment block above it.  Comment lines are
        # ``#`` prefixed and immediately precede the assignment.
        match = re.search(
            r"((?:^#[^\n]*\n)+)^POSTGRES_PASSWORD=\s*$",
            env_example_text,
            re.MULTILINE,
        )
        assert match is not None, (
            ".env.example POSTGRES_PASSWORD assignment is not preceded "
            "by a comment block; the operator has no inline guidance "
            "for generating a value."
        )
        comment_block = match.group(1)
        # The recommended generation commands in the docs/runbook are
        # ``secrets.token_urlsafe(32)`` and ``openssl rand``.  We
        # accept either being mentioned -- the assertion is that SOME
        # generation hint exists, not which.
        assert "token_urlsafe" in comment_block or "openssl rand" in comment_block, (
            ".env.example POSTGRES_PASSWORD comment block lists no "
            "generation command; an operator copying the template "
            "would fall back to inventing a weak default."
        )

    def test_postgres_password_block_references_docker_secrets_path(
        self, env_example_text: str,
    ) -> None:
        """The POSTGRES_PASSWORD block points operators at Docker secrets.

        Defense-in-depth note: even if an operator forgets to read
        the runbook, the .env.example block tells them about the
        file-backed posture so they can opt in.
        """
        match = re.search(
            r"((?:^#[^\n]*\n)+)^POSTGRES_PASSWORD=\s*$",
            env_example_text,
            re.MULTILINE,
        )
        assert match is not None
        comment_block = match.group(1)
        # The docker-secrets escape hatch must be discoverable from
        # the .env.example comment block -- not just from the runbook.
        assert "docker secret" in comment_block.lower() or (
            "/opt/docker/shekel/secrets" in comment_block
            and "F-148" in comment_block
        ), (
            ".env.example POSTGRES_PASSWORD comment block does not "
            "mention the Docker secrets opt-in (audit finding F-148 / "
            "Commit C-38).  Operators who read only this file will "
            "not discover the file-backed posture."
        )


# ──────────────────────────────────────────────────────────────────
# F-109 (URI form): .env.example DATABASE_URL templates use a sentinel
# ──────────────────────────────────────────────────────────────────


class TestEnvExampleUriTemplatesSanitized:
    """``.env.example`` no longer embeds ``shekel_pass`` in connection URIs.

    The standalone ``POSTGRES_PASSWORD=`` line was sanitised in C-38
    (covered by ``TestEnvExampleSanitized`` above).  The DATABASE_URL
    template that EMBEDS the same password inside a connection URI is
    the second F-109 surface, closed by the C-38 follow-up Issue 3
    work documented in
    ``shekel-audits/security-2026-04-15/c-38-followups.md``.
    ``TEST_DATABASE_URL`` was the other one until ``balance:X-br-4``
    deleted the line entirely; the first test below holds it deleted.

    These tests assert the URI lines never contain the historical
    ``shekel_pass`` default and always contain the sentinel token
    that ``app/config.py:_reject_sentinel`` rejects at load time.
    The two together form a closed feedback loop: an operator who
    edits the URI in .env to a real password keeps the application
    running; an operator who copies .env.example verbatim is caught
    at config load time with a clear app-level error.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def env_example_text(cls) -> str:
        """Return the full .env.example source as a string."""
        return ENV_EXAMPLE.read_text(encoding="utf-8")

    def test_no_test_database_url_template_exists(
        self, env_example_text: str,
    ) -> None:
        """``TEST_DATABASE_URL`` is absent, which is stronger than sanitised.

        It used to be the second URI template swept below, pointing at the
        long-lived ``shekel-dev-test-db`` container on port 5433.
        ``balance:X-br-4`` deleted that container: ``./scripts/test.sh`` starts
        a throwaway cluster per run and EXPORTS this variable at its unix
        socket, so a value in ``.env`` would be overwritten on every run and
        could only mislead.  A template that does not exist cannot be copied
        unsubstituted, so this asserts the absence rather than the sentinel --
        and it fails if anyone reintroduces a test DSN here, which is the
        regression worth catching.
        """
        match = re.search(
            r"^TEST_DATABASE_URL=([^\n]*)$",
            env_example_text,
            re.MULTILINE,
        )

        assert match is None, (
            ".env.example defines TEST_DATABASE_URL again, as "
            f"{match.group(1)!r}. The test runner exports this variable "
            "itself, naming the private cluster's unix socket, so a value "
            "here is dead at best and a credential template nobody sweeps "
            "at worst. Delete the line."
        )

    @pytest.mark.parametrize(
        "var_name",
        ["DATABASE_URL"],
    )
    def test_uri_template_does_not_embed_shekel_pass(
        self, env_example_text: str, var_name: str,
    ) -> None:
        """The URI line for ``var_name`` does not contain ``shekel_pass``.

        Anchored on the start-of-line ``<var_name>=`` assignment so
        the assertion targets the URI template specifically and does
        not also reject the historical reference in the comment
        block above (audit trail context is acceptable in comments;
        a functional credential in the assignment is not).
        """
        # Match the assignment line up to end-of-line.  The pattern
        # then asserts ``shekel_pass`` is NOT present anywhere in
        # the captured assignment.
        match = re.search(
            rf"^{var_name}=([^\n]*)$",
            env_example_text,
            re.MULTILINE,
        )
        assert match is not None, (
            f".env.example does not define ``{var_name}=`` on a line "
            "by itself; the template URI documenting password-auth is "
            "missing entirely.  An operator with no example to copy "
            "would invent one and likely embed a weak default."
        )
        assignment = match.group(1)
        assert "shekel_pass" not in assignment, (
            f".env.example ``{var_name}`` URI still embeds "
            "``shekel_pass`` (audit finding F-109 / Commit C-38 "
            "follow-up Issue 3 regression).  The URI must use the "
            f"sentinel token ``{ENV_EXAMPLE_DB_URL_SENTINEL}`` so "
            "app/config.py:_reject_sentinel fires when an operator "
            "copies the template without substituting a real password."
        )

    @pytest.mark.parametrize(
        "var_name",
        ["DATABASE_URL"],
    )
    def test_uri_template_carries_sentinel(
        self, env_example_text: str, var_name: str,
    ) -> None:
        """The URI line for ``var_name`` carries the sentinel token.

        Without the sentinel, the C-38 follow-up rejection helper
        has nothing to match against -- an operator who copies the
        template would silently authenticate against whatever
        password they happen to have in their dev database.  The
        sentinel is the load-bearing piece that makes the
        unsubstituted-template failure mode loud rather than silent.
        """
        match = re.search(
            rf"^{var_name}=([^\n]*)$",
            env_example_text,
            re.MULTILINE,
        )
        assert match is not None
        assignment = match.group(1)
        assert ENV_EXAMPLE_DB_URL_SENTINEL in assignment, (
            f".env.example ``{var_name}`` URI does not embed the "
            f"sentinel token ``{ENV_EXAMPLE_DB_URL_SENTINEL}``; "
            "app/config.py:_reject_sentinel cannot enforce the "
            "copy-paste-without-substitution failure mode the C-38 "
            "follow-up Issue 3 work introduces."
        )

    def test_database_url_logs_in_as_the_owner(
        self, env_example_text: str,
    ) -> None:
        """A host run logs in as ``shekel_owner``, the deploy's login (ruling plan#3608).

        ``flask db upgrade`` and the host scripts connect by this URL.  A
        migration run as any other login makes tables that login owns, and
        the next deploy, as the owner, cannot alter them until the
        provisioning script runs again.  The URL names the dev database the
        dev stack publishes, ``localhost:5432/shekel``.
        """
        match = re.search(r"^DATABASE_URL=([^\n]*)$", env_example_text, re.MULTILINE)
        assert match is not None
        url = urlsplit(match.group(1))
        assert (url.scheme, url.username, url.hostname, url.port, url.path) == (
            "postgresql", "shekel_owner", "localhost", 5432, "/shekel",
        ), match.group(1)
        assert url.password == ENV_EXAMPLE_DB_URL_SENTINEL, match.group(1)

    def test_database_section_documents_substitution(
        self, env_example_text: str,
    ) -> None:
        """Operator is told to replace the sentinel before booting.

        The audit-trail comment block above the DATABASE_URL block
        must explicitly call out the substitution -- otherwise an
        operator who skims the file may not realise the URI is a
        template requiring an edit.  We accept any reasonable hint
        (``REPLACE``, ``substitute``, etc.) tied to the sentinel
        token spelling, so a future copyedit that rewords the
        guidance does not break the assertion.
        """
        # Capture the comment block (one or more ``#``-prefixed
        # lines) that precedes the DATABASE_URL assignment.
        match = re.search(
            r"((?:^#[^\n]*\n)+)^DATABASE_URL=",
            env_example_text,
            re.MULTILINE,
        )
        assert match is not None, (
            ".env.example DATABASE_URL assignment is not preceded by "
            "an explanatory comment block; the operator has no inline "
            "context for the sentinel substitution requirement."
        )
        comment_block = match.group(1)
        # The sentinel must be named in the comment so the operator
        # can map their .env's literal value to the documented one.
        assert ENV_EXAMPLE_DB_URL_SENTINEL in comment_block, (
            ".env.example DATABASE_URL comment block does not name "
            f"the sentinel token ``{ENV_EXAMPLE_DB_URL_SENTINEL}``; "
            "an operator who hits the _reject_sentinel ValueError "
            "would have to grep the codebase to discover what the "
            "token means."
        )
