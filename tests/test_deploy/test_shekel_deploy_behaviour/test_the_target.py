"""The target the run deploys: :latest resolved to the digest listed for the address built from
the repository the script names, and the one signing identity cosign is handed.
"""

from __future__ import annotations

import pathlib
import shlex

from tests.test_deploy._repository import image_address, signing_identity

from ._helpers import _EARLIER_HOME, _OLD, _NEW, _NEW_DIGEST, _said, _NO_MIGRATIONS


class TestTheLatestTagResolvesToTheAddressesDigest:
    """The ``:latest`` path, where no digest is given: the RepoDigest listed for the address.

    Plan step balance:X-dm.  It read ``docker image inspect ... | grep -oE
    'sha256:...' | head -1`` under pipefail, and no test drove it, since
    every other test passes a digest.  Once ``head`` had its line, ``grep``
    could die writing the rest, and ``set -e`` then ended the run with no
    message of the script's own; a failed inspect, or an answer holding no
    digest, ended it the same way, so the refusal written for the second
    case never ran.  Since plan#4384 point 5 the digest taken is the one listed
    for the address the target is pulled from, not the first listed: an image
    held at two addresses lists both, the old one among them after a move.
    """

    def test_the_latest_tag_deploys_its_digest(self, stack):
        """Pulled from the named repository's package, in GHCR's lowercase, resolved to its
        digest, and pinned as its full reference."""
        result = stack.run(pull_latest=True, health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert f"pull -q {image_address()}:latest" in calls, (
            _said(result, calls)
        )

    def test_a_digest_list_larger_than_a_pipe_still_resolves(self, stack):
        """The address's digest is found however long the list around it.

        Every other line holds a digest too, so ``grep -oE`` had far more to
        write than a pipe holds once ``head -1`` had left: the replaced
        spelling failed this every run.
        """
        mirrors = [
            f"registry.example/mirror{i}@sha256:{i:064x}\n"
            for i in range(20000)
        ]
        result = stack.run(
            pull_latest=True, health="healthy",
            repo_digests="".join(mirrors[:10000] + [f"{_NEW}\n"] + mirrors[10000:]),
            **_NO_MIGRATIONS,
        )
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)

    def test_a_digest_listed_first_for_another_address_is_not_the_target(self, stack):
        """The image held at its earlier home too lists that reference first: the address's
        own line is the one pinned, its digest and its address."""
        earlier = f"{_EARLIER_HOME}@sha256:{'c' * 64}"
        result = stack.run(
            pull_latest=True, health="healthy", repo_digests=f"{earlier}\n{_NEW}\n",
            **_NO_MIGRATIONS,
        )
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert not [call for call in calls if earlier in call], _said(result, calls)

    def test_a_list_holding_only_other_addresses_is_refused(self, stack):
        """No line for the address: refused before the dump, the pin and any container, though
        every line holds a digest."""
        result = stack.run(
            pull_latest=True, repo_digests=f"{_EARLIER_HOME}@{_NEW_DIGEST}\n",
            **_NO_MIGRATIONS,
        )
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert (
            f"could not resolve digest for {image_address()}:latest"
            in result.stdout + result.stderr
        ), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == [], _said(result, calls)

    def test_a_failed_inspect_is_refused_in_the_script_s_own_words(self, stack):
        """Before the dump, the pin and any container."""
        result = stack.run(
            pull_latest=True, image_inspect_rc="1", **_NO_MIGRATIONS,
        )
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert (
            f"docker image inspect {image_address()}:latest failed"
            in result.stdout + result.stderr
        ), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == [], _said(result, calls)

    def test_an_answer_with_no_digest_is_refused_in_the_script_s_own_words(
        self, stack,
    ):
        """The refusal that ``set -e`` used to pre-empt now runs."""
        result = stack.run(pull_latest=True, repo_digests="", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert (
            f"could not resolve digest for {image_address()}:latest"
            in result.stdout + result.stderr
        ), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == [], _said(result, calls)


#: What the stub ``cosign`` prints on stdout for a signature it accepts, as cosign prints the
#: verified payload: the script drops it.
_PAYLOAD = '[{"critical": {"type": "cosign container image signature"}}]'

#: The issuer of every GitHub Actions token, which keyless signing records beside the SAN.
_ISSUER = "https://token.actions.githubusercontent.com"


def _install_cosign(stack, refusal: str | None = None) -> pathlib.Path:
    """Put a stub ``cosign`` first on the stack's ``PATH``, logging each call's arguments.

    Args:
        stack: The stack whose ``PATH`` it joins.
        refusal: What it writes to stderr before exiting 1, as cosign refuses a signature;
            None for one it accepts, exiting 0 with :data:`_PAYLOAD` on stdout.

    Returns:
        The log it writes: a line a call, its arguments separated by tabs.
    """
    log = stack.root / "cosign.log"
    answer = (
        f"printf '%s\\n' {shlex.quote(_PAYLOAD)}\nexit 0\n" if refusal is None
        else f"printf '%s\\n' {shlex.quote(refusal)} >&2\nexit 1\n"
    )
    cosign = stack.bin_dir / "cosign"
    cosign.write_text(
        "#!/usr/bin/env bash\n"
        f"(IFS=$'\\t'; printf '%s\\n' \"$*\") >>'{log}'\n" + answer,
        encoding="utf-8",
    )
    cosign.chmod(0o755)
    return log


def _verifies(log: pathlib.Path) -> list[list[str]]:
    """Each call the stub ``cosign`` logged, as its list of arguments.

    Args:
        log: The log :func:`_install_cosign` returned.

    Returns:
        One list a call, empty when the stub was never called.
    """
    if not log.exists():
        return []
    return [line.split("\t") for line in log.read_text(encoding="utf-8").splitlines()]


class TestOnlyMainsBuildInTheNamedRepositoryVerifies:
    """The one signing identity ``cosign verify`` is handed (card L5; ruling D12, plan#4384
    point 1).

    Every other test here passes ``--no-verify`` or stops before the verify, so these alone
    drive the verify call.  cosign compares ``--certificate-identity`` with the WHOLE of the
    certificate's SAN, so the identity handed is the whole claim, and these assert the call's
    every argument: no ``--certificate-identity-regexp``, which cosign searches for anywhere in
    the SAN and whose unanchored form once accepted a build of any ref, can ride beside it.
    That real cosign refuses a signature by another repository or another ref is measured on
    the throwaway stack (plan#4393); here a stub cosign records what it is handed.
    """

    def test_cosign_is_handed_main_s_build_of_the_named_repository_exactly(self, stack):
        """One verify, of the target at the address, accepting the one identity built from the
        repository the script names; the payload cosign prints is not repeated."""
        log = _install_cosign(stack)
        result = stack.run(args=["--dry-run", _NEW_DIGEST], **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert _verifies(log) == [[
            "verify",
            "--certificate-identity", signing_identity(),
            "--certificate-oidc-issuer", _ISSUER,
            _NEW,
        ]], _said(result, calls)
        assert "cosign verify OK." in result.stdout, _said(result, calls)
        assert _PAYLOAD not in result.stdout + result.stderr, _said(result, calls)

    def test_no_variable_moves_the_identity(self, stack):
        """``SHEKEL_IMAGE_REPO`` moves where the target is pulled from, as the throwaway-stack
        rehearsal needs, and no variable moves whose signature is accepted: neither the
        script's own names for the repository and the identity nor the ``SHEKEL_`` names its
        overrides take."""
        log = _install_cosign(stack)
        elsewhere = "registry.example:5000/rehearsal/shekel"
        someone_else = "someone-else/Shekel"
        result = stack.run(
            args=["--dry-run", _NEW_DIGEST],
            environment={
                "SHEKEL_IMAGE_REPO": elsewhere,
                "REPOSITORY": someone_else,
                "SHEKEL_REPOSITORY": someone_else,
                "COSIGN_IDENTITY": (
                    f"https://github.com/{someone_else}/.github/workflows/"
                    "docker-publish.yml@refs/heads/main"
                ),
                "SHEKEL_COSIGN_IDENTITY": (
                    f"https://github.com/{someone_else}/.github/workflows/"
                    "docker-publish.yml@refs/heads/main"
                ),
            },
            **_NO_MIGRATIONS,
        )
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert f"pull -q {elsewhere}@{_NEW_DIGEST}" in calls, _said(result, calls)
        assert _verifies(log) == [[
            "verify",
            "--certificate-identity", signing_identity(),
            "--certificate-oidc-issuer", _ISSUER,
            f"{elsewhere}@{_NEW_DIGEST}",
        ]], _said(result, calls)

    def test_a_refused_signature_ends_the_run_saying_why(self, stack):
        """cosign's refusal ends the run before the pre-flight, the dump, the pin and any
        container, and the refusal repeats what cosign said, which names the identity the
        signature does carry: after a move, the release's dry run is that identity's first
        read (plan#4384 point 6).  The reason's wording here is the test's own."""
        reason = (
            "Error: no matching signatures: none of the expected identities matched "
            "what was in the certificate, got subjects [https://github.com/someone-else/"
            "Shekel/.github/workflows/docker-publish.yml@refs/heads/main]"
        )
        log = _install_cosign(stack, refusal=reason)
        result = stack.run(args=[_NEW_DIGEST], **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert len(_verifies(log)) == 1, _said(result, calls)
        assert f"cosign verify FAILED for {_NEW}" in result.stderr, _said(result, calls)
        assert reason in result.stderr, _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == [], _said(result, calls)
        assert not [
            call for call in calls if call.startswith(("run ", "exec ", "compose"))
        ], _said(result, calls)
