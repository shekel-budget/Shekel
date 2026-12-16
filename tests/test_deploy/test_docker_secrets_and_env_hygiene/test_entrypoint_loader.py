"""entrypoint.sh's _load_secret: its source holds the contract, and run against real files it
loads, falls back, refuses an empty file and keeps every byte (audit finding F-148).
"""

from __future__ import annotations

import base64
import re
import subprocess
from pathlib import Path

import pytest

from ._helpers import ENTRYPOINT_SCRIPT, SECRET_KEY_HEX_BYTES, BASH_TEST_TIMEOUT_S


# ──────────────────────────────────────────────────────────────────
# F-148: entrypoint.sh _load_secret helper -- structural assertions
# ──────────────────────────────────────────────────────────────────


class TestEntrypointLoaderSourceShape:
    """The entrypoint carries the _load_secret helper with the right contract.

    Source-level checks pair with the behavioural tests below: a
    regression that removes the helper or changes its return-shape
    would fail BOTH this test class (immediately) and the behavioural
    class (slowly, via shell exec).  Catching it at source level
    surfaces the breakage without spawning bash.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def entrypoint_text(cls) -> str:
        """Return the full entrypoint.sh source as a string."""
        return ENTRYPOINT_SCRIPT.read_text(encoding="utf-8")

    def test_loader_function_is_defined(self, entrypoint_text: str) -> None:
        """``_load_secret() {`` appears in entrypoint.sh."""
        assert re.search(
            r"^_load_secret\(\)\s*\{",
            entrypoint_text,
            re.MULTILINE,
        ), (
            "entrypoint.sh no longer defines _load_secret; the F-148 "
            "Docker secrets loader has been removed (Commit C-38 regression)."
        )

    @pytest.mark.parametrize(
        "var_name,file_name",
        [
            ("SECRET_KEY", "secret_key"),
            ("POSTGRES_PASSWORD", "postgres_password"),
            ("APP_ROLE_PASSWORD", "app_role_password"),
            ("TOTP_ENCRYPTION_KEY", "totp_encryption_key"),
            ("TOTP_ENCRYPTION_KEY_OLD", "totp_encryption_key_old"),
            ("VALKEY_PASSWORD", "valkey_password"),
        ],
    )
    def test_loader_is_invoked_for_each_secret(
        self, entrypoint_text: str, var_name: str, file_name: str,
    ) -> None:
        """Every documented secret has a ``_load_secret <VAR> <file>`` call."""
        # Match the canonical invocation.  Whitespace tolerant but
        # we require the exact var/file pair so a typo
        # (``_load_secret SECRET_KEY postgres_password``) would
        # surface here instead of as a runtime auth error.
        assert re.search(
            rf"^\s*_load_secret\s+{var_name}\s+{file_name}\b",
            entrypoint_text,
            re.MULTILINE,
        ), (
            f"entrypoint.sh does not invoke ``_load_secret {var_name} "
            f"{file_name}``; the secret will not be loaded from the "
            "file-backed posture and the operator's docker secret "
            "would silently fall back to the env value (F-148 regression)."
        )

    def test_loader_invocations_precede_secret_key_validation(
        self, entrypoint_text: str,
    ) -> None:
        """Every ``_load_secret`` call appears BEFORE the SECRET_KEY shape check.

        Ordering invariant: the SECRET_KEY length / placeholder check
        only works correctly if the env var is already populated from
        whichever source (file or env).  A regression that runs the
        loader AFTER the validation would let a placeholder pass the
        shape check and then have its real value loaded -- the wrong
        value would never be inspected, defeating the validation.
        """
        loader_calls = list(re.finditer(
            r"^\s*_load_secret\s+\w+\s+\w+\b",
            entrypoint_text,
            re.MULTILINE,
        ))
        assert loader_calls, "no _load_secret invocations found"
        # The validation block opens with a ``-z "${SECRET_KEY}"``
        # check.  Find the earliest one.
        # ``:-`` tolerated: the nounset hardening (polyglot audit
        # OPS/SH-23) references the variable as ${SECRET_KEY:-} so the
        # crafted diagnostic fires instead of a bare unbound-variable.
        validation_match = re.search(
            r'\[\s*-z\s+"\$\{SECRET_KEY(?::-)?\}"\s*\]',
            entrypoint_text,
        )
        assert validation_match is not None, (
            "entrypoint.sh no longer validates SECRET_KEY shape"
        )
        last_loader_offset = max(m.start() for m in loader_calls)
        assert last_loader_offset < validation_match.start(), (
            "_load_secret invocation appears AFTER the SECRET_KEY "
            "shape check; the validation runs against the env-only "
            "value and the file-backed override would slip past it."
        )

    def test_secret_key_placeholder_rejected_at_entrypoint(
        self, entrypoint_text: str,
    ) -> None:
        """``replaced_by_docker_secret*`` rejected by the SECRET_KEY case statement.

        The placeholder is the documented form an operator leaves in
        .env when migrating to Posture 2 (file-backed secrets).  If
        the secret file at /run/secrets/secret_key is missing or
        unreadable, the placeholder remains as the active SECRET_KEY
        -- a publicly-known value.  Catching it here closes the gap
        where the operator believes they are on Posture 2 but is
        actually running on the placeholder.
        """
        # The case statement must include ``replaced_by_docker_secret*``
        # as one of the rejected patterns alongside the historical
        # placeholders.
        assert re.search(
            r"replaced_by_docker_secret\*",
            entrypoint_text,
        ), (
            "entrypoint.sh case statement does not reject the "
            "``replaced_by_docker_secret*`` placeholder; an operator "
            "whose docker secret file is missing would silently boot "
            "under the public placeholder value (audit finding F-148 "
            "regression / hole in Commit C-38)."
        )

    def test_loader_rebuilds_database_url_when_postgres_secret_loaded(
        self, entrypoint_text: str,
    ) -> None:
        """The DATABASE_URL rebuild branch fires when POSTGRES_PASSWORD comes from a file.

        Compose interpolates ``DATABASE_URL`` from
        ``${POSTGRES_PASSWORD}`` at config-time, baking whatever
        placeholder the operator put in .env into the URI.  When the
        loader overwrites ``POSTGRES_PASSWORD`` with the real value
        from /run/secrets, ``DATABASE_URL`` goes stale and the deploy
        scripts (init_database.py, seed_*.py) connect under the
        placeholder -- which the postgres role does not recognise.
        Asserting on the rebuild branch catches a regression that
        removes it.
        """
        # The rebuild block is conditional on the
        # ``_postgres_password_loaded_from_file`` flag.  Match the
        # opening conditional.
        assert re.search(
            r'_postgres_password_loaded_from_file.*?-eq\s+1.*?\bexport\s+DATABASE_URL=',
            entrypoint_text,
            re.DOTALL,
        ), (
            "entrypoint.sh no longer rebuilds DATABASE_URL when "
            "POSTGRES_PASSWORD comes from a docker secret file; the "
            "deploy scripts will connect under the .env placeholder "
            "instead of the real password."
        )
        # And DB_PASSWORD must be rebuilt too -- psql calls in the
        # entrypoint use it directly.
        assert re.search(
            r'_postgres_password_loaded_from_file.*?-eq\s+1.*?\bexport\s+DB_PASSWORD=',
            entrypoint_text,
            re.DOTALL,
        ), (
            "entrypoint.sh no longer rebuilds DB_PASSWORD when "
            "POSTGRES_PASSWORD comes from a docker secret file; the "
            "psql schema-creation and role-provisioning calls will "
            "use the .env placeholder password instead."
        )


# ──────────────────────────────────────────────────────────────────
# F-148: entrypoint.sh _load_secret helper -- behavioural tests
# ──────────────────────────────────────────────────────────────────


def _extract_loader_function(test_secrets_dir: Path) -> str:
    """Return the bash source of ``_load_secret`` rewritten to look in
    ``test_secrets_dir`` instead of /run/secrets.

    Extracts the function from the live entrypoint.sh so the
    behavioural tests exercise the production code (not a
    duplicate).  The single string substitution ``"/run/secrets/"`` ->
    ``"<test_dir>/"`` lets the otherwise-unmodified function read
    from the test fixture.

    The substitution ONLY targets the literal path inside the
    ``secret_path`` assignment.  The error-message references to
    ``/opt/docker/shekel/secrets/`` are operator hints and are not
    rewritten -- their content is irrelevant to behaviour and a
    rewrite would obscure the test output if a failure surfaces.
    """
    text = ENTRYPOINT_SCRIPT.read_text(encoding="utf-8")
    # Capture the function from "_load_secret() {" to the matching
    # "}" at column 0.  ``re.MULTILINE`` so ``^`` matches the start
    # of any line; ``re.DOTALL`` so ``.`` crosses newlines.
    match = re.search(
        r"^(_load_secret\(\)\s*\{.*?\n^\})",
        text,
        re.MULTILINE | re.DOTALL,
    )
    if match is None:
        pytest.fail(
            "Could not extract _load_secret from entrypoint.sh; the "
            "function must start with ``_load_secret() {`` at column "
            "0 and end with ``}`` at column 0."
        )
    func_source = match.group(1)
    # Rewrite only the literal path inside the secret_path
    # assignment.  The function uses
    # ``local secret_path="/run/secrets/${file_name}"`` -- we replace
    # ``/run/secrets/`` with the absolute test path.
    rewritten = func_source.replace("/run/secrets/", f"{test_secrets_dir}/")
    return rewritten


def _run_loader_script(loader_func_source: str, body: str) -> subprocess.CompletedProcess[str]:
    """Run a bash script that sources the loader and executes ``body``."""
    script = (
        "#!/bin/bash\n"
        "set -eEo pipefail\n"
        f"{loader_func_source}\n\n"
        f"{body}\n"
    )
    return subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        timeout=BASH_TEST_TIMEOUT_S,
        check=False,
    )


class TestEntrypointLoaderBehaviour:
    """Run the extracted ``_load_secret`` against real fixture files.

    These tests prove the function actually:
    1. Loads a value when the file exists.
    2. Falls back silently (env unchanged) when the file is absent.
    3. Rejects an empty file with a clear diagnostic.
    4. Strips trailing newlines (``echo`` writes them) without
       mangling internal newlines or special characters.
    """

    def test_loader_reads_secret_when_file_present(self, tmp_path: Path) -> None:
        """A populated file overrides any env value the helper sees."""
        secrets_dir = tmp_path / "secrets"
        secrets_dir.mkdir()
        (secrets_dir / "secret_key").write_text("a" * SECRET_KEY_HEX_BYTES)
        loader = _extract_loader_function(secrets_dir)

        result = _run_loader_script(
            loader,
            (
                # Pre-set the env var to a known wrong value so we
                # can prove the loader OVERWROTE it (not merely
                # appended to a missing var).
                "export TEST_SECRET_KEY=stale-env-value\n"
                "_load_secret TEST_SECRET_KEY secret_key\n"
                "echo \"VAR=${TEST_SECRET_KEY}\""
            ),
        )

        assert result.returncode == 0, (
            f"loader exited non-zero: stderr={result.stderr!r}"
        )
        # Exact match: 64 ``a`` characters, no trailing whitespace.
        assert f"VAR={'a' * SECRET_KEY_HEX_BYTES}\n" in result.stdout, (
            f"loader did not overwrite env var with file content; "
            f"stdout={result.stdout!r}"
        )

    def test_loader_falls_back_to_env_when_file_absent(self, tmp_path: Path) -> None:
        """A missing file is a silent no-op; env value is preserved."""
        secrets_dir = tmp_path / "secrets"
        secrets_dir.mkdir()
        # Note: NO file created.  The loader should not error.
        loader = _extract_loader_function(secrets_dir)

        result = _run_loader_script(
            loader,
            (
                "export TEST_SECRET=fallback-env-value\n"
                # The argument 'nonexistent_file' has no matching
                # file in secrets_dir, so the loader returns 0
                # without touching the var.
                "_load_secret TEST_SECRET nonexistent_file\n"
                "echo \"VAR=${TEST_SECRET}\""
            ),
        )

        assert result.returncode == 0, (
            f"loader exited non-zero on missing file: stderr={result.stderr!r}"
        )
        assert "VAR=fallback-env-value" in result.stdout, (
            "loader mutated the env var when the secret file was "
            f"absent; stdout={result.stdout!r}"
        )
        # No "Loaded ..." log line should fire when the file is absent.
        assert "Loaded " not in result.stdout, (
            "loader logged a ``Loaded ...`` line for a missing file; "
            "the no-op branch should be silent."
        )

    def test_loader_rejects_empty_secret_file(self, tmp_path: Path) -> None:
        """A present-but-empty file is a misconfiguration -- fail fast."""
        secrets_dir = tmp_path / "secrets"
        secrets_dir.mkdir()
        # Touch the file so it exists but contains no bytes.
        (secrets_dir / "empty_file").write_bytes(b"")
        loader = _extract_loader_function(secrets_dir)

        result = _run_loader_script(
            loader,
            "_load_secret TEST_SECRET empty_file",
        )

        assert result.returncode != 0, (
            "loader accepted an empty secret file and would have "
            "exported an empty value -- the operator's intent to use "
            "file-backed secrets is clear (file exists) but the file "
            "is empty; this is a misconfiguration that must fail fast."
        )
        assert "is present but empty" in result.stderr, (
            f"loader did not emit the expected diagnostic for an empty "
            f"secret file; stderr={result.stderr!r}"
        )

    def test_loader_strips_trailing_newline(self, tmp_path: Path) -> None:
        """``echo "value" > file`` writes a trailing newline; loader strips it.

        Bash's ``$(< file)`` command substitution strips trailing
        newlines, so a file written by the typical ``echo`` pattern
        produces the same in-process value as ``printf 'value' >
        file``.  This is documented in the helper's source comment
        and is the load-bearing reason the helper uses ``$(< ...)``
        instead of ``cat``.
        """
        secrets_dir = tmp_path / "secrets"
        secrets_dir.mkdir()
        # Use ``write_text`` -- Python's text-mode write does NOT add
        # a trailing newline, so we add one explicitly to mirror the
        # ``echo "value" > file`` shell pattern.
        (secrets_dir / "with_newline").write_text("value-with-trailing-newline\n")
        loader = _extract_loader_function(secrets_dir)

        result = _run_loader_script(
            loader,
            (
                "_load_secret TEST_VAR with_newline\n"
                # ``${#TEST_VAR}`` is the byte length.  29 chars
                # without the trailing newline; 30 with it.  We
                # assert on the length directly so a regression that
                # leaves the newline in surfaces as a precise number,
                # not a fuzzy "not equal".
                "echo \"LEN=${#TEST_VAR}\"\n"
                "echo \"VAL=${TEST_VAR}\""
            ),
        )

        assert result.returncode == 0, result.stderr
        # 27 = len("value-with-trailing-newline").
        assert "LEN=27" in result.stdout, (
            f"loader did not strip the trailing newline; stdout={result.stdout!r}"
        )
        assert "VAL=value-with-trailing-newline" in result.stdout

    def test_entrypoint_rejects_placeholder_when_secret_file_missing(
        self,
    ) -> None:
        """The entrypoint case statement rejects ``replaced_by_docker_secret*``.

        Behavioural check: extract the SECRET_KEY validation block
        from entrypoint.sh, run it in bash with the placeholder set
        as SECRET_KEY, assert the script exits non-zero with the
        placeholder diagnostic.  Mirrors the source-shape assertion
        in TestEntrypointLoaderSourceShape so a regression that
        leaves the case statement intact but breaks the case match
        (e.g. typo in the pattern) is still caught.
        """
        # Extract the entire SECRET_KEY validation section (header
        # ``# ── 0a.``) up to the next section (``# ── 0b.``).  The
        # placeholder (32+ chars) clears the length check, so the
        # case statement is what must catch it.  We capture the
        # whole 0a section because the case statement now contains
        # a nested case for the docker-secret hint -- a regex that
        # tries to capture only up to the first ``esac`` would
        # truncate at the inner one.
        text = ENTRYPOINT_SCRIPT.read_text(encoding="utf-8")
        match = re.search(
            r"(# ── 0a\. Validate SECRET_KEY shape.*?)(?=\n# ── 0b\.)",
            text,
            re.DOTALL,
        )
        if match is None:
            pytest.fail(
                "Could not extract SECRET_KEY validation section "
                "from entrypoint.sh; the section must start with "
                "``# ── 0a. Validate SECRET_KEY shape`` and end "
                "before ``# ── 0b.``."
            )
        validation = match.group(1)
        script = (
            "#!/bin/bash\n"
            "set -eEo pipefail\n"
            # 32+ char placeholder so the length check passes.
            'export SECRET_KEY="replaced_by_docker_secret_padded_to_be_long_enough"\n'
            f"{validation}\n"
            'echo "should-not-reach"\n'
        )
        result = subprocess.run(
            ["bash", "-c", script],
            capture_output=True,
            text=True,
            timeout=BASH_TEST_TIMEOUT_S,
            check=False,
        )
        assert result.returncode != 0, (
            "entrypoint.sh validation accepted "
            "``replaced_by_docker_secret_padded_...`` as a valid "
            "SECRET_KEY; the placeholder pattern is not in the "
            "rejected case branches."
        )
        assert "known placeholder" in result.stderr, (
            f"entrypoint.sh did not emit the ``known placeholder`` "
            f"diagnostic for the docker-secret placeholder; "
            f"stderr={result.stderr!r}"
        )
        # The hint about the missing /run/secrets/secret_key file
        # must surface so the operator knows where to look.
        assert "Migrating to Docker secrets" in result.stderr, (
            "entrypoint.sh placeholder rejection does not point the "
            "operator at the runbook section; the operator has no "
            "discoverable hint that the secret file is missing."
        )
        # ``should-not-reach`` confirms exit fired.
        assert "should-not-reach" not in result.stdout

    def test_loader_preserves_special_characters(self, tmp_path: Path) -> None:
        """Special characters (URL-safe base64, punctuation) survive the load.

        Fernet keys are URL-safe base64 (``A-Za-z0-9_-=``).  TOTP
        encryption keys generated by ``Fernet.generate_key()`` end
        with ``=`` padding which a sloppy shell substitution
        (``eval``, double-quoted ``$VAR`` in the wrong context) could
        mangle.  Random bash special chars (``$``, `` ``, ``"``)
        are tested so a future use of ``$()`` or unquoted variable
        expansion in the helper surfaces here.
        """
        secrets_dir = tmp_path / "secrets"
        secrets_dir.mkdir()
        # Use printf via Python directly to avoid any shell parsing.
        special = "k_AbC123-_=+/!@#$%^&*() with spaces and \"quotes\""
        (secrets_dir / "special_secret").write_text(special)
        loader = _extract_loader_function(secrets_dir)

        # We base64-encode the loaded value to assert on it without
        # going through any further shell quoting -- this isolates
        # the test from quoting bugs in the assertion harness itself.
        result = _run_loader_script(
            loader,
            (
                "_load_secret TEST_VAR special_secret\n"
                # ``printf '%s' "$TEST_VAR" | base64 -w0`` produces a
                # single-line base64 string we can compare exactly.
                "printf '%s' \"$TEST_VAR\" | base64 -w0\n"
                "echo \"\""  # newline so output is parseable
            ),
        )

        assert result.returncode == 0, result.stderr
        expected_b64 = base64.b64encode(special.encode("utf-8")).decode("ascii")
        assert expected_b64 in result.stdout, (
            f"loader mangled special characters; expected b64="
            f"{expected_b64!r}, got stdout={result.stdout!r}"
        )
