"""Image supply-chain tests: production's compose override pins the app's image, and the migrate
service's with it, to SHEKEL_IMAGE, the image's full reference, starts the copy the machine holds,
and refuses a missing pin; the base compose file and .env.example document the pin; and every
other compose image is pinned by tag and digest (audit finding F-060, finding BAL-653).
"""

from __future__ import annotations

import re

import pytest
import yaml

from tests.test_deploy._compose import production_compose_environment, render_production_compose
from tests.test_deploy._repository import image_address

from ._helpers import (
    DOCKER_COMPOSE,
    DEV_COMPOSE,
    PROD_COMPOSE_OVERRIDE,
    ENV_EXAMPLE,
    REQUIRED_PIN_PATTERN,
    _docker_available,
    TAG_AND_DIGEST_PATTERN,
    PINNED_ELSEWHERE,
    _compose_images,
)


# ──────────────────────────────────────────────────────────────────
# F-060: Image digest pinning lives in the prod override.
# ──────────────────────────────────────────────────────────────────


class TestProdComposeOverridePinsByDigest:
    """deploy/docker-compose.prod.yml takes the app service's image from
    SHEKEL_IMAGE, the image's full reference, address and digest, and
    FAILS LOUDLY when the variable is missing.  Audit findings F-060,
    F-155 / Commit C-36; ruling D11.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def parsed(cls) -> dict:
        """Return the parsed prod override document.

        Class-scoped so the YAML is parsed once and reused across
        every test in this class.
        """
        with PROD_COMPOSE_OVERRIDE.open(encoding="utf-8") as fh:
            return yaml.safe_load(fh)

    def test_app_service_overrides_image(self, parsed: dict) -> None:
        """The app service in the override declares an ``image:`` key.

        Without an override on this key, the merged compose would
        inherit the base file's ``${SHEKEL_IMAGE:-<address>:latest}``,
        which runs ``:latest`` when the pin is missing rather than
        refusing, and the pin never takes effect.
        """
        app = parsed["services"]["app"]
        assert "image" in app, (
            "deploy/docker-compose.prod.yml does not override "
            "services.app.image; the base ``:latest`` reference would "
            "be used in shared-mode production (audit finding F-060)."
        )

    def test_migrate_service_runs_the_app_s_pinned_image(self, parsed: dict) -> None:
        """The override pins the migrate service, the deploy, to the app's image.

        Without its own ``image:`` here, the migrate service would inherit the
        base file's ``:latest`` default and run whatever that tag names when the
        pin is missing, holding the database owner's password, while the app
        refuses.
        """
        services = parsed["services"]
        assert services["migrate"].get("image") == services["app"]["image"], (
            "deploy/docker-compose.prod.yml does not pin services.migrate.image "
            "to the app's pin; the deploy could run the base file's ``:latest``."
        )

    def test_image_is_the_required_pin_alone(self, parsed: dict) -> None:
        """The image override is ``${SHEKEL_IMAGE:?...}`` and nothing else.

        The ``:?`` syntax is the load-bearing fix: it makes the
        missing-variable case a hard parse failure with a clear
        remediation message, instead of silently falling back to a
        floating tag.  The line names no address of its own: the pin
        carries the address its image was pulled from, so the image
        production runs keeps that address after the image's address
        moves (ruling D11).
        """
        image = parsed["services"]["app"]["image"]
        assert REQUIRED_PIN_PATTERN.fullmatch(image), (
            f"deploy/docker-compose.prod.yml's app image is {image!r}, where "
            "it is ``${SHEKEL_IMAGE:?...}`` alone, so a missing pin fails "
            "``docker compose up`` rather than silently pulling whatever "
            "``:latest`` resolves to (audit finding F-060), and the pin "
            "names its own address (ruling D11)."
        )

    def test_the_app_starts_the_copy_the_machine_holds(self, parsed: dict) -> None:
        """The override sets the app's ``pull_policy: missing`` over the
        base file's ``always``.

        The pin may name an address that serves its image no longer:
        the old address after a move, which refuses this host.
        Measured 2026-12-14 (Docker Compose 5.8.1, the registry
        stopped): ``up`` with ``always`` FAILED for a digest the daemon
        held, so a deploy's rollback to the previous pin would fail at
        compose; with ``missing`` it started the copy held here.
        """
        policy = parsed["services"]["app"].get("pull_policy")
        assert policy == "missing", (
            f"deploy/docker-compose.prod.yml sets the app's pull_policy to "
            f"{policy!r}, where it is 'missing': with the base file's "
            "'always', compose asks the registry even for a digest the "
            "machine holds and fails when it refuses, which a rollback to "
            "an image whose address has moved meets."
        )


class TestBaseComposeDocumentsOverride:
    """The base docker-compose.yml carries a comment block warning
    operators that production must override the ``:latest`` tag with
    a digest pin.  Discoverability matters: an end user reading the
    base file must not assume ``:latest`` is the prod-safe default.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def text(cls) -> str:
        """Return the full base compose source as a string."""
        return DOCKER_COMPOSE.read_text(encoding="utf-8")

    def test_image_line_carries_c36_pointer(self, text: str) -> None:
        """The block above the ``image:`` line references C-36 and F-060.

        The comment is the documentation surface for the override
        requirement; a regression that drops it would silently
        weaken the discoverability of the production hardening.
        """
        # Find the app service block start, then read forward to the
        # image: line.  The pointer comment must appear within ~50
        # lines of the image: line (it sits directly above it in the
        # current layout).
        app_match = re.search(r"^  app:\s*$", text, re.MULTILINE)
        assert app_match is not None, "no ``app:`` service in base compose"
        # Find the image line after the app service marker: the YAML
        # anchor the migrate service runs the same image by, and a bundled
        # install's pin, SHEKEL_IMAGE (ruling plan#3753), with ``:latest``
        # at the address the deploy pulls a new target from as its default,
        # built from the deploy script's one name of the repository (ruling
        # D12).
        image_match = re.search(
            r"^    image:\s*(?:&[\w-]+\s+)?"
            rf"\$\{{SHEKEL_IMAGE:-{re.escape(image_address())}:latest\}}$",
            text[app_match.start():],
            re.MULTILINE,
        )
        assert image_match is not None, (
            f"base docker-compose.yml's app service lost the "
            f"``image: ${{SHEKEL_IMAGE:-{image_address()}:latest}}`` line, "
            f"the address the deploy pulls from.  If the image was moved "
            f"entirely to the prod override, this test must be updated to "
            f"assert on the override instead."
        )
        # Slice the block from app: to the image: line and look for
        # the audit pointer.
        block = text[app_match.start():app_match.start() + image_match.end()]
        assert "F-060" in block, (
            "base docker-compose.yml's app service block no longer "
            "mentions F-060 above the image: line; the C-36 "
            "documentation marker is missing.  Operators reading the "
            "base file would not know that ``:latest`` is intentionally "
            "non-production-safe."
        )
        assert "C-36" in block, (
            "base docker-compose.yml's app service block no longer "
            "mentions C-36 above the image: line; the documentation "
            "trail to the digest-pinning override is broken."
        )


class TestEnvExampleDocumentsThePin:
    """``.env.example`` declares SHEKEL_IMAGE so the operator
    knows to set it.  An undocumented required variable would only
    surface as a compose parse error at first ``up`` -- bad UX for
    a production deployment.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def text(cls) -> str:
        """Return the full .env.example source as a string."""
        return ENV_EXAMPLE.read_text(encoding="utf-8")

    def test_shekel_image_present(self, text: str) -> None:
        """``SHEKEL_IMAGE=`` appears as an active assignment.

        The empty value documents the operator's responsibility
        without baking a placeholder reference that could be mistaken
        for a real pin.
        """
        assert re.search(
            r"^SHEKEL_IMAGE=", text, re.MULTILINE,
        ), (
            ".env.example does not declare SHEKEL_IMAGE; "
            "operators reading the example would not know about the "
            "required variable until ``docker compose up`` failed at "
            "parse time (audit finding F-060)."
        )

    def test_documents_remediation_workflow(self, text: str) -> None:
        """The variable's leading comment block points at the
        rotation procedure in deploy/README.md.  Discoverability:
        the reader can find the next step without context-switching.
        """
        # The pointer must appear somewhere in the comment block above
        # the assignment.  We slice the file from the comment marker
        # for the digest section to the assignment line and assert on
        # the substring.
        match = re.search(
            r"((?:^#.*\n)+)SHEKEL_IMAGE=",
            text,
            re.MULTILINE,
        )
        assert match is not None, (
            ".env.example's SHEKEL_IMAGE has no leading comment "
            "block; the operator has no inline guidance."
        )
        block = match.group(1)
        for marker in ("F-060", "C-36", "deploy/README.md"):
            assert marker in block, (
                f".env.example's SHEKEL_IMAGE comment block does "
                f"not mention {marker!r}; the documentation trail is "
                f"incomplete."
            )


@pytest.mark.docker
class TestComposeOverrideRequiresDigest:
    """Subprocess test: ``docker compose config`` against the merged
    base + prod override must FAIL when SHEKEL_IMAGE is unset and
    SUCCEED with the image pinned.

    This is the highest-fidelity check: it exercises compose's actual
    interpolation and merge, so a regression in the ``:?`` syntax, in
    the env var name or in which file's ``pull_policy`` wins surfaces
    here even if the file-content tests above pass.
    """

    def test_missing_digest_fails_compose_parse(self) -> None:
        """Without SHEKEL_IMAGE, ``docker compose config`` exits non-zero
        with the override's remediation message, which names the
        variable and its shape.  This is the load-bearing security
        property: the operator CANNOT accidentally deploy without a pin.
        """
        if not _docker_available():
            pytest.skip("docker not available")
        env = production_compose_environment()
        del env["SHEKEL_IMAGE"]
        result = render_production_compose(env)
        assert result.returncode != 0, (
            f"docker compose config succeeded WITHOUT "
            f"SHEKEL_IMAGE set; the ``:?`` required-form "
            f"interpolation is broken.\n"
            f"  stdout: {result.stdout}\n  stderr: {result.stderr}"
        )
        # The remediation text in deploy/docker-compose.prod.yml, which
        # tells the operator what to set and in what shape.
        combined = result.stdout + result.stderr
        assert "SHEKEL_IMAGE=<address>@sha256:<digest>" in combined, (
            f"compose error does not carry the override's remediation "
            f"message; the operator would not know what to set.\n"
            f"  stdout: {result.stdout}\n  stderr: {result.stderr}"
        )

    def test_pinned_digest_succeeds(self) -> None:
        """With SHEKEL_IMAGE set to a full reference, the merged compose
        parses, its app image is that reference, and its app pulls only
        what the machine lacks: the override's ``missing`` wins over the
        base file's ``always`` in the merge.
        """
        if not _docker_available():
            pytest.skip("docker not available")
        env = production_compose_environment()
        result = render_production_compose(env)
        assert result.returncode == 0, (
            f"docker compose config failed WITH SHEKEL_IMAGE set to "
            f"{env['SHEKEL_IMAGE']!r}; the override pinning is broken.\n"
            f"  stdout: {result.stdout}\n  stderr: {result.stderr}"
        )
        app = yaml.safe_load(result.stdout)["services"]["app"]
        assert app["image"] == env["SHEKEL_IMAGE"], (
            f"merged compose runs the app from {app['image']!r}, where it "
            f"runs the pin {env['SHEKEL_IMAGE']!r}; check the ``image:`` "
            f"override in deploy/docker-compose.prod.yml."
        )
        assert app.get("pull_policy") == "missing", (
            f"merged compose gives the app pull_policy "
            f"{app.get('pull_policy')!r}, where the override's 'missing' "
            f"wins over the base file's 'always'."
        )
        # The deploy runs the web server's pinned build: a migrate
        # service left on the base file's ``:latest`` would run
        # whatever that tag names, with the owner's password.
        migrate = yaml.safe_load(result.stdout)["services"]["migrate"]
        assert migrate["image"] == env["SHEKEL_IMAGE"], (
            f"merged compose runs the deploy from {migrate['image']!r}, where "
            f"it runs the app's pin {env['SHEKEL_IMAGE']!r}."
        )


class TestEveryComposeImageIsPinnedByDigest:
    """Every image a compose file names is ``name:tag@sha256:<digest>``, so a push to a tag
    cannot change what a ``docker compose up`` runs (finding BAL-653): the tag says which
    version, the digest pins its bytes.  The app's and the image scan's probe's are pinned
    elsewhere (:data:`PINNED_ELSEWHERE`)."""

    def test_every_image_names_its_tag_and_digest(self) -> None:
        """Each compose image but those pinned elsewhere carries a tag and a sha256 digest;
        the census found the compose files production and dev use, and the exempt lines are
        still where the exemptions say, so neither can pass by reading nothing."""
        files, images = _compose_images()
        assert {"docker-compose.yml", "docker-compose.dev.yml",
                "deploy/docker-compose.prod.yml"} <= set(files), files
        assert PINNED_ELSEWHERE <= images.keys(), sorted(images)
        unpinned = {f"{name} {service}": image for (name, service), image in images.items()
                    if (name, service) not in PINNED_ELSEWHERE
                    and not TAG_AND_DIGEST_PATTERN.match(image)}
        assert not unpinned, (
            f"compose images pinned by tag alone: {unpinned}.  Pin each as "
            "``name:tag@sha256:<digest>``, the digest the multi-arch index's, read with "
            "``docker buildx imagetools inspect name:tag`` (finding BAL-653).")


class TestDevComposeRunsProductionsImages:
    """Each service ``docker-compose.dev.yml`` and ``docker-compose.yml`` both run from an
    image runs ONE image in both, tag and digest, so dev exercises what production runs (parity
    audit findings D04, the store, and D15, the database).  An interim fence (ruling
    plan#2560): each file still writes the pin, until step plan#2561 gives each image one
    home, a service file both extend, and deletes this class."""

    def test_each_service_both_files_run_from_an_image_runs_one_image(self) -> None:
        """The services both files run from an image (``db`` and ``valkey``; the app is built
        in dev) name the same image in each, so a bump of one file alone fails here."""
        _files, images = _compose_images()
        base, dev = ({service: image for (name, service), image in images.items()
                      if name == path.name} for path in (DOCKER_COMPOSE, DEV_COMPOSE))
        shared = {service: (base[service], dev[service]) for service in base.keys() & dev.keys()}
        assert {"db", "valkey"} <= shared.keys(), sorted(shared)
        differing = {name: pair for name, pair in shared.items() if pair[0] != pair[1]}
        assert not differing, (
            f"docker-compose.dev.yml runs other images than docker-compose.yml: {differing}.  "
            "Move both files' pins in one change (ruling plan#2560; plan#2561 gives each one "
            "home).")
