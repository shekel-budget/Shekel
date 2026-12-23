"""Image supply-chain tests: CI signs the published image with keyless Cosign, the deploy names
the repository whose signature it accepts once, that is the repository the code lives in, and
every file that tells a reader where the image or the code is spells that name; .gitignore keeps
a signing key out of the tree, and deploy/README.md documents the digest rotation (audit finding
F-155).
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
import yaml

from tests._repo_root import REPO_ROOT
from tests.test_deploy._repository import (
    DEPLOY_LIB,
    DEPLOY_SCRIPT,
    checked_out,
    image_address,
    named,
    repository_in,
    signing_identity,
)

from ._helpers import GITIGNORE, DEPLOY_README, DOCKER_PUBLISH_WORKFLOW, RELEASE_SKILL


# ──────────────────────────────────────────────────────────────────
# F-155: Cosign signing wired into CI.
# ──────────────────────────────────────────────────────────────────


class TestDockerPublishWorkflowSignsImage:
    """``.github/workflows/docker-publish.yml`` installs cosign and
    signs the just-pushed image with keyless OIDC.  Audit finding
    F-155 / Commit C-36.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def parsed(cls) -> dict:
        """Return the parsed workflow YAML."""
        with DOCKER_PUBLISH_WORKFLOW.open(encoding="utf-8") as fh:
            return yaml.safe_load(fh)

    @pytest.fixture(scope="class")
    @classmethod
    def text(cls) -> str:
        """Return the raw workflow text for substring assertions."""
        return DOCKER_PUBLISH_WORKFLOW.read_text(encoding="utf-8")

    def test_workflow_grants_id_token_write(self, parsed: dict) -> None:
        """Keyless OIDC requires ``id-token: write`` permissions.

        Without this, ``cosign sign`` fails with a 403 from the OIDC
        token endpoint.  We assert on the structured permissions
        block (not just the substring) so a regression that
        accidentally removes the permission surfaces here.
        """
        job = parsed["jobs"]["build-and-push"]
        permissions = job.get("permissions") or {}
        assert permissions.get("id-token") == "write", (
            "build-and-push job does not grant id-token: write; "
            "cosign keyless OIDC will fail with a 403 (audit finding "
            "F-155).  Add it to the job's permissions block."
        )

    def test_workflow_installs_cosign(self, parsed: dict) -> None:
        """A step installs cosign by sigstore/cosign-installer pinned by commit, and
        installs the installer's own default cosign.

        The installer's pinned commit is cosign's one home (ruling#2442): its
        default cosign is the binary it checks against the sha256 the action holds at
        that commit, so an update of the installer's line moves cosign with it and an
        upstream release cannot change what signs without a change here.  A
        ``cosign-release`` of the workflow's own would be a second home, which an
        update of the installer's line leaves behind.
        """
        steps = parsed["jobs"]["build-and-push"]["steps"]
        installer_step = next(
            (s for s in steps if "sigstore/cosign-installer" in (s.get("uses") or "")),
            None,
        )
        assert installer_step is not None, (
            ".github/workflows/docker-publish.yml does not install "
            "cosign via sigstore/cosign-installer; the sign step "
            "below would fail with ``cosign: not found``."
        )
        assert re.fullmatch(r"sigstore/cosign-installer@[0-9a-f]{40}",
                            installer_step["uses"]), (
            f"sigstore/cosign-installer is not pinned by commit "
            f"({installer_step['uses']!r}); the cosign it installs would move "
            f"with whatever the reference names."
        )
        assert "cosign-release" not in (installer_step.get("with") or {}), (
            "sigstore/cosign-installer is given a cosign-release; the installer's "
            "pinned commit is cosign's one home (ruling#2442), and an update "
            "of the installer's line would leave this one behind."
        )

    def test_workflow_signs_with_keyless_oidc(self, text: str) -> None:
        """A step invokes ``cosign sign --yes`` against the build digest.

        We check on the raw text because the actual sign command is
        in a multi-line shell ``run:`` block that's awkward to assert
        on via the parsed YAML.  ``--yes`` is required to suppress
        the interactive confirmation that would otherwise block CI.
        """
        assert "cosign sign --yes" in text, (
            ".github/workflows/docker-publish.yml does not run "
            "``cosign sign --yes``; without --yes the sign step "
            "blocks waiting for an interactive confirmation that "
            "never arrives in CI (audit finding F-155)."
        )
        # The sign target must reference the digest, not a tag.
        # Signing by tag would let a tag swap detach the signature
        # from the image bytes it attests to.
        assert "${DIGEST}" in text or "$DIGEST" in text, (
            ".github/workflows/docker-publish.yml does not pass the "
            "build digest to cosign sign; signing by tag alone is "
            "the F-155 anti-pattern (a tag swap would silently "
            "detach the signature)."
        )

    def test_the_summary_prints_the_pin_and_the_deploy_s_check(
        self, parsed: dict, tmp_path: Path,
    ) -> None:
        """The digest step, its script run as written under the environment GitHub gives it
        (:func:`_run_the_digest_step`), writes a summary holding the ``SHEKEL_IMAGE`` line
        ``shekel-deploy`` writes and a ``cosign verify`` of the one signer the deploy accepts,
        each built from the repository the deploy names (ruling D12): the address lowercased,
        as docker accepts a reference only so (the summary once printed
        ``ghcr.io/shekel-budget/Shekel@...``), and the identity matched whole, not the anchored
        regexp the deploy no longer checks.
        """
        digest = "sha256:" + "d" * 64
        _, _, written = _run_the_digest_step(parsed, tmp_path, digest)
        reference = f"{image_address()}@{digest}"
        assert f"\nSHEKEL_IMAGE={reference}\n" in written, written
        assert f"\n    --certificate-identity '{signing_identity()}' \\\n" in written, written
        assert f"\n    {reference}\n" in written, written
        assert "regexp" not in written, written


#: The image build's step that prints the image it pushed, in the run's log and its summary.
DIGEST_STEP = "Emit image digest for downstream pinning"


def _run_the_digest_step(parsed: dict, tmp_path: Path, digest: str) -> tuple[dict, str, str]:
    """Run the image build's digest step's script as written, ``DIGEST`` being ``digest``.

    The script reads only its environment: ``REGISTRY`` and ``IMAGE_NAME`` from the
    workflow's ``env``, ``DIGEST`` from the build step, ``GITHUB_REPOSITORY`` from the
    runner.  So it is run here with the values GitHub would give a run of the repository
    the deploy names, under the shell GitHub runs a ``run:`` in.

    Args:
        parsed: ``docker-publish.yml`` as parsed.
        tmp_path: A directory the step's summary file is written in.
        digest: The build step's digest, ``sha256:`` and 64 hex digits.

    Returns:
        The step as parsed, the script's standard output (what the run's log shows of it)
        and the summary it wrote.
    """
    step = next(
        (s for s in parsed["jobs"]["build-and-push"]["steps"] if s.get("name") == DIGEST_STEP),
        None,
    )
    assert step is not None, "docker-publish.yml lost its digest summary step"
    assert step["env"] == {"DIGEST": "${{ steps.build.outputs.digest }}"}, step["env"]
    assert parsed["env"]["IMAGE_NAME"] == "${{ github.repository }}", parsed["env"]
    assert "${{" not in step["run"], (
        "the summary step's script holds an expression, which this test cannot give it "
        "as GitHub would: pass the value through the step's env instead"
    )
    summary = tmp_path / "summary.md"
    environment = {
        "PATH": "/usr/bin:/bin",
        "REGISTRY": parsed["env"]["REGISTRY"],
        "IMAGE_NAME": named(),
        "GITHUB_REPOSITORY": named(),
        "DIGEST": digest,
        "GITHUB_STEP_SUMMARY": str(summary),
    }
    ran = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        env=environment, capture_output=True, text=True, timeout=30, check=False,
    )
    assert ran.returncode == 0, ran.stderr
    return step, ran.stdout, summary.read_text(encoding="utf-8")


def _as_the_run_log_shows(step: dict, printed: str) -> str:
    """The digest step's part of a run's log as ``gh run view --log`` prints it, after a line
    of another step's that a real log holds too.

    The shape is a real release's log (``releases/2026-11-14/build_log_43659499436.txt``,
    read 2026-12-14): each line is the job, a tab, the step, a tab, a timestamp and the line;
    GitHub first echoes the step's script a line at a time in color, then prints its output;
    and each job's ``Set up job`` prints the runner's image as ``Image: ubuntu-26.04``, with
    no digest.

    Args:
        step: The digest step as parsed.
        printed: The script's standard output.

    Returns:
        The log's text, each line ending in a newline.
    """
    def logged(name: str, text: str) -> str:
        """One line of the job ``build-and-push``'s step ``name``, printing ``text``."""
        return f"build-and-push\t{name}\t2026-12-15T00:44:25.7217368Z {text}\n"

    return "".join(
        [logged("Set up job", "Image: ubuntu-26.04")]
        + [logged(DIGEST_STEP, f"\x1b[36;1m{line}\x1b[0m") for line in step["run"].splitlines()]
        + [logged(DIGEST_STEP, line) for line in printed.splitlines()]
    )


class TestTheReleaseReadsTheBuiltImagesDigest:
    """The release's step 7 (``.claude/skills/release/SKILL.md``) reads the digest of the image
    the release built from the build's log, by a ``sed`` program, and hands it to the dry run
    and the deploy.  The image build's digest step prints the line that program reads, so the
    two are held together here: task#4390 changed the line to the image's full reference and
    left the program reading the old one, so the release carrying it would have read no digest
    after its merge into ``main`` (the adversarial review, task#4363).
    """

    #: Step 7's ``sed`` program, on the line that appends ``DIGEST`` to the run's values.
    PROGRAM = re.compile(r"sed -n '([^']+)' \"\$R/build_log_<run>\.txt\"")

    def test_step_7_reads_the_digest_the_build_prints(self, tmp_path: Path) -> None:
        """Step 7's one ``sed`` program, run over a log holding the digest step's output as
        that step prints it, prints exactly the digest: not the runner's ``Image:`` line, and
        not GitHub's echo of the step's own script."""
        programs = self.PROGRAM.findall(RELEASE_SKILL.read_text(encoding="utf-8"))
        assert len(programs) == 1, (
            f"{RELEASE_SKILL} holds {len(programs)} sed programs reading the build log, where "
            f"step 7's is the one: {programs}"
        )
        with DOCKER_PUBLISH_WORKFLOW.open(encoding="utf-8") as fh:
            parsed = yaml.safe_load(fh)
        digest = "sha256:" + "d" * 64
        step, printed, _ = _run_the_digest_step(parsed, tmp_path, digest)
        log = tmp_path / "build_log.txt"
        log.write_text(_as_the_run_log_shows(step, printed), encoding="utf-8")
        read = subprocess.run(
            ["sed", "-n", programs[0], str(log)],
            capture_output=True, text=True, timeout=30, check=False,
        )
        assert read.returncode == 0, read.stderr
        assert read.stdout == f"{digest}\n", (
            f"step 7's sed program {programs[0]!r} read {read.stdout!r} from the build's log, "
            f"where the digest step printed {printed!r}: the release would hand the dry run "
            f"and the deploy no digest, or the wrong one."
        )


class TestTheDeployNamesTheRepositoryOnce:
    """``deploy/shekel-deploy.sh`` names the repository on one line, and the address it pulls
    from and the one identity it accepts are built from it (ruling D12, ruling#4384 point 2).

    The image-build workflow derives where it publishes from the repository it runs in, so
    it follows a move of the code by itself; the deploy, which names the repository, does
    not.  The move to saltyreformed-labs was followed by hand (``16a2a6cf8``, 2026-10-20),
    and the move to shekel-budget left the deploy pulling from the old address and accepting
    only the old repository's signature.  So the name is held to the ``owner/name`` this
    checkout's ``origin`` names, and the next rename fails CI until the deploy moves with it.

    By ``owner/name`` alone, on whichever host serves ``origin`` (ruling#5136): CI runs on
    GitHub and on this computer's Gitea, whose copy of the repository has the same name.  So a
    move from one host to the other is not seen here, though the deploy pulls from GHCR and
    accepts GitHub's signer alone: step#4380, which moves both to Gitea, takes that over.
    """

    def test_the_name_is_the_repository_origin_names(self) -> None:
        """The one name is ``owner/name`` of the repository the checkout fetches as
        ``origin``: in CI, the repository CI runs in, on either host."""
        origin = checked_out()
        assert named() == origin, (
            f"{DEPLOY_SCRIPT} names {named()!r} on its REPOSITORY line, but this checkout's "
            f"origin is {origin!r}: the code has moved and the deploy has not.  That line "
            f"moves where a release's image is pulled from and the one signer the deploy "
            f"accepts, so before a release deploys, the image must exist at the new address, "
            f"pull with no credential and carry the identity built from the new name "
            f"(ruling#4384 point 6)."
        )

    @pytest.mark.parametrize("written", [
        "git@github.com:{}.git",
        "https://github.com/{}",
        "http://10.250.255.1:3000/{}",
        "ssh://git@127.0.0.1:2222/{}.git/",
    ])
    def test_origin_is_read_as_owner_and_name_on_any_host(self, written: str) -> None:
        """``origin`` as a clone over SSH writes it, as GitHub's checkout does, and as it does
        on Gitea's runner, which gives the address and port the runner registered with, and
        over SSH with a port, ``.git`` and a final ``/``: each is read as the last two parts of
        its path.  One with no two parts names none."""
        assert repository_in(written.format(named())) == named()
        assert repository_in(named().split("/")[1]) is None

    def test_no_other_line_of_the_deploy_names_it(self) -> None:
        """Neither the script nor the functions it sources spells the repository again, in
        any case: a second spelling that agrees today is the line the next move misses."""
        name = named().lower()
        spellings = [
            f"{path.name}:{number}: {line}"
            for path in (DEPLOY_SCRIPT, DEPLOY_LIB)
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if name in line.lower()
        ]
        assert len(spellings) == 1, (
            f"the deploy spells the repository {named()!r} on {len(spellings)} lines, where "
            f"its REPOSITORY line is the one: {spellings}"
        )


#: The files outside the deploy that spell where Shekel's image or code is, each on a line a
#: reader copies or follows (a pull, a download, a clone, a link).  The census is a grep of the
#: tracked tree for :data:`SPELLING` on 2026-12-14 (task#4391), less what spells no place anyone
#: is sent: what governs nothing (``historical/``), a dated record of a measurement
#: (``docs/audits/``), and the tools' recorded answers and test inputs (``tools/``).  The
#: image-build workflow and ``docs/runbook.md`` are not in it: they derive the address or name
#: none.  ``docs/runbook/2_deployment.md`` joined with step#4352's host steps (task#4392), which
#: take the old address from the running container rather than spell it.
SPELLING_FILES = (
    "README.md",
    "docker-compose.yml",
    ".env.example",
    "scripts/deploy.sh",
    "observability.md",
    "deploy/README.md",
    "docs/runbook/4_security_operations.md",
)

#: A spelling of Shekel's package at GHCR or of its repository at GitHub, ``host/owner/shekel``
#: in any case, the name whole (not ``shekel-plan``, not ``shekel-audits``).
SPELLING = re.compile(
    r"\b(?P<host>ghcr\.io|github\.com|raw\.githubusercontent\.com)/"
    r"(?P<repository>[\w.-]+/shekel)(?![\w-])",
    re.IGNORECASE,
)


class TestEveryOtherSpellingIsTheDeploysName:
    """Each file outside the deploy that tells a reader where Shekel's image or code is spells
    the repository the deploy names (ruling D12, step#4352 item 3): the package as the address
    the deploy pulls from, lowercase as docker accepts it, and the repository as the name whole,
    in its case, which a clone's directory takes.

    The publisher derives its address from the repository it runs in, so it followed the move
    to shekel-budget; these files did not, and sent a reader to an address that refuses this
    host.  So each is held to the deploy's one line, and a move the deploy follows fails here
    until each follows too.
    """

    @pytest.mark.parametrize("path", SPELLING_FILES)
    def test_each_spelling_is_the_deploy_s_name(self, path: str) -> None:
        """Every spelling in the file is the deploy's name, and the file holds at least one, so
        a spelling the pattern stops reading fails here rather than passing unread."""
        text = (REPO_ROOT / path).read_text(encoding="utf-8")
        spellings = [f"{match['host'].lower()}/{match['repository']}"
                     for match in SPELLING.finditer(text)]
        assert spellings, (
            f"{path} spells no address of Shekel's that SPELLING reads ({SPELLING.pattern}): "
            f"if it names none now, take it out of SPELLING_FILES; if it spells one another "
            f"way, the pattern must read that way too."
        )
        github = {f"{host}/{named()}" for host in ("github.com", "raw.githubusercontent.com")}
        wrong = [spelled for spelled in spellings
                 if spelled != image_address() and spelled not in github]
        assert not wrong, (
            f"{path} spells Shekel's address as {wrong}, where the deploy names {named()!r}: "
            f"the package is {image_address()!r} and the repository "
            f"'github.com/{named()}', each spelled so."
        )


class TestGitignoreExcludesCosignKeys:
    """.gitignore excludes cosign private key files so a careless
    ``git add cosign.key`` in the repo root cannot leak a signing
    key.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def text(cls) -> str:
        """Return the full .gitignore source as a string."""
        return GITIGNORE.read_text(encoding="utf-8")

    def test_root_cosign_key_excluded(self, text: str) -> None:
        """``cosign.key`` (root path or any nested path) is ignored."""
        assert re.search(
            r"^cosign\.key\b", text, re.MULTILINE,
        ), (
            ".gitignore does not exclude cosign.key at the repo root; "
            "a stray ``git add`` could leak the signing key (audit "
            "finding F-155 hardening)."
        )

    def test_nested_cosign_keys_excluded(self, text: str) -> None:
        """A glob covers cosign.key files in subdirectories.

        Operators may keep keys under deploy/ or scripts/; the
        gitignore must catch those paths too.
        """
        # ``**/cosign.key`` is the canonical recursive form.  Accept
        # any equivalent that catches subdirectories.
        assert re.search(
            r"^\*\*/cosign\.key\b|^\*\.cosign\.key\b",
            text,
            re.MULTILINE,
        ), (
            ".gitignore does not exclude cosign.key in subdirectories; "
            "a key dropped under deploy/ or scripts/ would track."
        )


class TestDeployReadmeDocumentsRotation:
    """deploy/README.md carries the Image-digest-pinning + Cosign
    rotation procedure.  Operators reading the README must find the
    workflow without context-switching to the audit findings.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def text(cls) -> str:
        """Return the full deploy README source as a string."""
        return DEPLOY_README.read_text(encoding="utf-8")

    def test_readme_section_exists(self, text: str) -> None:
        """The README has an ``Image Digest Pinning`` section header."""
        assert re.search(
            r"^##\s+Image\s+Digest\s+Pinning",
            text,
            re.MULTILINE | re.IGNORECASE,
        ), (
            "deploy/README.md does not have an ``Image Digest Pinning`` "
            "section; the operator has no documented rotation procedure."
        )

    @pytest.mark.parametrize(
        "marker",
        (
            "SHEKEL_IMAGE=",
            "cosign verify",
            "F-060",
            "F-155",
            "C-36",
        ),
    )
    def test_readme_mentions_marker(self, text: str, marker: str) -> None:
        """Each load-bearing marker the operator needs appears in the
        README.  Catches a partial documentation regression where
        the workflow is renamed but the documentation lags.
        """
        assert marker in text, (
            f"deploy/README.md does not mention {marker!r}; the "
            f"operator workflow documentation is incomplete."
        )

    def test_the_verify_example_checks_the_deploy_s_one_signer(self, text: str) -> None:
        """The README's ``cosign verify`` names the one identity the deploy accepts, whole
        (``--certificate-identity``, ruling D12), and the address it pulls from, each built
        from the deploy script's one name of the repository: a move of the code that the
        deploy follows fails here until this example follows too."""
        assert f"--certificate-identity '{signing_identity()}'" in text, (
            f"deploy/README.md's cosign verify does not name {signing_identity()!r} whole, the "
            f"one signer the deploy accepts."
        )
        assert f"{image_address()}@sha256:<digest>" in text, (
            f"deploy/README.md does not name {image_address()!r}, the address the deploy pulls "
            f"a new image from."
        )
        assert "--certificate-identity-regexp" not in text, (
            "deploy/README.md still verifies by a regexp, which the deploy no longer checks."
        )
