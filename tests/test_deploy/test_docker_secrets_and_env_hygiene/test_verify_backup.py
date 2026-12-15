"""scripts/verify_backup.sh hard-codes no password, and its get_db_password reads the database
container's own, refusing loudly when it cannot (audit finding F-109).
"""

from __future__ import annotations

import re
import subprocess

import pytest

from ._helpers import VERIFY_BACKUP_SCRIPT, BASH_TEST_TIMEOUT_S


# ──────────────────────────────────────────────────────────────────
# F-109 (script form): scripts/verify_backup.sh removed shekel_pass
# ──────────────────────────────────────────────────────────────────


class TestVerifyBackupScriptCredentialHygiene:
    """``scripts/verify_backup.sh`` no longer hard-codes ``shekel_pass``.

    Two F-109 surfaces in the script (documented in
    ``shekel-audits/security-2026-04-15/c-38-followups.md`` Issue 3
    "Related cleanup"):

    1. Line 236 (pre-C-38-followup): ``|| echo "shekel_pass"``
       fallback fires when the live DB container does not expose
       POSTGRES_PASSWORD, silently constructing a leaked-credential
       URL.  Replaced with a ``get_db_password()`` helper that exits
       1 with a clear diagnostic.
    2. Line 243 (pre-C-38-followup): unconditional
       ``shekel_pass`` URL in the dev branch, ignoring the
       ``db_password`` variable resolved in the prod branch.
       Refactored to share the helper's output across both branches.

    Text-level assertions below pair with the behavioural class
    further down that proves the helper's failure mode.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def script_text(cls) -> str:
        """Return the full verify_backup.sh source as a string."""
        return VERIFY_BACKUP_SCRIPT.read_text(encoding="utf-8")

    def test_script_does_not_embed_shekel_pass_in_uri(
        self, script_text: str,
    ) -> None:
        """No literal ``:shekel_pass@`` credential fragment remains.

        Anchored on the URI fragment ``user:password@host`` so the
        assertion targets functional credentials specifically.  The
        word ``shekel_pass`` still appears in the audit-trail
        comments naming the historical default -- those are
        deliberate and must not be rejected.
        """
        assert ":shekel_pass@" not in script_text, (
            "scripts/verify_backup.sh still embeds ``:shekel_pass@`` "
            "as a literal credential fragment in a connection URI "
            "(audit finding F-109 / Commit C-38 follow-up Issue 3 "
            "regression).  Resolve the password via the "
            "``get_db_password`` helper instead of hard-coding the "
            "historical leaked default."
        )

    def test_script_does_not_fall_back_to_shekel_pass(
        self, script_text: str,
    ) -> None:
        """No EXECUTABLE ``|| echo "shekel_pass"`` fallback remains.

        The historical pattern was
        ``$(docker exec ... printenv POSTGRES_PASSWORD || echo "shekel_pass")``.
        The ``|| echo`` fallback silently constructed a leaked-
        credential URL when the live DB container did not expose
        POSTGRES_PASSWORD -- a misconfiguration that must surface
        as a hard failure, not as a working connection to a
        leaked-credential database.

        Audit-trail comments that QUOTE the historical pattern (for
        documentation of why the fix exists) are deliberate and
        must not be flagged.  The line-by-line scan below skips
        comment-only lines so those references survive while a
        regression in executable code is still caught.
        """
        pattern = re.compile(r"\|\|\s*echo\s+[\"']?shekel_pass[\"']?")
        for line_no, line in enumerate(script_text.splitlines(), start=1):
            stripped = line.lstrip()
            # Skip comment-only lines.  Inline comments after
            # executable code (e.g. ``foo  # bar``) are extremely
            # rare in shell and the audit-trail comments use the
            # full-line form, so a strict "starts with #" filter is
            # sufficient.  An executable line that has a trailing
            # comment with a quoted ``|| echo "shekel_pass"`` is
            # not anticipated; if such a line is ever introduced,
            # the failure mode is "rejected with a false positive"
            # which the developer can resolve by lifting the
            # comment to its own line.
            if stripped.startswith("#"):
                continue
            assert not pattern.search(line), (
                f"scripts/verify_backup.sh line {line_no} still "
                f"falls back to ``shekel_pass`` (audit F-109).  "
                f"Line: {line!r}.  Replace the fallback with a hard "
                "exit via the ``get_db_password`` helper."
            )

    def test_script_defines_get_db_password(self, script_text: str) -> None:
        """The ``get_db_password()`` function is defined in the script.

        Source-level assertion that the helper exists -- a refactor
        that inlines the resolution back into ``run_integrity_checks``
        would weaken the encapsulation and reopen the fallback
        surface this test class closes.
        """
        assert re.search(
            r"^get_db_password\(\)\s*\{",
            script_text,
            re.MULTILINE,
        ), (
            "scripts/verify_backup.sh does not define a "
            "``get_db_password`` function; the encapsulation that "
            "the C-38 follow-up introduces has been lost."
        )

    def test_get_db_password_returns_nonzero_on_empty(
        self, script_text: str,
    ) -> None:
        """The helper signals failure with ``return 1`` (or ``exit 1``).

        The load-bearing behaviour: when POSTGRES_PASSWORD is not
        discoverable, the helper must propagate failure to the
        caller's ``set -e`` so the script exits before constructing
        a connection URL.  ``return`` is preferred (function scope)
        but ``exit 1`` would also work, so accept either.
        """
        # Extract the function body and assert it contains a
        # non-zero return or exit on the empty-password branch.
        match = re.search(
            r"^get_db_password\(\)\s*\{(.*?)^\}",
            script_text,
            re.MULTILINE | re.DOTALL,
        )
        assert match is not None, (
            "Could not extract the body of ``get_db_password`` from "
            "scripts/verify_backup.sh; the function definition is "
            "malformed or missing."
        )
        body = match.group(1)
        # Look for the empty-check branch followed by a non-zero
        # return / exit.  We accept either ordering.
        assert re.search(r"return\s+[1-9]\d*\b|exit\s+[1-9]\d*\b", body), (
            "``get_db_password`` does not return or exit non-zero on "
            "the empty-password branch; the caller's ``set -e`` "
            "would not propagate the failure and the script would "
            "construct a connection URL with an empty password."
        )

    def test_run_integrity_checks_uses_shared_db_password(
        self, script_text: str,
    ) -> None:
        """Both branches of ``run_integrity_checks`` use ``${db_password}``.

        The pre-C-38-followup script resolved the password only in
        the prod branch and then unconditionally hard-coded
        ``shekel_pass`` in the dev branch.  The fix is to resolve
        once via the helper and share the resolved value across
        both branches.  This test locks in the shared usage so a
        future refactor cannot accidentally reintroduce a hard-coded
        password in either branch.
        """
        # Extract the run_integrity_checks function body.
        match = re.search(
            r"^run_integrity_checks\(\)\s*\{(.*?)^\}",
            script_text,
            re.MULTILINE | re.DOTALL,
        )
        assert match is not None, (
            "Could not extract the body of ``run_integrity_checks`` "
            "from scripts/verify_backup.sh."
        )
        body = match.group(1)
        # Both DATABASE_URL constructions must reference db_password.
        # The prod branch builds the URL with printf into a 0600 env-file
        # (polyglot audit OPS/SH-08: the value must never ride docker's
        # argv), so the shared variable appears as a printf argument.
        prod_branch_uses_var = re.search(
            r"DATABASE_URL=postgresql://[^\n]*\n?[^\n]*\$\{db_password\}",
            body,
        )
        dev_branch_uses_var = re.search(
            r"verify_url=\"postgresql://[^@\n]*\$\{db_password\}@",
            body,
        )
        assert prod_branch_uses_var, (
            "``run_integrity_checks`` prod-branch DATABASE_URL does "
            "not reference ``${db_password}``; the resolved password "
            "is being shadowed or replaced with a literal."
        )
        assert dev_branch_uses_var, (
            "``run_integrity_checks`` dev-branch verify_url does "
            "not reference ``${db_password}``; the dev branch is "
            "still constructing a URL with a hard-coded password "
            "(audit F-109 regression)."
        )


def _extract_get_db_password_function(stub_container: str) -> str:
    """Return the bash source of ``get_db_password`` from verify_backup.sh.

    The function is returned verbatim; the caller is expected to
    wrap it in a harness script that defines ``log``, sets
    ``DB_CONTAINER=stub_container``, and stubs ``docker`` to
    simulate ``docker exec`` returning a chosen value.

    Args:
        stub_container: The DB_CONTAINER value the test harness
            will set.  Returned by reference for documentation
            purposes; the function body itself reads
            ``${DB_CONTAINER}`` dynamically so no source rewrite is
            needed.

    Returns:
        The full ``get_db_password() { ... }`` source as a string.
    """
    del stub_container  # informational arg only -- see docstring
    text = VERIFY_BACKUP_SCRIPT.read_text(encoding="utf-8")
    match = re.search(
        r"^(get_db_password\(\)\s*\{.*?\n^\})",
        text,
        re.MULTILINE | re.DOTALL,
    )
    if match is None:
        pytest.fail(
            "Could not extract get_db_password from "
            "scripts/verify_backup.sh; the function must start with "
            "``get_db_password() {`` at column 0 and end with "
            "``}`` at column 0."
        )
    return match.group(1)


def _run_get_db_password_harness(
    docker_stub_body: str,
) -> subprocess.CompletedProcess[str]:
    """Run a bash script that exercises ``get_db_password``.

    The harness defines a ``docker`` function whose body the caller
    supplies, then sources the extracted production
    ``get_db_password`` and tries to capture its output into
    ``db_password``.  ``set -euo pipefail`` mirrors the production
    script's ``set`` flags so the command-substitution propagation
    of non-zero exits is exercised exactly as in production.

    Args:
        docker_stub_body: Bash body inserted into a stub ``docker``
            function.  Typical contents: ``return 0`` to simulate
            empty output, or ``echo "value"`` to simulate a real
            POSTGRES_PASSWORD lookup.

    Returns:
        The ``subprocess.CompletedProcess`` from running the
        harness via ``bash -c``.  The caller asserts on returncode,
        stdout (which carries the captured password on success),
        and stderr (which carries the diagnostic on failure).
    """
    get_db_password_src = _extract_get_db_password_function("fake-db-container")
    harness = (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        # Mirror the production script's ``log`` helper so the
        # extracted function's log calls do not fail with "command
        # not found".
        "log() {\n"
        '    local level="$1"\n'
        "    shift\n"
        "    echo \"[stub-log] [${level}] $*\"\n"
        "}\n"
        # DB_CONTAINER is read by get_db_password.  The value does
        # not matter (the stub docker function ignores it) but it
        # must be set or ``${DB_CONTAINER}`` expansion would trip
        # the ``set -u`` flag.
        'DB_CONTAINER="fake-db-container"\n'
        # Stub docker so the function's ``docker exec ... printenv``
        # call routes through here instead of the real binary.
        "docker() {\n"
        f"    {docker_stub_body}\n"
        "}\n"
        # Insert the production function under test.
        f"{get_db_password_src}\n"
        # Capture the function's output into a variable.  ``set -e``
        # propagates a non-zero exit from the command substitution
        # to the harness; we therefore wrap the invocation in an
        # ``if`` to keep going so the test can inspect the exit
        # code rather than aborting the harness.
        "if db_password=$(get_db_password); then\n"
        '    echo "OK: db_password=${db_password}"\n'
        "    exit 0\n"
        "else\n"
        "    rc=$?\n"
        '    echo "FAIL: rc=${rc}"\n'
        "    exit ${rc}\n"
        "fi\n"
    )
    return subprocess.run(
        ["bash", "-c", harness],
        capture_output=True,
        text=True,
        timeout=BASH_TEST_TIMEOUT_S,
        check=False,
    )


class TestVerifyBackupScriptGetDbPasswordBehaviour:
    """Run the extracted ``get_db_password`` against stubbed docker.

    The script-level subprocess tests below prove the helper's
    failure mode at the bash layer -- a stubbed ``docker`` function
    simulates the ``docker exec ... printenv POSTGRES_PASSWORD``
    failure modes the live runtime would experience.  The text-level
    tests above prove the function is wired correctly; these prove
    it actually exits with the right code and message.
    """

    def test_returns_password_when_docker_exec_succeeds(self) -> None:
        """A non-empty stub return value is echoed by the helper."""
        result = _run_get_db_password_harness(
            docker_stub_body="echo 'real-postgres-secret'",
        )
        assert result.returncode == 0, (
            f"get_db_password failed when docker stub returned a "
            f"real value: stdout={result.stdout!r}, "
            f"stderr={result.stderr!r}"
        )
        # The harness echoes "OK: db_password=<value>" on success.
        assert "OK: db_password=real-postgres-secret" in result.stdout, (
            f"get_db_password did not echo the stub-supplied "
            f"password verbatim; stdout={result.stdout!r}"
        )

    def test_exits_nonzero_when_docker_exec_returns_empty(self) -> None:
        """An empty docker-exec output triggers a hard failure.

        The load-bearing assertion of the C-38 follow-up.  Without
        this branch firing, the script would build a connection
        URL with an empty password and surface a misleading
        Postgres "password authentication failed" error.
        """
        result = _run_get_db_password_harness(
            # Simulate ``docker exec ... printenv POSTGRES_PASSWORD``
            # returning success with no output -- the most realistic
            # production failure mode (container running but env
            # channel scrubbed).
            docker_stub_body="return 0",
        )
        assert result.returncode != 0, (
            "get_db_password accepted an empty docker exec output "
            "and built a URL with an empty password; the audit "
            "F-109 follow-up failure mode is not enforced."
        )

    def test_exits_nonzero_when_docker_exec_itself_fails(self) -> None:
        """A non-zero docker exec also triggers the empty-password branch.

        The function uses ``|| password=""`` to fold a failing
        ``docker exec`` into the same empty-password branch.  This
        is the right behaviour: an unreachable container is just
        as bad as one with a missing env var.
        """
        result = _run_get_db_password_harness(
            # Simulate ``docker exec`` failing entirely (e.g.
            # container died, daemon unreachable).
            docker_stub_body="return 1",
        )
        assert result.returncode != 0, (
            "get_db_password accepted a failing docker exec and "
            "did not propagate the failure; an unreachable "
            "container should be treated as missing-password too."
        )

    def test_failure_diagnostic_refuses_shekel_pass_fallback(self) -> None:
        """The error message points at the historical fallback.

        Operator-facing context: the diagnostic must make it
        obvious WHY the script refuses to proceed.  Without this
        wording, an operator might assume the script is buggy and
        patch it back to the ``|| echo "shekel_pass"`` form.  The
        explicit "refusing to fall back" phrasing names the
        failure mode and points at the audit finding.
        """
        result = _run_get_db_password_harness(
            docker_stub_body="return 0",
        )
        # log() writes its full prefix to stdout; in get_db_password
        # we redirect log() calls to stderr.  Either stream carries
        # the message in practice -- assert on the combined output
        # so a future log-redirect refactor does not break us.
        combined = result.stdout + result.stderr
        assert "POSTGRES_PASSWORD" in combined, (
            f"get_db_password failure diagnostic does not name "
            f"POSTGRES_PASSWORD; the operator has no obvious clue "
            f"where to look.  stdout={result.stdout!r}, "
            f"stderr={result.stderr!r}"
        )
        # The diagnostic should mention the refusal to fall back so
        # an operator does not patch the script back to the unsafe
        # form.  We accept either ``refus`` (refuse/refusing/...) or
        # the explicit audit finding number.
        assert "refus" in combined.lower() or "F-109" in combined, (
            f"get_db_password failure diagnostic does not explain "
            f"why the script refuses to construct a URL with the "
            f"historical default; an operator may patch the script "
            f"back to the unsafe ``|| echo \"shekel_pass\"`` form. "
            f"stdout={result.stdout!r}, stderr={result.stderr!r}"
        )
