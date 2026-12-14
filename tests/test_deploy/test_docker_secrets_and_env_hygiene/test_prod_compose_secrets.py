"""Production's compose override declares the Docker secrets and grants each service its own, the
merged configuration parses, and the runbook documents the posture (audit finding F-148).
"""

from __future__ import annotations

import re
import subprocess

import pytest
import yaml

from tests._repo_root import REPO_ROOT

from ._helpers import (
    DOCKER_COMPOSE,
    DOCKER_COMPOSE_PROD,
    RUNBOOK_SECRETS,
    DOCKER_SUBPROCESS_TIMEOUT_S,
    _docker_available,
    _service_secret_names,
)


# ──────────────────────────────────────────────────────────────────
# F-148: deploy/docker-compose.prod.yml secrets block
# ──────────────────────────────────────────────────────────────────


class TestProdComposeSecretsBlock:
    """The shared-mode prod override declares Docker secrets and grants access.

    Source-text checks complement the ``docker compose config``
    integration test below: text checks catch a misshapen secret
    declaration immediately, while the integration check catches
    structural bugs that pass the text scan but fail compose's
    schema validation.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def compose_text(cls) -> str:
        """Return the full deploy/docker-compose.prod.yml source as a string."""
        return DOCKER_COMPOSE_PROD.read_text(encoding="utf-8")

    @pytest.fixture(scope="class")
    @classmethod
    def prod_compose(cls) -> dict[str, object]:
        """Return deploy/docker-compose.prod.yml parsed into a dict.

        The access-grant assertions parse the document rather than
        regex the raw text so they accept both the short
        (``- secret_key``) and long (``- source: secret_key``) Compose
        secret syntaxes -- see ``_service_secret_names``.  The
        ``${VAR:?msg}`` interpolation tokens in the override are inert
        plain scalars to the YAML parser; the secrets structure under
        assertion does not depend on them being resolved.
        """
        return yaml.safe_load(DOCKER_COMPOSE_PROD.read_text(encoding="utf-8"))

    @pytest.mark.parametrize(
        "secret_name",
        [
            "secret_key",
            "postgres_password",
            "app_role_password",
            "totp_encryption_key",
            "valkey_password",
        ],
    )
    def test_top_level_secrets_block_declares_secret(
        self, compose_text: str, secret_name: str,
    ) -> None:
        """Each required secret has a top-level declaration with a file path."""
        # Match the YAML block: ``<name>:`` followed by an indented
        # ``file: /opt/docker/shekel/secrets/<name>`` line.
        pattern = (
            rf"^  {secret_name}:\n"
            rf"\s+file:\s+/opt/docker/shekel/secrets/{secret_name}\b"
        )
        assert re.search(pattern, compose_text, re.MULTILINE), (
            f"deploy/docker-compose.prod.yml does not declare the "
            f"``{secret_name}`` secret with a file path under "
            f"/opt/docker/shekel/secrets/.  The runbook documents "
            "this exact path; a drift would silently break operator "
            "pre-flight commands."
        )

    @pytest.mark.parametrize(
        "secret_name",
        [
            "secret_key",
            "postgres_password",
            "app_role_password",
            "totp_encryption_key",
            "valkey_password",
        ],
    )
    def test_app_service_grants_access_to_secret(
        self, prod_compose: dict[str, object], secret_name: str,
    ) -> None:
        """The app service's ``secrets:`` list grants access to every required secret."""
        granted = _service_secret_names(prod_compose, "app")
        assert secret_name in granted, (
            f"app service in deploy/docker-compose.prod.yml does not "
            f"reference ``{secret_name}`` in its ``secrets:`` list; "
            "the secret will be declared at the top level but never "
            f"mounted into /run/secrets/ for the container.  The app "
            f"service grants access to: {sorted(granted)}."
        )

    def test_db_service_grants_access_to_postgres_password(
        self, prod_compose: dict[str, object],
    ) -> None:
        """The db service mounts the postgres_password secret natively."""
        granted = _service_secret_names(prod_compose, "db")
        assert "postgres_password" in granted, (
            "db service does not mount the ``postgres_password`` "
            "docker secret; the postgres image cannot read /run/"
            "secrets/postgres_password and the POSTGRES_PASSWORD_FILE "
            f"handoff will fail at container start.  The db service "
            f"grants access to: {sorted(granted)}."
        )

    def test_db_service_uses_postgres_password_file(
        self, compose_text: str,
    ) -> None:
        """``POSTGRES_PASSWORD_FILE`` is set in the db environment.

        The postgres image's docker-entrypoint.sh reads this env var
        natively to populate the superuser password from a file.
        """
        db_match = re.search(
            r"\n  db:\n(.+?)(?=\n  \w|\nnetworks:|\nsecrets:|\Z)",
            compose_text,
            re.DOTALL,
        )
        assert db_match is not None, "db service block missing"
        db_body = db_match.group(1)
        assert re.search(
            r"POSTGRES_PASSWORD_FILE:\s+/run/secrets/postgres_password",
            db_body,
        ), (
            "db service environment does not set "
            "POSTGRES_PASSWORD_FILE=/run/secrets/postgres_password; "
            "the postgres image will not read the docker secret."
        )

    def test_db_service_overrides_postgres_password_to_empty(
        self, compose_text: str,
    ) -> None:
        """``POSTGRES_PASSWORD: ""`` is required for the postgres image's mutex.

        The postgres image's ``file_env`` helper errors when both
        POSTGRES_PASSWORD and POSTGRES_PASSWORD_FILE are non-empty
        (the "both set are exclusive" check).  Setting
        POSTGRES_PASSWORD to the empty string lets the file-backed
        branch run.
        """
        db_match = re.search(
            r"\n  db:\n(.+?)(?=\n  \w|\nnetworks:|\nsecrets:|\Z)",
            compose_text,
            re.DOTALL,
        )
        assert db_match is not None, "db service block missing"
        db_body = db_match.group(1)
        # Match either ``POSTGRES_PASSWORD: ""`` or
        # ``POSTGRES_PASSWORD: ''`` -- both are valid YAML for an
        # empty string.  The pattern is built explicitly via raw
        # strings so the pylint implicit-str-concat warning does not
        # fire on adjacent string literals.
        empty_yaml_pattern = r'POSTGRES_PASSWORD:\s+(""|' + "''" + r')'
        assert re.search(empty_yaml_pattern, db_body), (
            "db service environment does not override the base file's "
            "POSTGRES_PASSWORD interpolation to an empty string; the "
            "postgres image's file_env helper will see both env vars "
            "as non-empty and error with ``both ... are exclusive``."
        )


# ──────────────────────────────────────────────────────────────────
# F-148: docker compose merged config integration check
# ──────────────────────────────────────────────────────────────────


@pytest.mark.docker
class TestProdComposeMergedConfig:
    """``docker compose config`` parses the secrets block successfully.

    Skipped on hosts without docker.  Catches a structural break in
    the secrets block that the source-text tests above might miss
    (e.g. a YAML indentation error that slips past the regex but
    fails the schema validator).
    """

    def test_docker_compose_config_succeeds_with_secrets_block(self) -> None:
        """The merged config parses and includes every declared secret."""
        if not _docker_available():
            pytest.skip("docker not available; cannot run docker compose config")

        env = {
            "PATH": "/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin",
            "POSTGRES_PASSWORD": "test-postgres-password",
            "SECRET_KEY": "test-secret-key",
            "APP_ROLE_PASSWORD": "test-app-role-password",
            "SHEKEL_IMAGE_DIGEST": "sha256:" + "0" * 64,
            # The Valkey password the app and the valkey service
            # interpolate (``${SHEKEL_VALKEY_PASSWORD:?...}``).
            "SHEKEL_VALKEY_PASSWORD": "test-valkey-password",
        }
        result = subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                "/dev/null",
                "-f",
                str(DOCKER_COMPOSE),
                "-f",
                str(DOCKER_COMPOSE_PROD),
                "config",
            ],
            capture_output=True,
            text=True,
            timeout=DOCKER_SUBPROCESS_TIMEOUT_S,
            check=False,
            cwd=str(REPO_ROOT),
            env=env,
        )
        assert result.returncode == 0, (
            "docker compose config failed for the merged base + "
            "shared-mode override:\n"
            f"  stdout: {result.stdout}\n"
            f"  stderr: {result.stderr}"
        )
        merged = result.stdout

        # Every required secret appears in the merged top-level
        # secrets: block.  Compose annotates each secret with a
        # ``name: shekel-prod_<name>`` line; we match on the file:
        # line which must reference /opt/docker/shekel/secrets/.
        for secret in (
            "secret_key",
            "postgres_password",
            "app_role_password",
            "totp_encryption_key",
        ):
            expected = f"file: /opt/docker/shekel/secrets/{secret}"
            assert expected in merged, (
                f"merged compose config does not include the {secret} "
                f"secret with file path /opt/docker/shekel/secrets/"
                f"{secret}; the shared-mode prod stack would not mount "
                "the file at /run/secrets/<name> for the container."
            )

        # The db service's POSTGRES_PASSWORD must be the empty
        # string in the merged config -- the override step that
        # bypasses the postgres image's mutex check.
        assert 'POSTGRES_PASSWORD: ""' in merged, (
            "merged compose config does not show POSTGRES_PASSWORD as "
            'an empty string ("") on the db service; the postgres '
            "image will see both POSTGRES_PASSWORD and "
            "POSTGRES_PASSWORD_FILE as non-empty and error at start."
        )

        # Every required secret must be wired into the app service so
        # the entrypoint can read ``/run/secrets/<name>``.  Compose's
        # rendered long form is ``- source: <name>\n  target:
        # <name>``: ``target`` is the in-container *filename* (Docker
        # mounts it at /run/secrets/<target> at runtime), so ``docker
        # compose config`` never emits an absolute ``/run/secrets/``
        # path -- asserting on that prefix is wrong for either secret
        # syntax.  Parse the merged document and assert on the source-
        # name set, which is robust to the short/long split and to
        # the rendering detail.
        merged_doc = yaml.safe_load(merged)
        app_secrets = _service_secret_names(merged_doc, "app")
        for secret in (
            "secret_key",
            "postgres_password",
            "app_role_password",
            "totp_encryption_key",
        ):
            assert secret in app_secrets, (
                f"merged compose config does not wire {secret} into "
                "the app service's ``secrets:`` list; the "
                "entrypoint.sh _load_secret helper will not find the "
                f"file at /run/secrets/{secret}.  The app service "
                f"grants access to: {sorted(app_secrets)}."
            )


# ──────────────────────────────────────────────────────────────────
# Documentation -- the runbook covers the docker-secrets posture
# ──────────────────────────────────────────────────────────────────


class TestRunbookDocumentsDockerSecretsPosture:
    """``docs/runbook_secrets.md`` covers the file-backed posture.

    Operator-documentation check: the runbook is the source of truth
    for migration and rotation procedures.  A code change that adds
    docker-secrets support without runbook coverage leaves operators
    with no procedure for the new posture.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def runbook_text(cls) -> str:
        """Return the full docs/runbook_secrets.md source as a string."""
        return RUNBOOK_SECRETS.read_text(encoding="utf-8")

    def test_runbook_describes_two_postures(self, runbook_text: str) -> None:
        """The runbook explicitly contrasts env-backed and file-backed postures."""
        assert "Posture 1" in runbook_text and "Posture 2" in runbook_text, (
            "runbook_secrets.md does not split the two postures into "
            "named sections; operators cannot easily decide which "
            "posture they are running."
        )
        assert "env-backed" in runbook_text.lower(), (
            "runbook does not name the env-backed posture explicitly"
        )
        assert "file-backed" in runbook_text.lower(), (
            "runbook does not name the file-backed posture explicitly"
        )

    def test_runbook_documents_migration_procedure(
        self, runbook_text: str,
    ) -> None:
        """A concrete migration procedure appears under a section header."""
        assert "Migrating to Docker secrets" in runbook_text, (
            "runbook does not include a ``Migrating to Docker secrets`` "
            "section; operators have no documented step-by-step path "
            "from env-backed to file-backed."
        )
        # The procedure must reference the canonical secrets
        # directory path.  A drift between this path and the compose
        # file's secret declarations would silently break operators
        # following the runbook.
        assert "/opt/docker/shekel/secrets" in runbook_text, (
            "runbook migration procedure does not reference "
            "/opt/docker/shekel/secrets/; operators following the "
            "runbook would not know where to put the secret files."
        )

    def test_runbook_secret_inventory_lists_app_role_password(
        self, runbook_text: str,
    ) -> None:
        """The Secret Inventory table includes APP_ROLE_PASSWORD.

        Pre-C-38 the inventory listed three secrets; C-13 added
        APP_ROLE_PASSWORD without updating the inventory.  C-38
        closes that gap.  A regression that drops the row would
        re-create the documentation hole the audit surfaced.
        """
        # Find the inventory table -- a heading-3 ``## Secret
        # Inventory`` followed by a markdown table.  The table rows
        # have ``| `VAR` |`` shape.
        inventory_match = re.search(
            r"## Secret Inventory(.+?)## ", runbook_text, re.DOTALL,
        )
        assert inventory_match is not None, "Secret Inventory section missing"
        table_body = inventory_match.group(1)
        assert "`APP_ROLE_PASSWORD`" in table_body, (
            "Secret Inventory table does not list APP_ROLE_PASSWORD; "
            "the C-13 secret is undocumented in the inventory and "
            "operators rebuilding from disaster would miss it."
        )
