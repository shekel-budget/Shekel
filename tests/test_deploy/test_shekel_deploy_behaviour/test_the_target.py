"""The target the run deploys: :latest resolved to its digest, and the one signing identity cosign
is handed.
"""

from __future__ import annotations

import re

from ._helpers import _OLD, _NEW, _said, _NO_MIGRATIONS


class TestTheLatestTagResolvesToItsFirstDigest:
    """The ``:latest`` path, where no digest is given: the first RepoDigest.

    Plan step balance:X-dm.  It read ``docker image inspect ... | grep -oE
    'sha256:...' | head -1`` under pipefail, and no test drove it, since
    every other test passes a digest.  Once ``head`` had its line, ``grep``
    could die writing the rest, and ``set -e`` then ended the run with no
    message of the script's own; a failed inspect, or an answer holding no
    digest, ended it the same way, so the refusal written for the second
    case never ran.
    """

    def test_the_latest_tag_deploys_its_digest(self, stack):
        """Pulled, resolved to its digest, and pinned."""
        result = stack.run(pull_latest=True, health="healthy", **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)
        assert "pull -q ghcr.io/saltyreformed-labs/shekel:latest" in calls, (
            _said(result, calls)
        )

    def test_a_digest_list_larger_than_a_pipe_still_resolves(self, stack):
        """The FIRST digest is taken, however long the list after it.

        Every later line holds a digest too, so ``grep -oE`` had far more to
        write than a pipe holds once ``head -1`` had left: the replaced
        spelling failed this every run.
        """
        mirrors = "".join(
            f"registry.example/mirror{i}@sha256:{i:064x}\n"
            for i in range(20000)
        )
        result = stack.run(
            pull_latest=True, health="healthy",
            repo_digests=f"ghcr.io/saltyreformed-labs/shekel@{_NEW}\n" + mirrors,
            **_NO_MIGRATIONS,
        )
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        assert stack.pin == _NEW, _said(result, calls)

    def test_a_failed_inspect_is_refused_in_the_script_s_own_words(self, stack):
        """Before the dump, the pin and any container."""
        result = stack.run(
            pull_latest=True, image_inspect_rc="1", **_NO_MIGRATIONS,
        )
        calls = stack.invocations
        assert result.returncode == 1, _said(result, calls)
        assert (
            "docker image inspect ghcr.io/saltyreformed-labs/shekel:latest failed"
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
            "could not resolve digest for ghcr.io/saltyreformed-labs/shekel:latest"
            in result.stdout + result.stderr
        ), _said(result, calls)
        assert stack.pin == _OLD, _said(result, calls)
        assert stack.dumps == [], _said(result, calls)


#: The image-build workflow of the repository's home since the move to
#: saltyreformed-labs (ruling R-BAL173); a SAN is this, ``@``, and the ref built.
_BUILT_BY = (
    "https://github.com/saltyreformed-labs/Shekel/.github/workflows/"
    "docker-publish.yml"
)


class TestOnlyMainsBuildInTheNewHomeVerifies:
    """The one signing identity ``cosign verify`` is handed (card L5).

    Every other test here passes ``--no-verify`` or stops before the verify,
    so no test drove the verify call, and the identity regexp it hands cosign
    was a literal nothing read.  cosign matches that regexp ANYWHERE in the
    certificate's SAN, so the unanchored form it replaced accepted a build of
    any ref.  A stub ``cosign`` records what it was handed, and the regexp is
    graded with ``re.search``, the search cosign makes; Go's engine and
    Python's agree on every SAN below (none ends in a newline, the one place
    their ``$`` differ).
    """

    def test_the_regexp_admits_main_s_build_and_refuses_every_other(
        self, stack,
    ):
        """One verify, of the target, accepting only the new home's main."""
        cosign_log = stack.root / "cosign.log"
        cosign = stack.bin_dir / "cosign"
        cosign.write_text(
            "#!/usr/bin/env bash\n"
            f"(IFS=$'\\t'; printf '%s\\n' \"$*\") >>'{cosign_log}'\n",
            encoding="utf-8",
        )
        cosign.chmod(0o755)
        result = stack.run(args=["--dry-run", _NEW], **_NO_MIGRATIONS)
        calls = stack.invocations
        assert result.returncode == 0, _said(result, calls)
        verifies = [
            line.split("\t")
            for line in cosign_log.read_text(encoding="utf-8").splitlines()
        ]
        assert len(verifies) == 1, (verifies, _said(result, calls))
        verify = verifies[0]
        assert verify[0] == "verify" and verify[-1] == (
            f"ghcr.io/saltyreformed-labs/shekel@{_NEW}"
        ), verify
        regexp = verify[verify.index("--certificate-identity-regexp") + 1]
        cases = {
            f"{_BUILT_BY}@refs/heads/main": True,
            # Signed before the move: no second identity is accepted.
            "https://github.com/SaltyReformed/Shekel/.github/workflows/"
            "docker-publish.yml@refs/heads/main": False,
            f"{_BUILT_BY}@refs/heads/dev": False,
            f"{_BUILT_BY}@refs/tags/v1": False,
            # Case exact.
            f"{_BUILT_BY}@refs/heads/main".replace("/Shekel/", "/shekel/"): False,
            # Anchored at the start, then at the end.
            f"https://example.com/?{_BUILT_BY}@refs/heads/main": False,
            f"{_BUILT_BY}@refs/heads/main-x": False,
        }
        assert {
            san: re.search(regexp, san) is not None for san in cases
        } == cases, regexp
